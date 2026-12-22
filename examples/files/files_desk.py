# SPDX-License-Identifier: GPL-3.0-or-later
"""File dialogs (#15): open one file or several, save with a question before replacing a file, choose a folder;
file types, sorting, hidden files, the folder as breadcrumbs, and folders that cannot be read.

    python examples/files/files_desk.py [FOLDER]      (--demo: a folder made for it; or ... --web 127.0.0.1:9090)

What to try (with --demo, the folder has Python and text files, a hidden file, a link to a folder, a broken link
and, on Linux and macOS, a folder that cannot be read):

- F3 (File > Open): Ins marks several files; File type chooses Python or text files (Up and Down, or Ctrl+Down
  for the list); typing in the list filters it; Backspace goes up a folder; a click on a part of the folder at
  the bottom goes there; Alt+F10 (or a right click on the files) sorts them by name, extension, size or date,
  and shows the hidden files (Ctrl+H too).
- F2 (File > Save as): a name Windows refuses is refused (on Windows); an existing file is replaced only after a
  question.
- File > Choose folder: OK on "." chooses the folder shown.
- Enter the folder that cannot be read: the dialog says why and stays where it was.
"""

from __future__ import annotations

import argparse
import os
import sys
import tempfile
from pathlib import Path

from textual import work
from textual.widgets import Log
from textual_vision.constants import Command
from textual_vision.menus import Menu, Separator, SubMenu
from textual_vision.status_line import StatusDef

from turboframe import web
from turboframe.ui.app import DesktopApp
from turboframe.ui.commands import CommandDef
from turboframe.ui.dialogs import choose_folder, open_files, save_file
from turboframe.ui.windows import TVWindow

CM_OPEN, CM_SAVE_AS, CM_FOLDER = (Command.USER + n for n in range(1, 4))
FILTERS = [("Python files", "*.py;*.pyi"), ("Text files", "*.txt;*.md"), ("All files", "*")]


def demo_folder(root: Path | None = None) -> Path:
    """A folder with something of each kind to try (in a new temporary folder unless ``root`` is given)."""
    root = root or Path(tempfile.mkdtemp(prefix="turboframe-files-"))
    (root / "src").mkdir(parents=True)
    (root / "src" / "app.py").write_text("print('hello')\n")
    (root / "src" / "types.pyi").write_text("def f() -> int: ...\n")
    (root / "notes.md").write_text("# Notes\n")
    (root / "readme.txt").write_text("Try the dialogs on these files.\n" * 40)
    (root / "setup.py").write_text("")
    (root / ".settings.py").write_text("HIDDEN = True\n")
    try:
        (root / "link-to-src").symlink_to(root / "src", target_is_directory=True)
        (root / "broken-link.txt").symlink_to(root / "gone.txt")
    except (OSError, NotImplementedError):
        pass  # Windows without the privilege for links
    if os.name != "nt":
        (root / "locked").mkdir()
        (root / "locked").chmod(0)
    return root


class LogWindow(TVWindow):
    def __init__(self) -> None:
        super().__init__("Chosen", number=1)
        self.log_view = Log()

    def compose_content(self):
        yield self.log_view


class FilesDesk(DesktopApp):
    TITLE = "Files"
    COMMAND_DEFS = [
        CommandDef(CM_OPEN, "file.open", "~O~pen...", "f3", "Open one file or several (Ins marks them)"),
        CommandDef(CM_SAVE_AS, "file.save_as", "Save ~a~s...", "f2", "Choose where to save, a file replaced only "
                   "after a question"),
        CommandDef(CM_FOLDER, "file.folder", "Choose ~f~older...", "", "Choose a folder"),
        CommandDef(Command.QUIT, "app.quit", "E~x~it", "alt+x", "Leave"),
    ]

    def __init__(self, folder: Path) -> None:
        super().__init__()
        self.folder = folder
        self.log_window = LogWindow()
        self.chosen: list = []  # what each dialog gave, for the tests

    def init_menu_bar(self) -> Menu:
        item = self.menu_item
        return Menu([SubMenu("~F~ile", item(CM_OPEN), item(CM_SAVE_AS), item(CM_FOLDER), Separator(),
                             item(Command.QUIT))])

    def init_status_line(self) -> list[StatusDef]:
        return [StatusDef(0, 0xFFFF, [self.status_item(c) for c in (CM_OPEN, CM_SAVE_AS, Command.QUIT)])]

    def on_mount(self) -> None:
        self.insert_window(self.log_window)
        self.call_after_refresh(self.start)

    def start(self) -> None:
        self.desktop.tile()
        self.say(f"Folder: {self.folder}. F3 opens, F2 saves as")

    def say(self, text: str) -> None:
        self.log_window.log_view.write_line(text)
        self.hint(text)

    def on_command_message(self, message) -> None:
        if message.command == CM_OPEN:
            self.open()
        elif message.command == CM_SAVE_AS:
            self.save_as()
        elif message.command == CM_FOLDER:
            self.folder_dialog()
        else:
            return
        message.prevent_default()

    def tell(self, what: str, result) -> None:
        self.chosen.append(result)
        if result is None:
            self.say(f"{what}: cancelled")
        elif isinstance(result, list):
            self.say(f"{what}: {', '.join(p.name for p in result)}")
        else:
            self.say(f"{what}: {result}")

    @work(group="files", exclusive=True)
    async def open(self) -> None:
        self.tell("Open", await open_files(self, "Open", self.folder, filters=FILTERS))

    @work(group="files", exclusive=True)
    async def save_as(self) -> None:
        self.tell("Save as", await save_file(self, "Save as", self.folder, "readme.txt", filters=FILTERS))

    @work(group="files", exclusive=True)
    async def folder_dialog(self) -> None:
        self.tell("Folder", await choose_folder(self, "Choose a folder", self.folder))


def main() -> None:
    parser = argparse.ArgumentParser(description="File dialogs")
    parser.add_argument("folder", nargs="?", type=Path, default=None)
    parser.add_argument("--demo", action="store_true", help="a folder made for the example")
    args, _ = parser.parse_known_args()
    folder = demo_folder() if args.demo or args.folder is None else args.folder
    if not web.launch(title="Files"):
        FilesDesk(folder).run()


if __name__ == "__main__":
    sys.exit(main())
