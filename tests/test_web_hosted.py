# SPDX-License-Identifier: GPL-3.0-or-later
"""turboframe.web.hosted: the hosted server's routes, sign-in, sessions and ends (docs/multiuser-web.md, 6, 7.1, 7.3,
8.3), with aiohttp's test server and fake processes: no application and no login desktop runs."""

from __future__ import annotations

import asyncio
import json
import os
import sys
import textwrap
from pathlib import Path

import pytest

pytest.importorskip("aiohttp")
pytest.importorskip("ruamel.yaml")
pytest.importorskip("argon2")

from aiohttp import DummyCookieJar, WSMsgType, WSServerHandshakeError  # noqa: E402
from aiohttp.test_utils import TestClient, TestServer  # noqa: E402
from argon2 import PasswordHasher  # noqa: E402

from turboframe import hosting  # noqa: E402
from turboframe.hosting import ENV  # noqa: E402
from turboframe.web import WEB_CHILD_ENV, WebUsageError, hosted  # noqa: E402
from turboframe.web.auth import LoginThrottle, YamlAccounts  # noqa: E402
from turboframe.web.config import load  # noqa: E402
from turboframe.web.hosted import HostedServer, driver_env, login_command  # noqa: E402

CHEAP = PasswordHasher(time_cost=1, memory_cost=8, parallelism=1)
PASSWORD = "correct horse"
HOST = "127.0.0.1:8000"
URL = f"http://{HOST}"


class FakeStdin:
    def __init__(self, owner: FakeProcess) -> None:
        self.owner = owner
        self.data = bytearray()

    def write(self, data: bytes) -> None:
        self.data += data
        if b'"type": "quit"' in data:
            self.owner.finish(0)

    async def drain(self) -> None:
        pass

    def is_closing(self) -> bool:
        return self.owner.returncode is not None

    def metas(self) -> list[dict]:
        out, data = [], bytes(self.data)
        while data:
            kind, size = data[:1], int.from_bytes(data[1:5], "big")
            if kind == b"M":
                out.append(json.loads(data[5:5 + size]))
            data = data[5 + size:]
        return out


class FakeProcess:
    """A process that speaks Textual's web protocol as the test says."""

    pid = 999999

    def __init__(self) -> None:
        self.stdout = asyncio.StreamReader()
        self.stderr = asyncio.StreamReader()
        self.stdin = FakeStdin(self)
        self.returncode: int | None = None
        self._done = asyncio.Event()
        self.stdout.feed_data(b"__GANGLION__\n")

    def draw(self, data: bytes) -> None:
        self.stdout.feed_data(b"D" + len(data).to_bytes(4, "big") + data)

    def meta(self, data: dict) -> None:
        payload = json.dumps(data).encode()
        self.stdout.feed_data(b"M" + len(payload).to_bytes(4, "big") + payload)

    def finish(self, code: int) -> None:
        if self.returncode is None:
            self.returncode = code
            self.stdout.feed_eof()
            self.stderr.feed_eof()
            self._done.set()

    def kill(self) -> None:
        self.finish(-9)

    async def wait(self) -> int:
        await self._done.wait()
        return self.returncode


@pytest.fixture(autouse=True)
def no_delays(monkeypatch):
    monkeypatch.setattr(LoginThrottle, "DELAY_STEP", 0.0)
    monkeypatch.setattr(LoginThrottle, "DELAY_MAX", 0.0)
    monkeypatch.setattr(hosted, "QUIT_GRACE", 0.5)


