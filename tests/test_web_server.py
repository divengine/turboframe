# SPDX-License-Identifier: GPL-3.0-or-later
"""The web mode's server (#67), with a real application behind it: access, the session's size, its life."""

from __future__ import annotations

import asyncio
import json
import sys
import time
from pathlib import Path

import pytest

from turboframe.web import WebOptions

APP = Path(__file__).with_name("web_app.py")

# ------------------------------------------------------------------ the server, with an application behind it
aiohttp = pytest.importorskip("aiohttp")
psutil = pytest.importorskip("psutil")
from turboframe.web import server as web_server  # noqa: E402
from turboframe.web.server import CSP, NUDGE, Session, WebServer  # noqa: E402

WAIT = 60.0 if sys.platform == "win32" else 30.0


async def until(predicate, timeout: float = WAIT, what: str = "") -> None:
    end = time.monotonic() + timeout
    while not predicate():
        assert time.monotonic() < end, f"timed out waiting for {what or predicate}"
        await asyncio.sleep(0.05)


class Served:
    """A server for one test, on a free port, with web_app.py recording in ``record``."""

    def __init__(self, tmp_path: Path, res=None, max_sessions: int = 4, exchange: bool = True) -> None:
        self.exchange = exchange
        self.record = tmp_path / "record"
        self.record.mkdir()
        self.server = WebServer([sys.executable, str(APP), str(self.record)], WebOptions("127.0.0.1", 0, res),
                                title="Web test", max_sessions=max_sessions)

    async def __aenter__(self):
        await self.server.start()
        self.base = f"http://127.0.0.1:{self.server.port}"
        self.host = f"127.0.0.1:{self.server.port}"
        self.http = aiohttp.ClientSession(cookie_jar=aiohttp.DummyCookieJar())
        if self.exchange:  # as a browser does: the printed address, once, for the cookie
            async with self.http.get(f"{self.base}/?token={self.server.token}", allow_redirects=False) as r:
                assert r.status == 303
        return self

    async def __aexit__(self, *exc):
        await self.http.close()
        await self.server.stop()

    def headers(self, **extra) -> dict:
        return {"Cookie": f"{self.server.cookie_name}={self.server.cookie}", **extra}

    async def connect(self, **params):
        query = "&".join(f"{k}={v}" for k, v in params.items())
        return await self.http.ws_connect(f"{self.base}/ws?{query}",
                                          headers=self.headers(Origin=f"http://{self.host}"))

    def pids(self) -> list[int]:
        return [int(p.name.split("-")[1]) for p in self.record.glob("pid-*")]

    def size(self) -> str:
        path = self.record / "size"
        return path.read_text(encoding="utf-8") if path.exists() else ""


async def drawn(ws, timeout: float = WAIT) -> bytes:
    """Data the application drew, as it arrives."""
    data = b""
    end = time.monotonic() + timeout
    while len(data) < 2000 and time.monotonic() < end:
        message = await ws.receive(timeout=max(0.1, end - time.monotonic()))
        if message.type == aiohttp.WSMsgType.BINARY:
            data += message.data
        elif message.type in (aiohttp.WSMsgType.CLOSE, aiohttp.WSMsgType.CLOSED, aiohttp.WSMsgType.CLOSING):
            break
    return data


async def test_the_page_needs_the_token_once_then_its_cookie(tmp_path):
    async with Served(tmp_path, exchange=False) as s:
        async with s.http.get(s.base + "/", allow_redirects=False) as r:
            assert r.status == 403
        async with s.http.get(s.base + "/", headers=s.headers()) as r:
            assert r.status == 403  # the cookie's value alone is not enough before the address was opened
        async with s.http.get(s.base + "/?token=wrong", allow_redirects=False) as r:
            assert r.status == 403
        async with s.http.get(f"{s.base}/?token={s.server.token}", allow_redirects=False) as r:
            assert r.status == 303 and r.headers["Location"] == "/"  # the token leaves the address
            cookie = r.headers["Set-Cookie"]
            assert f"{s.server.cookie_name}={s.server.cookie}" in cookie
            assert "HttpOnly" in cookie and "SameSite=Strict" in cookie
            assert f"Max-Age={int(web_server.COOKIE_TTL)}" in cookie and s.server.token not in cookie
        async with s.http.get(s.base + "/", headers=s.headers()) as r:
            text = await r.text()
            assert r.status == 200 and r.headers["Content-Security-Policy"] == CSP
            assert 'id="terminal"' in text and "googleapis" not in text and "http" not in text.split("<body")[1]


