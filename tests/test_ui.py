# SPDX-License-Identifier: GPL-3.0-or-later
"""The desktop pieces in a bare textual-vision application: the locations window with its filter, the
status line's hint and spinner, F10, the command range, and the framework's language."""

from __future__ import annotations

import time
from pathlib import Path

import pytest
from textual_vision.app import Application
from textual_vision.constants import Command
from textual_vision.menus import Menu, MenuItem, SubMenu
from textual_vision.status_line import StatusDef, StatusItem

from turboframe import i18n
from turboframe.ui import desktop
from turboframe.ui.desktop import FRAMEWORK_COMMANDS, SPINNER, DropMenuBar, HintStatusLine, check_commands
from turboframe.ui.filter import PROMPT, FilterLine, matches
from turboframe.ui.windows import LocationsWindow, MessageItem, TVWindow, _TVWindow


async def wait_for(pilot, predicate, *, timeout: float = 10.0, what: str = "") -> None:
    deadline = time.monotonic() + timeout
    while not predicate():
        if time.monotonic() > deadline:
            raise AssertionError(f"timed out waiting for {what or predicate}")
        await pilot.pause(0.02)


class Desk(Application):
    def __init__(self) -> None:
        super().__init__()
        self.went: list[tuple] = []

    def init_menu_bar(self):
        return Menu([SubMenu("~F~ile", Menu([MenuItem("E~x~it", Command.QUIT, "alt+x")]))])

    def init_status_line(self):
        return [StatusDef(0, 0xFFFF, [StatusItem("~Alt+X~ Exit", "", Command.QUIT)])]

    def goto_location(self, path, start, end) -> None:
        self.went.append((path, start, end))


async def test_locations_window_filters_and_goes_to_a_location():
    app = Desk()
    async with app.run_test(size=(100, 30)) as pilot:
        window = LocationsWindow("Find results", number=1)
        app.insert_window(window)
        await wait_for(pilot, lambda: window.list.is_mounted, what="the list")
        window.show([MessageItem("a.py:1 alpha", Path("a.py"), 0, 5), MessageItem("b.py:2 beta", Path("b.py"), 10, 14),
                     MessageItem("no place")])
        window.list.focus()
        await pilot.press("b", "e")
        await wait_for(pilot, lambda: window.list.filter_counts()[0] == 1, what="the filter")
        await pilot.press("enter")
        await wait_for(pilot, lambda: app.went, what="goto_location")
        assert app.went == [(Path("b.py"), 10, 14)]


async def test_an_empty_locations_window_says_so():
    app = Desk()
    async with app.run_test(size=(100, 30)) as pilot:
        window = LocationsWindow("Messages")
        app.insert_window(window)
        await wait_for(pilot, lambda: window.list.is_mounted, what="the list")
        window.show([MessageItem("one")])
        window.show([])  # a search that found nothing after one that did
        assert window.list.all_items == [LocationsWindow.EMPTY]


async def test_status_line_shows_a_spinner_while_busy():
    app = Desk()
    async with app.run_test(size=(100, 30)) as pilot:
        line = HintStatusLine([StatusDef(0, 0xFFFF, [])])
        await app.mount(line)
        line.set_hint("Python")
        assert line.hint(0) == "Python"
        token = line.start_busy("indexing")
        assert line.hint(0) == f"{SPINNER[0]} indexing" and line.busy_label == "indexing"
        line.relabel_busy(token, "indexing 2")
        assert line.busy_label == "indexing 2"
        line.stop_busy(token)
        assert line.hint(0) == "Python" and line.busy_label is None


def test_drop_menu_bar_is_a_menu_bar():
    from textual_vision.menus import MenuBar

    assert issubclass(DropMenuBar, MenuBar) and hasattr(DropMenuBar, "open_first")


def test_the_framework_command_range():
    assert FRAMEWORK_COMMANDS.start == Command.USER + 10000 and len(FRAMEWORK_COMMANDS) == 1000
    check_commands([Command.USER + 1, Command.USER + 440, Command.USER + 9999])
    with pytest.raises(ValueError):
        check_commands([Command.USER + 10000])
    with pytest.raises(ValueError):
        check_commands([Command.USER + 7, Command.USER + 7])
    framework_own = [v for k, v in vars(desktop).items() if k.startswith("CM_")]
    assert all(v in FRAMEWORK_COMMANDS for v in framework_own)


def test_the_old_window_name_is_kept():
    assert _TVWindow is TVWindow


def test_matches_ignores_case():
    assert matches("Find Results", "res") and not matches("Find", "x")


def test_the_framework_speaks_english_until_the_app_chooses(monkeypatch):
    import importlib

    monkeypatch.setenv("LANGUAGE", "es")
    fresh = importlib.reload(i18n)
    try:
        assert fresh.current == "en" and fresh._("type to filter") == "type to filter"
    finally:
        importlib.reload(i18n)


def test_the_framework_speaks_the_app_language():
    try:
        assert i18n.use("es") == "es"
        assert i18n._("type to filter") == "escribe para filtrar"
        assert "es" in i18n.available()
        assert i18n.use("xx") == "en"
        assert i18n._("type to filter") == "type to filter"
    finally:
        i18n.use("en")


def test_the_prompt_is_one_cell_wide_glyphs():
    from rich.cells import cell_len

    assert cell_len(PROMPT) == len(PROMPT)
    assert FilterLine
