# SPDX-License-Identifier: GPL-3.0-or-later
# Adapted from divengine/divide, tests/test_lsp.py (test_completion_filtered_by_what_is_typed,
# test_language_server_in_the_editor, test_without_a_server_the_status_says_so),
# 34353a64ff7421b823804d43ef3d6dc318546aaf; and divengine/turbodoo, tests/test_lsp.py
# (test_completions_and_signatures_as_the_editor_shows_them, test_f12_alt_left_references_and_problems_in_the_editor),
# 2586afe399de84b044a7c5ba9ea45b34cb56ed9a; changes: turboframe.ui.lsp on a small DesktopApp with the editors'
# mixin and tests/fake_lsp_server.py instead of divide's phpactor or turbodoo's basedpyright; the PHP-like hooks
# (the "$" names, the "$" and ">" triggers, the call's parentheses) are the test host's; the hover shows in a
# box (turbodoo's); waits bounded with wait_for, long enough for a server on Windows; adds the guards (a stop
# while a server starts, the exit), reference_items, the problems' offsets and Spanish.
"""A language server in the editor: completion_result, signature_layout, and the fake server end to end."""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

import pytest

pytest.importorskip("pygls", reason="pygls is not installed (the lsp extra)")

from lsprotocol import types  # noqa: E402
from textual import work  # noqa: E402
from textual.binding import Binding  # noqa: E402
from textual_vision.constants import Command  # noqa: E402
from textual_vision.events import CommandMessage  # noqa: E402
from textual_vision.menus import Menu, MenuItem, SubMenu  # noqa: E402
from textual_vision.status_line import StatusDef, StatusItem  # noqa: E402

from turboframe import i18n, process  # noqa: E402
from turboframe.lsp.session import Location, LspSession, ServerSpec  # noqa: E402
from turboframe.testing import wait_for  # noqa: E402
from turboframe.ui import history  # noqa: E402
from turboframe.ui.app import DesktopApp  # noqa: E402
from turboframe.ui.completion import CARET  # noqa: E402
from turboframe.ui.desktop import FRAMEWORK_COMMANDS  # noqa: E402
from turboframe.ui.editing import EditorMixin  # noqa: E402
from turboframe.ui.editor import CodeEditor, EditorWindow  # noqa: E402
from turboframe.ui.lsp import (  # noqa: E402
    CM_LSP_BACK, CM_LSP_DEFINITION, CM_LSP_HOVER, CM_LSP_PROBLEMS, CM_LSP_REFERENCES, CM_LSP_RESTART, LSP_COMMANDS,
    OFF, LspMixin, ProblemsWindow, ReferencesWindow, completion_result, lf_offset, reference_items, signature_layout,
)

FAKE = Path(__file__).with_name("fake_lsp_server.py")
WAIT = 60.0 if sys.platform == "win32" else 30.0  # a wait on the server (processes start slowly on Windows)
SIZE = (120, 36)
SRC = """<?php
class Shop {
    public function total(): float { return 1.0; }
}
$shop = new Shop();
echo $shop->
"""


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))  # the servers' temporary folders
    history.set_store(history.MemoryStore())
    yield
    process.kill_all()  # whatever a test leaves running
    i18n.use("en")


# ---------------------------------------------------------------- pure parts
def test_the_commands_are_turboframes_own():
    assert all(c in FRAMEWORK_COMMANDS for c in LSP_COMMANDS) and len(LSP_COMMANDS) == 6
    assert min(LSP_COMMANDS) == FRAMEWORK_COMMANDS[42] and max(LSP_COMMANDS) == FRAMEWORK_COMMANDS[47]


