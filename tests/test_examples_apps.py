# SPDX-License-Identifier: GPL-3.0-or-later
"""The example applications (examples/workbench, lsp, git, watch, debugger, console) run and do what the wiki says."""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from textual_vision.events import CommandMessage

from turboframe import i18n
from turboframe.config import JsonStore
from turboframe.testing import dialog_ready, wait_for
from turboframe.testing.i18n import catalogue_problems
from turboframe.ui import history
from turboframe.ui.dialogs import MessageBox
from turboframe.ui.diffview import DiffView
from turboframe.ui.editor import LogWindow, OutputWindow
from turboframe.ui.findfiles import FindResultsWindow
from turboframe.ui.history import MemoryStore
from turboframe.ui.language import CM_LANGUAGE, LanguageDialog
from turboframe.ui.palette import CM_GOTO_FILE, PaletteDialog

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"
for folder in ("workbench", "lsp", "git", "watch", "debugger", "console"):
    sys.path.insert(0, str(EXAMPLES / folder))
import post_mortem  # noqa: E402
import workbench  # noqa: E402

SIZE = (110, 32)
WAIT = 60.0 if sys.platform == "win32" else 30.0  # processes and notifications are slower on Windows


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
    history.set_store(MemoryStore())
    monkeypatch.setattr(DiffView, "store", None)
    yield
    workbench.DOMAIN.use("en")
    i18n.use("en")


def project(root: Path) -> Path:
    root.mkdir()
    (root / "hello.py").write_bytes(b'print("hello")\nfor i in range(3):\n    print(i)\n')
    (root / "notes.md").write_bytes(b"# Notes\nhello world\n")
    return root.resolve()


# ------------------------------------------------------------------ the workbench
async def test_workbench_edits_saves_runs_and_searches(tmp_path):
    root = project(tmp_path / "shop")
    app = workbench.Workbench(root, MemoryStore())
    async with app.run_test(size=SIZE) as pilot:
        await wait_for(pilot, lambda: app.explorer_window() is not None, what="the explorer")
        await app.open_file(root / "hello.py")
        await wait_for(pilot, lambda: app.editors(), what="the editor")
        window = app.editors()[0]
        await wait_for(pilot, lambda: window.styles.offset.x.value == workbench.EXPLORER_WIDTH,
                       what="the editor beside the explorer")
        assert app.recent.entries("files") == [root / "hello.py"]

        window.editor.focus()
        await pilot.press("end", "enter", *"print('more')")
        await wait_for(pilot, lambda: window.dirty, what="an unsaved change")
        app.post_message(CommandMessage(workbench.Command.SAVE))
        await wait_for(pilot, lambda: not window.dirty, what="the save")
        assert "print('more')" in (root / "hello.py").read_text(encoding="utf-8")

        app.post_message(CommandMessage(workbench.CM_RUN))
        await wait_for(pilot, lambda: any("[exit code 0]" in line for w in app.query(LogWindow) for line in w.lines),
                       timeout=WAIT, what="the run's output")
        assert app.query_one(LogWindow).lines == ["hello", "more", "0", "1", "2", "[exit code 0]"]

        app.post_message(CommandMessage(workbench.CM_CHECK))
        await wait_for(pilot, lambda: [w for w in app.query(OutputWindow) if not isinstance(w, LogWindow)],
                       what="the Output window")
        output = next(w for w in app.query(OutputWindow) if not isinstance(w, LogWindow))
        assert "no syntax errors" in output.view.text

        app.post_message(CommandMessage(workbench.CM_FIND_IN_FILES))
        await wait_for(pilot, lambda: dialog_ready(app), what="Find in files")
        await pilot.press(*"hello", "enter")
        await wait_for(pilot, lambda: app.query(FindResultsWindow) and len(app.query_one(FindResultsWindow).items) >= 3,
                       what="the results")