async def test_a_server_restarts_on_its_port_right_after_it_closed_its_connections(tmp_path):
    """A stop closes the browser's connections from the server's side, which leaves them in TIME_WAIT on its port
    for a minute; a restart on that port (the address changes, the port does not) must not fail meanwhile."""
    first = WebServer([sys.executable, str(APP)], WebOptions("127.0.0.1", 0))
    await first.start()
    port = first.port
    reader, writer = await asyncio.open_connection("127.0.0.1", port)
    writer.write(f"GET / HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\n\r\n".encode())  # kept alive, as a browser does
    await writer.drain()
    await reader.readuntil(b"\r\n\r\n")
    await first.stop()  # the server closes the connection first: TIME_WAIT is on its side
    await reader.read()
    writer.close()
    again = WebServer([sys.executable, str(APP)], WebOptions("127.0.0.1", port))
    await again.start()
    try:
        assert again.port == port
    finally:
        await again.stop()


async def test_two_servers_on_one_machine_keep_their_own_cookies(tmp_path):
    """A browser sends a host's cookies to all its ports: each server's cookie is named by its port, so opening one
    does not overwrite the other's, and one's cookie does not open the other."""
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    async with Served(tmp_path / "a") as a, Served(tmp_path / "b") as b:
        assert a.server.cookie_name != b.server.cookie_name
        assert str(a.server.port) in a.server.cookie_name
        both = {"Cookie": f"{a.server.cookie_name}={a.server.cookie}; {b.server.cookie_name}={b.server.cookie}"}
        for s in (a, b):
            async with s.http.get(s.base + "/", headers=both) as r:
                assert r.status == 200
        crossed = {"Cookie": f"{b.server.cookie_name}={a.server.cookie}"}
        async with b.http.get(b.base + "/", headers=crossed) as r:
            assert r.status == 403
        # the unnamed cookie of a TurboFrame before v0.3.0, left in a browser, opens nothing, even with the secret
        unnamed = {"Cookie": f"turboframe_session={a.server.cookie}"}
        async with a.http.get(a.base + "/", headers=unnamed) as r:
            assert r.status == 403


async def test_the_address_opens_once(tmp_path):
    """A token left in a browser's history, a log or a terminal's scrollback opens nothing once it was used; the
    browser that used it still gets in with the address (from its history), by its cookie."""
    async with Served(tmp_path) as s:  # opened once already, by the helper
        async with s.http.get(f"{s.base}/?token={s.server.token}", allow_redirects=False) as r:
            assert r.status == 403 and "works once" in await r.text()
        async with s.http.get(f"{s.base}/?token={s.server.token}", headers=s.headers(), allow_redirects=False) as r:
            assert r.status == 303 and "Set-Cookie" not in r.headers  # in already: no new cookie


async def test_the_address_opened_twice_at_once_lets_one_browser_in(tmp_path):
    """Two requests with the token at the same moment: one gets the cookie, the other is refused (the check and the
    spending of the token happen with no await between them)."""
    async with Served(tmp_path, exchange=False) as s:
        async def open_it():
            async with s.http.get(f"{s.base}/?token={s.server.token}", allow_redirects=False) as r:
                return r.status, "Set-Cookie" in r.headers
        results = await asyncio.gather(*(open_it() for _ in range(8)))
        assert sorted(results) == [(303, True)] + [(403, False)] * 7


async def test_an_open_session_outlives_the_cookie_but_a_new_one_needs_it(tmp_path):
    """The cookie lets a browser open sessions; one already open goes on until its tab closes, as a terminal does."""
    async with Served(tmp_path) as s:
        ws = await s.connect(width=80, height=24)
        assert await drawn(ws)
        s.server.cookie_expires = time.monotonic() - 1
        await ws.send_str('["stdin","x"]')
        await until(lambda: (s.record / "keys").exists() and "x" in (s.record / "keys").read_text(encoding="utf-8"),
                    what="a key after the cookie expired")
        with pytest.raises(aiohttp.WSServerHandshakeError):
            await s.connect(width=80, height=24)
        await ws.close()


async def test_an_address_nobody_opened_expires(tmp_path, monkeypatch):
    async with Served(tmp_path, exchange=False) as s:
        monkeypatch.setattr(web_server, "TOKEN_TTL", 0.2)
        await asyncio.sleep(0.3)
        async with s.http.get(f"{s.base}/?token={s.server.token}", allow_redirects=False) as r:
            assert r.status == 403 and "expired" in await r.text()


async def test_the_cookie_expires_and_a_new_server_revokes_everything(tmp_path, monkeypatch):
    async with Served(tmp_path) as s:
        s.server.cookie_expires = time.monotonic() - 1  # COOKIE_TTL over, whatever the browser kept
        async with s.http.get(s.base + "/", headers=s.headers()) as r:
            assert r.status == 403
        with pytest.raises(aiohttp.WSServerHandshakeError):
            await s.connect(width=80, height=24)
    other = WebServer([sys.executable, str(APP)], WebOptions("127.0.0.1", 0))
    assert other.token != s.server.token and other.cookie != s.server.cookie  # a restart: new secrets