def configuration(tmp_path: Path, *, server: str | None = None, login: str = "", sessions: str = "") -> Path:
    for name in ("docs", "notes", "state"):
        (tmp_path / name).mkdir(exist_ok=True)
    hashed = CHEAP.hash(PASSWORD)
    server = server or f"""
        server:
          listen: "{HOST}"
          public_url: "{URL}"
          state: {tmp_path / 'state'}
        """
    path = tmp_path / "web.yaml"
    path.write_text("version: 1\n" + textwrap.dedent(server) + textwrap.dedent(f"""
        workspaces:
          - id: docs
            root: {tmp_path / 'docs'}
          - id: notes
            root: {tmp_path / 'notes'}
            title: Notes
        accounts:
          - id: ana
            name: Ana
            password: "{hashed}"
            workspaces: [docs]
          - id: bea
            name: Bea
            password: "{hashed}"
            workspaces: [docs, notes]
        """) + textwrap.dedent(login) + textwrap.dedent(sessions), encoding="utf-8")
    if os.name == "posix":
        path.chmod(0o600)
    return path


class Hosted:
    """A hosted server for one test; ``logins`` and ``sessions`` are the fake processes it started."""

    def __init__(self, tmp_path: Path, **config) -> None:
        self.config = load(configuration(tmp_path, **config))
        self.server = HostedServer(["app"], self.config, title="Hosted test",
                                   authenticator=YamlAccounts(self.config.accounts, using=CHEAP))
        self.logins: list[FakeProcess] = []
        self.sessions: list[FakeProcess] = []
        self.envs: list[dict] = []

        async def start_login(folder, size):
            self.logins.append(FakeProcess())
            return self.logins[-1]

        async def start_session(current, size):
            env, _folders, _root = self.server.session_command(current, size)
            self.envs.append(env)
            self.sessions.append(FakeProcess())
            return self.sessions[-1]

        self.server._start_login = start_login
        self.server._start_session = start_session

    async def __aenter__(self):
        self.client = TestClient(TestServer(self.server.make_app()), cookie_jar=DummyCookieJar())
        await self.client.start_server()
        return self

    async def __aexit__(self, *exc):
        await self.client.close()

    def headers(self, cookie: str | None = None, **extra) -> dict:
        found = {"Host": HOST, "Origin": URL, **extra}
        if cookie:
            found["Cookie"] = f"{self.server.cookie}={cookie}"
        return found

    async def login(self):
        return await self.client.ws_connect("/ws/login", headers=self.headers())

    async def sign_in(self, user: str = "ana", workspace: str | None = None) -> str:
        """The whole sign-in, as the page and the login desktop do it: the cookie's value."""
        ws = await self.login()
        await until(lambda: self.logins)
        fake = self.logins[-1]
        fake.meta({"type": "turboframe-login", "username": user, "password": PASSWORD, "workspace": workspace})
        message = await ws.receive_json(timeout=10)
        assert message[0] == "turboframe-signed-in"
        await ws.close()
        response = await self.client.post("/auth", json={"ticket": message[1]}, headers=self.headers())
        assert response.status == 200
        return response.cookies[self.server.cookie].value

    async def open(self, cookie: str, session: str | None = None):
        path = "/ws" + (f"?session={session}" if session else "")
        ws = await self.client.ws_connect(path, headers=self.headers(cookie))
        message = await ws.receive_json(timeout=10)
        assert message[0] == "turboframe-session"
        return ws, message[1]


async def until(predicate, timeout: float = 10.0) -> None:
    loop = asyncio.get_running_loop()
    end = loop.time() + timeout
    while not predicate():
        assert loop.time() < end, "timed out"
        await asyncio.sleep(0.01)


async def test_host_and_origin_are_checked(tmp_path):
    async with Hosted(tmp_path) as h:
        assert (await h.client.get("/", headers={"Host": "evil.example:8000"})).status == 421
        page = await h.client.get("/", headers=h.headers())
        assert page.status == 200 and 'data-state="login"' in await page.text()
        assert (await h.client.post("/auth", json={"ticket": "x"}, headers={"Host": HOST})).status == 403
        assert (await h.client.post("/logout", headers=h.headers(Origin="https://evil.example"))).status == 403
        for path in ("/ws/login", "/ws"):
            with pytest.raises(WSServerHandshakeError) as refused:
                await h.client.ws_connect(path, headers=h.headers(Origin="https://evil.example"))
            assert refused.value.status == 403
        assert "Strict-Transport-Security" not in page.headers  # plain HTTP on loopback