def test_completion_filtered_by_what_is_typed():
    items = [types.CompletionItem(label="total", sort_text="2"), types.CompletionItem(label="taxes", sort_text="1"),
             types.CompletionItem(label="name")]
    result = completion_result(items, "$a->t", 5)
    assert [c.label for c in result.items] == ["taxes", "total"] and result.start == 4
    # after a namespace only the name is replaced
    result = completion_result([types.CompletionItem(label="div"), types.CompletionItem(label="is_url")],
                               "\\divengine\\d", 12)
    assert [c.label for c in result.items] == ["div"] and result.start == 11
    # a language's sigils: "$" in the prefix, a variable's name without it in the list (divide's normalisation)
    variables = [types.CompletionItem(label="$total"), types.CompletionItem(label="taxes")]
    assert [c.label for c in completion_result(variables, "$t", 2, prefix="$t").items] == ["$total"]
    plain = completion_result(variables, "\\t", 2, prefix="\\t")
    assert plain.items == []
    unsigiled = completion_result(variables, "\\t", 2, prefix="\\t", normalize=lambda s: s.lstrip("\\").lstrip("$"))
    assert [c.label for c in unsigiled.items] == ["$total", "taxes"]


def test_completions_and_signatures_as_the_editor_shows_them():
    text = "fields.Ch"
    items = [types.CompletionItem("Char", kind=types.CompletionItemKind.Class),
             types.CompletionItem("Float", kind=types.CompletionItemKind.Class),
             types.CompletionItem("search", insert_text="search(${1:domain})", sort_text="a",
                                  insert_text_format=types.InsertTextFormat.Snippet)]
    result = completion_result(items, text, len(text))
    assert [c.label for c in result.items] == ["Char"] and result.start == len("fields.")
    assert result.items[0].detail == "class"
    snippet = completion_result(items, "se", 2).items[0]
    assert snippet.insert == f"search({CARET}domain)" or snippet.insert.startswith("search(")
    help_ = types.SignatureHelp([types.SignatureInformation(
        "(string: str,\n    required: bool = False) -> Char",
        parameters=[types.ParameterInformation((1, 12)), types.ParameterInformation((18, 40))])],
        active_signature=0, active_parameter=1)
    lines, mark = signature_layout(help_, 60)
    assert lines[0] == "(string: str, required: bool = False) -> Char"
    assert lines[0][mark[1]:mark[2]] == "required: bool = False"  # the span follows the collapsed label
    named = types.SignatureHelp([types.SignatureInformation(
        "total(int $a, string $b): float", documentation="Adds it all up.",
        parameters=[types.ParameterInformation("int $a"), types.ParameterInformation("string $b")])],
        active_signature=0, active_parameter=1)
    lines, mark = signature_layout(named, 60)
    assert lines[0][mark[1]:mark[2]] == "string $b" and "Adds it all up." in lines
    assert signature_layout(None, 60) is None and signature_layout(types.SignatureHelp([]), 60) is None


def test_reference_items_and_lf_offsets(tmp_path):
    a, b = tmp_path / "a.py", tmp_path / "sub" / "b.py"
    texts = {a: "x = 1\r\nprint(x)\r\n", b: "from a import x\n"}
    found = [Location(a, 1, 6, 1, 7), Location(b, 0, 14, 0, 15), Location(a, 0, 0, 0, 1)]
    rows = reference_items(tmp_path, found, texts)
    assert rows[0].text == "3 references · 2 files"
    assert [r.text for r in rows[1:]] == ["a.py:1: x = 1", "a.py:2: print(x)", "sub/b.py:1: from a import x"]
    second = rows[2]
    assert (second.start, second.end) == (len("x = 1\nprint("), len("x = 1\nprint(x"))  # \n newlines
    assert lf_offset(texts[a], 1, 0) == len("x = 1\n")
    i18n.use("es")
    assert reference_items(None, found[:1], texts)[0].text == "1 referencia · 1 archivo"


# ---------------------------------------------------------------- the host
class MemoryStore:
    def __init__(self, data: dict) -> None:
        self.data = data

    def load(self) -> dict:
        return dict(self.data)

    def save(self, data: dict) -> None:
        self.data = dict(data)


class Session(LspSession):
    CLIENT_NAME = "tester"
    APP_NAME = "tester"


