# SPDX-License-Identifier: GPL-3.0-or-later
"""The desktop's windows (#13): docked windows, split panes, tabbed documents, a window list, Tile and Cascade
beside the docked windows, every window kept inside a smaller terminal, and the layout kept between runs.

    python examples/workspace/workspace_desk.py [--fresh]     (or ... --web 127.0.0.1:9090)

What to try:

- Alt+0: the window list, the one on top first; type to filter, Enter brings one up.
- Window > Tile, Window > Cascade: the Index (docked at the left) and the Messages (docked at the bottom) stay
  where they are. Window > Dock messages lets the Messages go, or docks them again.
- The Outline window is split: drag the line between its panes, or Alt+Right and Alt+Left.
- The Documents window has tabs: click one, or Ctrl+PgDn and Ctrl+PgUp; Ctrl+N adds one, Ctrl+F4 closes it.
- Make the terminal (or the browser) smaller: the docked windows stay at their sides, no window is left out of
  reach.
- Move, resize, zoom and stack the windows, then leave (Alt+X) and start it again: they come back as they
  were (``--fresh`` starts from the default layout; the layout is kept in the user's configuration folder).
"""

from __future__ import annotations

import argparse
import sys

from textual.widgets import Log, Static
from textual_vision.constants import Command
from textual_vision.menus import Menu, Separator, SubMenu
from textual_vision.status_line import StatusDef

from turboframe import web
from turboframe.config import JsonStore
from turboframe.ui import layout
from turboframe.ui.app import DesktopApp
from turboframe.ui.commands import CommandDef
from turboframe.ui.editor import CodeEditor
from turboframe.ui.panes import Split
from turboframe.ui.tabs import DocumentTabs, TabbedWindow
from turboframe.ui.windowlist import CM_WINDOW_LIST, choose_window
from turboframe.ui.windows import TVWindow

(CM_TILE, CM_CASCADE, CM_NEXT, CM_ZOOM, CM_NEW, CM_CLOSE_DOC, CM_WIDER, CM_NARROWER,
 CM_DOCK) = (Command.USER + n for n in range(1, 10))
INDEX_WIDTH = 24
MESSAGES_HEIGHT = 6
OUTLINE = """Chapter 1. Windows
Chapter 2. Docking
Chapter 3. Split panes
Chapter 4. Tabs"""


def editor(text: str, id: str | None = None) -> CodeEditor:
    """A text in the theme's editor colours, without line numbers."""
    view = CodeEditor(text, show_line_numbers=False)
    if id is not None:
        view.id = id
    return view


class IndexWindow(TVWindow):
    def __init__(self) -> None:
        super().__init__("Index", number=1)

    def compose_content(self):
        yield Static("Docked at the left.\n\nTile and Cascade\nleave it here.")


class MessagesWindow(TVWindow):
    def __init__(self) -> None:
        super().__init__("Messages", number=2)
        self.log_view = Log(id="messages")

    def compose_content(self):
        yield self.log_view


class OutlineWindow(TVWindow):
    """Split panes: the outline at the left, the text at the right."""

    def __init__(self) -> None:
        super().__init__("Outline", number=3)
        self.split = Split(editor(OUTLINE, "outline"), editor("Drag the line at the left.", "text"), size=22)

    def compose_content(self):
        yield self.split


class DocumentsWindow(TabbedWindow):
    def __init__(self) -> None:
        super().__init__("Documents", number=4)


