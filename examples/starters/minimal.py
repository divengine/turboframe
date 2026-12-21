# SPDX-License-Identifier: GPL-3.0-or-later
"""Starter: the smallest useful desktop. A menu bar, a status line, one numbered window. Copy it and grow it.

    python examples/starters/minimal.py        (or ... --web 127.0.0.1:9090; Alt+X exits)
"""

from __future__ import annotations

from textual.widgets import Static
from textual_vision.constants import Command
from textual_vision.menus import Menu, MenuItem, SubMenu
from textual_vision.status_line import StatusDef, StatusItem

from turboframe import web
from turboframe.ui.app import DesktopApp
from turboframe.ui.windows import TVWindow


class MainWindow(TVWindow):
    def compose_content(self):
        yield Static("Your application starts here.")


class Minimal(DesktopApp):
    TITLE = "Minimal"

    def init_menu_bar(self) -> Menu:
        return Menu([SubMenu("~F~ile", MenuItem("E~x~it", Command.QUIT, "alt+x"))])

    def init_status_line(self) -> list[StatusDef]:
        return [StatusDef(0, 0xFFFF, [StatusItem("~Alt+X~ Exit", "alt+x", Command.QUIT),
                                      StatusItem("~F10~ Menu", "f10", Command.MENU)])]

    def on_mount(self) -> None:
        self.insert_window(MainWindow("Main", number=1))


if __name__ == "__main__":
    if not web.launch(title="Minimal"):
        Minimal().run()
