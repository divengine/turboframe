# SPDX-License-Identifier: GPL-3.0-or-later
"""The six window palettes side by side: blue, cyan, gray, red, magenta and green (TVWindow(palette=...)), each
window with the same text and list, in any theme.

- Options > a theme (or Options > Colors...) repaints every window in that theme's version of its palette.
- F6 (Window > Next) and Shift+F6 make another window the active one, a click too: the active window's frame
  is drawn in its palette's active colours, the others in their passive ones.
- Tab moves the focus into the active window's list; its current item is shown in the palette's selection,
  and in its "passive" selection when the focus is elsewhere.
- Window > Palette > a name gives the active window another palette; Window > Tile arranges them again.

Run it from a checkout:  python examples/palettes.py [theme]        (Alt+X exits)
In a browser:            python examples/palettes.py --web [--res 150x45]
"""

from __future__ import annotations

import sys

from textual.app import ComposeResult
from textual.widgets import Static
from textual_vision.constants import Command
from textual_vision.list_box import ListBox
from textual_vision.menus import Menu, MenuItem, Separator, SubMenu
from textual_vision.status_line import StatusDef, StatusItem

from turboframe import web
from turboframe.ui import themes
from turboframe.ui.app import DesktopApp
from turboframe.ui.desktop import FRAMEWORK_COMMANDS, check_commands
from turboframe.ui.history import MemoryStore
from turboframe.ui.windows import TVWindow

CM_COLORS = Command.USER + 1
CM_NEXT = Command.USER + 2
CM_PREVIOUS = Command.USER + 3
CM_TILE = Command.USER + 4
CM_THEME = Command.USER + 100  # + the index of the theme
CM_PALETTE = Command.USER + 200  # + the index of the palette
THEME_NAMES = list(themes.THEMES)
PALETTES = themes.WINDOW_PALETTES
check_commands([CM_COLORS, CM_NEXT, CM_PREVIOUS, CM_TILE, *(CM_THEME + n for n in range(len(THEME_NAMES))),
                *(CM_PALETTE + n for n in range(len(PALETTES)))])
assert CM_PALETTE + len(PALETTES) < FRAMEWORK_COMMANDS.start

TEXT = "The same text and list in every window: compare the frame, the title, the list and its selection."
ITEMS = ["readme.md", "notes/plan.md", "src/main.py", "src/util.py", "tests/test_main.py", "LICENSE"]


class PaletteWindow(TVWindow):
    """A window in one palette, with a line of text and a list."""

    DEFAULT_CSS = """
    PaletteWindow Static { height: auto; margin: 0 1; }
    PaletteWindow ListBox { height: 1fr; margin: 1 1 0 1; }
    """

    def compose_content(self) -> ComposeResult:
        yield Static(f"palette={self.palette!r}. {TEXT}")
        yield ListBox(list(ITEMS))


class Palettes(DesktopApp):
    TITLE = "TurboFrame window palettes"

    def __init__(self, palette: str | None = None) -> None:
        self.colors_store = MemoryStore()  # a real application keeps "palette" and "colors" in its config
        super().__init__(palette=palette)

    def init_menu_bar(self) -> Menu:
        return Menu([
            SubMenu("~F~ile", MenuItem("E~x~it", Command.QUIT, "alt+x")),
            SubMenu("~W~indow", MenuItem("~N~ext", CM_NEXT, "F6"), MenuItem("~P~revious", CM_PREVIOUS, "Shift+F6"),
                    MenuItem("~T~ile", CM_TILE), Separator(),
                    *(MenuItem(f"Palette: {name}", CM_PALETTE + i) for i, name in enumerate(PALETTES))),
            SubMenu("~O~ptions", MenuItem("Color~s~...", CM_COLORS), Separator(),
                    *(MenuItem(themes.get(n).label, CM_THEME + i) for i, n in enumerate(THEME_NAMES))),
        ])

    def init_status_line(self) -> list[StatusDef]:
        return [StatusDef(0, 0xFFFF, [StatusItem("~F6~ Next", "f6", CM_NEXT),
                                      StatusItem("~Shift+F6~ Previous", "shift+f6", CM_PREVIOUS),
                                      StatusItem("~F10~ Menu", "f10", Command.MENU),
                                      StatusItem("~Alt+X~ Exit", "alt+x", Command.QUIT)])]

    def on_mount(self) -> None:
        windows = [PaletteWindow(name.capitalize(), number=n, palette=name) for n, name in enumerate(PALETTES, 1)]
        for window in windows:
            self.insert_window(window)
        self.call_after_refresh(self.desktop.tile)
        # windows inserted before they are mounted all keep an active frame: make one the active window again
        self.call_after_refresh(self.raise_window, windows[0])
        self.call_after_refresh(self.hint, self.theme)

    def on_command_message(self, message) -> None:
        command = message.command
        if command == CM_COLORS:
            self.run_worker(self.choose_colors())
        elif command in (CM_NEXT, CM_PREVIOUS):
            self.cycle_windows(forward=command == CM_NEXT)
        elif command == CM_TILE:
            self.desktop.tile()
        elif CM_THEME <= command < CM_THEME + len(THEME_NAMES):
            self.theme = THEME_NAMES[command - CM_THEME]
        elif CM_PALETTE <= command < CM_PALETTE + len(PALETTES):
            window = self.active_window()
            if isinstance(window, TVWindow):
                window.palette = PALETTES[command - CM_PALETTE]
                self.hint(f"{window.title}: {window.palette}")
        else:
            super().on_command_message(message)

    def watch_theme(self, name: str) -> None:
        super().watch_theme(name)
        self.hint(name)


def main(argv: list[str] | None = None) -> None:
    args = sys.argv[1:] if argv is None else list(argv)
    if web.launch(["palettes", *args], title="Window palettes"):  # --web: the same desktop in a browser
        return
    Palettes(args[0] if args else themes.DEFAULT).run()


if __name__ == "__main__":
    main()
