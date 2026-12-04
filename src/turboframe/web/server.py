# SPDX-License-Identifier: GPL-3.0-or-later
"""The web server of ``--web``: the application's sessions behind a page and a WebSocket (the ``web`` extra).

The protocol is Textual's own web driver (``textual.drivers.web_driver``): a session's process is the application
started with ``TEXTUAL_DRIVER`` set; it writes packets on its standard output (``D`` data for the terminal, ``M``
meta as JSON) after a ``__GANGLION__`` line, and reads ``D`` (keys, as the terminal sends them) and ``M`` (resize,
focus, blur, quit) packets on its standard input. The page is a terminal (xterm.js, served from this package)
that shows the data and sends the keys.

What protects it, since a browser page can talk to any port of this machine:

- it serves loopback addresses only (``turboframe.web.parse_address`` refuses the others);
- a secret token, printed once on the terminal in the URL to open, is exchanged on the first visit for an
  HttpOnly, SameSite=Strict cookie, and the page drops the token from its address; the page and the WebSocket
  need that cookie;
- the ``Host`` header must name the address served (another name pointed at 127.0.0.1, DNS rebinding, is
  refused) and the WebSocket's ``Origin`` must be the page's own (no other site's page connects);
- the page forbids every outside source (``Content-Security-Policy``): it loads its scripts and styles from here;
- sessions are limited (``max_sessions``), messages too, and a session's process is the application's command,
  fixed when the server started: nothing the browser sends becomes a command, and no shell is involved;
- no access log is kept, so the token is never written anywhere but the terminal that started the server.

A session ends with its tab: the application is asked to quit and, if it has not after ``QUIT_GRACE`` seconds,
killed with what it started (its process group, on POSIX). Ctrl+C ends every session, then the server.
"""

from __future__ import annotations

import asyncio
import hmac
import html
import json
import os
import secrets
import signal
import sys
import time
import webbrowser
from collections import deque
from pathlib import Path

from aiohttp import WSMsgType, web

from turboframe import process
from turboframe.i18n import _
from turboframe.web import MAX_COLS, MAX_ROWS, MIN_COLS, MIN_ROWS, WEB_CHILD_ENV, WebOptions

__all__ = ["COOKIE", "COOKIE_TTL", "MAX_MESSAGE", "QUIT_GRACE", "STATIC", "Session", "TOKEN_TTL", "WebServer",
           "page_html"]

STATIC = Path(__file__).with_name("static")
STATIC_FILES = {"xterm.js": "text/javascript", "addon-fit.js": "text/javascript", "client.js": "text/javascript",
                "xterm.css": "text/css", "turboframe-web.css": "text/css"}
COOKIE = "turboframe_session"  # the cookie's name is this and the port: cookies do not tell ports apart
TOKEN_TTL = 600.0  # seconds the printed address works if nobody opens it; it works once
COOKIE_TTL = 12 * 3600.0  # seconds the browser's cookie lets it in, from when the address was opened
MAX_MESSAGE = 1 << 20  # bytes a browser message may have (a paste included)
QUIT_GRACE = 5.0  # seconds a session's application has to quit before it is killed
# An Escape: Textual waits ESCDELAY (100 ms) for what may follow it, and resolves a lone Escape, and an Escape and a
# letter (Alt+X), on its parser's next tick. On Windows its web driver reads its input with no timeout, so that tick
# comes only with the next input: Escape (closing a menu) and Alt+letter waited for the next key. A meta packet the
# driver ignores wakes the read; these are the delays, after keys with an Escape, at which one is sent.
ESCAPE_NUDGES = (0.15, 0.4)
NUDGE = {"type": "turboframe-tick"}  # not a type Textual's web driver handles: it only makes its parser tick
STDERR_KEPT = 64 * 1024  # bytes of a session's error output kept, to show when it fails
CSP = ("default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
       "font-src 'self'; connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'")


