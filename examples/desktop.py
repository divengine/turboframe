# SPDX-License-Identifier: GPL-3.0-or-later
"""A minimal Turbo Vision desktop built with TurboFrame: themes with their $tf-* roles, drop shadows, F10 and
Alt+letter menus, a status line with a hint, a window with a filtered list of places, and a dialog with its
history (File > Go to line), a progress box over a job with file marks (File > Count lines), and
Options > Colors.

Run it from a checkout:  python examples/desktop.py [theme]   (Options > Theme switches it; Alt+X exits)
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

from textual import work
from textual_vision.app import Application
from textual_vision.constants import Command
from textual_vision.menus import Menu, MenuBar, MenuItem, Separator, SubMenu
from textual_vision.status_line import StatusDef, StatusItem, StatusLine

from turboframe.i18n import _
from turboframe.ui import icons, themes
from turboframe.ui.colors import ColorsMixin
from turboframe.ui.compat import fix_alt_keys
from turboframe.ui.desktop import FRAMEWORK_COMMANDS, DropMenuBar, HintStatusLine, check_commands
from turboframe.ui.dialogs import DialogScreen, GotoLineDialog
from turboframe.ui.history import MemoryStore
from turboframe.ui.progress import ProgressDialog, run_with_progress
from turboframe.ui.shadow import ShadowScreen
from turboframe.ui.windows import LocationsWindow, MessageItem

# An application numbers its own commands from Command.USER, below TurboFrame's range.
CM_PLACES = Command.USER + 1
CM_GOTO = Command.USER + 2
CM_COLORS = Command.USER + 3
CM_COUNT = Command.USER + 4
CM_THEME = Command.USER + 100  # + the index of the theme
THEME_NAMES = list(themes.THEMES)
check_commands([CM_PLACES, CM_GOTO, CM_COLORS, CM_COUNT, *(CM_THEME + n for n in range(len(THEME_NAMES)))])
assert CM_THEME + len(THEME_NAMES) < FRAMEWORK_COMMANDS.start


class Desktop(ColorsMixin, Application):
    TITLE = "TurboFrame desktop"
    ENABLE_COMMAND_PALETTE = False
    CSS = """
    MenuBar .menubar--item-active, MenuBox .menubox--item-active { color: $tf-menu-active; }
    MenuBar .menubar--hotkey, MenuBox .menubox--hotkey, Button .button--hotkey { text-style: $tf-hotkey-style; }
    Background { background: $tf-desktop; color: $tf-desktop-pattern; }
    """

    def __init__(self, palette: str = themes.DEFAULT) -> None:
        fix_alt_keys()
        super().__init__(theme=themes.DEFAULT)  # textual-vision knows only its own themes
        themes.set_ansi16(self.console.color_system in ("standard", "windows"))
        for p in themes.THEMES.values():
            self.register_theme(p.textual_theme())  # textual-vision's chrome, with the $tf-* roles
        self.theme = palette if palette in themes.THEMES else themes.DEFAULT  # (the watcher calls themes.use)
        self.went: list[tuple] = []
        self.counted: int | None = None
        self.colors_store = MemoryStore()  # a real application keeps "palette" and "colors" in its config

    def get_default_screen(self) -> ShadowScreen:
        return ShadowScreen(id="_default")

    def compose(self):
        for widget in super().compose():
            if isinstance(widget, MenuBar):
                widget = DropMenuBar(menu=widget.menu)
                self._menu_bar = widget
            elif isinstance(widget, StatusLine):
                widget = HintStatusLine(defs=self.init_status_line())
                self._status_line = widget
            yield widget

    def init_menu_bar(self) -> Menu:
        return Menu([
            SubMenu(_("~F~ile"), MenuItem(_("~P~laces"), CM_PLACES, "f3"),
                    MenuItem(_("~G~o to line"), CM_GOTO, "ctrl+g"), MenuItem(_("~C~ount lines"), CM_COUNT),
                    Separator(),
                    MenuItem(_("E~x~it"), Command.QUIT, "alt+x")),
            SubMenu(_("~O~ptions"), MenuItem(_("Color~s~..."), CM_COLORS), Separator(),
                    *(MenuItem(_(themes.get(n).label), CM_THEME + i) for i, n in enumerate(THEME_NAMES))),
        ])

    def init_status_line(self) -> list[StatusDef]:
        return [StatusDef(0, 0xFFFF, [StatusItem("~F3~ Places", "f3", CM_PLACES),
                                      StatusItem("~F10~ Menu", "f10", Command.MENU),
                                      StatusItem("~Alt+X~ Exit", "alt+x", Command.QUIT)])]

    def on_mount(self) -> None:
        self.show_places()

    def on_command_message(self, message) -> None:
        command = message.command
        if command == CM_PLACES:
            self.show_places()
        elif command == CM_GOTO:
            self.go_to_line()
        elif command == CM_COUNT:
            self.count_lines()
        elif command == CM_COLORS:
            self.run_worker(self.choose_colors())
        elif CM_THEME <= command < CM_THEME + len(THEME_NAMES):
            self.theme = THEME_NAMES[command - CM_THEME]
        else:
            super().on_command_message(message)

    def hint(self, text: str) -> None:
        status = getattr(self, "_status_line", None)  # textual-vision sets the theme before it makes the bars
        if isinstance(status, HintStatusLine):
            status.set_hint(text)

    def watch_theme(self, name: str) -> None:
        themes.use(name)  # what the code paints (shadows, lists) asks themes.current()
        self.hint(name)

    def show_places(self) -> None:
        window = LocationsWindow("Places", number=1)
        self.insert_window(window)
        here = Path(__file__)
        self.call_after_refresh(window.show, [
            MessageItem(f"{here.name}:{n} {line.strip()}", here, n, n)
            for n, line in enumerate(here.read_text(encoding="utf-8").splitlines(), 1) if line.startswith("class ")
            or line.startswith("    def ")
        ])

    @work
    async def go_to_line(self) -> None:
        dialog = GotoLineDialog(1)  # its line remembers the numbers given (turboframe.ui.history)
        if await self.push_screen_wait(DialogScreen(dialog)) == Command.OK:
            self.hint(f"line {dialog.line}")

    @work
    async def count_lines(self) -> None:
        """A job under the progress box: the lines of TurboFrame's sources, each file with its mark."""
        files = sorted((Path(__file__).resolve().parents[1] / "src").rglob("*.py"))
        dialog = ProgressDialog("Count lines", [("File", "")])

        async def job() -> int:
            total = 0
            for n, path in enumerate(files):
                dialog.set("File", f"{icons.mark_for(path)[0]} {path.name}")
                total += len(path.read_text(encoding="utf-8").splitlines())
                dialog.progress((n + 1) / len(files))
                await asyncio.sleep(0.02)  # Esc stops it meanwhile
            return total

        self.counted = await run_with_progress(self, dialog, job(),
                                               lambda total: ("Success", True, [("Lines", str(total))]))

    def goto_location(self, path, start, end) -> None:
        """LocationsWindow calls this on Enter: a real application opens its editor there."""
        self.went.append((path, start, end))
        self.hint(f"{path.name}:{start}")


if __name__ == "__main__":
    Desktop(sys.argv[1] if len(sys.argv) > 1 else themes.DEFAULT).run()