async def test_another_host_name_is_refused_everywhere(tmp_path):
    """DNS rebinding: a name the attacker controls, resolved to 127.0.0.1, reaches the port but not the server."""
    async with Served(tmp_path) as s:
        for path in ("/", f"/?token={s.server.token}", "/ws", "/static/client.js"):
            async with s.http.get(s.base + path, headers=s.headers(Host=f"rebind.example:{s.server.port}"),
                                  allow_redirects=False) as r:
                assert r.status == 421, path
        async with s.http.get(s.base + "/", headers=s.headers(Host=f"localhost:{s.server.port}")) as r:
            assert r.status == 200  # localhost names this machine too


async def test_static_files_are_the_packages_only(tmp_path):
    async with Served(tmp_path) as s:
        for name, kind in (("xterm.js", "text/javascript"), ("client.js", "text/javascript"),
                           ("xterm.css", "text/css"), ("addon-fit.js", "text/javascript")):
            async with s.http.get(f"{s.base}/static/{name}") as r:
                assert r.status == 200 and r.content_type == kind and len(await r.read()) > 100
        for name in ("LICENSE-xterm.txt", "..%2Fserver.py", "missing.js", "%2e%2e%2f__init__.py"):
            async with s.http.get(f"{s.base}/static/{name}") as r:
                assert r.status == 404, name


async def test_the_websocket_needs_the_cookie_and_the_pages_origin(tmp_path):
    async with Served(tmp_path) as s:
        url = f"{s.base}/ws"
        for headers in ({"Origin": f"http://{s.host}"},  # no cookie
                        s.headers(Origin="http://evil.example"),  # another site's page
                        s.headers(Origin=f"https://{s.host}"),
                        s.headers()):  # no Origin at all
            with pytest.raises(aiohttp.WSServerHandshakeError) as refused:
                await s.http.ws_connect(url, headers=headers)
            assert refused.value.status == 403
        assert s.pids() == []  # nothing was started for them


async def test_a_session_runs_the_application_at_the_fixed_size_and_ends_it_with_the_tab(tmp_path):
    async with Served(tmp_path, res=(120, 60)) as s:
        ws = await s.connect(width=90, height=30)  # what the browser proposes does not count
        assert (await drawn(ws))  # the application draws
        await until(lambda: s.size() == "120x60", what="the fixed size")
        await ws.send_str(json.dumps(["resize", {"width": 100, "height": 30}]))
        await ws.send_str("not json")  # ignored, as is an unknown message
        await ws.send_str(json.dumps(["run", "rm -rf /"]))
        await ws.send_str(json.dumps(["ping", "1"]))
        pong = await ws.receive(timeout=WAIT)
        while pong.type == aiohttp.WSMsgType.BINARY:
            pong = await ws.receive(timeout=WAIT)
        assert json.loads(pong.data) == ["pong", "1"]  # still answering after the bad messages
        assert s.size() == "120x60"  # a fixed size ignores the browser's
        [pid] = s.pids()
        await ws.close()
        await until(lambda: not psutil.pid_exists(pid) or psutil.Process(pid).status() == psutil.STATUS_ZOMBIE,
                    what="the application to end with its tab")
        await until(lambda: not s.server.sessions, what="the session forgotten")


async def test_an_automatic_size_follows_the_browser(tmp_path):
    async with Served(tmp_path) as s:
        ws = await s.connect(width=90, height=30)
        await until(lambda: s.size() == "90x30", what="the browser's size")
        await ws.send_str(json.dumps(["resize", {"width": 100, "height": 40}]))
        await until(lambda: s.size() == "100x40", what="the new size")
        await ws.send_str(json.dumps(["resize", {"width": 100000, "height": 40}]))  # out of bounds: ignored
        await ws.send_str(json.dumps(["resize", {"width": "100", "height": 40}]))
        await asyncio.sleep(0.5)
        assert s.size() == "100x40"
        await ws.close()