async def test_sign_in_the_ticket_and_the_cookie(tmp_path):
    async with Hosted(tmp_path) as h:
        ws = await h.login()
        await until(lambda: h.logins)
        fake = h.logins[0]
        assert fake.stdin.metas()[0] == {"type": "turboframe-login-setup", "title": "Hosted test", "theme": "",
                                         "reason": ""}
        fake.meta({"type": "turboframe-login", "username": "ana", "password": "wrong!", "workspace": None})
        await until(lambda: len(fake.stdin.metas()) > 1)
        assert fake.stdin.metas()[1] == {"type": "turboframe-login-result", "ok": False,
                                         "message": "Wrong user name or password."}
        fake.meta({"type": "turboframe-login", "username": "ana", "password": PASSWORD, "workspace": None})
        signed = await ws.receive_json(timeout=10)
        assert signed[0] == "turboframe-signed-in"
        assert (await ws.receive(timeout=10)).type in (WSMsgType.CLOSE, WSMsgType.CLOSED, WSMsgType.CLOSING)
        await until(lambda: fake.returncode is not None)  # the login context ended
        auth = await h.client.post("/auth", json={"ticket": signed[1]}, headers=h.headers())
        assert auth.status == 200
        cookie = auth.cookies[h.server.cookie]
        assert cookie["httponly"] and cookie["samesite"] == "Strict" and cookie["path"] == "/"
        again = await h.client.post("/auth", json={"ticket": signed[1]}, headers=h.headers())
        assert again.status == 403  # once
        page = await h.client.get("/", headers=h.headers(cookie.value))
        assert 'data-state="app"' in await page.text()
        with pytest.raises(WSServerHandshakeError) as refused:
            await h.client.ws_connect("/ws/login", headers=h.headers(cookie.value))
        assert refused.value.status == 409


async def test_the_login_context_never_reaches_the_page(tmp_path):
    async with Hosted(tmp_path) as h:
        ws = await h.login()
        await until(lambda: h.logins)
        fake = h.logins[0]
        fake.meta({"type": "turboframe-login", "username": "ana", "password": "nope", "workspace": None})
        fake.meta({"type": "turboframe-something", "secret": PASSWORD})
        fake.draw(b"drawn")
        message = await ws.receive(timeout=10)
        assert message.type == WSMsgType.BINARY and message.data == b"drawn"  # only the screen goes to the page
        await ws.close()


async def test_several_workspaces_are_chosen_in_the_login_desktop(tmp_path):
    async with Hosted(tmp_path) as h:
        ws = await h.login()
        await until(lambda: h.logins)
        fake = h.logins[0]
        fake.meta({"type": "turboframe-login", "username": "bea", "password": PASSWORD, "workspace": None})
        await until(lambda: len(fake.stdin.metas()) > 1)
        assert fake.stdin.metas()[1]["choose"] == [{"id": "docs", "title": "docs"}, {"id": "notes", "title": "Notes"}]
        fake.meta({"type": "turboframe-login", "username": "bea", "password": PASSWORD, "workspace": "notes"})
        assert (await ws.receive_json(timeout=10))[0] == "turboframe-signed-in"
        await ws.close()


async def test_login_contexts_are_bounded(tmp_path):
    async with Hosted(tmp_path, sessions="sessions:\n  max_login: 1\n") as h:
        first = await h.login()
        await until(lambda: h.logins)
        with pytest.raises(WSServerHandshakeError) as refused:
            await h.login()
        assert refused.value.status == 429
        await first.close()


