# SPDX-License-Identifier: GPL-3.0-or-later
"""A DesktopApp that starts a child process (a sleep of a minute) and shows its pid: Alt+X must end both.

Run by acceptance/terminal/test_rt_desktop.py in a real terminal."""

from __future__ import annotations

import sys

from textual_vision.constants import Command
from textual_vision.menus import Menu, MenuItem, SubMenu
from textual_vision.status_line import StatusDef, StatusItem

from turboframe import process
from turboframe.ui.app import DesktopApp


class Children(DesktopApp):
    TITLE = "children"

    def init_menu_bar(self) -> Menu:
        return Menu([SubMenu("~F~ile", MenuItem("E~x~it", Command.QUIT, "alt+x"))])

    def init_status_line(self) -> list[StatusDef]:
        return [StatusDef(0, 0xFFFF, [StatusItem("~Alt+X~ Exit", "alt+x", Command.QUIT)])]

    def on_mount(self) -> None:
        self.run_worker(self.spawn())

    async def spawn(self) -> None:
        child = await process.start(sys.executable, "-c", "import time; time.sleep(60)")
        self.hint(f"child {child.pid} running")


if __name__ == "__main__":
    Children().run()