async def test_sessions_are_independent_and_limited(tmp_path):
    async with Served(tmp_path, max_sessions=2) as s:
        first = await s.connect(width=80, height=24)
        await until(lambda: len(s.pids()) == 1, what="the first application")
        [one] = s.pids()
        second = await s.connect(width=80, height=24)
        await until(lambda: len(s.pids()) == 2, what="two applications")
        [other] = [pid for pid in s.pids() if pid != one]
        with pytest.raises(aiohttp.WSServerHandshakeError) as refused:
            await s.connect(width=80, height=24)
        assert refused.value.status == 429
        await first.close()
        await until(lambda: not psutil.pid_exists(one) or psutil.Process(one).status() == psutil.STATUS_ZOMBIE,
                    what="the first application ended")
        assert psutil.pid_exists(other) and psutil.Process(other).status() != psutil.STATUS_ZOMBIE  # not the other
        await until(lambda: len(s.server.sessions) == 1, what="the first session's place freed")
        third = await s.connect(width=80, height=24)  # a place again
        await until(lambda: len(s.pids()) == 3, what="a new application")
        await second.close()
        await third.close()


async def test_stopping_the_server_ends_every_session(tmp_path):
    served = Served(tmp_path)
    async with served as s:
        ws = await s.connect(width=80, height=24)
        await until(lambda: len(s.pids()) == 1, what="the application")
        [pid] = s.pids()
    await until(lambda: not psutil.pid_exists(pid) or psutil.Process(pid).status() == psutil.STATUS_ZOMBIE,
                what="the application to end with the server")
    kinds = []
    while not ws.closed and len(kinds) < 1000:  # what the application drew is still buffered, then the close
        kinds.append((await ws.receive(timeout=5)).type)
        if kinds[-1] in (aiohttp.WSMsgType.CLOSE, aiohttp.WSMsgType.CLOSED, aiohttp.WSMsgType.CLOSING):
            break
    assert ws.closed or kinds[-1] in (aiohttp.WSMsgType.CLOSE, aiohttp.WSMsgType.CLOSED, aiohttp.WSMsgType.CLOSING)


async def test_an_application_that_quits_ends_its_session(tmp_path):
    async with Served(tmp_path) as s:
        ws = await s.connect(width=80, height=24)
        assert await drawn(ws)
        await ws.send_str(json.dumps(["stdin", "\x1bx"]))  # Alt+X: Exit
        end = time.monotonic() + WAIT
        while time.monotonic() < end:
            message = await ws.receive(timeout=WAIT)
            if message.type in (aiohttp.WSMsgType.CLOSE, aiohttp.WSMsgType.CLOSED, aiohttp.WSMsgType.CLOSING):
                break
        assert time.monotonic() < end, "the page was not told the session ended"
        await until(lambda: not s.server.sessions, what="the session forgotten")


async def test_a_lone_escape_is_followed_by_ticks_for_the_applications_parser():
    """On Windows Textual's web driver reads its input with no timeout, so a lone Escape (closing a menu) waited for
    the next key. After one, the server sends meta packets the driver ignores but that make its parser tick."""
    from types import SimpleNamespace

    class Stdin:
        def __init__(self) -> None:
            self.data = b""

        def write(self, data: bytes) -> None:
            self.data += data

        async def drain(self) -> None:
            pass

        def is_closing(self) -> bool:
            return False

    def packets(data: bytes) -> list[tuple[bytes, bytes]]:
        found = []
        while data:
            size = int.from_bytes(data[1:5], "big")
            found.append((data[:1], data[5:5 + size]))
            data = data[5 + size:]
        return found

    session = Session(SimpleNamespace(options=WebOptions()), socket=None, size=(80, 24))
    session.process = SimpleNamespace(stdin=Stdin(), returncode=None)
    await session.handle(json.dumps(["stdin", "a"]))
    await asyncio.sleep(0.6)
    assert packets(session.process.stdin.data) == [(b"D", b"a")]  # a key: nothing more
    session.process.stdin.data = b""
    await session.handle(json.dumps(["stdin", "\x1b"]))
    await asyncio.sleep(0.6)
    tick = json.dumps(NUDGE).encode()
    assert packets(session.process.stdin.data) == [(b"D", b"\x1b"), (b"M", tick), (b"M", tick)]
    session.process.stdin.data = b""
    await session.handle(json.dumps(["stdin", "\x1bx"]))  # Alt+X: Textual resolves it on a tick too
    await asyncio.sleep(0.6)
    assert packets(session.process.stdin.data) == [(b"D", b"\x1bx"), (b"M", tick), (b"M", tick)]


def test_textual_resolves_escape_and_alt_keys_on_a_tick():
    """Why the ticks are needed: Textual's parser gives Escape and Alt+letter only on a later tick, while complete
    sequences (F10, the mouse) come at once. If this changes upstream, the ticks become unnecessary, not wrong."""
    from textual._xterm_parser import XTermParser

    for sequence, at_once in (("\x1b", False), ("\x1bx", False), ("\x1b[21~", True), ("\x1b[<0;10;5M", True)):
        parser = XTermParser()
        assert bool(list(parser.feed(sequence))) is at_once, repr(sequence)
