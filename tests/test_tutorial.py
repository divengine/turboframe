# SPDX-License-Identifier: GPL-3.0-or-later
"""The tutorial's five steps (examples/tutorial) run and do what the wiki says they do."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest
from textual_vision.events import CommandMessage
from textual_vision.menus import MenuBox

from turboframe.testing import dialog_ready, wait_for
from turboframe.ui import history, themes
from turboframe.ui.colors import ColorsDialog
from turboframe.ui.dialogs import FileDialog, SearchDialog
from turboframe.ui.diffview import DiffView
from turboframe.ui.history import MemoryStore
from turboframe.ui.progress import ProgressDialog
from turboframe.ui.windows import LocationsWindow

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "examples" / "tutorial"))
import step1_hello  # noqa: E402
import step2_windows  # noqa: E402
import step3_dialogs  # noqa: E402
import step4_themes  # noqa: E402
import step5_tasks  # noqa: E402


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
    history.set_store(MemoryStore())
    monkeypatch.setattr(DiffView, "store", None)
    yield
    themes.use(themes.DEFAULT)


async def test_step1_hello():
    app = step1_hello.Hello()
    async with app.run_test(size=(80, 24)) as pilot:
        await wait_for(pilot, lambda: "Welcome" in app.status_line._hint_text, what="the hint")
        await pilot.press("f10")
        await wait_for(pilot, lambda: app.screen.query(MenuBox), what="the menu")
        await pilot.press("escape", "escape", "alt+x")
        await wait_for(pilot, lambda: not app.is_running, what="the exit")


async def test_step2_windows():
    app = step2_windows.Windows()
    async with app.run_test(size=(100, 30)) as pilot:
        await wait_for(pilot, lambda: len(app.windows()) == 2, what="two notes")
        app.post_message(CommandMessage(step2_windows.CM_NEW))
        await wait_for(pilot, lambda: len(app.windows()) == 3, what="a third note")
        await pilot.press("alt+1")
        await wait_for(pilot, lambda: app.active_window().number == 1, what="Alt+1")
        app.post_message(CommandMessage(step2_windows.CM_NEXT))
        await wait_for(pilot, lambda: app.active_window().number != 1, what="F6")
        app.post_message(CommandMessage(step2_windows.CM_FILES))
        await wait_for(pilot, lambda: app.screen.query(LocationsWindow) and app.query_one(LocationsWindow).items,
                       what="the files")
        files = app.query_one(LocationsWindow)
        files.list.focus()
        await pilot.press(*"windows")
        await wait_for(pilot, lambda: files.list.filter_counts()[0] == 1, what="the filter")
        await pilot.press("enter")
        await wait_for(pilot, lambda: "step2_windows.py" in app.status_line._hint_text, what="goto_location")


async def test_step3_dialogs():
    store = MemoryStore()
    app = step3_dialogs.Dialogs(store)
    async with app.run_test(size=(100, 30)) as pilot:
        await wait_for(pilot, lambda: app.windows(), what="the file window")
        app.post_message(CommandMessage(step3_dialogs.CM_FIND))
        await wait_for(pilot, lambda: dialog_ready(app) and app.screen.query(SearchDialog), what="Find")
        await pilot.press(*"JsonStore", "enter")
        await wait_for(pilot, lambda: "found at line" in app.status_line._hint_text, what="the match")
        assert app.active_window().editor.selected_text == "JsonStore"
        assert history.entries("find") == ["JsonStore"] and store.load()["history"]["find"] == ["JsonStore"]
        app.post_message(CommandMessage(step3_dialogs.CM_OPEN))
        await wait_for(pilot, lambda: dialog_ready(app) and app.screen.query(FileDialog), what="Open")
        dialog = app.screen.query_one(FileDialog)
        dialog.input.data = "step1_hello.py"
        await pilot.press("enter")
        await wait_for(pilot, lambda: any(w.title == "step1_hello.py" for w in app.windows()), what="the file")


async def test_step4_themes():
    store = MemoryStore()
    app = step4_themes.Themes(store)
    async with app.run_test(size=(100, 32)) as pilot:
        await wait_for(pilot, lambda: app.windows(), what="the roles")
        app.post_message(CommandMessage(step4_themes.CM_THEME + step4_themes.THEME_NAMES.index("phosphor-amber")))
        await wait_for(pilot, lambda: themes.current().name == "phosphor-amber", what="the theme")
        app.post_message(CommandMessage(step4_themes.CM_COLORS))
        await wait_for(pilot, lambda: dialog_ready(app) and app.screen.query(ColorsDialog), what="Colors")
        app.screen.query_one(ColorsDialog).themes.focus()
        await pilot.press("down")
        await wait_for(pilot, lambda: app.theme != "phosphor-amber", what="the preview")
        await pilot.click("#ok")
        await wait_for(pilot, lambda: "palette" in store.load(), what="OK")
        assert store.load()["palette"] == app.theme
    assert step4_themes.Themes(store).theme == store.load()["palette"]  # the next start


async def test_step5_tasks(tmp_path):
    def run(*args):
        subprocess.run(["git", *args], cwd=tmp_path, check=True, capture_output=True)

    run("init", "-q")
    run("config", "user.email", "t@example.org")
    run("config", "user.name", "Tutorial")
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "a.py").write_text("x = 1\n", encoding="utf-8")
    run("add", ".")
    run("commit", "-q", "-m", "first")
    (tmp_path / "src" / "a.py").write_text("x = 2\n", encoding="utf-8")
    app = step5_tasks.Tasks(MemoryStore(), root=tmp_path)
    async with app.run_test(size=(100, 32)) as pilot:
        app.post_message(CommandMessage(step5_tasks.CM_COUNT))
        await wait_for(pilot, lambda: app.counted is not None, what="the count")
        assert app.counted == 1
        await wait_for(pilot, lambda: not app.screen.query(ProgressDialog), what="the box closed")
        app.post_message(CommandMessage(step5_tasks.CM_RUN))
        await wait_for(pilot, lambda: any("exit code 0" in i.text for w in app.query(LocationsWindow) for i in w.items),
                       what="the output")
        app.post_message(CommandMessage(step5_tasks.CM_CHANGES))
        # the window may be there before its view is composed: query, never query_one, while waiting
        await wait_for(pilot, lambda: any(view.rows for view in app.query(DiffView)), what="the diff")
        rows = app.query_one(DiffView).rows_text()
        assert any("x = 2" in r for r in rows) and any("x = 1" in r for r in rows)