class Smart(CodeEditor):
    SMART_LANGUAGES = frozenset({"python"})  # the fake server does not mind the language: Textual knows python


class SmartWindow(EditorWindow):
    EDITOR = Smart


def key(binding: str, command: int) -> Binding:
    return Binding(binding, f"cmd({int(command)})", show=False, priority=True)


SERVER = ServerSpec("fake", ("fake-language-server",), language="python")


class Desk(LspMixin, EditorMixin, DesktopApp):
    """The hooks divide's PHP would set: names may start with "$", "$" and ">" open the list, a signature
    holds while its call's parentheses are open."""

    EDITOR_WINDOW = SmartWindow
    LSP_SERVERS = (SERVER,)
    lsp_session_class = Session
    LSP_NAME = __import__("re").compile(r"[A-Za-z0-9_$]*$")
    LSP_SIGILS = "$"
    LSP_TRIGGERS = "$>"
    BINDINGS = [key("f12", CM_LSP_DEFINITION), key("shift+f12", CM_LSP_REFERENCES), key("ctrl+f1", CM_LSP_HOVER),
                key("alt+left", CM_LSP_BACK)]

    def __init__(self, folder: Path, opened: tuple[Path, ...] = (), command: list[str] | None = None) -> None:
        super().__init__()
        self.folder = folder
        self.opened = opened
        self.started = False
        self.lsp_store = MemoryStore({"lsp_commands": {"fake": command or [sys.executable, str(FAKE)]}})

    def init_menu_bar(self):
        return Menu([SubMenu("~F~ile", MenuItem("E~x~it", Command.QUIT))])

    def init_status_line(self):
        return [StatusDef(0, 0xFFFF, [StatusItem("~Alt+X~ Exit", "", Command.QUIT)])]

    def on_mount(self) -> None:
        self.call_after_refresh(self.start)

    @work
    async def start(self) -> None:
        for path in self.opened:
            await self.open_file(path)
        self.started = True

    def action_cmd(self, command: int) -> None:
        if not self.dialog_open():
            self.post_message(CommandMessage(command))

    def on_command_message(self, message: CommandMessage) -> None:
        message.stop()
        message.prevent_default()
        self.run_command(message.command, message.info)

    @work(group="command")
    async def run_command(self, command: int, info: object = None) -> None:
        if not await self.lsp_command(command, info):
            await self.editor_command(command, info)

    def lsp_in_call(self, editor) -> bool:
        before = editor.text[:editor._caret_index() or 0]
        return before.count("(") > before.count(")")


def project(tmp_path: Path) -> Path:
    folder = tmp_path / "p"
    folder.mkdir()
    (folder / "a.py").write_bytes(SRC.encode("utf-8"))
    return (folder / "a.py").resolve()


def labels(editor) -> list[str]:
    return [c.label for c in editor._popup.items] if editor.completing else []


