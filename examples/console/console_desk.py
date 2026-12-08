# SPDX-License-Identifier: GPL-3.0-or-later
"""Local consoles in a TurboFrame desktop: the user's shell, in windows, natively or in a web browser.

    pip install "turboframe[console] @ git+https://github.com/divengine/turboframe@v0.4.0"
    python examples/console/console_desk.py [FOLDER] [-- PROGRAM [ARGUMENTS...]]
    python examples/console/console_desk.py --web          # the same desktop in a browser (and the web extra)

A console opens at the start, running your shell (or PROGRAM, given after --) in FOLDER. File > New console
(Alt+N) opens another; Window > Tile puts them side by side. In a console every key goes to the program, Ctrl+C,
F10 and Tab included: Ctrl+] gives the keyboard back to the desktop (the menu bar, Alt+N, Alt+X) until you click a
console. Shift+PageUp and Shift+PageDown scroll back; Shift with the mouse selects, and the selection is copied.

The example offers consoles in web mode too (CONSOLE_IN_WEB): whoever opens the address it prints, with its token,
has a shell on this computer as you. TurboFrame's web mode serves only this computer (loopback), but read
docs/console.md, section 6.1, before you set CONSOLE_IN_WEB in an application.
"""

from __future__ import annotations

import sys
from pathlib import Path

from textual import work
from textual_vision.constants import Command
from textual_vision.events import CommandMessage
from textual_vision.menus import Menu, MenuItem, Separator, SubMenu
from textual_vision.status_line import StatusDef, StatusItem

from turboframe import web
from turboframe.ui.app import DesktopApp
from turboframe.ui.console import CM_NEW_CONSOLE, ConsoleMixin, ConsoleWindow
from turboframe.ui.desktop import DeskTop

CM_TILE = Command.USER + 1


class ConsoleDeskTop(DeskTop):
    def on_resize(self) -> None:
        self.app.call_after_refresh(self.app.arrange)  # the consoles follow the terminal's (or the browser's) size


class ConsoleDesk(ConsoleMixin, DesktopApp):
    TITLE = "Consoles"
    CONSOLE_IN_WEB = True  # this example is about consoles, in a browser too: see the docstring

    def __init__(self, folder: Path, program: list[str] | None = None) -> None:
        super().__init__()
        self.folder = folder
        self.program = program or None

    def console_argv(self) -> list[str] | None:
        return self.program

    def init_menu_bar(self) -> Menu:
        return Menu([
            SubMenu("~F~ile", *[MenuItem(i.name, i.command, "Alt+N") for i in self.console_menu_items()],
                    Separator(), MenuItem("E~x~it", Command.QUIT, "Alt+X")),
            SubMenu("~W~indow", MenuItem("~T~ile", CM_TILE), MenuItem("~C~lose", Command.CLOSE, "Alt+F3")),
        ])

    def init_status_line(self) -> list[StatusDef]:
        return [StatusDef(0, 0xFFFF, [
            StatusItem("~Ctrl+]~ Desktop", "", Command.VALID), StatusItem("~Alt+N~ New console", "alt+n", CM_NEW_CONSOLE),
            StatusItem("~F10~ Menu", "f10", Command.MENU), StatusItem("~Alt+X~ Exit", "alt+x", Command.QUIT)])]

    def on_mount(self) -> None:
        self.post_message(CommandMessage(CM_NEW_CONSOLE))

    def on_command_message(self, message: CommandMessage) -> None:
        if message.command in (CM_NEW_CONSOLE, CM_TILE, Command.QUIT):
            message.stop()
            message.prevent_default()
            self.run_command(message.command)

    @work(group="command")
    async def run_command(self, command: int) -> None:
        if command == Command.QUIT:
            self.exit()
        elif command == CM_TILE:
            self.desktop.tile()
        elif await self.console_command(command):
            self.call_after_refresh(self.arrange)

    def init_desktop(self) -> DeskTop:
        return ConsoleDeskTop()

    def place_console(self, window: ConsoleWindow) -> None:
        """The first console takes the whole desktop from the start, so its program starts with that size."""
        if not any(isinstance(w, ConsoleWindow) for w in self.windows()):
            window.styles.offset = (0, 0)
            window.styles.width, window.styles.height = self.desktop.size.width, self.desktop.size.height
        super().place_console(window)

    def arrange(self) -> None:
        consoles = [w for w in self.windows() if isinstance(w, ConsoleWindow)]
        if len(consoles) == 1:  # the first one takes the desktop
            consoles[0].styles.offset = (0, 0)
            consoles[0].styles.width, consoles[0].styles.height = self.desktop.size.width, self.desktop.size.height
        elif consoles:
            self.desktop.tile()


def main(argv: list[str] | None = None) -> None:
    args = sys.argv[1:] if argv is None else list(argv)
    if web.launch(["console_desk", *args], title="Consoles"):  # --web [HOST:PORT]: the same desktop in a browser
        return
    program = args[args.index("--") + 1:] if "--" in args else []
    rest = args[:args.index("--")] if "--" in args else args
    folder = Path(rest[0]).resolve() if rest else Path.cwd()
    try:
        import turboframe.console.avt  # noqa: F401  (the emulator: pyavt)
    except ImportError:
        raise SystemExit('This example needs the console extra: pip install "turboframe[console] @ git+..."') from None
    ConsoleDesk(folder, program).run()


if __name__ == "__main__":
    main()
