# SPDX-License-Identifier: GPL-3.0-or-later
"""Clicks that come close together on the desktop and the menu bar (#73): the menu a click opens stays open."""

from __future__ import annotations

from textual import events
from textual_vision.constants import Command
from textual_vision.menus import Menu, MenuItem, SubMenu
from textual_vision.status_line import StatusDef, StatusItem

from turboframe.testing import wait_for
from turboframe.ui.app import DesktopApp


class Desk(DesktopApp):
    def init_menu_bar(self):
        return Menu([SubMenu("~F~ile", MenuItem("E~x~it", Command.QUIT, "Alt+X")),
                     SubMenu("~S~earch", MenuItem("~F~ind", Command.USER + 1))])

    def init_status_line(self):
        return [StatusDef(0, 0xFFFF, [StatusItem("~Alt+X~ Exit", "alt+x", Command.QUIT)])]


def press(x: int, y: int) -> events.MouseDown:
    return events.MouseDown(None, x=x, y=y, delta_x=0, delta_y=0, button=1, shift=False, meta=False, ctrl=False,
                            screen_x=x, screen_y=y)


async def test_a_click_on_the_desktop_just_before_does_not_close_the_menu_the_next_click_opens():
    """#73: the desktop's MouseDown bubbles back to the application a moment later, as a forwarded copy;
    textual-vision's application closed an open menu on any MouseDown outside it, that copy included, so a menu
    opened by a click that came right after a click on the desktop closed at once. Only the terminal's own event
    closes the menu now."""
    app = Desk()
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause()
        bar = app.menu_bar
        assert not bar.active
        app.post_message(press(40, 12))  # the desktop
        app.post_message(press(9, 0))  # "Search" in the menu bar, at once
        await wait_for(pilot, lambda: bar.active, what="the menu opened")
        for _ in range(5):
            await pilot.pause()  # the desktop's MouseDown has bubbled back to the application by now
        assert bar.active, "the menu the click opened was closed by the earlier click's bubbled copy"
        # a click outside the open menu, from the terminal, still closes it
        app.post_message(press(40, 12))
        await wait_for(pilot, lambda: not bar.active, what="the menu closed by a click outside")