async def test_workbench_go_to_file_language_and_its_settings(tmp_path, isolated_config):
    root = project(tmp_path / "shop")
    store = JsonStore(workbench.APP)
    app = workbench.Workbench(root, store)
    async with app.run_test(size=SIZE) as pilot:
        await wait_for(pilot, lambda: app.explorer_window() is not None, what="the explorer")
        app.post_message(CommandMessage(CM_GOTO_FILE))
        await wait_for(pilot, lambda: dialog_ready(app) and app.screen.query(PaletteDialog), what="Go to file")
        await pilot.press(*"note", "enter")
        await wait_for(pilot, lambda: [w for w in app.editors() if w.path == root / "notes.md"], what="notes.md")

        app.post_message(CommandMessage(CM_LANGUAGE))
        await wait_for(pilot, lambda: dialog_ready(app) and app.screen.query(LanguageDialog), what="Options > Language")
        assert app.language_choices() == ["auto", "en", "es"]
        await pilot.press("down", "down", "space", "enter")  # Automatic, English, Español
        await wait_for(pilot, lambda: store.get("language") == "es", what="the language kept")
        await pilot.press("enter")  # "applies the next time"
    saved = store.load()
    assert saved["recent"]["folders"] == [str(root)] and str(root / "notes.md") in saved["recent"]["files"]


async def test_workbench_in_spanish(tmp_path):
    workbench.DOMAIN.use("es")
    app = workbench.Workbench(project(tmp_path / "shop"), MemoryStore())
    async with app.run_test(size=SIZE) as pilot:
        await wait_for(pilot, lambda: app.explorer_window() is not None, what="the explorer")
        labels = [m.name for m in app.init_menu_bar().items]
        assert labels[:3] == ["~A~rchivo", "~B~uscar", "~E~jecutar"]
        assert i18n._("Output") == "Salida"  # TurboFrame's texts switched with the application's


def test_the_workbench_catalogue_is_complete():
    po = EXAMPLES / "workbench" / "locale" / "es" / "LC_MESSAGES" / "workbench.po"
    assert catalogue_problems(po, src=EXAMPLES / "workbench") == []


# ------------------------------------------------------------------ the language server
async def test_lsp_example(tmp_path):
    pytest.importorskip("pygls", reason="pygls is not installed (the lsp extra)")
    import lsp_editor
    from turboframe.ui.completion import CompletionPopup
    from turboframe.ui.lsp import CM_LSP_PROBLEMS, CM_LSP_REFERENCES, ProblemsWindow, ReferencesWindow

    file = tmp_path / "shop.py"
    file.write_bytes((EXAMPLES / "lsp" / "sample" / "shop.py").read_bytes())
    app = lsp_editor.LspEditor(file)
    async with app.run_test(size=SIZE) as pilot:
        await wait_for(pilot, lambda: app.editors() and app.editors()[0].editor.diagnostics, timeout=WAIT,
                       what="the TODO's warning")
        editor = app.editors()[0].editor
        editor.focus()
        await wait_for(pilot, lambda: app.focused is editor, what="the editor's focus")
        editor.go_to(22, 0)
        await pilot.press("end", "enter", *"sub", "ctrl+space")
        await wait_for(pilot, lambda: app.screen.query(CompletionPopup), timeout=WAIT, what="the completion list")
        await pilot.press("enter")
        await wait_for(pilot, lambda: editor.text.rstrip().endswith("subtotal"),
                       what=f"the completion: {editor.text[-60:]!r}")

        app.post_message(CommandMessage(CM_LSP_PROBLEMS))
        await wait_for(pilot, lambda: app.query(ProblemsWindow) and app.query_one(ProblemsWindow).items, what="Problems")
        assert "Something is still to do here" in app.query_one(ProblemsWindow).items[0].text

        editor.go_to(11, 6)  # subtotal, where it is defined
        app.post_message(CommandMessage(CM_LSP_REFERENCES, info=app.editors()[0]))
        await wait_for(pilot, lambda: app.query(ReferencesWindow) and len(app.query_one(ReferencesWindow).items) == 4,
                       timeout=WAIT, what="the references (three, and the one just typed)")
        await pilot.press("alt+x")
        await wait_for(pilot, lambda: dialog_ready(app) and app.screen.query(MessageBox), what="the save question")
        await pilot.press("n")
        await wait_for(pilot, lambda: not app.is_running, timeout=WAIT, what="the exit")


