# SPDX-License-Identifier: GPL-3.0-or-later
"""DesktopApp: it starts in the stored palette and depth, draws shadows and TurboFrame's bars, numbers and cycles
its windows, shows a spinner while busy, runs dialogs, and lets processes start only while it runs."""

from __future__ import annotations

import asyncio
import sys

import pytest
from textual import constants as textual_constants
from textual import work
from textual_vision.constants import Command
from textual_vision.menus import Menu, MenuItem, SubMenu
from textual_vision.status_line import StatusDef, StatusItem

from turboframe import process
from turboframe.testing import wait_for
from turboframe.ui import themes
from turboframe.ui.app import DesktopApp
from turboframe.ui.desktop import SPINNER, DropMenuBar, HintStatusLine
from turboframe.ui.dialogs import information
from turboframe.ui.history import MemoryStore
from turboframe.ui.shadow import ShadowScreen
from turboframe.ui.windows import TVWindow


@pytest.fixture(autouse=True)
def keep_colour_system():
    was = textual_constants.COLOR_SYSTEM
    yield
    textual_constants.COLOR_SYSTEM = was


class Desk(DesktopApp):
    def __init__(self, store=None, **kwargs) -> None:
        self.colors_store = store
        super().__init__(**kwargs)
        self.answers: list = []

    def init_menu_bar(self):
        return Menu([SubMenu("~F~ile", MenuItem("E~x~it", Command.QUIT, "alt+x"))])

    def init_status_line(self):
        return [StatusDef(0, 0xFFFF, [StatusItem("~Alt+X~ Exit", "alt+x", Command.QUIT)])]

    @work
    async def ask(self) -> None:
        self.answers.append(await self.run_dialog(information("Note", "Read me.")))


def test_it_starts_in_the_stored_palette_and_depth():
    store = MemoryStore()
    store.save({"palette": "phosphor-amber", "colors": "256"})
    app = Desk(store)
    assert app.theme == "phosphor-amber" == themes.current().name
    assert textual_constants.COLOR_SYSTEM == "256"
    assert Desk(store, palette="modern-dark", colors="16").theme == "modern-dark"
    assert textual_constants.COLOR_SYSTEM == "standard"
    assert Desk().theme == themes.DEFAULT and Desk(palette="nonsense").theme == themes.DEFAULT
    assert set(themes.THEMES) <= set(app.available_themes)


async def test_shadows_bars_and_the_tf_roles():
    app = Desk(palette="modern-dark")
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause()
        assert isinstance(app.screen, ShadowScreen)
        assert isinstance(app.menu_bar, DropMenuBar) and isinstance(app.status_line, HintStatusLine)
        assert app.get_css_variables()["tf-desktop"] == themes.get("modern-dark").colour("desktop")
        app.theme = "phosphor-green"
        await pilot.pause()
        assert themes.current().name == "phosphor-green"  # what the code paints follows


async def test_numbered_windows_alt_number_and_cycling():
    app = Desk()
    async with app.run_test(size=(80, 24)) as pilot:
        assert app.free_number() == 1
        made = []
        for n in range(3):
            window = TVWindow(f"W{n}", number=app.free_number())
            app.insert_window(window)
            made.append(window)
            await pilot.pause()
        assert [w.number for w in made] == [1, 2, 3] and app.free_number() == 4
        assert app.active_window() is made[2]
        await pilot.press("alt+1")
        await wait_for(pilot, lambda: app.active_window() is made[0], what="Alt+1")
        app.cycle_windows(forward=True)  # the bottom one comes up
        await pilot.pause()
        assert app.active_window() is made[1]
        app.cycle_windows(forward=False)  # the top one goes down
        await pilot.pause()
        assert app.active_window() is made[0] and app.windows()[0] is made[1]


async def test_busy_shows_a_spinner_and_a_hint():
    app = Desk()
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause()
        status = app.status_line
        app.hint("ready")
        with app.busy("Indexing"):
            await pilot.pause(0.3)
            assert "Indexing" in status._hint_text and any(ch in status._hint_text for ch in SPINNER)
        await pilot.pause(0.1)
        assert "Indexing" not in status._hint_text


async def test_run_dialog():
    app = Desk()
    async with app.run_test(size=(80, 24)) as pilot:
        app.ask()
        await wait_for(pilot, app.dialog_open, what="the dialog")
        await pilot.press("enter")
        await wait_for(pilot, lambda: app.answers, what="the answer")
        assert app.answers == [Command.OK] and not app.dialog_open()


async def test_processes_start_while_it_runs_and_none_outlive_it():
    app = Desk()
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause()
        child = await process.start(sys.executable, "-c", "import time; time.sleep(60)")
        assert child in process.running()
    await asyncio.wait_for(child.wait(), 10)  # killed as the app closed
    with pytest.raises(asyncio.CancelledError):  # the loop's app is closing: nothing starts
        await process.start(sys.executable, "-c", "pass")
    process.opening()