async def test_a_session_its_environment_and_its_context(tmp_path, monkeypatch):
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "x")
    async with Hosted(tmp_path) as h:
        cookie = await h.sign_in()
        with pytest.raises(WSServerHandshakeError) as refused:
            await h.client.ws_connect("/ws", headers=h.headers())  # no cookie
        assert refused.value.status == 403
        ws, _session = await h.open(cookie)
        h.sessions[0].draw(b"screen")
        message = await ws.receive(timeout=10)
        assert message.type == WSMsgType.BINARY and message.data == b"screen"
        env = h.envs[0]
        assert "AWS_SECRET_ACCESS_KEY" not in env and env[WEB_CHILD_ENV] == "1"
        assert env["TEXTUAL_DRIVER"] == "turboframe.web.driver:TurboFrameWebDriver"
        ctx = hosting.HostingContext.from_json(env[ENV])
        assert ctx.user.id == "ana" and ctx.workspace.root == tmp_path / "docs" and not ctx.programs_allowed
        assert ctx.home == tmp_path / "state" / "ana" / "home" and env["HOME"] == str(ctx.home)
        assert ctx.ends - ctx.started == h.config.sessions.lifetime
        await ws.close()


async def test_a_dropped_connection_is_taken_back_by_its_tab_only(tmp_path):
    async with Hosted(tmp_path) as h:
        cookie = await h.sign_in()
        ws, session = await h.open(cookie)
        duplicate, other = await h.open(cookie, session)  # attached: a duplicated tab gets its own
        assert other != session and len(h.sessions) == 2
        await ws.close()
        await until(lambda: not h.server.manager.sessions()[0].attached)
        back, same = await h.open(cookie, session)
        assert same == session and len(h.sessions) == 2
        assert {"type": "turboframe-redraw"} in h.sessions[0].stdin.metas()
        h.sessions[0].draw(b"again")
        assert (await back.receive(timeout=10)).data == b"again"
        await back.close()
        await duplicate.close()


async def test_logout_ends_every_tab_and_clears_the_cookie(tmp_path):
    async with Hosted(tmp_path) as h:
        cookie = await h.sign_in()
        one, _ = await h.open(cookie)
        two, _ = await h.open(cookie)
        response = await h.client.post("/logout", headers=h.headers(cookie))
        assert response.status == 200 and response.cookies[h.server.cookie].value == ""
        for ws in (one, two):
            assert await ws.receive_json(timeout=10) == ["turboframe-signed-out", "logout"]
        assert all(p.returncode is not None for p in h.sessions)
        assert h.server.manager.sign_in(cookie) is None
        with pytest.raises(WSServerHandshakeError):
            await h.client.ws_connect("/ws", headers=h.headers(cookie))


async def test_an_application_that_quits_frees_its_place(tmp_path):
    async with Hosted(tmp_path, sessions="sessions:\n  max_per_user: 1\n") as h:
        cookie = await h.sign_in()
        ws, _ = await h.open(cookie)
        h.sessions[0].meta({"type": "exit"})
        h.sessions[0].finish(0)
        assert await ws.receive_json(timeout=10) == ["turboframe-signed-out", "ended"]
        await until(lambda: not h.server.manager.sessions())
        again, _ = await h.open(cookie)
        await again.close()


async def test_the_ticker_ends_and_notices(tmp_path):
    async with Hosted(tmp_path) as h:
        cookie = await h.sign_in()
        ws, _ = await h.open(cookie)
        sign_in = h.server.manager.sign_in(cookie)
        sign_in.started -= h.config.sessions.lifetime - 60  # a minute left
        await h.server.tick()
        assert any(m.get("type") == "turboframe-notice" for m in h.sessions[0].stdin.metas())
        sign_in.started -= 60
        await h.server.tick()
        assert await ws.receive_json(timeout=10) == ["turboframe-signed-out", "lifetime"]


async def test_https_sets_a_host_cookie_and_hsts(tmp_path):
    server = f"""
        server:
          listen: "{HOST}"
          public_url: "https://apps.example.org"
          behind_proxy: true
          state: {tmp_path / 'state'}
        """
    async with Hosted(tmp_path, server=server) as h:
        assert h.server.cookie.startswith("__Host-")
        headers = {"Host": "apps.example.org", "Origin": "https://apps.example.org"}
        page = await h.client.get("/", headers=headers)
        assert page.headers["Strict-Transport-Security"] == "max-age=31536000"
        assert "includeSubDomains" not in page.headers["Strict-Transport-Security"]
        response = await h.client.post("/logout", headers=headers)
        assert "Secure" in response.headers["Set-Cookie"]


