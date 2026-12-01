# SPDX-License-Identifier: GPL-3.0-or-later
"""The example desktop runs: its menus open with F10 and Alt+letter, a theme switch reaches the $tf-* roles,
a place in the filtered list goes where it says, and Go to line remembers."""

import sys
import time
from pathlib import Path

from textual_vision.events import CommandMessage
from textual_vision.menus import MenuBox

from turboframe.ui import history, themes
from turboframe.ui.colors import ColorsDialog
from turboframe.ui.dialogs import GotoLineDialog
from turboframe.ui.progress import ProgressDialog
from turboframe.ui.windows import LocationsWindow

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "examples"))
from desktop import CM_COLORS, CM_COUNT, CM_GOTO, CM_THEME, THEME_NAMES, Desktop  # noqa: E402


async def wait_for(pilot, predicate, *, timeout: float = 10.0, what: str = "") -> None:
    deadline = time.monotonic() + timeout
    while not predicate():
        if time.monotonic() > deadline:
            raise AssertionError(f"timed out waiting for {what or predicate}")
        await pilot.pause(0.02)


async def test_the_example_desktop_runs():
    app = Desktop("modern-dark")
    async with app.run_test(size=(100, 30)) as pilot:
        window = app.query_one(LocationsWindow)
        await wait_for(pilot, lambda: len(window.items) > 3, what="the places")
        assert app.get_css_variables()["tf-desktop"] == themes.get("modern-dark").colour("desktop")
        await pilot.press("f10")
        await wait_for(pilot, lambda: app.screen.query(MenuBox), what="F10's menu")
        await pilot.press("escape", "escape")
        app.post_message(CommandMessage(CM_THEME + THEME_NAMES.index("phosphor-amber")))
        await wait_for(pilot, lambda: themes.current().name == "phosphor-amber", what="the theme switch")
        assert app.get_css_variables()["tf-desktop"] == themes.get("phosphor-amber").colour("desktop")
        window.list.focus()
        await pilot.press("g", "o", "t", "o")  # every place says desktop.py: only one says goto
        await wait_for(pilot, lambda: window.list.filter_counts()[0] == 1, what="the filter")
        await pilot.press("enter")
        await wait_for(pilot, lambda: app.went, what="goto_location")
        assert app.went[0][0].name == "desktop.py"


async def test_the_example_go_to_line_remembers():
    history.set_store(history.MemoryStore())
    app = Desktop()
    async with app.run_test(size=(100, 30)) as pilot:
        app.post_message(CommandMessage(CM_GOTO))
        await wait_for(pilot, lambda: app.screen.query(GotoLineDialog), what="the dialog")
        for _ in range(6):  # the line selects its text after a refresh: typing then replaces it
            await pilot.pause()
        await pilot.press("4", "2", "enter")
        await wait_for(pilot, lambda: not app.screen.query(GotoLineDialog), what="OK")
        assert history.entries("line") == ["42"]


async def test_the_example_colors_keeps_the_theme():
    app = Desktop()
    async with app.run_test(size=(100, 32)) as pilot:
        app.post_message(CommandMessage(CM_COLORS))
        await wait_for(pilot, lambda: app.screen.query(ColorsDialog), what="the dialog")
        dialog = app.screen.query_one(ColorsDialog)
        dialog.themes.focus()
        await pilot.press("down")
        await wait_for(pilot, lambda: app.theme != themes.DEFAULT, what="the preview")
        await pilot.click("#ok")
        await wait_for(pilot, lambda: "palette" in app.colors_store.load(), what="OK")
        assert app.colors_store.load()["palette"] == app.theme == themes.current().name


async def test_the_example_counts_lines_under_a_progress_box():
    app = Desktop()
    async with app.run_test(size=(100, 32)) as pilot:
        app.post_message(CommandMessage(CM_COUNT))
        await wait_for(pilot, lambda: app.screen.query(ProgressDialog), what="the box")
        dialog = app.screen.query_one(ProgressDialog)
        await wait_for(pilot, lambda: app.counted is not None, what="the count")
        assert app.counted > 1000 and dialog.ok and dialog.rows["Lines"] == str(app.counted)
        assert dialog.rows["File"][0] == "@"  # a Python file's mark