# ---------------------------------------------------------------- with the fake server
async def test_the_language_server_in_the_editor(tmp_path):
    path = project(tmp_path)
    app = Desk(path.parent, (path,))
    async with app.run_test(size=SIZE) as pilot:
        await wait_for(pilot, lambda: app.started, what="the file")
        window = app.active_editor()
        ed = window.editor
        await wait_for(pilot, lambda: app.lsp_session(ed) is not None, timeout=WAIT, what="the server")
        assert app.lsp_status(ed) == "fake" and app.lsp_session() is app.lsp_session(ed)

        # the server's diagnostics in the editor
        ed.move_cursor((4, 0))
        ed.insert("// BAD\n")
        await wait_for(pilot, lambda: any("BAD is not allowed" in d.message for d in ed.diagnostics), timeout=WAIT,
                       what="the diagnostic")
        assert [d.severity for d in ed.diagnostics if "BAD" in d.message] == ["warning"]

        # completion after ->, filtered as you type, snippets with the caret inside
        ed.move_cursor((6, len("echo $shop->")))
        await pilot.press("t")
        await wait_for(pilot, lambda: labels(ed) == ["total", "taxes", "Tpl (Engine)"], timeout=WAIT,
                       what="the list")
        await pilot.press("o")
        await wait_for(pilot, lambda: labels(ed) == ["total"], timeout=WAIT, what="the list filtered")
        await pilot.press("enter")
        await wait_for(pilot, lambda: ed.document.get_line(6) == "echo $shop->total()", what="the snippet")
        assert ed.cursor_location == (6, len("echo $shop->total("))

        # Symbol information: the server's hover, in a box under the cursor
        ed.move_cursor((5, 14))
        await pilot.press("ctrl+f1")
        await wait_for(pilot, lambda: ed.hover_shown, timeout=WAIT, what="the hover")
        assert "A shop." in ed._hover.lines

        # Go to definition: the name in the declaration's first line; Go back returns
        ed.move_cursor((5, 14))
        await pilot.press("f12")
        await wait_for(pilot, lambda: ed.selection.start == (1, 6), timeout=WAIT, what="the definition")
        assert ed.selection.end == (1, 10) and ed.selected_text == "Shop"
        await pilot.press("alt+left")
        await wait_for(pilot, lambda: ed.cursor_location == (5, 14), what="the way back")

        # the documentation of the selected completion, beside the list
        ed.move_cursor((6, len("echo $shop->total()")))
        ed.insert(";\n$shop->")
        await pilot.press("t", "o")
        await wait_for(pilot, lambda: ed.completing and ed._doc is not None and ed._doc.display, timeout=WAIT,
                       what="the documentation")
        assert ed._doc.lines[-3:] == ["Shop::total", "", "Adds it all up."]
        await pilot.press("escape")
        await wait_for(pilot, lambda: not ed._doc.display, what="the documentation to close")

        # the signature over the line while typing the arguments, the parameter marked
        ed.insert("tal(")
        await wait_for(pilot, lambda: ed.signature_shown, timeout=WAIT, what="the signature")
        lines, mark = ed._signature.lines, ed._signature.mark
        assert lines[0] == "total(int $a, string $b): float" and lines[0][mark[1]:mark[2]] == "int $a"
        assert "Adds it all up." in lines
        await pilot.press("1", ",")
        await wait_for(pilot, lambda: ed.signature_shown
                       and ed._signature.lines[0][ed._signature.mark[1]:ed._signature.mark[2]] == "string $b",
                       timeout=WAIT, what="the second parameter")
        await pilot.press(")")
        await wait_for(pilot, lambda: not ed.signature_shown, timeout=WAIT, what="the signature to close")
        ed.insert(";")

        # a class: inserted by its name, with the `use` line the server sends
        ed.move_cursor((ed.document.line_count - 1, 0))
        ed.insert("$t = new ")
        await pilot.press("T", "p")
        await wait_for(pilot, lambda: labels(ed) == ["Tpl (Engine)"], timeout=WAIT, what="the class")
        await pilot.press("enter")
        await wait_for(pilot, lambda: ed.text.startswith("<?php\n\nuse Engine\\Tpl;\nclass Shop {"),
                       what="the edits in the server's order")
        assert ed.document.get_line(ed.cursor_location[0]) == "$t = new Tpl"

        # Find references: the References window; the diagnostics in the Problems window
        ed.move_cursor((5, 14))
        await pilot.press("shift+f12")
        await wait_for(pilot, lambda: any(isinstance(w, ReferencesWindow) for w in app.windows()), timeout=WAIT,
                       what="the references")
        references = next(w for w in app.windows() if isinstance(w, ReferencesWindow))
        assert references.items[0].text == "1 reference · 1 file" and references.items[1].text.startswith("a.py:1:")
        app.run_command(CM_LSP_PROBLEMS)
        await wait_for(pilot, lambda: app.problems_window() is not None
                       and any("BAD" in i.text for i in app.problems_window().items), timeout=WAIT, what="the problems")
        [item] = app.problems_window().items
        assert ": warning: BAD is not allowed" in item.text and item.path == path
        assert ed.text.replace("\r\n", "\n")[item.start:item.end] == "BAD"

        # an untitled window is not the server's; a closed one leaves it
        untitled = app.new_file("x = BAD\n")
        await wait_for(pilot, lambda: untitled.is_mounted, what="the untitled window")
        session = app.lsp_session(ed)
        assert all(p == path for p in session.versions)
        app.discard_editor(window)
        await wait_for(pilot, lambda: path not in session.versions, what="the close told to the server")
        await app.lsp_shutdown()
        assert not session.running and app.lsp_session() is None


