# SPDX-License-Identifier: GPL-3.0-or-later
"""The desktop's windows (#13): a window list, Tile and Cascade beside a docked window, every window kept inside
a smaller terminal, and the layout kept between runs.

    python examples/workspace/workspace_desk.py [--fresh]     (or ... --web 127.0.0.1:9090)

What to try:

- Alt+0: the window list, the one on top first; type to filter, Enter brings one up.
- Window > Tile, Window > Cascade: the Index window, docked at the left, stays where it is.
- Make the terminal (or the browser) smaller: no window is left out of reach.
- Move, resize, zoom and stack the windows, then leave (Alt+X) and start it again: they come back as they
  were (``--fresh`` starts from the default layout; the layout is kept in the user's configuration folder).
"""

from __future__ import annotations

import argparse
import sys

from textual.widgets import Static, TextArea
from textual_vision.constants import Command, OptionFlag
from textual_vision.menus import Menu, Separator, SubMenu
from textual_vision.status_line import StatusDef

from turboframe import web
from turboframe.config import JsonStore
from turboframe.ui import layout
from turboframe.ui.app import DesktopApp
from turboframe.ui.commands import CommandDef
from turboframe.ui.windowlist import CM_WINDOW_LIST, choose_window
from turboframe.ui.windows import TVWindow

CM_TILE, CM_CASCADE, CM_NEXT, CM_ZOOM, CM_NEW = (Command.USER + n for n in range(1, 6))
INDEX_WIDTH = 24


class IndexWindow(TVWindow):
    """Docked at the left: not tileable, so Tile and Cascade arrange the others beside it."""

    def __init__(self) -> None:
        super().__init__("Index", number=1)
        self.tv_options &= ~OptionFlag.TILEABLE

    def compose_content(self):
        yield Static("Docked at the left.\n\nTile and Cascade\nleave it here.")


class NoteWindow(TVWindow):
    def __init__(self, number: int) -> None:
        super().__init__(f"Note {number}", number=number)

    def compose_content(self):
        yield TextArea(f"{self.title}: move me, resize me, zoom me.")


class WorkspaceDesk(DesktopApp):
    TITLE = "Workspace"
    store = JsonStore("turboframe-workspace", "layout.json")
    COMMAND_DEFS = [
        CommandDef(CM_NEW, "window.new", "~N~ew note", "ctrl+n", "Open another note"),
        CommandDef(CM_WINDOW_LIST, "window.list", "~L~ist...", "alt+0", "Every window, the one on top first"),
        CommandDef(CM_TILE, "window.tile", "~T~ile", "", "The windows side by side, beside the Index"),
        CommandDef(CM_CASCADE, "window.cascade", "C~a~scade", "", "The windows staggered, beside the Index"),
        CommandDef(CM_ZOOM, "window.zoom", "~Z~oom", "f5", "The window on top over the whole desktop, or back"),
        CommandDef(CM_NEXT, "window.next", "N~e~xt", "f6", "The next window"),
        CommandDef(Command.QUIT, "app.quit", "E~x~it", "alt+x", "Leave: the layout is kept"),
    ]

    def __init__(self, fresh: bool = False) -> None:
        super().__init__()
        self.fresh = fresh

    def init_menu_bar(self) -> Menu:
        item = self.menu_item
        return Menu([SubMenu("~F~ile", item(CM_NEW), Separator(), item(Command.QUIT)),
                     SubMenu("~W~indow", item(CM_WINDOW_LIST), Separator(), item(CM_TILE), item(CM_CASCADE),
                             item(CM_ZOOM), item(CM_NEXT))])

    def init_status_line(self) -> list[StatusDef]:
        return [StatusDef(0, 0xFFFF, [self.status_item(c) for c in (CM_WINDOW_LIST, CM_NEW, CM_NEXT,
                                                                       Command.QUIT)])]

    def on_mount(self) -> None:
        index = IndexWindow()
        index.styles.offset, index.styles.width, index.styles.height = (0, 0), INDEX_WIDTH, "100%"
        self.insert_window(index)
        for n in (2, 3, 4):
            self.insert_window(NoteWindow(n))
        self.call_after_refresh(self.start)

    def start(self) -> None:
        saved = None if self.fresh else self.store.load().get("layout")
        if not layout.restore(self, saved):
            self.call_after_refresh(self.desktop.tile)  # once the Index's place is laid out: Tile goes beside it
        self.hint("Alt+0 every window; the layout is kept when you leave")

    def save_layout(self) -> None:
        """While the windows are still there: Exit saves before textual-vision ends the application."""
        self.store.save({**self.store.load(), "layout": layout.capture(self)})

    def on_command_message(self, message) -> None:
        command = message.command
        window = self.active_window()
        if command == Command.QUIT:
            self.save_layout()
            return  # textual-vision's handler exits
        if command == CM_WINDOW_LIST:
            self.run_worker(choose_window(self), group="window-list", exclusive=True)
        elif command == CM_NEW:
            number = self.free_number()
            if number:
                self.insert_window(NoteWindow(number))
        elif command == CM_TILE:
            self.desktop.tile()
        elif command == CM_CASCADE:
            self.desktop.cascade()
        elif command == CM_ZOOM and window is not None:
            window.toggle_zoom()
        elif command == CM_NEXT:
            self.cycle_windows(forward=True)
        else:
            return
        message.prevent_default()


def main() -> None:
    parser = argparse.ArgumentParser(description="The desktop's windows")
    parser.add_argument("--fresh", action="store_true", help="start from the default layout")
    args, _ = parser.parse_known_args()
    if not web.launch(title="Workspace"):
        WorkspaceDesk(fresh=args.fresh).run()


if __name__ == "__main__":
    sys.exit(main())