def page_html(title: str, res: tuple[int, int] | None) -> str:
    """The page: a terminal, fixed at ``res`` cells or following the window."""
    size = f"{res[0]}x{res[1]}" if res else ""
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{html.escape(title)}</title>
<link rel="stylesheet" href="/static/xterm.css"><link rel="stylesheet" href="/static/turboframe-web.css">
<script src="/static/xterm.js"></script><script src="/static/addon-fit.js"></script>
</head><body class="{'fixed' if res else 'auto'}">
<div id="terminal" data-res="{size}"></div>
<div id="ended" hidden><p>{html.escape(_('The session has ended.'))}</p>
<p>{html.escape(_('Reload the page to start the application again.'))}</p></div>
<script src="/static/client.js"></script>
</body></html>"""


def packet(kind: bytes, payload: bytes) -> bytes:
    return kind + len(payload).to_bytes(4, "big") + payload


class Session:
    """One browser tab: the application's process and the WebSocket it talks through."""

    def __init__(self, server: "WebServer", socket: web.WebSocketResponse, size: tuple[int, int]) -> None:
        self.server = server
        self.socket = socket
        self.size = size
        self.process: asyncio.subprocess.Process | None = None
        self.stderr: deque[bytes] = deque()
        self._stderr_bytes = 0
        self._nudges: list[asyncio.TimerHandle] = []

    async def start(self) -> None:
        cols, rows = self.size
        env = dict(os.environ, TEXTUAL_DRIVER="textual.drivers.web_driver:WebDriver", TEXTUAL_FPS="60",
                   TEXTUAL_COLOR_SYSTEM="truecolor", TERM_PROGRAM="turboframe-web", COLUMNS=str(cols),
                   ROWS=str(rows), PYTHONUNBUFFERED="1", **{WEB_CHILD_ENV: "1"})
        env.pop("TEXTUAL", None)  # no devtools from the server's environment
        self.process = await process.start(*self.server.argv, group=True, stdin=asyncio.subprocess.PIPE,
                                           stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
                                           env=env, cwd=self.server.cwd)

    async def meta(self, data: dict) -> None:
        await self._write(packet(b"M", json.dumps(data).encode("utf-8")))

    async def _write(self, data: bytes) -> None:
        stdin = self.process.stdin if self.process is not None else None
        if stdin is None or stdin.is_closing():
            return
        try:
            stdin.write(data)
            await stdin.drain()
        except (BrokenPipeError, ConnectionResetError, RuntimeError):
            pass

    async def pump_output(self) -> None:
        """The application's packets to the browser, until it ends (then the page says the session ended)."""
        out = self.process.stdout
        try:
            for _line in range(50):  # whatever the program prints before the protocol starts
                line = await out.readline()
                if not line or line == b"__GANGLION__\n":
                    break
            while True:
                kind = await out.readexactly(1)
                size = int.from_bytes(await out.readexactly(4), "big")
                payload = await out.readexactly(size)
                if kind == b"D":
                    await self.socket.send_bytes(payload)
                elif kind == b"M":
                    meta = json.loads(payload)
                    if meta.get("type") == "exit":
                        break
                    if meta.get("type") == "open_url" and str(meta.get("url", "")).startswith(("http://",
                                                                                               "https://")):
                        await self.socket.send_str(json.dumps(["open_url", {"url": meta["url"]}]))
                # P (file deliveries) is not served: downloads are not part of the web mode yet
        except (asyncio.IncompleteReadError, ConnectionResetError, ValueError):
            pass
        finally:
            if not self.socket.closed:
                await self.socket.close()

    async def pump_errors(self) -> None:
        err = self.process.stderr
        while chunk := await err.read(4096):
            self.stderr.append(chunk)
            self._stderr_bytes += len(chunk)
            while self._stderr_bytes > STDERR_KEPT and len(self.stderr) > 1:
                self._stderr_bytes -= len(self.stderr.popleft())

    async def handle(self, message: str) -> None:
        """A message from the page: ``["stdin", text]``, ``["resize", {"width", "height"}]``, ``["focus"]``,
        ``["blur"]`` or ``["ping", value]``. Anything else is ignored."""
        trace = os.environ.get("TURBOFRAME_WEB_TRACE")  # tests only: what each page sent, keys included
        if trace:
            with open(trace, "a", encoding="utf-8") as out:
                out.write(f"{id(self)} {message!r}\n")
        try:
            kind, *rest = json.loads(message)
        except (ValueError, TypeError):
            return
        if kind == "stdin" and rest and isinstance(rest[0], str):
            await self._write(packet(b"D", rest[0].encode("utf-8")))
            if "\x1b" in rest[0]:
                self._nudge_after_escape()
        elif kind == "resize" and rest and isinstance(rest[0], dict) and self.server.options.res is None:
            width, height = rest[0].get("width"), rest[0].get("height")
            if (isinstance(width, int) and isinstance(height, int)
                    and MIN_COLS <= width <= MAX_COLS and MIN_ROWS <= height <= MAX_ROWS):
                self.size = (width, height)
                await self.meta({"type": "resize", "width": width, "height": height})
        elif kind in ("focus", "blur"):
            await self.meta({"type": kind})
        elif kind == "ping" and rest and isinstance(rest[0], str) and len(rest[0]) < 64:
            await self.socket.send_str(json.dumps(["pong", rest[0]]))

    def _nudge_after_escape(self) -> None:
        """Make the application's parser tick once an Escape's delay is over (see ``ESCAPE_NUDGES``)."""
        try:
            delay = int(os.environ.get("ESCDELAY", "100")) / 1000
        except ValueError:
            delay = 0.1
        loop = asyncio.get_running_loop()
        for handle in self._nudges:
            handle.cancel()
        self._nudges = [loop.call_later(max(after, delay * 1.5 + after - ESCAPE_NUDGES[0]),
                                        lambda: asyncio.ensure_future(self.meta(NUDGE)))
                        for after in ESCAPE_NUDGES]

    async def stop(self) -> None:
        """Ask the application to quit; kill it, and what it started, if it has not after ``QUIT_GRACE``."""
        for handle in self._nudges:
            handle.cancel()
        proc = self.process
        if proc is None or proc.returncode is not None:
            return
        await self.meta({"type": "quit"})
        try:
            await asyncio.wait_for(asyncio.shield(proc.wait()), QUIT_GRACE)
        except asyncio.TimeoutError:
            process.kill_group(proc)
            await asyncio.shield(proc.wait())
        process.kill_group(proc)  # what it left behind in its group, if anything

    def failure(self) -> str:
        """The end of the application's error output, when it ended with an error."""
        return b"".join(self.stderr).decode("utf-8", "replace").strip()


