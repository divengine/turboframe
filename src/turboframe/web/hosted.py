# SPDX-License-Identifier: GPL-3.0-or-later
"""The hosted web mode's server: accounts, sign-in, sessions per tab (docs/multiuser-web.md, 6, 7.1, 7.3, 8.3).

``HostedServer(argv, config)`` serves the application ``argv`` to the accounts of ``config`` (``web.config``). The
local ``--web`` mode (``web.server``) does not change.

Routes (6.1)::

    GET  /                   the page, in login state or application state (by the cookie)
    GET  /static/NAME        the page's fixed files
    GET  /ws/login           a login context (7.1), within max_login; refused once signed in
    POST /auth               {"ticket": T}: a one-use ticket for the authentication cookie
    GET  /ws[?session=ID]    the application session: this tab's own taken back, or a new one (6.4)
    POST /logout             ends the sign-in and its sessions, clears the cookie

- Every request's ``Host`` must be the public URL's; every WebSocket and ``POST`` must have its ``Origin``. ``POST``
  bodies are small JSON. Under HTTPS the cookie is ``__Host-`` and ``Secure``, and ``Strict-Transport-Security`` is
  sent (without ``includeSubDomains``).
- TLS is the server's own (``server.tls``: TLS 1.2 or later) or a proxy's on this machine (``behind_proxy``: the
  client address for the throttle is then ``X-Forwarded-For``'s last entry, from loopback only).
- A login context is a process of its own per tab that runs none of the application's code
  (``python -I -m turboframe.ui.login``; a frozen executable runs its login hook instead), in an empty temporary
  folder with the allow-listed environment. It sends ``turboframe-login`` (user, password, workspace) on its output;
  the server never forwards that type, verifies it (``web.auth.sign_in``: throttle, Argon2id), and answers it
  (``turboframe-login-result``) or gives the page a ticket (``["turboframe-signed-in", T]``) and ends it.
- A session is the application's process, inside the isolation backend's sandbox when there is one (11.2), with
  its account's folders and environment (``hosting.Folders``, ``hosting.session_env``) and its context
  (``hosting.HostingContext``). A dropped connection detaches it: it keeps running, its output is dropped, until
  its tab takes it back (``turboframe-redraw``) or ``reconnect_grace`` ends it.
- The rules (limits, idle, lifetime, notices, reconnection) are ``web.sessions.SessionManager``'s; a timer asks it
  what is due every ``TICK`` seconds and ends processes accordingly.

No access log is kept. The server never logs a password, a ticket or a cookie.
"""

from __future__ import annotations

__all__ = ["HOOK_MARK", "LOGIN_MODULE", "ROLE_ENV", "TICK", "HostedServer", "Relay", "driver_env", "hosted_page",
           "login_command"]

import asyncio
import html
import json
import os
import secrets
import shutil
import signal
import ssl
import sys
import tempfile
import time
from collections import deque
from collections.abc import Callable, Iterable, Sequence
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from aiohttp import WSMsgType, web

from turboframe import hosting, isolation, process
from turboframe.hosting import Folders, HostedWorkspace, HostingContext, Identity
from turboframe.i18n import _
from turboframe.web import MAX_COLS, MAX_ROWS, MIN_COLS, MIN_ROWS, WEB_CHILD_ENV, WebUsageError
from turboframe.web.auth import WRONG, LoginThrottle, YamlAccounts, client_address, sign_in
from turboframe.web.config import HostedConfig, cookie_name
from turboframe.web.driver import DRIVER
from turboframe.web.server import CSP, ESCAPE_NUDGES, MAX_MESSAGE, NUDGE, QUIT_GRACE, STATIC, STATIC_FILES, packet
from turboframe.web.sessions import Ended, LoginEnded, Notice, Refused, Session, SessionManager, SignIn

LOGIN_MODULE = "turboframe.ui.login"
ROLE_ENV = "TURBOFRAME_WEB_ROLE"  # "login": a frozen executable's login hook runs the login desktop instead
HOOK_MARK = "_turboframe_login_hook"  # set on sys by the login hook of a frozen executable
LOGIN_ACCOUNT = "turboframe-login"  # the sandbox's account for login contexts
TICK = 1.0  # seconds between two looks at what is due
MAX_BODY = 4096  # bytes of a POST's JSON
MAX_FIELD = 1024  # characters of a user name, password or workspace id from a login context
STDERR_KEPT = 64 * 1024
UNSAVED_WAIT = 2.0  # seconds the other tabs have to say what they have not saved (8.2)
MAX_TITLES = 20  # titles of unsaved documents kept from one tab's answer
SIGNED_OUT = ("logout", "logout-elsewhere", "idle", "lifetime", "revoked", "ended")  # reasons the page may show


