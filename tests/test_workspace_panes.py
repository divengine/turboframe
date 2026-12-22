# SPDX-License-Identifier: GPL-3.0-or-later
"""The desktop's windows, part two (#13): docking, split panes and tabbed documents."""

from __future__ import annotations

import pytest
from textual.widgets import Static, TextArea

from turboframe.testing import wait_for
from turboframe.ui import layout
from turboframe.ui.app import DesktopApp
from turboframe.ui.desktop import focus_target
from turboframe.ui.panes import Split
from turboframe.ui.tabs import DocumentTabs, TabbedWindow
from turboframe.ui.windows import TVWindow


class W(TVWindow):
    def compose_content(self):
        yield Static(self.title)


class Desk(DesktopApp):
    def __init__(self, titles=("left", "bottom", "one", "two")) -> None:
        super().__init__()
        self.titles = titles

    def on_mount(self) -> None:
        for n, title in enumerate(self.titles, 1):
            self.insert_window(W(title, number=n))


def place(app, window) -> tuple[int, int, int, int]:
    d = app.desktop.region
    return window.region.x - d.x, window.region.y - d.y, window.outer_size.width, window.outer_size.height


def by_title(app, title):
    return next(w for w in app.windows() if w.title == title)


async def ready(pilot, app) -> None:
    await wait_for(pilot, lambda: len(app.windows()) == len(app.titles), what="windows")
    await pilot.pause()


async def test_docked_windows_stay_at_their_sides_and_tile_goes_beside_them():
    app = Desk()
    async with app.run_test(size=(120, 40)) as pilot:
        await ready(pilot, app)
        desktop = app.desktop
        left, bottom = by_title(app, "left"), by_title(app, "bottom")
        desktop.dock(bottom, "bottom", 8)
        desktop.dock(left, "left", 24)
        height = desktop.size.height
        await wait_for(pilot, lambda: place(app, left) == (0, 0, 24, height - 8)
                       and place(app, bottom) == (0, height - 8, 120, 8), what="docked")
        assert desktop.docked_side(left) == "left" and desktop.tile_region() == (24, 0, 96, height - 8)
        desktop.tile()
        await pilot.pause()
        one, two = by_title(app, "one"), by_title(app, "two")
        await wait_for(pilot, lambda: all(place(app, w)[0] >= 24 and place(app, w)[1] + place(app, w)[3] <= height - 8
                                          for w in (one, two)), what="tiled in the room left")

        await pilot.resize_terminal(80, 30)  # a smaller terminal: still at their sides
        await wait_for(pilot, lambda: desktop.size.width == 80, what="smaller")
        height = desktop.size.height
        await wait_for(pilot, lambda: place(app, left) == (0, 0, 24, height - 8)
                       and place(app, bottom) == (0, height - 8, 80, 8), what="docked again")

        left.styles.width = 30  # the user made it wider: kept
        desktop.arrange_docked()
        await pilot.resize_terminal(100, 30)
        await wait_for(pilot, lambda: place(app, left)[2] == 30 and place(app, bottom)[2] == 100, what="kept")

        desktop.undock(left)
        assert desktop.docked_side(left) is None and desktop.tile_region().x == 0
        left.close()
        bottom.close()
        await wait_for(pilot, lambda: len(app.windows()) == 2, what="closed")
        assert desktop.tile_region() == (0, 0, *desktop.size)
        with pytest.raises(ValueError):
            desktop.dock(one, "top")


async def test_a_docked_window_comes_back_docked_with_its_restored_size():
    app = Desk(("left", "one"))
    async with app.run_test(size=(100, 30)) as pilot:
        await ready(pilot, app)
        left = by_title(app, "left")
        app.desktop.dock(left, "left", 20)
        await pilot.pause()
        saved = layout.capture(app)
        saved["windows"][0].update(x=40, y=5, width=33)  # moved and resized before it was saved
        layout.restore(app, saved)
        await wait_for(pilot, lambda: place(app, left) == (0, 0, 33, app.desktop.size.height), what="docked, 33 wide")


class SplitWindow(TVWindow):
    def compose_content(self):
        yield Split(TextArea("left", id="a"), Split(TextArea("top", id="b"), TextArea("bottom", id="c"),
                                                     vertical=True, ratio=0.25, id="inner"), size=20, id="outer")


class SplitDesk(DesktopApp):
    moved: list = []

    def on_split_moved(self, message: Split.Moved) -> None:
        self.moved.append(message.split)

    def on_mount(self) -> None:
        self.moved = []
        window = SplitWindow("Split")
        window.styles.width, window.styles.height = 82, 22
        self.insert_window(window)