# ------------------------------------------------------------------ git
@pytest.mark.skipif(shutil.which("git") is None, reason="git is not installed")
async def test_git_example(tmp_path):
    import git_desk
    from turboframe.ui.git import CM_GIT_CHANGES, CM_GIT_HISTORY, GitChangesWindow, GitHistoryWindow

    root = git_desk.demo_repository(tmp_path / "shop")
    app = git_desk.GitDesk(root, MemoryStore())
    async with app.run_test(size=SIZE) as pilot:
        await wait_for(pilot, lambda: app.git_state is not None, timeout=WAIT, what="the repository's state")
        assert app.git_state.branch == "main"
        app.post_message(CommandMessage(CM_GIT_CHANGES))
        await wait_for(pilot, lambda: app.query(GitChangesWindow), timeout=WAIT, what="Changes")
        app.post_message(CommandMessage(CM_GIT_HISTORY))
        await wait_for(pilot, lambda: app.query(GitHistoryWindow), timeout=WAIT, what="History")
        assert app.query_one(GitHistoryWindow).styles.offset.x.value == git_desk.EXPLORER_WIDTH
        log = subprocess.run(["git", "log", "--oneline"], cwd=root, capture_output=True, text=True).stdout
        assert len(log.splitlines()) == 2


# ------------------------------------------------------------------ watching
async def test_watch_example(tmp_path):
    pytest.importorskip("watchdog", reason="watchdog is not installed (the watch extra)")
    import watch_folder

    root = project(tmp_path / "shop")
    (root / "docs").mkdir()
    app = watch_folder.WatchDesk(root)
    async with app.run_test(size=SIZE) as pilot:
        await wait_for(pilot, lambda: app.log_window.lines, what="the first line")
        await pilot.pause(0.5)
        (root / "docs" / "guide.md").write_bytes(b"# Guide\n")
        await wait_for(pilot, lambda: any("docs" in line for line in app.log_window.lines), timeout=WAIT,
                       what="the change in docs")


# ------------------------------------------------------------------ the debugger windows
async def test_post_mortem_example():
    app = post_mortem.PostMortem(EXAMPLES / "debugger" / "sample" / "average.py")
    async with app.run_test(size=SIZE) as pilot:
        await wait_for(pilot, lambda: app.frames and app.editors(), timeout=WAIT, what="the failing calls")
        assert [f["function"] for f in app.frames] == ["average", "report", "main", "<module>"]
        assert app.variables.lines == ["values = []", "total = 0", "count = 0"]
        assert app.editors()[0].editor.execution_row == 7
        await wait_for(pilot, lambda: app.focused is app.stack.list, what="the call stack's focus")
        await pilot.press("down", "enter")
        await wait_for(pilot, lambda: "name = 'nights'" in app.variables.lines, what="report()'s variables")
        assert app.editors()[0].editor.execution_row == 13
        assert any("ZeroDivisionError" in line for line in app.output.lines)
        assert not any(str(EXAMPLES) in line for line in app.output.lines)  # paths relative to the program


async def test_console_example(tmp_path):
    pytest.importorskip("avt", reason="the console extra (pyavt) is not installed")
    import console_desk
    from turboframe.ui.console import CM_NEW_CONSOLE, ConsoleWindow

    program = [sys.executable, "-c", "import os; print('console in', os.path.basename(os.getcwd())); input()"]
    app = console_desk.ConsoleDesk(tmp_path, program)
    async with app.run_test(size=SIZE) as pilot:
        def consoles():
            return [w for w in app.windows() if isinstance(w, ConsoleWindow)]

        await wait_for(pilot, lambda: len(consoles()) == 1, timeout=WAIT, what="the first console")
        first = consoles()[0]
        await wait_for(pilot, lambda: f"console in {tmp_path.name}" in first.view.session.emulator.text()
                       if first.view.session else False, timeout=WAIT, what="the program's output")
        assert first.region.width == app.desktop.size.width  # the first one takes the desktop
        emulator = first.view.session.emulator
        assert (emulator.cols, emulator.rows) == (first.view.size.width, first.view.size.height)  # from the start
        await pilot.resize_terminal(SIZE[0] + 10, SIZE[1] + 4)
        await wait_for(pilot, lambda: first.region.width == app.desktop.size.width == SIZE[0] + 10
                       and emulator.cols == first.view.size.width, what="the console to follow the terminal")
        app.post_message(CommandMessage(CM_NEW_CONSOLE))
        await wait_for(pilot, lambda: len(consoles()) == 2, timeout=WAIT, what="a second console")
        await wait_for(pilot, lambda: all(w.region.width < app.desktop.size.width for w in consoles()),
                       what="the consoles tiled")
        sessions = [w.view.session for w in consoles()]
    assert all(s is None or s.closed for s in sessions)