async def test_a_restart_and_save_as_tell_the_server(tmp_path):
    path = project(tmp_path)
    app = Desk(path.parent, (path,))
    async with app.run_test(size=SIZE) as pilot:
        await wait_for(pilot, lambda: app.started, what="the file")
        window = app.active_editor()
        await wait_for(pilot, lambda: app.lsp_session(window.editor) is not None, timeout=WAIT, what="the server")
        first = app.lsp_session(window.editor)
        app.run_command(CM_LSP_RESTART)
        await wait_for(pilot, lambda: app.lsp_session(window.editor) not in (None, first), timeout=WAIT,
                       what="the new server")
        assert not first.running
        session = app.lsp_session(window.editor)
        await wait_for(pilot, lambda: path in session.versions, what="the file told again")
        other = (path.parent / "b.py").resolve()
        assert await app.save(window, other)
        await wait_for(pilot, lambda: other in session.versions and path not in session.versions, timeout=WAIT,
                       what="the new name told")
        await app.lsp_shutdown()


async def test_a_stop_while_a_server_starts_and_the_exit_start_nothing(tmp_path):
    path = project(tmp_path)
    app = Desk(path.parent)
    # Opening the file arms its sync (SYNC_AFTER). That sync may legitimately start the server again for the editor
    # once the stop is over; on a slow runner it fired between the discard and the assertion and left a new pending
    # session (#65). This test drives lsp_ensure itself, so the open's sync is kept out of its way.
    app.SYNC_AFTER = 3600
    gate = asyncio.Event()

    class Held(Session):
        async def start(self) -> bool:
            await gate.wait()  # still starting until the test says: the stop comes in that time, whatever the machine
            return await super().start()

    app.lsp_session_class = Held
    async with app.run_test(size=SIZE) as pilot:
        window = await app.open_file(path)
        editor = window.editor
        task = asyncio.ensure_future(app.lsp_ensure(editor))
        await wait_for(pilot, lambda: app._ls.pending, timeout=WAIT, what="the server starting")
        stopping = asyncio.ensure_future(app.lsp_stop())
        await pilot.pause()
        gate.set()
        await asyncio.wait_for(stopping, WAIT)
        assert await asyncio.wait_for(task, WAIT) is None  # discarded, not kept
        assert app.lsp_session(editor) is None and not app._ls.pending
        await app.lsp_shutdown()
        assert await app.lsp_ensure(editor) is None  # exiting: a late change starts nothing
        assert app.lsp_session() is None


