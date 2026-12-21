# SPDX-License-Identifier: GPL-3.0-or-later
"""The desktop's windows (#13): kept inside a smaller terminal, Cascade beside the docked ones in their order,
the window list (Alt+0), the layout captured and restored, and a dialog over overlapping windows."""

from __future__ import annotations

import json

from textual.widgets import Input
from textual_vision.constants import OptionFlag

from turboframe.testing import dialog_ready, wait_for
from turboframe.ui import layout
from turboframe.ui.app import DesktopApp
from turboframe.ui.commands import CommandDef
from turboframe.ui.dialogs import information
from turboframe.ui.windowlist import CM_WINDOW_LIST, WindowListDialog, choose_window
from turboframe.ui.windows import TVWindow


class W(TVWindow):
    def compose_content(self):
        yield Input(id=f"in-{self.number}")


class Desk(DesktopApp):
    COMMAND_DEFS = [CommandDef(CM_WINDOW_LIST, "window.list", "~L~ist...", "alt+0", "Every window")]

    def __init__(self, titles=("one", "two", "three")) -> None:
        super().__init__()
        self.titles = titles

    def on_mount(self) -> None:
        for n, title in enumerate(self.titles, 1):
            self.insert_window(W(title, number=n))

    def on_command_message(self, message) -> None:
        if message.command == CM_WINDOW_LIST:
            message.prevent_default()
            self.run_worker(choose_window(self))


def place(app, window) -> tuple[int, int, int, int]:
    d = app.desktop.region
    return window.region.x - d.x, window.region.y - d.y, window.outer_size.width, window.outer_size.height


async def ready(pilot, app) -> None:
    await wait_for(pilot, lambda: len(app.windows()) == len(app.titles) and app.focused is not None, what="windows")


def by_title(app, title):
    return next(w for w in app.windows() if w.title == title)


async def test_a_smaller_terminal_keeps_every_window_inside():
    app = Desk()
    async with app.run_test(size=(120, 40)) as pilot:
        await ready(pilot, app)
        one, two = by_title(app, "one"), by_title(app, "two")
        one.styles.offset, one.styles.width, one.styles.height = (80, 25), 30, 10
        two.styles.offset, two.styles.width, two.styles.height = (5, 3), 100, 30
        await pilot.pause()
        await pilot.resize_terminal(40, 12)
        await wait_for(pilot, lambda: app.desktop.size == (40, 12), what="the smaller desktop")
        await wait_for(pilot, lambda: all(place(app, w)[0] + place(app, w)[2] <= app.desktop.size.width
                                          and place(app, w)[1] + place(app, w)[3] <= app.desktop.size.height
                                          for w in app.windows()), what="every window inside")
        assert place(app, two)[2] == app.desktop.size.width  # wider than the desktop: as wide as it


async def test_cascade_leaves_the_docked_window_and_keeps_the_order():
    app = Desk()
    async with app.run_test(size=(120, 40)) as pilot:
        await ready(pilot, app)
        dock = by_title(app, "one")
        dock.tv_options &= ~OptionFlag.TILEABLE  # docked at the left, as the explorer
        dock.styles.offset, dock.styles.width, dock.styles.height = (0, 0), 30, app.desktop.size.height
        await pilot.pause()
        top_before = app.windows()[-1]
        app.desktop.cascade()
        await pilot.pause()
        assert place(app, dock)[:3] == (0, 0, 30)
        two, three = by_title(app, "two"), by_title(app, "three")
        assert place(app, two)[0] >= 30 and place(app, three)[0] == place(app, two)[0] + 1  # staggered, in order
        assert app.windows()[-1] is top_before


async def test_the_window_list_brings_up_the_one_chosen():
    app = Desk()
    async with app.run_test(size=(100, 30)) as pilot:
        await ready(pilot, app)
        await pilot.press("alt+0")
        await wait_for(pilot, lambda: dialog_ready(app), what="the list")
        dialog = app.screen.query_one(WindowListDialog)
        assert dialog.list.all_items == ["3  three", "2  two", "1  one"]  # the one on top first
        await pilot.press(*"one")
        await wait_for(pilot, lambda: dialog.list.filter_counts() == (1, 3), what="the filter")
        await pilot.press("enter")
        await wait_for(pilot, lambda: app.active_window() is by_title(app, "one"), what="one on top")
        await wait_for(pilot, lambda: getattr(app.focused, "id", None) == "in-1", what="its focus")
        await pilot.press("alt+0")
        await wait_for(pilot, lambda: dialog_ready(app), what="the list again")
        await pilot.press("escape")
        await wait_for(pilot, lambda: not app.screen.query(WindowListDialog), what="closed")
        assert app.active_window() is by_title(app, "one")


async def test_the_layout_comes_back_in_a_new_run():
    first = Desk()
    async with first.run_test(size=(120, 40)) as pilot:
        await ready(pilot, first)
        one, two = by_title(first, "one"), by_title(first, "two")
        one.styles.offset, one.styles.width, one.styles.height = (50, 10), 40, 12
        two.styles.offset, two.styles.width, two.styles.height = (2, 1), 30, 8
        by_title(first, "three").zoom()
        first.raise_window(one)
        await wait_for(pilot, lambda: place(first, one) == (50, 10, 40, 12) and place(first, two) == (2, 1, 30, 8)
                       and first.windows()[-1] is one, what="laid out")  # capture() reads what is drawn
        saved = json.loads(json.dumps(layout.capture(first)))  # through JSON, as a store keeps it
    assert [w["key"] for w in saved["windows"]] == ["two", "three", "one"]

    second = Desk()
    async with second.run_test(size=(120, 40)) as pilot:
        await ready(pilot, second)
        placed = layout.restore(second, saved)
        await pilot.pause()
        assert [w.title for w in placed] == ["two", "three", "one"]
        assert [w.title for w in second.windows()] == ["two", "three", "one"]
        assert place(second, by_title(second, "one")) == (50, 10, 40, 12)
        assert place(second, by_title(second, "two")) == (2, 1, 30, 8)
        assert by_title(second, "three").zoomed
        assert layout.restore(second, {"version": 99}) == []
        assert layout.restore(second, {"version": 1, "windows": [{"key": "one", "x": "a"}, "junk"]}) == []


async def test_a_layout_from_a_larger_terminal_is_fitted():
    app = Desk(("one",))
    async with app.run_test(size=(50, 16)) as pilot:
        await ready(pilot, app)
        layout.restore(app, {"version": 1, "windows": [{"key": "one", "x": 70, "y": 30, "width": 90,
                                                         "height": 40, "zoomed": False}]})
        one = by_title(app, "one")
        await wait_for(pilot, lambda: place(app, one) == (0, 0, *app.desktop.size), what="fitted")


async def test_a_dialog_over_overlapping_windows_keeps_their_keys_and_gives_the_focus_back():
    app = Desk()
    async with app.run_test(size=(100, 30)) as pilot:
        await ready(pilot, app)
        for w in app.windows():  # all over each other
            w.styles.offset, w.styles.width, w.styles.height = (5, 2), 40, 12
        await pilot.pause()
        app.run_worker(app.run_dialog(information("Note", "Over the windows")))
        await wait_for(pilot, lambda: dialog_ready(app), what="the dialog")
        await pilot.press("alt+1", "alt+0", "x")
        await pilot.pause()
        assert app.active_window() is by_title(app, "three") and not app.screen.query(WindowListDialog)
        assert app.query_one("#in-3", Input).value == ""
        await pilot.press("escape")
        await wait_for(pilot, lambda: getattr(app.focused, "id", None) == "in-3", what="the focus back")