async def test_split_panes_share_the_window_and_the_divider_moves():
    app = SplitDesk()
    async with app.run_test(size=(100, 30)) as pilot:
        await wait_for(pilot, lambda: app.query("#c"), what="the panes")
        await pilot.pause()
        outer, inner = app.query_one("#outer", Split), app.query_one("#inner", Split)
        # The first pane takes its size on the split's first Resize, a layout later (CI saw 39, half, before it).
        await wait_for(pilot, lambda: outer.first_size == 20, what="the first pane 20 wide")
        room = outer.room
        assert app.query_one("#a").outer_size.width == 20
        assert outer.second.outer_size.width == room - 20
        assert inner.first_size == round(inner.room * 0.25)
        outer.move_divider(5)
        await pilot.pause()
        assert outer.first_size == 25 and app.moved and app.moved[-1] is outer
        outer.set_size(1)  # never under the minimum (what the split gives: a TextArea's border takes 4 anyway)
        await pilot.pause()
        assert outer.first.styles.width.value == 3
        outer.set_size(10_000)
        await pilot.pause()
        assert outer.first.styles.width.value == outer.room - 3
        outer.set_size(40)
        await pilot.pause()

        divider = outer.divider.region  # dragged with the mouse, ten columns left
        await pilot.mouse_down(outer.divider)
        await pilot.hover(outer.divider, offset=(-10, 0))
        await pilot.mouse_up(outer.divider)  # where it is now (offsets count from the divider's place)
        await wait_for(pilot, lambda: outer.first_size == 30, what="dragged")
        assert divider.x - outer.divider.region.x == 10

        window = app.windows()[0]  # a larger window keeps the share
        window.styles.width = 162
        # The first pane is sized on the split's Resize, after the layout that made it wider (on Windows, CI saw
        # the room grown and the first pane not yet): wait for both.
        await wait_for(pilot, lambda: outer.room > room and abs(outer.first_size / outer.room - 30 / room) < 0.02,
                       what="wider, the share kept")
        with pytest.raises(ValueError):
            Split(Static(), Static(), ratio=1.0)


class TabsDesk(DesktopApp):
    def on_document_tabs_activated(self, message: DocumentTabs.Activated) -> None:
        self.seen.append(("Activated", message.key))

    def on_document_tabs_closed(self, message: DocumentTabs.Closed) -> None:
        self.seen.append(("Closed", message.key))

    def on_mount(self) -> None:
        self.seen = []
        self.window = TabbedWindow("Documents")
        self.window.styles.width, self.window.styles.height = 40, 12
        self.insert_window(self.window)


async def test_tabbed_documents_add_switch_and_close():
    app = TabsDesk()
    async with app.run_test(size=(80, 24)) as pilot:
        await wait_for(pilot, lambda: app.window.tabs.is_mounted, what="the window")
        tabs: DocumentTabs = app.window.tabs
        for name in ("one.txt", "two.txt", "three.txt"):
            await tabs.add(TextArea(name, id=name.split(".")[0]), name, activate=False)
        assert tabs.keys() == ["one.txt", "two.txt", "three.txt"] and tabs.active == "one.txt"
        await wait_for(pilot, lambda: getattr(app.focused, "id", None) == "one", what="the first in focus")
        await wait_for(pilot, lambda: tabs.strip.render_line(0).text.startswith(" one.txt │ two.txt │ three.txt │"),
                       what="the tabs drawn")

        await pilot.press("ctrl+pagedown")
        await wait_for(pilot, lambda: tabs.active == "two.txt" and getattr(app.focused, "id", None) == "two",
                       what="the next")
        assert not app.query_one("#one").display or not app.query_one("#one").region
        await pilot.press("ctrl+pageup", "ctrl+pageup")
        await wait_for(pilot, lambda: tabs.active == "three.txt", what="round to the last")

        await pilot.click(tabs.strip, offset=(12, 0))  # on "two.txt"
        await wait_for(pilot, lambda: tabs.active == "two.txt", what="clicked")

        tabs.set_title("two.txt", "two.txt*")
        assert "two.txt*" in tabs.strip.render_line(0).text and tabs.title("two.txt") == "two.txt*"
        await tabs.close("two.txt")
        await wait_for(pilot, lambda: tabs.active == "three.txt" and not app.query("#two"), what="closed")
        await wait_for(pilot, lambda: app.seen[-2:] == [("Activated", "three.txt"), ("Closed", "two.txt")],
                       what="told")
        with pytest.raises(ValueError):
            await tabs.add(Static(), "one.txt")
        await tabs.close("three.txt")
        await tabs.close("one.txt")
        assert tabs.active is None and len(tabs) == 0


async def test_a_window_brought_up_never_gives_the_focus_to_a_hidden_document():
    """The window remembers the widget that had the focus in it; when that is a document whose tab is no longer
    shown, the focus goes to the one shown (CI saw it stay on the hidden one: examples/workspace)."""
    app = TabsDesk()
    async with app.run_test(size=(80, 24)) as pilot:
        await wait_for(pilot, lambda: app.window.tabs.is_mounted, what="the window")
        tabs = app.window.tabs
        await tabs.add(TextArea("one", id="one"), "one.txt")
        await tabs.add(TextArea("two", id="two"), "two.txt")
        await wait_for(pilot, lambda: getattr(app.focused, "id", None) == "two", what="the second in focus")
        app.window._tf_focus = app.query_one("#one")  # remembered, then hidden: as when a tab switches first
        assert not app.query_one("#one").display
        assert focus_target(app.window) is app.query_one("#two")


async def test_the_tab_strip_keeps_the_active_tab_in_sight():
    app = TabsDesk()
    async with app.run_test(size=(80, 24)) as pilot:
        await wait_for(pilot, lambda: app.window.tabs.is_mounted, what="the window")
        tabs = app.window.tabs
        for n in range(8):
            await tabs.add(Static(f"{n}"), f"document-{n}.txt")
        await wait_for(pilot, lambda: "document-7.txt" in tabs.strip.render_line(0).text, what="the last in sight")
        line = tabs.strip.render_line(0).text
        assert "document-7.txt" in line and "document-0.txt" not in line and len(line) == tabs.strip.size.width