def test_the_login_command_runs_none_of_the_applications_code(monkeypatch):
    assert login_command() == [sys.executable, "-I", "-m", "turboframe.ui.login"]
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    with pytest.raises(WebUsageError, match="login hook"):
        login_command()
    monkeypatch.setattr(sys, hosted.HOOK_MARK, True, raising=False)
    assert login_command() == [sys.executable]


def test_the_driver_environment():
    env = driver_env(100, 30)
    assert env["COLUMNS"] == "100" and env["ROWS"] == "30" and env[WEB_CHILD_ENV] == "1"


def test_the_backend_paths_reach_the_context(tmp_path):
    from turboframe import isolation

    class Inside(isolation.Backend):
        name = "fake"

        def _trial(self):
            return isolation.Availability(True, "", frozenset({"files"}))

        def inside(self, sandbox):  # paths of its own, absolute on every system
            return tmp_path / "mounted" / "workspace", tmp_path / "mounted" / "home" / sandbox.account

    config = load(configuration(tmp_path))
    server = HostedServer(["app"], config, authenticator=YamlAccounts(config.accounts, using=CHEAP),
                          backend=Inside())
    current = server.manager
    login = current.open_login()
    _ident, sign_in = current.redeem(current.issue_ticket(login, hosting.Identity("ana", "Ana", ("docs",)), "docs"))
    env, folders, root = server.session_command(sign_in, (80, 24))
    ctx = hosting.HostingContext.from_json(env[ENV])
    assert ctx.workspace.root == tmp_path / "mounted" / "workspace"
    assert ctx.home == tmp_path / "mounted" / "home" / "ana" and env["HOME"] == str(ctx.home)
    assert ctx.guarantees == ("files",)
    assert root == tmp_path / "docs" and folders.home == tmp_path / "state" / "ana" / "home"


async def test_logout_asks_the_other_tabs_and_ends_them_all(tmp_path, monkeypatch):
    monkeypatch.setattr(hosted, "UNSAVED_WAIT", 0.5)
    async with Hosted(tmp_path) as h:
        cookie = await h.sign_in()
        one, _ = await h.open(cookie)
        two, _ = await h.open(cookie)
        three, _ = await h.open(cookie)
        asking, saving, silent = h.sessions
        asking.meta({"type": "turboframe-logout-check"})
        await until(lambda: any(m["type"] == "turboframe-unsaved?" for m in saving.stdin.metas()))
        question = next(m for m in saving.stdin.metas() if m["type"] == "turboframe-unsaved?")
        saving.meta({"type": "turboframe-unsaved", "id": question["id"], "count": 1, "titles": ["notes.md"]})
        await until(lambda: any(m["type"] == "turboframe-logout-check-result" for m in asking.stdin.metas()))
        result = next(m for m in asking.stdin.metas() if m["type"] == "turboframe-logout-check-result")
        assert result["tabs"] == [{"answered": True, "count": 1, "titles": ["notes.md"]}, {"answered": False}]
        asking.meta({"type": "turboframe-logout"})
        assert await one.receive_json(timeout=10) == ["turboframe-signed-out", "logout"]
        assert await two.receive_json(timeout=10) == ["turboframe-signed-out", "logout-elsewhere"]
        assert await three.receive_json(timeout=10) == ["turboframe-signed-out", "logout-elsewhere"]
        assert h.server.manager.sign_in(cookie) is None


async def test_the_login_desktop_is_told_why_the_last_session_ended(tmp_path):
    async with Hosted(tmp_path) as h:
        for reason, told in (("idle", "idle"), ("<script>", "")):
            ws = await h.client.ws_connect(f"/ws/login?reason={reason}", headers=h.headers())
            await until(lambda: h.logins and h.logins[-1].stdin.metas())
            assert h.logins[-1].stdin.metas()[0]["reason"] == told
            await ws.close()
            await until(lambda: h.server.manager.logins == 0)
