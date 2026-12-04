# SPDX-License-Identifier: GPL-3.0-or-later
# Adapted from divengine/divide, tests/test_lsp.py (test_find_command, test_servers_get_a_temp_dir_of_their_own),
# 705453d2bf4dceed35bb7ccd3987052057042675; changes: turboframe.lsp.session; adds the session against a fake
# server without an editor, its settings, references, failures, and a stop or a cancel while it starts.
"""A language server's session: starting it, speaking to it, and making sure it ends."""

from __future__ import annotations

import asyncio
import os
import subprocess
import sys
from pathlib import Path

import pytest

pytest.importorskip("pygls", reason="pygls is not installed (the lsp extra)")

from lsprotocol import types  # noqa: E402

from turboframe import i18n, process  # noqa: E402
from turboframe.lsp.session import (  # noqa: E402
    Location, LspRequestFailed, LspSession, LspTimeout, ServerSpec, diagnostics_in, find_command, locations,
    section_of, server_temp_dir, temp_root, uri_of,
)

FAKE = Path(__file__).with_name("fake_lsp_server.py")
SPEC = ServerSpec("fake", ("fake-server", "--stdio"), language="php", section="fake",
                  project_bins=("vendor/bin/fake-server",), init_options={"hello": 1})
TEXT = "<?php\n$shop->total(1, 2);\nBAD here\n"


@pytest.fixture(autouse=True)
def own_cache(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))


@pytest.fixture
def running():
    """Whatever a test leaves running is killed afterwards (the session tracks its server's process)."""
    yield
    process.kill_all()


class Session(LspSession):
    CLIENT_NAME = "tester"
    APP_NAME = "tester"

    def settings(self) -> dict:
        return {"fake": {"answer": 42}}


def range_(line, start, end):
    return types.Range(start=types.Position(line=line, character=start), end=types.Position(line=line, character=end))


# ------------------------------------------------------------------ pure parts
def test_find_command(tmp_path):
    assert find_command(SPEC, tmp_path, [sys.executable, str(FAKE)]) == [sys.executable, str(FAKE)]
    assert find_command(SPEC, tmp_path, ["/nowhere/fake-server"]) is None
    assert find_command(SPEC, tmp_path) is None  # not in the project, not on the PATH
    env = tmp_path / "env" / "bin"
    env.mkdir(parents=True)
    tool = env / "fake-server"
    tool.write_text("", encoding="utf-8")
    os.chmod(tool, 0o755)
    if sys.platform != "win32":
        assert find_command(SPEC, tmp_path, folders=[env]) == [str(tool), "--stdio"]
    (tmp_path / "vendor" / "bin").mkdir(parents=True)
    (tmp_path / "vendor" / "bin" / "fake-server").write_text("", encoding="utf-8")
    assert find_command(SPEC, tmp_path, folders=[env]) == [str(tmp_path / "vendor/bin/fake-server"), "--stdio"]


def test_server_spec_hashes_without_its_options():
    assert hash(SPEC) == hash(ServerSpec("fake", ("fake-server", "--stdio"), language="php", section="fake",
                                         project_bins=("vendor/bin/fake-server",), init_options={"other": 2}))


def test_section_of():
    settings = {"python": {"analysis": {"extraPaths": ["a"]}}}
    assert section_of(settings, "python.analysis") == {"extraPaths": ["a"]}
    assert section_of(settings, "") == settings and section_of(settings, None) == settings
    assert section_of(settings, "python.missing") is None and section_of(settings, "python.analysis.extraPaths.x") is None


def test_diagnostics_become_text_ranges_and_can_be_filtered():
    text = "one\ntwo BAD\n"
    items = [
        types.Diagnostic(range=range_(1, 4, 7), message="bad", severity=types.DiagnosticSeverity.Error),
        types.Diagnostic(range=range_(0, 0, 0), message="empty", severity=types.DiagnosticSeverity.Warning,
                         source="lint"),
        types.Diagnostic(range=range_(0, 0, 3), message="a hint", severity=types.DiagnosticSeverity.Hint),
    ]
    found = diagnostics_in(text, items, "fake")
    assert [(d.start, d.end, d.severity, d.message, d.line, d.column) for d in found] == [
        (8, 11, "error", "bad (fake)", 1, 4), (0, 1, "warning", "empty (lint)", 0, 0)]
    kept = diagnostics_in(text, items, "fake", keep=lambda text, items: [d for d in items if d.message != "bad"])
    assert [d.message for d in kept] == ["empty (lint)"]


def test_locations_from_locations_and_links(tmp_path):
    target = tmp_path / "a.php"
    target.write_text("", encoding="utf-8")
    link = types.LocationLink(target_uri=uri_of(target), target_range=range_(1, 0, 9),
                              target_selection_range=range_(1, 4, 7))
    plain = types.Location(uri=uri_of(target), range=range_(2, 1, 3))
    assert locations(None) == [] and locations([]) == []
    assert locations(link) == [Location(target.resolve(), 1, 4, 1, 7)]
    assert locations([plain, link])[0] == Location(target.resolve(), 2, 1, 2, 3)