class WebServer:
    """Serve ``argv`` (an application's command, started once per browser tab) on ``options``' address."""

    def __init__(self, argv: list[str], options: WebOptions, *, title: str | None = None, max_sessions: int = 4,
                 cwd: str | None = None) -> None:
        self.argv = list(argv)
        self.options = options
        self.title = title or Path(argv[-1] if len(argv) > 1 else argv[0]).stem or "TurboFrame"
        self.max_sessions = max_sessions
        self.cwd = cwd
        self.token = secrets.token_urlsafe(32)  # in the URL to open: once, within TOKEN_TTL
        self.cookie = secrets.token_urlsafe(32)  # what the browser keeps instead, for COOKIE_TTL
        self.token_issued = time.monotonic()
        self.token_used = False
        self.cookie_expires = 0.0  # no cookie is good until the token is used
        self.sessions: set[Session] = set()
        self._runner: web.AppRunner | None = None
        self._stopped: asyncio.Event | None = None

    @property
    def cookie_name(self) -> str:
        """``COOKIE`` and the port: a browser sends a host's cookies to every port of it, so two servers on one
        machine (two applications, or one at two sizes) would otherwise overwrite each other's cookie."""
        return f"{COOKIE}_{self.port}"

    # ------------------------------------------------------------ addresses
    @property
    def port(self) -> int:
        return self.options.port

    @property
    def url(self) -> str:
        """The address to open, with the token."""
        return f"http://{self.options.url_host}:{self.port}/?token={self.token}"

    def allowed_hosts(self) -> set[str]:
        """The ``Host`` headers that name this server: its address, and ``localhost`` for a loopback one."""
        port = self.port
        names = {f"{self.options.url_host}:{port}", f"localhost:{port}"}
        if self.options.host.lower() == "localhost":
            names |= {f"127.0.0.1:{port}", f"[::1]:{port}"}
        return {n.lower() for n in names}

    def _host_ok(self, request: web.Request) -> bool:
        return request.headers.get("Host", "").lower() in self.allowed_hosts()

    def _cookie_ok(self, request: web.Request) -> bool:
        return (time.monotonic() < self.cookie_expires
                and hmac.compare_digest(request.cookies.get(self.cookie_name, ""), self.cookie))

    # ------------------------------------------------------------ the application
    def make_app(self) -> web.Application:
        app = web.Application(middlewares=[self._guard])
        app.add_routes([web.get("/", self.index), web.get("/ws", self.websocket),
                        web.get("/static/{name}", self.static)])
        app.on_shutdown.append(self._close_sessions)
        return app

    @web.middleware
    async def _guard(self, request: web.Request, handler):
        if not self._host_ok(request):  # another name for this machine: DNS rebinding
            return web.Response(status=421, text="Misdirected request\n")
        response = await handler(request)
        response.headers.setdefault("Content-Security-Policy", CSP)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        response.headers.setdefault("Cross-Origin-Opener-Policy", "same-origin")
        response.headers.setdefault("Cache-Control", "no-store")
        return response

    async def index(self, request: web.Request) -> web.StreamResponse:
        token = request.query.get("token")
        if token is not None:
            if self._cookie_ok(request):  # this browser is in already (the address again, from its history)
                raise web.HTTPSeeOther("/")
            if not hmac.compare_digest(token, self.token):
                return web.Response(status=403, text=_("Forbidden: open the address the terminal printed.") + "\n")
            if self.token_used:
                return web.Response(status=403, text=_(
                    "This address was opened already, and works once. Restart the server for a new one.") + "\n")
            if time.monotonic() - self.token_issued > TOKEN_TTL:
                return web.Response(status=403, text=_(
                    "This address has expired. Restart the server for a new one.") + "\n")
            self.token_used = True  # in history, a log or a scrollback, it opens nothing any more
            self.cookie_expires = time.monotonic() + COOKIE_TTL
            moved = web.HTTPSeeOther("/")  # the token leaves the address bar
            moved.set_cookie(self.cookie_name, self.cookie, httponly=True, samesite="Strict", path="/",
                             max_age=int(COOKIE_TTL))
            raise moved
        if not self._cookie_ok(request):
            return web.Response(status=403, text=_("Forbidden: open the address the terminal printed.") + "\n")
        return web.Response(text=page_html(self.title, self.options.res), content_type="text/html")

    async def static(self, request: web.Request) -> web.StreamResponse:
        name = request.match_info["name"]
        kind = STATIC_FILES.get(name)
        if kind is None:
            raise web.HTTPNotFound()
        return web.Response(body=(STATIC / name).read_bytes(), content_type=kind,
                            headers={"Cache-Control": "no-store"})

    async def websocket(self, request: web.Request) -> web.StreamResponse:
        if not self._cookie_ok(request):
            return web.Response(status=403, text="Forbidden\n")
        origin = request.headers.get("Origin", "")
        if origin.lower() != f"http://{request.headers.get('Host', '').lower()}":  # another site's page
            return web.Response(status=403, text="Forbidden origin\n")
        if len(self.sessions) >= self.max_sessions:
            return web.Response(status=429, text=_("Too many sessions: close another tab first.") + "\n")
        size = self.options.res or self._size_from(request)
        socket = web.WebSocketResponse(heartbeat=20, max_msg_size=MAX_MESSAGE)
        await socket.prepare(request)
        session = Session(self, socket, size)
        self.sessions.add(session)
        try:
            await session.start()
        except (OSError, asyncio.CancelledError) as exc:
            self.sessions.discard(session)
            print(_("the application did not start: {why}").format(why=exc), file=sys.stderr)
            await socket.close()
            return socket
        tasks = [asyncio.ensure_future(session.pump_output()), asyncio.ensure_future(session.pump_errors())]
        try:
            async for message in socket:
                if message.type == WSMsgType.TEXT:
                    await session.handle(message.data)
                elif message.type == WSMsgType.ERROR:
                    break
        finally:
            await session.stop()
            for task in tasks:
                try:
                    await asyncio.wait_for(task, QUIT_GRACE)
                except (asyncio.TimeoutError, asyncio.CancelledError):
                    task.cancel()
            self.sessions.discard(session)
            code = session.process.returncode if session.process is not None else None
            if code not in (0, None) and session.failure():
                print(_("the application ended with {code}:").format(code=code), file=sys.stderr)
                print(session.failure()[-4000:], file=sys.stderr)
        return socket

    @staticmethod
    def _size_from(request: web.Request) -> tuple[int, int]:
        try:
            cols = int(request.query.get("width", "80"))
            rows = int(request.query.get("height", "24"))
        except ValueError:
            cols, rows = 80, 24
        return max(MIN_COLS, min(MAX_COLS, cols)), max(MIN_ROWS, min(MAX_ROWS, rows))

    async def _close_sessions(self, app: web.Application | None = None) -> None:
        await asyncio.gather(*(s.socket.close() for s in list(self.sessions)), return_exceptions=True)
        await asyncio.gather(*(s.stop() for s in list(self.sessions)), return_exceptions=True)

    # ------------------------------------------------------------ running
    async def start(self) -> None:
        """Bind and serve (``OSError`` when the address cannot be bound); for ``serve`` and the tests."""
        self.token_issued = time.monotonic()  # TOKEN_TTL counts from when the address can be opened
        process.opening()
        self._runner = web.AppRunner(self.make_app(), access_log=None, handle_signals=False)
        await self._runner.setup()
        # reuse_address as asyncio sets it: on POSIX the port is bound again at once after a stop that closed its
        # sessions (their connections wait in TIME_WAIT on this side), and a port another server listens on is
        # still refused; on Windows it is not set, which there would let another socket take the port
        site = web.TCPSite(self._runner, self.options.host, self.options.port)
        try:
            await site.start()
        except OSError:
            await self._runner.cleanup()
            self._runner = None
            raise
        if self.options.port == 0:  # a free port chosen by the system (the tests)
            sockets = site._server.sockets if site._server is not None else []  # noqa: SLF001
            if sockets:
                self.options = WebOptions(self.options.host, sockets[0].getsockname()[1], self.options.res)

    async def stop(self) -> None:
        """End every session, then the server."""
        await self._close_sessions()
        if self._runner is not None:
            await self._runner.cleanup()
            self._runner = None
        process.closing()
        await process.settle()
        process.kill_all()

    async def run(self, *, open_browser: bool = False) -> None:
        await self.start()
        size = f"{self.options.res[0]}x{self.options.res[1]}" if self.options.res else _("the browser's window")
        print(_("Serving {title} at {url}").format(title=self.title, url=self.url), flush=True)
        print(_("The address opens once, within {minutes} minutes; then that browser stays in for {hours} hours. "
                "Restarting the server gives a new address and shuts every browser out.").format(
                    minutes=int(TOKEN_TTL // 60), hours=int(COOKIE_TTL // 3600)), flush=True)
        print(_("Terminal size: {size}. Press Ctrl+C to stop.").format(size=size), flush=True)
        if open_browser:
            webbrowser.open(self.url)
        self._stopped = asyncio.Event()
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGINT, signal.SIGTERM):
            try:
                loop.add_signal_handler(sig, self._stopped.set)
            except (NotImplementedError, RuntimeError):  # Windows: Ctrl+C cancels asyncio.run's task instead
                pass
        if hasattr(signal, "SIGBREAK"):  # Windows' Ctrl+Break: by default it ends the process with no cleanup
            signal.signal(signal.SIGBREAK, lambda *_args: loop.call_soon_threadsafe(self._stopped.set))
        try:
            await self._stopped.wait()
        finally:
            await self.stop()

    def serve(self, *, open_browser: bool = False) -> None:
        """Serve until Ctrl+C; ``OSError`` when the address cannot be bound (a port in use)."""
        try:
            asyncio.run(self.run(open_browser=open_browser))
        except KeyboardInterrupt:
            pass