async def test_an_editors_sync_while_a_stopped_start_is_discarded_starts_its_server_again(tmp_path):
    """#65's order, forced: the opened file's sync arrives while lsp_ensure discards a start that a stop cut short.
    The editor still wants a server, so one starts again: a new pending session, which the test above met on a slow
    runner when its assertion came in that moment. That is the intended behaviour; the test above now keeps the
    open's sync out of its way."""
    path = project(tmp_path)
    app = Desk(path.parent)
    app.SYNC_AFTER = 3600  # the sync is triggered by hand, below, at the moment that matters
    synced: list = []

    gate = asyncio.Event()

    class Slow(Session):
        async def start(self) -> bool:
            if not synced:
                await gate.wait()  # the first start stays starting until the stop has come
            return await super().start()

        async def stop(self) -> None:
            st, name = app._ls, self.server.name
            if not synced and name not in st.starting and st.pending.get(name) is not self:
                # lsp_ensure discarding the start the stop cut short: no start to join any more
                synced.append(None)
                app.lsp_sync(window)  # the editor's sync comes now
                await asyncio.sleep(0.2)
            await super().stop()

    app.lsp_session_class = Slow
    async with app.run_test(size=SIZE) as pilot:
        window = await app.open_file(path)
        task = asyncio.ensure_future(app.lsp_ensure(window.editor))
        await wait_for(pilot, lambda: app._ls.pending, timeout=WAIT, what="the server starting")
        first = next(iter(app._ls.pending.values()))
        stopping = asyncio.ensure_future(app.lsp_stop())
        await pilot.pause()
        gate.set()
        await asyncio.wait_for(stopping, WAIT)
        assert await asyncio.wait_for(task, WAIT) is None  # the first start, discarded
        assert app._ls.pending or app._ls.sessions  # what #65's assertion met: a start already under way again
        await wait_for(pilot, lambda: app.lsp_session(window.editor) is not None, timeout=WAIT,
                       what="the server started again for the editor")
        assert synced == [None] and app.lsp_session(window.editor) is not first
        await app.lsp_shutdown()


async def test_without_a_server_the_status_says_so(tmp_path, monkeypatch):
    monkeypatch.setenv("PATH", str(tmp_path / "nowhere"))
    path = project(tmp_path)
    app = Desk(path.parent, command=[str(tmp_path / "nowhere" / "fake-language-server")])
    async with app.run_test(size=SIZE) as pilot:
        window = await app.open_file(path)
        assert await app.lsp_ensure(window.editor) is None
        assert app.lsp_status(window.editor) == "No language server for python: install fake"
        app.lsp_store = MemoryStore({"lsp": {"python": OFF}})
        await app.lsp_stop()
        assert app.lsp_server_for(window.editor) is None
        i18n.use("es")
        assert app.lsp_status(window.editor) == "No hay servidor de lenguaje para python: instala fake"
        await pilot.pause()


# ------------------------------------------------------------------ a slow server (#69)
SLOW = Path(__file__).with_name("slow_lsp_server.py")


def slow_events(log: Path, kind: str) -> list[str]:
    lines = log.read_text(encoding="utf-8").splitlines() if log.exists() else []
    return [line.split()[2] for line in lines if line.split()[1] == kind]


def slow_desk(tmp_path: Path, text: str = "Fields.Ch"):
    """A desk whose server computes one completion at a time, each only once ``gate`` exists: the test decides
    when it answers, so no wait here depends on the machine's speed."""
    log, gate, path = tmp_path / "server.log", tmp_path / "gate", tmp_path / "use.py"
    path.write_text(text, encoding="utf-8")
    app = Desk(tmp_path, (path,), command=[sys.executable, str(SLOW), "0", str(log), str(gate)])
    return app, log, gate


async def ready_at_the_end(pilot, app):
    """The editor focused at the end of its text, its server running; the calls to complete() counted."""
    await wait_for(pilot, lambda: app.started, what="the file")
    ed = app.active_editor().editor
    await wait_for(pilot, lambda: app.lsp_session(ed) is not None, timeout=WAIT, what="the server")
    session = app.lsp_session(ed)
    calls: list[int] = []
    complete = session.complete

    async def counted(*args, **kwargs):
        calls.append(1)
        return await complete(*args, **kwargs)

    session.complete = counted
    ed.move_cursor((0, len(ed.text)))
    ed.focus()
    await pilot.pause()
    return ed, calls


