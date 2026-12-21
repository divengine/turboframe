# SPDX-License-Identifier: GPL-3.0-or-later
"""Commands defined once (turboframe.ui.commands): notes and a log, whose menus, keys, status line, hints, local
menu and command palette all come from COMMAND_DEFS.

    python examples/commands/commands_desk.py [--keys KEYS.json]     (or ... --web 127.0.0.1:9090)

What to try:

- F10, then View: Word wrap is checked as the note on top has it; Save is greyed until the note changes; the
  status line says what the item under the bar does.
- Ctrl+L empties a note, and clears the log when the log is on top: one key, two scopes.
- Alt+F10 (or Shift+F10) in a note: its local menu, of the same commands.
- Alt+P: every command that can run now, found by typing, those of no menu too (Hidden thing, F7).
- Alt+1, Alt+2, F6: each window gets the focus back where it had it.
- --keys KEYS.json, as {"notes.save": "ctrl+s"}: keys by name; what cannot be given is said in the log.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from textual import work
from textual.binding import Binding
from textual.widgets import TextArea
from textual_vision.constants import Command
from textual_vision.menus import Menu, Separator, SubMenu
from textual_vision.status_line import StatusDef

from turboframe import web
from turboframe.ui.app import DesktopApp
from turboframe.ui.commands import CommandDef
from turboframe.ui.localmenu import pop_local_menu
from turboframe.ui.palette import CM_COMMANDS, PaletteMixin
from turboframe.ui.windows import TVWindow

CM_NEW, CM_SAVE, CM_WRAP, CM_EMPTY, CM_CLEAR_LOG, CM_LOG, CM_NEXT, CM_LOCAL, CM_HIDDEN = (
    Command.USER + n for n in range(1, 10))


class NoteWindow(TVWindow):
    def __init__(self, number: int) -> None:
        super().__init__(f"Note {number}", number=number)
        self.saved = ""

    def compose_content(self):
        yield TextArea(soft_wrap=False)

    @property
    def text(self) -> TextArea:
        return self.query_one(TextArea)

    @property
    def modified(self) -> bool:
        return self.text.text != self.saved

    BINDINGS = [Binding("alt+f10,shift+f10", "app.command(%d)" % CM_LOCAL, show=False)]


class LogWindow(TVWindow):
    def compose_content(self):
        yield TextArea(read_only=True)

    def say(self, line: str) -> None:
        area = self.query_one(TextArea)
        area.insert(line + "\n", area.document.end)


class CommandsDesk(PaletteMixin, DesktopApp):
    TITLE = "Commands"
    COMMAND_DEFS = [
        CommandDef(CM_NEW, "notes.new", "~N~ew note", "ctrl+n", "Open a new, empty note"),
        CommandDef(CM_SAVE, "notes.save", "~S~ave", "f2", "Keep the note's text (once it changed)", scope=NoteWindow),
        CommandDef(CM_EMPTY, "notes.empty", "~E~mpty note", "ctrl+l", "Take all the text out", scope=NoteWindow),
        CommandDef(CM_WRAP, "view.wrap", "~W~ord wrap", "f8", "Wrap long lines in this note", scope=NoteWindow,
                   checkable=True),
        CommandDef(CM_CLEAR_LOG, "log.clear", "~C~lear log", "ctrl+l", "Take every line out", scope=LogWindow),
        CommandDef(CM_LOG, "window.log", "~L~og", "f4", "Bring up the log"),
        CommandDef(CM_NEXT, "window.next", "~N~ext", "f6", "The next window"),
        CommandDef(CM_COMMANDS, "commands", "~C~ommands...", "alt+p", "Every command, found by typing"),
        CommandDef(CM_LOCAL, "notes.local", "Local menu", "", "This note's commands", scope=NoteWindow),
        CommandDef(CM_HIDDEN, "hidden", "Hidden thing", "f7", "A command on no menu: the palette finds it"),
        CommandDef(Command.QUIT, "app.quit", "E~x~it", "alt+x", "Leave"),
    ]

    def __init__(self, keys: dict[str, str] | None = None) -> None:
        super().__init__()
        self.keys = keys or {}

    def init_menu_bar(self) -> Menu:
        item = self.menu_item
        return Menu([
            SubMenu("~F~ile", item(CM_NEW), item(CM_SAVE), Separator(), item(Command.QUIT)),
            SubMenu("~E~dit", item(CM_EMPTY), item(CM_CLEAR_LOG)),
            SubMenu("~V~iew", item(CM_WRAP)),
            SubMenu("~W~indow", item(CM_LOG), item(CM_NEXT), item(CM_COMMANDS)),
        ])

    def init_status_line(self) -> list[StatusDef]:
        return [StatusDef(0, 0xFFFF, [self.status_item(c) for c in (CM_SAVE, CM_NEW, CM_COMMANDS, Command.QUIT)])]

    def on_mount(self) -> None:
        self.log_window = LogWindow("Log", number=9)
        self.insert_window(self.log_window)
        self.insert_window(NoteWindow(1))
        self.call_after_refresh(self.start)

    def start(self) -> None:
        for problem in self.set_command_keys(self.keys) + self.command_problems():
            self.log_window.say(f"keys: {problem}")
        self.hint("F10 menu, Alt+P commands, Alt+F10 a note's local menu")

    # ------------------------------------------------------------- what can run, what is checked
    def note(self) -> NoteWindow | None:
        window = self.active_window()
        return window if isinstance(window, NoteWindow) else None

    def command_available(self, command: int) -> bool:
        if command == CM_SAVE:
            note = self.note()
            return note is not None and note.modified
        return True

    def command_checked(self, command: int) -> bool | None:
        if command == CM_WRAP:
            note = self.note()
            return note is not None and note.text.soft_wrap
        return None

    # ------------------------------------------------------------- the commands
    def on_command_message(self, message) -> None:
        if message.command in self.command_defs() and message.command != Command.QUIT:
            message.prevent_default()
            self.run_command(message.command)

    @work(group="command")
    async def run_command(self, command: int) -> None:
        note = self.note()
        if command == CM_NEW:
            self.insert_window(NoteWindow(self.free_number()))
        elif command == CM_SAVE and note is not None:
            note.saved = note.text.text
        elif command == CM_EMPTY and note is not None:
            note.text.clear()
        elif command == CM_WRAP and note is not None:
            note.text.soft_wrap = not note.text.soft_wrap
        elif command == CM_CLEAR_LOG:
            self.log_window.query_one(TextArea).clear()
            return
        elif command == CM_LOG:
            self.raise_window(self.log_window)
        elif command == CM_NEXT:
            self.cycle_windows(forward=True)
        elif command == CM_COMMANDS:
            await self.palette_command(command)
        elif command == CM_LOCAL and note is not None:
            region = note.text.content_region
            chosen = await pop_local_menu(self, self.command_menu(CM_SAVE, CM_EMPTY, Separator(), CM_WRAP),
                                          (region.x + 2, region.y + 1))
            if chosen is not None:
                self.run_command(chosen)
            return
        name = self.command_defs()[int(command)].name
        self.log_window.say(f"{name}" + (f" in {note.title}" if note is not None else ""))


def main() -> None:
    parser = argparse.ArgumentParser(description="Commands defined once")
    parser.add_argument("--keys", type=Path, help='a JSON file of keys by name, as {"notes.save": "ctrl+s"}')
    args, _ = parser.parse_known_args()
    keys = json.loads(args.keys.read_text(encoding="utf-8")) if args.keys else None
    if not web.launch(title="Commands"):
        CommandsDesk(keys).run()


if __name__ == "__main__":
    sys.exit(main())