def test_the_temp_root_is_the_systems_cache(monkeypatch, tmp_path):
    """#53: on Windows the cache is %LOCALAPPDATA% (it was ~/.cache there too); $XDG_CACHE_HOME wins when set."""
    monkeypatch.delenv("XDG_CACHE_HOME", raising=False)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "Local"))
    monkeypatch.setattr(sys, "platform", "win32")
    assert temp_root("app") == tmp_path / "Local" / "app" / "tmp"
    monkeypatch.setattr(sys, "platform", "linux")
    assert temp_root("app") == Path.home() / ".cache" / "app" / "tmp"
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "xdg"))
    for platform in ("win32", "linux"):
        monkeypatch.setattr(sys, "platform", platform)
        assert temp_root("app") == tmp_path / "xdg" / "app" / "tmp"


def test_servers_get_a_temp_dir_of_their_own():
    gone = subprocess.Popen([sys.executable, "-c", "pass"])
    gone.wait()
    stale = temp_root("tester") / f"{gone.pid}-old"
    stale.mkdir(parents=True)
    (stale / "php123").write_text("x", encoding="utf-8")
    mine = temp_root("tester") / f"{os.getpid()}-other"
    mine.mkdir()
    made = server_temp_dir("tester")
    assert made.parent == temp_root("tester") and made.name.startswith(f"{os.getpid()}-")
    assert not stale.exists() and mine.exists()
    assert temp_root().parent.name == "turboframe"


# ------------------------------------------------------------------ the session
async def until(predicate, timeout: float = 10.0) -> None:
    end = asyncio.get_running_loop().time() + timeout
    while not predicate():
        assert asyncio.get_running_loop().time() < end, "timed out"
        await asyncio.sleep(0.02)


async def test_a_session_from_start_to_stop(tmp_path, running):
    path = tmp_path / "shop.php"
    path.write_text(TEXT, encoding="utf-8")
    published: dict[Path, list] = {}
    session = Session(SPEC, [sys.executable, str(FAKE)], tmp_path,
                      on_diagnostics=lambda p, d: published.__setitem__(p, d))
    assert await session.start(timeout=30) and session.running and session.failed is None
    temp = session.temp
    assert temp is not None and temp.is_dir() and temp.parent == temp_root("tester")
    assert session.trigger_characters == ["$", ">"] and "(" in session.signature_characters
    session.open(path, TEXT)
    await until(lambda: path.resolve() in {p.resolve() for p in published})
    [found] = diagnostics_in(TEXT, next(iter(published.values())), "fake")
    assert TEXT[found.start:found.end] == "BAD" and found.severity == "warning"

    items, incomplete = await session.completion(path, TEXT.index("total"))
    assert [i.label for i in items][:3] == ["total", "taxes", "name"] and not incomplete
    resolved = await session.resolve(items[0])
    assert "Adds it all up." in resolved.documentation.value
    hover = await session.hover(path, 0)
    assert "A shop." in hover.contents.value
    inside = TEXT.index("total(") + len("total(1, ")
    help_ = await session.signature(path, inside)
    assert help_.signatures[0].label.startswith("total(") and help_.active_parameter == 1
    [definition] = await session.definition(path, 0)
    assert definition.path == path.resolve() and (definition.line, definition.end_line) == (1, 3)
    [reference] = await session.references(path, 0)
    assert (reference.line, reference.character, reference.end_character) == (0, 0, 4)

    config = tmp_path / "config.php"
    session.open(config, "config\n")
    hover = await session.hover(config, 0)
    assert hover.contents.value == "42"  # the server asked for fake.answer: the session's settings()

    published.clear()
    session.change(path, "<?php\nfine\n")
    await until(lambda: published)
    assert diagnostics_in("<?php\nfine\n", next(iter(published.values())), "fake") == []
    assert session.versions[path] == 2
    session.change(path, "<?php\nfine\n")  # the same text: not sent again
    assert session.versions[path] == 2
    session.save(path)
    session.close(path)
    assert path not in session.versions and await session.completion(path, 0) == ([], False)

    server = session.client._server
    await session.stop()
    assert not session.running and server.returncode is not None and not temp.exists()


async def test_a_server_that_cannot_start_or_does_not_answer(tmp_path, running):
    missing = Session(SPEC, [str(tmp_path / "no-such-server")], tmp_path)
    assert not await missing.start() and missing.failed.startswith("cannot start")
    silent = Session(SPEC, [sys.executable, "-c", "import sys, time; print('warming up', file=sys.stderr, "
                                                   "flush=True); time.sleep(60)"], tmp_path)
    assert not await silent.start(timeout=1.5)
    assert silent.failed == "fake did not answer: warming up"
    assert silent.client._server.returncode is not None and silent.temp is None
    i18n.use("es")
    try:
        again = Session(SPEC, [str(tmp_path / "no-such-server")], tmp_path)
        assert not await again.start() and again.failed.startswith("no se puede iniciar")
    finally:
        i18n.use("en")