def driver_env(cols: int, rows: int) -> dict[str, str]:
    """What a login context's or a session's process needs to speak the web protocol through TurboFrame's driver."""
    return {"TEXTUAL_DRIVER": DRIVER, "TEXTUAL_FPS": "60", "TEXTUAL_COLOR_SYSTEM": "truecolor",
            "TERM_PROGRAM": "turboframe-web", "COLUMNS": str(cols), "ROWS": str(rows), "PYTHONUNBUFFERED": "1",
            WEB_CHILD_ENV: "1"}


def login_command() -> list[str]:
    """The login context's command: the server's own interpreter, isolated (``-I``: no current folder, no
    ``PYTHON*`` variables, no user site-packages), running TurboFrame's login module only. A frozen executable is
    the application itself: it runs its login hook (``ROLE_ENV=login``) and refuses without one."""
    if getattr(sys, "frozen", False):
        if not getattr(sys, HOOK_MARK, False):
            raise WebUsageError(_("this executable was built without TurboFrame's login hook (docs/multiuser-web.md, "
                                  "7.1), so it cannot serve the hosted mode"))
        return [sys.executable]
    return [sys.executable, "-I", "-m", LOGIN_MODULE]


def hosted_page(title: str, res: tuple[int, int] | None, state: str) -> str:
    """The page: a terminal, in ``login`` or ``app`` state (the client connects to /ws/login or /ws)."""
    size = f"{res[0]}x{res[1]}" if res else ""
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{html.escape(title)}</title>
<link rel="stylesheet" href="/static/xterm.css"><link rel="stylesheet" href="/static/turboframe-web.css">
<script src="/static/xterm.js"></script><script src="/static/addon-fit.js"></script>
</head><body class="{'fixed' if res else 'auto'}" data-mode="hosted" data-state="{html.escape(state)}"
data-busy="{html.escape(_('The server is busy or this account has all its sessions open: try again in a moment.'))}">
<div id="terminal" data-res="{size}"></div>
<div id="ended" hidden><p id="ended-why">{html.escape(_('The session has ended.'))}</p>
<p>{html.escape(_('Reload the page to sign in again.'))}</p></div>
<script src="/static/client.js"></script>
</body></html>"""


class Relay:
    """One process speaking Textual's web protocol, and the page it is attached to (or none: detached, its output
    dropped). ``on_meta`` gets every meta packet but ``exit`` and ``open_url``; nothing else reaches the page."""

    def __init__(self, proc: Any, *, on_meta: Callable[[dict], Any] | None = None,
                 resizable: bool = True) -> None:
        self.process = proc
        self.socket: web.WebSocketResponse | None = None
        self.on_meta = on_meta
        self.resizable = resizable
        self.ended = asyncio.Event()
        self.stderr: deque[bytes] = deque()
        self._stderr_bytes = 0
        self._nudges: list[asyncio.TimerHandle] = []
        self._tasks: list[asyncio.Task] = []

    def start(self) -> None:
        self._tasks = [asyncio.ensure_future(self._pump_output()), asyncio.ensure_future(self._pump_errors())]

    async def to_page(self, message: Any) -> None:
        socket = self.socket
        if socket is not None and not socket.closed:
            try:
                await socket.send_str(json.dumps(message))
            except (ConnectionResetError, RuntimeError):
                pass

    async def write_meta(self, data: dict) -> None:
        await self._write(packet(b"M", json.dumps(data).encode("utf-8")))

    async def _write(self, data: bytes) -> None:
        stdin = getattr(self.process, "stdin", None)
        if stdin is None or stdin.is_closing():
            return
        try:
            stdin.write(data)
            await stdin.drain()
        except (BrokenPipeError, ConnectionResetError, RuntimeError, OSError):
            pass

    async def _pump_output(self) -> None:
        out = self.process.stdout
        try:
            for _line in range(50):  # whatever the program prints before the protocol starts
                line = await out.readline()
                if not line or line == b"__GANGLION__\n":
                    break
            while True:
                kind = await out.readexactly(1)
                size = int.from_bytes(await out.readexactly(4), "big")
                if size > 64 * 1024 * 1024:
                    break
                payload = await out.readexactly(size)
                if kind == b"D":
                    socket = self.socket
                    if socket is not None and not socket.closed:  # detached: dropped
                        try:
                            await socket.send_bytes(payload)
                        except (ConnectionResetError, RuntimeError):
                            pass
                elif kind == b"M":
                    meta = json.loads(payload)
                    if not isinstance(meta, dict):
                        continue
                    if meta.get("type") == "exit":
                        break
                    if meta.get("type") == "open_url" and str(meta.get("url", "")).startswith(("http://",
                                                                                               "https://")):
                        await self.to_page(["open_url", {"url": meta["url"]}])
                    elif self.on_meta is not None:
                        await self.on_meta(meta)
        except (asyncio.IncompleteReadError, ConnectionResetError, ValueError, OSError):
            pass
        finally:
            self.ended.set()

    async def _pump_errors(self) -> None:
        err = getattr(self.process, "stderr", None)
        if err is None:
            return
        try:
            while chunk := await err.read(4096):
                self.stderr.append(chunk)
                self._stderr_bytes += len(chunk)
                while self._stderr_bytes > STDERR_KEPT and len(self.stderr) > 1:
                    self._stderr_bytes -= len(self.stderr.popleft())
        except (ConnectionResetError, OSError):
            pass

    async def handle(self, message: str) -> None:
        """A message from the page: ``["stdin", text]``, ``["resize", {...}]``, ``["focus"]``, ``["blur"]``,
        ``["ping", value]``; anything else is ignored. Nothing from the page becomes a meta type of its choosing."""
        try:
            kind, *rest = json.loads(message)
        except (ValueError, TypeError):
            return
        if kind == "stdin" and rest and isinstance(rest[0], str):
            await self._write(packet(b"D", rest[0].encode("utf-8")))
            if "\x1b" in rest[0]:
                self._nudge_after_escape()
        elif kind == "resize" and rest and isinstance(rest[0], dict) and self.resizable:
            width, height = rest[0].get("width"), rest[0].get("height")
            if (isinstance(width, int) and isinstance(height, int)
                    and MIN_COLS <= width <= MAX_COLS and MIN_ROWS <= height <= MAX_ROWS):
                await self.write_meta({"type": "resize", "width": width, "height": height})
        elif kind in ("focus", "blur"):
            await self.write_meta({"type": kind})
        elif kind == "ping" and rest and isinstance(rest[0], str) and len(rest[0]) < 64:
            await self.to_page(["pong", rest[0]])

    def _nudge_after_escape(self) -> None:
        loop = asyncio.get_running_loop()
        for handle in self._nudges:
            handle.cancel()
        self._nudges = [loop.call_later(after, lambda: asyncio.ensure_future(self.write_meta(NUDGE)))
                        for after in ESCAPE_NUDGES]

    async def stop(self, *, grace: float = QUIT_GRACE) -> None:
        """Ask the process to quit; kill it, and what it started, if it has not after ``grace`` seconds."""
        for handle in self._nudges:
            handle.cancel()
        proc = self.process
        if proc.returncode is None:
            await self.write_meta({"type": "quit"})
            try:
                await asyncio.wait_for(asyncio.shield(proc.wait()), grace)
            except asyncio.TimeoutError:
                process.kill_group(proc)
                process.kill(proc)
                await asyncio.shield(proc.wait())
        process.kill_group(proc)  # what it left behind in its group, if anything
        for task in self._tasks:
            if task is asyncio.current_task():
                continue  # stopped from its own pump: it ends by itself
            try:
                await asyncio.wait_for(task, grace)
            except (asyncio.TimeoutError, asyncio.CancelledError):
                task.cancel()
        self.ended.set()


class HostedServer:
    """Serve ``argv`` (the application's command, started once per tab) to the accounts of ``config``.

    ``authenticator`` (``YamlAccounts`` by default) and ``login_argv`` (``login_command()``) are for tests and for
    applications that bring their own; ``clock`` drives the session rules. ``hosted_env`` names environment
    variables the application needs (``launch(hosted_env=...)``)."""

    def __init__(self, argv: Sequence[str], config: HostedConfig, *, title: str | None = None,
                 authenticator: YamlAccounts | None = None, login_argv: Sequence[str] | None = None,
                 hosted_env: Iterable[str] = (), clock: Callable[[], float] = time.monotonic,
                 wall: Callable[[], float] = time.time,
                 backend: isolation.Backend | None = None) -> None:
        self.argv = list(argv)
        self.config = config
        server = config.server
        self.title = server.title or title or "TurboFrame"
        self.accounts = authenticator or YamlAccounts.from_config(config)
        self.throttle = LoginThrottle(config.login, clock=clock)
        self.manager = SessionManager(config.sessions, clock=clock, wall=wall)
        self.login_argv = list(login_argv) if login_argv is not None else None
        self.hosted_env = tuple(hosted_env)
        execution = config.execution
        self.backend = backend if backend is not None else (
            None if execution.isolation == "none" else isolation.backend(execution.isolation))
        parts = urlsplit(server.public_url)
        self.public_url = server.public_url
        self.host = parts.netloc.lower()
        self.secure = parts.scheme == "https"
        self.cookie = cookie_name(server.public_url)
        self._logins: dict[str, Relay] = {}
        self._questions: dict[str, dict[str, asyncio.Future]] = {}  # logout checks waiting for other tabs
        self._runner: web.AppRunner | None = None
        self._ticker: asyncio.Task | None = None
        self._stopped: asyncio.Event | None = None

    # -- checks ---------------------------------------------------------------------------------------------

    def _host_ok(self, request: web.Request) -> bool:
        return request.headers.get("Host", "").lower() == self.host

    def _origin_ok(self, request: web.Request) -> bool:
        return request.headers.get("Origin", "").lower() == self.public_url

    def _signed_in(self, request: web.Request) -> SignIn | None:
        return self.manager.sign_in(request.cookies.get(self.cookie))

    def _address(self, request: web.Request) -> str:
        return client_address(request.remote or "", request.headers.get("X-Forwarded-For"),
                              behind_proxy=self.config.server.behind_proxy)

    def _size(self, request: web.Request) -> tuple[int, int]:
        if self.config.server.res:
            return self.config.server.res
        try:
            cols, rows = int(request.query.get("width", "80")), int(request.query.get("height", "24"))
        except ValueError:
            cols, rows = 80, 24
        return max(MIN_COLS, min(MAX_COLS, cols)), max(MIN_ROWS, min(MAX_ROWS, rows))

    # -- the application ------------------------------------------------------------------------------------

    def make_app(self) -> web.Application:
        app = web.Application(middlewares=[self._guard], client_max_size=MAX_BODY)
        app.add_routes([web.get("/", self.index), web.get("/static/{name}", self.static),
                        web.get("/ws/login", self.login_socket), web.post("/auth", self.auth),
                        web.get("/ws", self.session_socket), web.post("/logout", self.logout)])
        app.on_startup.append(self._start_ticker)
        app.on_shutdown.append(self._shutdown)
        return app

    @web.middleware
    async def _guard(self, request: web.Request, handler):
        if not self._host_ok(request):  # another name for this server: DNS rebinding, or a misrouted request
            return web.Response(status=421, text="Misdirected request\n")
        if request.method == "POST" and not self._origin_ok(request):
            return web.Response(status=403, text="Forbidden origin\n")
        response = await handler(request)
        response.headers.setdefault("Content-Security-Policy", CSP)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        response.headers.setdefault("Cross-Origin-Opener-Policy", "same-origin")
        response.headers.setdefault("Cache-Control", "no-store")
        if self.secure:
            response.headers.setdefault("Strict-Transport-Security", "max-age=31536000")
        return response

    async def index(self, request: web.Request) -> web.StreamResponse:
        state = "app" if self._signed_in(request) else "login"
        return web.Response(text=hosted_page(self.title, self.config.server.res, state), content_type="text/html")

    async def static(self, request: web.Request) -> web.StreamResponse:
        kind = STATIC_FILES.get(request.match_info["name"])
        if kind is None:
            raise web.HTTPNotFound()
        return web.Response(body=(STATIC / request.match_info["name"]).read_bytes(), content_type=kind)

    def _set_cookie(self, response: web.StreamResponse, value: str) -> None:
        response.set_cookie(self.cookie, value, httponly=True, samesite="Strict", path="/", secure=self.secure,
                            max_age=int(self.config.sessions.lifetime))

    async def auth(self, request: web.Request) -> web.StreamResponse:
        """``{"ticket": T}``: the ticket, once, for the cookie."""
        try:
            data = await request.json()
        except (ValueError, web.HTTPException):
            return web.Response(status=400, text="Bad request\n")
        ticket = data.get("ticket") if isinstance(data, dict) else None
        found = self.manager.redeem(ticket) if isinstance(ticket, str) and len(ticket) < 256 else None
        if found is None:
            return web.Response(status=403, text="Forbidden\n")
        ident, _sign_in = found
        response = web.json_response({"ok": True})
        self._set_cookie(response, ident)
        return response

    async def logout(self, request: web.Request) -> web.StreamResponse:
        """End this browser's sign-in and every tab of it; the cookie is cleared even if it had ended already."""
        current = self._signed_in(request)
        if current is not None:
            await self._end_all(self.manager.logout(current))
        response = web.json_response({"ok": True})
        response.del_cookie(self.cookie, path="/", secure=self.secure, httponly=True, samesite="Strict")
        return response

    # -- login contexts -------------------------------------------------------------------------------------

    async def login_socket(self, request: web.Request) -> web.StreamResponse:
        if not self._origin_ok(request):
            return web.Response(status=403, text="Forbidden origin\n")
        if self._signed_in(request) is not None:
            return web.Response(status=409, text="Signed in already\n")
        try:
            login = self.manager.open_login()
        except Refused as refused:
            return web.Response(status=429, text=str(refused) + "\n")
        socket = web.WebSocketResponse(heartbeat=20, max_msg_size=MAX_MESSAGE)
        await socket.prepare(request)
        folder = Path(tempfile.mkdtemp(prefix="turboframe-login-"))
        address = self._address(request)
        relay: Relay | None = None
        try:
            try:
                proc = await self._start_login(folder, self._size(request))
            except (OSError, WebUsageError) as error:
                print(_("the login desktop did not start: {why}").format(why=error), file=sys.stderr)
                return socket
            relay = Relay(proc, resizable=self.config.server.res is None)
            relay.on_meta = lambda meta: self._login_meta(login, relay, meta, address)
            relay.socket = socket
            self._logins[login] = relay
            relay.start()
            reason = request.query.get("reason", "")
            await relay.write_meta({"type": "turboframe-login-setup", "title": self.title,
                                    "theme": self.config.server.theme or "",
                                    "reason": reason if reason in SIGNED_OUT else ""})
            await self._serve(socket, relay, lambda: self.manager.login_input(login))
        finally:
            self.manager.close_login(login)
            self._logins.pop(login, None)
            if relay is not None:
                await relay.stop()
            if not socket.closed:
                await socket.close()
            shutil.rmtree(folder, ignore_errors=True)
        return socket

    async def _start_login(self, folder: Path, size: tuple[int, int]):
        argv = self.login_argv if self.login_argv is not None else login_command()
        env = {**hosting.session_env(Folders(folder), base=os.environ), **driver_env(*size)}
        if getattr(sys, "frozen", False):
            env[ROLE_ENV] = "login"
        if self.backend is not None:
            sandbox = isolation.Sandbox(LOGIN_ACCOUNT, workspace=folder, home=folder,
                                        install=isolation.default_install(), env=env)
            inside_workspace, inside_home = self.backend.inside(sandbox)
            env = {**hosting.session_env(Folders(inside_home), base=os.environ), **driver_env(*size)}
            sandbox = isolation.Sandbox(LOGIN_ACCOUNT, workspace=folder, home=folder,
                                        install=isolation.default_install(), env=env)
            return process.track(await self.backend.start(argv, sandbox, stdin=asyncio.subprocess.PIPE,
                                                          stdout=asyncio.subprocess.PIPE,
                                                          stderr=asyncio.subprocess.PIPE))
        return await process.start(*argv, group=True, stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
                                   stderr=asyncio.subprocess.PIPE, env=env, cwd=str(folder))

    async def _login_meta(self, login: str, relay: Relay, meta: dict, address: str) -> None:
        """A login context's meta: only ``turboframe-login`` means something; nothing is forwarded to the page."""
        if meta.get("type") != "turboframe-login":
            return
        username, password = meta.get("username"), meta.get("password")
        workspace = meta.get("workspace")
        if not (isinstance(username, str) and isinstance(password, str) and len(username) <= MAX_FIELD
                and len(password) <= MAX_FIELD and (workspace is None or isinstance(workspace, str))):
            await relay.write_meta({"type": "turboframe-login-result", "ok": False, "message": _(WRONG)})
            return
        identity = await sign_in(self.accounts, self.throttle, username, password, address)
        if identity is None:
            await relay.write_meta({"type": "turboframe-login-result", "ok": False, "message": _(WRONG)})
            return
        chosen = self._workspace_for(identity, workspace)
        if chosen is None:  # several workspaces and none chosen yet: the login desktop asks which
            choices = [{"id": w, "title": self.config.workspaces[w].title or w} for w in identity.workspaces
                       if w in self.config.workspaces]
            await relay.write_meta({"type": "turboframe-login-result", "ok": False, "choose": choices})
            return
        try:
            ticket = self.manager.issue_ticket(login, identity, chosen)
        except (KeyError, ValueError):  # the context ended meanwhile
            return
        await relay.to_page(["turboframe-signed-in", ticket])
        socket = relay.socket
        relay.socket = None
        if socket is not None and not socket.closed:
            await socket.close()

    def _workspace_for(self, identity: Identity, wanted: str | None) -> str | None:
        usable = [w for w in identity.workspaces if w in self.config.workspaces]
        if wanted is not None:
            return wanted if wanted in usable else None
        return usable[0] if len(usable) == 1 else None

    # -- sessions -------------------------------------------------------------------------------------------

    async def session_socket(self, request: web.Request) -> web.StreamResponse:
        if not self._origin_ok(request):
            return web.Response(status=403, text="Forbidden origin\n")
        current = self._signed_in(request)
        if current is None:
            return web.Response(status=403, text="Forbidden\n")
        try:
            session, new = self.manager.attach(current, request.query.get("session"))
        except Refused as refused:
            return web.Response(status=429, text=str(refused) + "\n")
        socket = web.WebSocketResponse(heartbeat=20, max_msg_size=MAX_MESSAGE)
        await socket.prepare(request)
        if new:
            try:
                proc = await self._start_session(current, self._size(request))
            except (OSError, ValueError) as error:
                self.manager.end_session(session)
                print(_("the application did not start: {why}").format(why=error), file=sys.stderr)
                await socket.close()
                return socket
            relay = Relay(proc, resizable=self.config.server.res is None)
            relay.on_meta = lambda meta: self._session_meta(session, meta)
            session.handle = relay
            relay.socket = socket
            relay.start()
            asyncio.ensure_future(self._watch(session, relay))
        else:
            relay = session.handle
            relay.socket = socket
            await relay.write_meta({"type": "turboframe-redraw"})
        await relay.to_page(["turboframe-session", session.id])
        try:
            await self._serve(socket, relay, lambda: self.manager.input(session))
        finally:
            if relay.socket is socket:
                relay.socket = None
                if not relay.ended.is_set() and session in session.sign_in.sessions:
                    self.manager.detach(session)  # a dropped connection: the tab may take it back
        return socket

    async def _session_meta(self, session: Session, meta: dict) -> None:
        """What a session may ask (8.2): which other tabs of its sign-in hold unsaved changes
        (``turboframe-logout-check``), its own answer to that question (``turboframe-unsaved``), and to log out
        (``turboframe-logout``). Nothing else from a session means anything to the server."""
        kind = meta.get("type")
        if kind == "turboframe-unsaved":
            waiting = self._questions.get(str(meta.get("id", "")), {})
            future = waiting.get(session.id)
            if future is not None and not future.done():
                count = meta.get("count")
                titles = meta.get("titles")
                titles = [str(t)[:200] for t in titles[:MAX_TITLES]] if isinstance(titles, list) else []
                future.set_result({"count": count if isinstance(count, int) and count >= 0 else len(titles),
                                   "titles": titles})
        elif kind == "turboframe-logout-check" and session in session.sign_in.sessions:
            asyncio.ensure_future(self._logout_check(session))  # not in the pump: its screen keeps coming
        elif kind == "turboframe-logout" and session in session.sign_in.sessions:
            asyncio.ensure_future(self._logout(session))  # ending it stops this very pump

    async def _logout_check(self, session: Session) -> None:
        tabs = await self._ask_unsaved(session)
        await session.handle.write_meta({"type": "turboframe-logout-check-result", "tabs": tabs})

    async def _logout(self, session: Session) -> None:
        ended = self.manager.logout(session.sign_in)
        await asyncio.gather(*(self._end(e.session, "logout" if e.session is session else "logout-elsewhere")
                               for e in ended), return_exceptions=True)

    async def _ask_unsaved(self, asking: Session) -> list[dict]:
        """Ask every other tab of ``asking``'s sign-in, attached or not, what it has not saved; wait at most
        ``UNSAVED_WAIT``. The tabs with something unsaved, and those that did not answer (``answered: false``)."""
        others = [s for s in asking.sign_in.sessions if s is not asking and s.handle is not None
                  and not s.handle.ended.is_set()]
        if not others:
            return []
        loop = asyncio.get_running_loop()
        question = secrets.token_hex(8)
        waiting = {s.id: loop.create_future() for s in others}
        self._questions[question] = waiting
        try:
            for other in others:
                await other.handle.write_meta({"type": "turboframe-unsaved?", "id": question})
            await asyncio.wait(list(waiting.values()), timeout=UNSAVED_WAIT)
        finally:
            self._questions.pop(question, None)
        tabs = []
        for future in waiting.values():
            if not future.done():
                tabs.append({"answered": False})
            elif future.result()["count"]:
                tabs.append({"answered": True, **future.result()})
        return tabs

    async def _watch(self, session: Session, relay: Relay) -> None:
        """The application ended by itself (the user quit it): its place is freed and its page told."""
        await relay.ended.wait()
        if session in session.sign_in.sessions:
            self.manager.end_session(session)
            await relay.to_page(["turboframe-signed-out", "ended"])
            socket = relay.socket
            if socket is not None and not socket.closed:
                await socket.close()
            await relay.stop()

    def context(self, current: SignIn, workspace_root: Path, home: Path) -> HostingContext:
        """The context a session of ``current`` gets, with the paths as it sees them."""
        ws = self.config.workspaces[current.workspace]
        availability = self.backend.check() if self.backend is not None else None
        return HostingContext(
            user=current.identity,
            workspace=HostedWorkspace(ws.id, ws.title or ws.id, workspace_root, ws.hard_links, ws.cross_mounts),
            home=home, programs=self.config.execution.programs,
            isolation=self.config.execution.isolation if self.backend is not None else "none",
            guarantees=tuple(sorted(availability.guarantees)) if availability else (),
            started=current.started_wall, ends=self.manager.ends_wall(current))

    def session_command(self, current: SignIn, size: tuple[int, int]) -> tuple[dict[str, str], Folders, Path]:
        """The environment, the account's folders and the workspace root for a new session of ``current``
        (the paths as the session will see them: inside the sandbox when there is one)."""
        folders = Folders.of(self.config.server.state, current.account)
        root = self.config.workspaces[current.workspace].root
        inside_root, inside_home = root, folders.home
        if self.backend is not None:
            inside_root, inside_home = self.backend.inside(
                isolation.Sandbox(current.account, workspace=root, home=folders.home))
        ctx = self.context(current, inside_root, inside_home)
        env = {**hosting.session_env(Folders(inside_home), names=self.hosted_env), **driver_env(*size),
               **ctx.environ()}
        env.pop("TEXTUAL", None)  # no devtools from the server's environment
        return env, folders, root

    async def _start_session(self, current: SignIn, size: tuple[int, int]):
        env, folders, root = self.session_command(current, size)
        folders.create()
        execution = self.config.execution
        if self.backend is not None:
            sandbox = isolation.Sandbox(current.account, workspace=root, home=folders.home,
                                        install=isolation.default_install(), ro_paths=execution.ro_paths,
                                        rw_paths=execution.rw_paths, network=execution.network,
                                        limits=execution.limits, env=env)
            return process.track(await self.backend.start(self.argv, sandbox, stdin=asyncio.subprocess.PIPE,
                                                          stdout=asyncio.subprocess.PIPE,
                                                          stderr=asyncio.subprocess.PIPE))
        return await process.start(*self.argv, group=True, stdin=asyncio.subprocess.PIPE,
                                   stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE, env=env,
                                   cwd=str(root))

    async def _serve(self, socket: web.WebSocketResponse, relay: Relay, touched: Callable[[], None]) -> None:
        """The page's messages to ``relay`` until the page or the process goes."""
        ended = asyncio.ensure_future(relay.ended.wait())
        try:
            async for message in socket:
                if message.type == WSMsgType.TEXT:
                    touched()
                    await relay.handle(message.data)
                elif message.type == WSMsgType.ERROR:
                    break
                if ended.done():
                    break
        finally:
            ended.cancel()

    # -- ends -----------------------------------------------------------------------------------------------

    async def _end(self, session: Session, reason: str) -> None:
        relay: Relay | None = session.handle
        if relay is None:
            return
        await relay.to_page(["turboframe-signed-out", reason])
        socket = relay.socket
        relay.socket = None
        if socket is not None and not socket.closed:
            await socket.close()
        await relay.stop()

    async def _end_all(self, ended: list[Ended]) -> None:
        await asyncio.gather(*(self._end(e.session, e.reason) for e in ended), return_exceptions=True)

    async def tick(self) -> None:
        """Act on what the session rules say is due now."""
        for event in self.manager.tick():
            if isinstance(event, Ended):
                asyncio.ensure_future(self._end(event.session, event.reason))
            elif isinstance(event, Notice) and event.session.handle is not None:
                await event.session.handle.write_meta({"type": "turboframe-notice", "kind": "lifetime",
                                                       "ends": event.ends_wall})
            elif isinstance(event, LoginEnded):
                relay = self._logins.pop(event.login, None)
                if relay is not None and relay.socket is not None and not relay.socket.closed:
                    await relay.socket.close()

    async def _start_ticker(self, app: web.Application) -> None:
        async def run() -> None:
            while True:
                await asyncio.sleep(TICK)
                try:
                    await self.tick()
                except Exception as error:  # noqa: BLE001 - one bad tick must not stop the timer
                    print(f"turboframe: {type(error).__name__}: {error}", file=sys.stderr)

        self._ticker = asyncio.ensure_future(run())

    async def _shutdown(self, app: web.Application | None = None) -> None:
        if self._ticker is not None:
            self._ticker.cancel()
        await self._end_all(self.manager.revoke())
        for relay in list(self._logins.values()):
            if relay.socket is not None and not relay.socket.closed:
                await relay.socket.close()

    # -- running --------------------------------------------------------------------------------------------

    def ssl_context(self) -> ssl.SSLContext | None:
        """The server's own TLS (``server.tls``): TLS 1.2 or later, the file's certificate and key."""
        server = self.config.server
        if not server.tls:
            return None
        context = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH)
        context.minimum_version = ssl.TLSVersion.TLSv1_2
        context.load_cert_chain(str(server.certificate), str(server.key))
        return context

    def check(self) -> None:
        """Before binding: the isolation backend's trial (11.2, rule 5). ``isolation.IsolationUnavailable`` with
        the reason: the server does not start rather than run sessions unconfined."""
        if self.backend is not None:
            self.backend.require()

    async def start(self) -> None:
        self.check()
        process.opening()
        self._runner = web.AppRunner(self.make_app(), access_log=None, handle_signals=False)
        await self._runner.setup()
        server = self.config.server
        site = web.TCPSite(self._runner, server.host, server.port, ssl_context=self.ssl_context())
        try:
            await site.start()
        except OSError:
            await self._runner.cleanup()
            self._runner = None
            raise

    async def stop(self) -> None:
        if self._runner is not None:
            await self._runner.cleanup()
            self._runner = None
        process.closing()
        await process.settle()
        process.kill_all()

    def describe(self) -> list[str]:
        """What the server says when it starts: where, how many workspaces and accounts, what programs may do."""
        server, execution = self.config.server, self.config.execution
        where = f"[{server.host}]:{server.port}" if ":" in server.host else f"{server.host}:{server.port}"
        lines = [_("Serving {title} at {url} (listening on {where}{how})").format(
            title=self.title, url=self.public_url, where=where,
            how=_(", TLS") if server.tls else _(", behind a proxy") if server.behind_proxy else "")]
        lines.append(_("{workspaces} workspaces, {accounts} accounts; sessions: at most {total}, {per_user} per "
                       "account").format(workspaces=len(self.config.workspaces), accounts=len(self.config.accounts),
                                         total=self.config.sessions.max_total,
                                         per_user=self.config.sessions.max_per_user))
        if execution.programs == "allow" and self.backend is not None:
            lines.append(_("Programs and consoles: allowed, inside the {name} sandbox").format(
                name=execution.isolation))
        else:
            lines.append(_("Programs and consoles: disabled"))
        lines.append(_("Changes to the configuration take effect when the server restarts. Press Ctrl+C to stop."))
        return lines

    async def run(self) -> None:
        """Serve until Ctrl+C or SIGTERM."""
        await self.start()
        for line in self.describe():
            print(line, flush=True)
        self._stopped = asyncio.Event()
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGINT, signal.SIGTERM):
            try:
                loop.add_signal_handler(sig, self._stopped.set)
            except (NotImplementedError, RuntimeError):  # Windows: Ctrl+C cancels asyncio.run's task instead
                pass
        if hasattr(signal, "SIGBREAK"):
            signal.signal(signal.SIGBREAK, lambda *_args: loop.call_soon_threadsafe(self._stopped.set))
        try:
            await self._stopped.wait()
        finally:
            await self.stop()

    def serve(self) -> None:
        """``run()`` until stopped; ``OSError`` when the address cannot be bound, ``isolation.IsolationUnavailable``
        when the configured isolation does not work here."""
        try:
            asyncio.run(self.run())
        except KeyboardInterrupt:
            pass