class WorkspaceDesk(DesktopApp):
    TITLE = "Workspace"
    store = JsonStore("turboframe-workspace", "layout.json")
    COMMAND_DEFS = [
        CommandDef(CM_NEW, "document.new", "~N~ew document", "ctrl+n", "Another tab in the Documents window"),
        CommandDef(CM_CLOSE_DOC, "document.close", "~C~lose document", "ctrl+f4", "Close the tab shown",
                   scope=DocumentsWindow),
        CommandDef(CM_WINDOW_LIST, "window.list", "~L~ist...", "alt+0", "Every window, the one on top first"),
        CommandDef(CM_TILE, "window.tile", "~T~ile", "", "The windows side by side, beside the docked ones"),
        CommandDef(CM_CASCADE, "window.cascade", "C~a~scade", "", "The windows staggered, beside the docked ones"),
        CommandDef(CM_ZOOM, "window.zoom", "~Z~oom", "f5", "The window on top over the whole desktop, or back"),
        CommandDef(CM_NEXT, "window.next", "N~e~xt", "f6", "The next window"),
        CommandDef(CM_DOCK, "window.dock", "~D~ock messages", "", "Keep the Messages at the bottom, or let them go",
                   checkable=True),
        CommandDef(CM_WIDER, "split.wider", "Split ~w~ider", "alt+right", "The left pane wider",
                   scope=OutlineWindow),
        CommandDef(CM_NARROWER, "split.narrower", "Split na~r~rower", "alt+left", "The left pane narrower",
                   scope=OutlineWindow),
        CommandDef(Command.QUIT, "app.quit", "E~x~it", "alt+x", "Leave: the layout is kept"),
    ]

    def __init__(self, fresh: bool = False) -> None:
        super().__init__()
        self.fresh = fresh
        self.index = IndexWindow()
        self.messages = MessagesWindow()
        self.outline = OutlineWindow()
        self.documents = DocumentsWindow()
        self.serial = 0

    def init_menu_bar(self) -> Menu:
        item = self.menu_item
        return Menu([SubMenu("~F~ile", item(CM_NEW), item(CM_CLOSE_DOC), Separator(), item(Command.QUIT)),
                     SubMenu("~W~indow", item(CM_WINDOW_LIST), Separator(), item(CM_TILE), item(CM_CASCADE),
                             item(CM_ZOOM), item(CM_NEXT), Separator(), item(CM_DOCK), item(CM_WIDER),
                             item(CM_NARROWER))])

    def init_status_line(self) -> list[StatusDef]:
        return [StatusDef(0, 0xFFFF, [self.status_item(c) for c in (CM_WINDOW_LIST, CM_NEW, CM_NEXT,
                                                                       Command.QUIT)])]

    def on_mount(self) -> None:
        for window in (self.index, self.messages, self.outline, self.documents):
            self.insert_window(window)
        self.desktop.dock(self.index, "left", INDEX_WIDTH)
        self.desktop.dock(self.messages, "bottom", MESSAGES_HEIGHT)
        self.call_after_refresh(self.start)

    async def start(self) -> None:
        for name in ("readme.txt", "todo.txt"):
            await self.new_document(name)
        self.documents.tabs.activate("readme.txt")
        saved = None if self.fresh else self.store.load().get("layout")
        if not layout.restore(self, saved):
            self.call_after_refresh(self.desktop.tile)  # once the docked windows are laid out: Tile goes beside
        self.say("Alt+0 every window; the layout is kept when you leave")

    def say(self, text: str) -> None:
        self.messages.log_view.write_line(text)
        self.hint(text)

    async def new_document(self, name: str | None = None) -> None:
        if name is None:
            self.serial += 1
            name = f"untitled-{self.serial}.txt"
        await self.documents.tabs.add(editor(f"{name}: a document in a tab."), name)

    def save_layout(self) -> None:
        """While the windows are still there: Exit saves before textual-vision ends the application."""
        self.store.save({**self.store.load(), "layout": layout.capture(self)})

    def command_checked(self, command: int) -> bool | None:
        if command == CM_DOCK:
            return self.desktop.docked_side(self.messages) is not None
        return None

    def command_available(self, command: int) -> bool:
        if command == CM_CLOSE_DOC:
            return len(self.documents.tabs) > 0
        return True

    def on_document_tabs_activated(self, message: DocumentTabs.Activated) -> None:
        self.say(f"Document {message.key}")

    def on_split_moved(self, message: Split.Moved) -> None:
        self.say(f"The outline is {message.split.first_size} columns wide")

    def on_command_message(self, message) -> None:
        command = message.command
        window = self.active_window()
        if command == Command.QUIT:
            self.save_layout()
            return  # textual-vision's handler exits
        if command == CM_WINDOW_LIST:
            self.run_worker(choose_window(self), group="window-list", exclusive=True)
        elif command == CM_NEW:
            self.raise_window(self.documents)
            self.run_worker(self.new_document(), group="documents")
        elif command == CM_CLOSE_DOC and self.documents.tabs.active is not None:
            self.run_worker(self.documents.tabs.close(self.documents.tabs.active), group="documents")
        elif command == CM_TILE:
            self.desktop.tile()
        elif command == CM_CASCADE:
            self.desktop.cascade()
        elif command == CM_ZOOM and window is not None:
            window.toggle_zoom()
        elif command == CM_NEXT:
            self.cycle_windows(forward=True)
        elif command == CM_DOCK:
            if self.desktop.docked_side(self.messages):
                self.desktop.undock(self.messages)
                self.say("The Messages may go anywhere now")
            else:
                self.desktop.dock(self.messages, "bottom", MESSAGES_HEIGHT)
                self.say("The Messages are docked at the bottom")
        elif command in (CM_WIDER, CM_NARROWER):
            self.outline.split.move_divider(2 if command == CM_WIDER else -2)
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