async def test_a_stop_while_it_starts_ends_the_server(tmp_path, running):
    session = Session(SPEC, [sys.executable, str(FAKE)], tmp_path)
    starting = asyncio.create_task(session.start(timeout=30))
    await until(lambda: session.client._server is not None, timeout=10)
    await session.stop()
    assert await starting is False or not session.running
    await until(lambda: session.client._server.returncode is not None)


async def test_a_cancelled_start_ends_the_server(tmp_path, running):
    session = Session(SPEC, [sys.executable, "-c", "import time; time.sleep(60)"], tmp_path)
    starting = asyncio.create_task(session.start(timeout=30))
    await until(lambda: session.client._server is not None, timeout=10)
    starting.cancel()
    with pytest.raises(asyncio.CancelledError):
        await starting
    await until(lambda: session.client._server.returncode is not None)


# ------------------------------------------------------------------ a slow server (#69)
SLOW = Path(__file__).with_name("slow_lsp_server.py")


async def slow_session(tmp_path, delay: float = 0.0):
    """A session with a server that computes one completion at a time, each only once ``gate`` exists (then
    ``delay`` seconds): the test decides when the server answers. Its log and the gate."""
    log, gate = tmp_path / "server.log", tmp_path / "gate"
    spec = ServerSpec("slow", ("slow-server",), language="python")
    session = Session(spec, [sys.executable, str(SLOW), str(delay), str(log), str(gate)], tmp_path)
    assert await session.start(), session.failed
    doc = tmp_path / "use.py"
    doc.write_text("Fields.Ch", encoding="utf-8")
    session.open(doc, "Fields.Ch")
    return session, doc, log, gate


def events(log: Path, kind: str) -> list[str]:
    lines = log.read_text(encoding="utf-8").splitlines() if log.exists() else []
    return [line.split()[2] for line in lines if line.split()[1] == kind]


async def test_no_answer_in_time_is_told_from_an_empty_one_and_cancelled_in_the_server(tmp_path, running):
    """#69: a timed-out completion came back as ([], False), what a server says when it has nothing, and the server
    still computed it. complete() says LspTimeout and the server is told to drop the request."""
    session, doc, log, gate = await slow_session(tmp_path)
    try:
        with pytest.raises(LspTimeout):
            await session.complete(doc, 9, timeout=0.2)  # the gate is closed: no answer
        await until(lambda: len(events(log, "cancel")) == 1)
        assert events(log, "cancel") == events(log, "request")[:1]  # the very request that ran out of time
        assert await session.completion(doc, 9, timeout=0.2) == ([], False)  # v0.2's contract kept
        await until(lambda: len(events(log, "cancel")) == 2)
        gate.touch()
        items, _ = await session.complete(doc, 9, timeout=30)  # an answer in time: its items
        assert [i.label for i in items] == ["Char", "Chars"]
        first, second, explicit = events(log, "request")
        assert events(log, "cancel") == [first, second]  # both told to drop, in order
        # each of the two either skipped (cancelled before its turn) or, at most one, already under way
        assert set(events(log, "skip")) | set(events(log, "computed")) == {first, second, explicit}
        assert events(log, "computed")[-1] == explicit and len(events(log, "computed")) <= 2
        with pytest.raises(LspRequestFailed):
            await session.complete(tmp_path / "never-opened.py", 0)
    finally:
        await session.stop()
    with pytest.raises(LspRequestFailed):
        await session.complete(doc, 9)  # stopped


async def test_a_cancelled_request_is_cancelled_in_the_server(tmp_path, running):
    """#69: requests superseded while typing stayed queued in the server; cancelled tasks now cancel them there,
    so the server skips them and the next request is not computed behind them."""
    session, doc, log, gate = await slow_session(tmp_path)
    try:
        typing = [asyncio.ensure_future(session.complete(doc, n)) for n in (7, 8, 9)]
        await until(lambda: len(events(log, "request")) == 3 and len(events(log, "compute")) == 1)
        for task in typing:
            task.cancel()
        for task in typing:
            with pytest.raises(asyncio.CancelledError):
                await task
        await until(lambda: len(events(log, "cancel")) == 3)
        gate.touch()
        items, _ = await session.complete(doc, 9, timeout=30)  # the explicit one
        assert [i.label for i in items] == ["Char", "Chars"]
        first, second, third, explicit = events(log, "request")
        assert events(log, "skip") == [second, third]  # dropped, never computed
        assert events(log, "computed") == [first, explicit]  # the one already under way, then this one
    finally:
        await session.stop()
