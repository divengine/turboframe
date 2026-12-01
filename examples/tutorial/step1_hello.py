# SPDX-License-Identifier: GPL-3.0-or-later
"""Step 1: the smallest TurboFrame application. A desktop, a menu bar, a status line, Alt+X to exit.

    python examples/tutorial/step1_hello.py
"""

from __future__ import annotations

from textual_vision.constants import Command
from textual_vision.menus import Menu, MenuItem, SubMenu
from textual_vision.status_line import StatusDef, StatusItem

from turboframe.ui.app import DesktopApp


class Hello(DesktopApp):
    TITLE = "Hello"

    def init_menu_bar(self) -> Menu:
        # ~X~ marks the hotkey: Alt+F opens File, then X runs Exit
        return Menu([SubMenu("~F~ile", MenuItem("E~x~it", Command.QUIT, "Alt+X"))])

    def init_status_line(self) -> list[StatusDef]:
        # the status line's items are keys too: a click or the key runs the command
        return [StatusDef(0, 0xFFFF, [StatusItem("~Alt+X~ Exit", "alt+x", Command.QUIT),
                                      StatusItem("~F10~ Menu", "f10", Command.MENU)])]

    # Textual calls on_mount and on_command_message of every class in the hierarchy, the subclass's first.
    # So the tutorial's later steps do not redefine them: they override start() and handle(), and call
    # super() when they want what the step before did.
    def on_mount(self) -> None:
        self.start()

    def on_command_message(self, message) -> None:
        if self.handle(message.command):
            message.prevent_default()  # handled: textual-vision's own handler (Exit, F10...) is not called

    def start(self) -> None:
        """What the application does once its screen is up."""
        self.hint("Welcome to TurboFrame")

    def handle(self, command: int) -> bool:
        """Run one of the application's own commands; False for the others (textual-vision's run them)."""
        return False


if __name__ == "__main__":
    Hello().run()