async def test_completions_superseded_while_typing_are_cancelled_and_ctrl_space_goes_first(tmp_path):
    """#69: each key typed asked the server for completions, every request stayed queued in a slow server, and
    Ctrl+Space waited behind them until it ran out of time, with nothing shown and nothing said. Now each new
    request of an editor cancels the one before, in the server too: the explicit one waits at most for the one
    already being computed."""
    app, log, gate = slow_desk(tmp_path, text="Fields")
    async with app.run_test(size=SIZE) as pilot:
        ed, calls = await ready_at_the_end(pilot, app)
        await pilot.press(".", "C", "h")  # the letters ask the server as they are typed
        await wait_for(pilot, lambda: slow_events(log, "compute"), timeout=WAIT, what="the first one being computed")
        await pilot.press("ctrl+space")  # the last request sent

        def settled() -> bool:  # every request arrived, and all but the explicit one (the last) were cancelled
            requests = slow_events(log, "request")
            return len(requests) == len(calls) >= 2 and set(requests[:-1]) <= set(slow_events(log, "cancel"))

        await wait_for(pilot, settled, timeout=WAIT, what="the superseded requests cancelled")
        gate.touch()
        await wait_for(pilot, lambda: ed.completing, timeout=WAIT, what="the list")
        assert [item.label for item in ed._popup.result.items] == ["Char", "Chars"]
        requests = slow_events(log, "request")
        assert slow_events(log, "computed") == [requests[0], requests[-1]]  # under way, then Ctrl+Space's
        assert set(slow_events(log, "skip")) == set(requests[1:-1])  # the rest dropped, never computed
        await app.lsp_shutdown()


async def test_an_explicit_completion_out_of_time_is_asked_once_more_then_the_user_is_told(tmp_path):
    """#69: a timeout looked like an empty answer. An explicit request out of time is asked once more while
    nothing changed, then the user is told the server did not answer; nothing pretends to be an empty list."""
    app, log, gate = slow_desk(tmp_path)
    app.COMPLETION_TIMEOUT = app.COMPLETION_RETRY = 0.3  # the gate stays closed: no answer at all
    async with app.run_test(size=SIZE) as pilot:
        ed, calls = await ready_at_the_end(pilot, app)
        await pilot.press("ctrl+space")
        await wait_for(pilot, lambda: any("did not answer in time" in str(n.message) for n in app._notifications),
                       timeout=WAIT, what="the message")
        await wait_for(pilot, lambda: len(slow_events(log, "cancel")) == 2, timeout=WAIT, what="both cancelled")
        assert not ed.completing and len(calls) == 2 == len(slow_events(log, "request"))  # asked twice, no more
        await app.lsp_shutdown()


async def test_an_explicit_completion_answered_on_its_retry_is_shown(tmp_path):
    app, log, gate = slow_desk(tmp_path)
    app.COMPLETION_TIMEOUT, app.COMPLETION_RETRY = 0.3, WAIT
    async with app.run_test(size=SIZE) as pilot:
        ed, calls = await ready_at_the_end(pilot, app)
        await pilot.press("ctrl+space")
        await wait_for(pilot, lambda: len(slow_events(log, "request")) == 2, timeout=WAIT, what="the retry")
        gate.touch()  # the server answers now: the first request is still computed, then the retry
        await wait_for(pilot, lambda: ed.completing, timeout=WAIT, what="the list, from the retry")
        assert [item.label for item in ed._popup.result.items] == ["Char", "Chars"]
        assert not any("did not answer" in str(n.message) for n in app._notifications)
        await app.lsp_shutdown()


async def test_an_automatic_completion_out_of_time_says_nothing(tmp_path):
    app, log, gate = slow_desk(tmp_path, text="Fields.")
    app.COMPLETION_TIMEOUT = 0.3
    async with app.run_test(size=SIZE) as pilot:
        ed, calls = await ready_at_the_end(pilot, app)
        await pilot.press("C")  # a name's letter: an automatic request
        await wait_for(pilot, lambda: slow_events(log, "cancel"), timeout=WAIT, what="the request cancelled")
        await pilot.pause(0.5)
        assert not ed.completing and not any("did not answer" in str(n.message) for n in app._notifications)
        assert len(calls) == 1 == len(slow_events(log, "request"))  # never asked again
        await app.lsp_shutdown()
