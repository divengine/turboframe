# SPDX-License-Identifier: GPL-3.0-or-later
"""Folders watched for changes made outside the application, through the system's own notifications.

    pip install "turboframe[watch] @ git+https://github.com/divengine/turboframe@v0.2.1"
    python examples/watch/watch_folder.py [FOLDER]

Two views of the same thing:

- the explorer (left) watches the folders it shows open: create, rename or delete a file in FOLDER from
  another terminal, and it appears, moves or goes, with the bar and the scroll where they were;
- the log (right) is a FolderWatcher of the example's own, on FOLDER and its subfolders (each watched alone,
  not recursively): every batch of changes it reports, coalesced, is one line.

FolderWatcher calls back on watchdog's thread; the application moves the call to its own with
call_from_thread before it touches a widget.
"""

from __future__ import annotations

import sys
from datetime import datetime
from pathlib import Path

from textual_vision.constants import Command
from textual_vision.menus import Menu, MenuItem, SubMenu
from textual_vision.status_line import StatusDef, StatusItem

from turboframe.ui.app import DesktopApp
from turboframe.ui.editor import LogWindow
from turboframe.ui.explorer import ExplorerMixin

try:
    from turboframe.watch import Batch, FolderWatcher
    import watchdog  # noqa: F401  (FolderWatcher imports it when the first folder is watched)
except ImportError:  # the watch extra is not installed
    raise SystemExit('This example needs the watch extra: pip install "turboframe[watch] @ git+..."') from None

EXPLORER_WIDTH = 30


class WatchDesk(ExplorerMixin, DesktopApp):
    TITLE = "Watching"

    def __init__(self, folder: Path) -> None:
        super().__init__()
        self.folder = Path(folder).resolve()
        self.watcher: FolderWatcher | None = None
        self.log_window = LogWindow("Changes", number=0)

    def init_menu_bar(self) -> Menu:
        return Menu([SubMenu("~F~ile", MenuItem("E~x~it", Command.QUIT, "Alt+X"))])

    def init_status_line(self) -> list[StatusDef]:
        return [StatusDef(0, 0xFFFF, [StatusItem("~Alt+X~ Exit", "alt+x", Command.QUIT)])]

    def on_mount(self) -> None:
        self.call_after_refresh(self.start)

    def start(self) -> None:
        size = self.desktop.size
        explorer = self.show_explorer()
        if explorer is not None:
            explorer.styles.offset, explorer.styles.width, explorer.styles.height = (0, 0), EXPLORER_WIDTH, size.height
        self.log_window.number = self.free_number()
        self.insert_window(self.log_window)
        self.log_window.styles.offset = (EXPLORER_WIDTH, 0)
        self.log_window.styles.width, self.log_window.styles.height = size.width - EXPLORER_WIDTH, size.height
        self.watcher = FolderWatcher(self.changed_elsewhere, self.refused_elsewhere)
        self.watch_folders()
        self.note(f"Watching {self.folder.name} and its subfolders: change something there from another terminal.")

    def watch_folders(self) -> None:
        """Watch the folder and every subfolder (FolderWatcher watches each one alone, up to MAX_WATCHED)."""
        folders = [self.folder, *(p for p in sorted(self.folder.rglob("*")) if p.is_dir() and ".git" not in p.parts)]
        self.watcher.set_folders(folders)

    # watchdog's thread: hand over to the application's
    def changed_elsewhere(self, batch: Batch) -> None:
        self.call_from_thread(self.show_batch, batch)

    def refused_elsewhere(self, folder: Path, why: str) -> None:
        self.call_from_thread(self.note, f"cannot watch {folder}: {why}")

    # the application's thread
    def show_batch(self, batch: Batch) -> None:
        if batch.everything:
            self.note("many changes at once: everything is read again")
        else:
            names = ", ".join(sorted(p.relative_to(self.folder).as_posix() if p != self.folder else self.folder.name
                                     for p in batch.folders))
            self.note(f"changed in: {names}")
        self.watch_folders()  # a new subfolder is watched too, a deleted one dropped

    def note(self, text: str) -> None:
        self.log_window.add(f"{datetime.now():%H:%M:%S}  {text}")

    async def on_unmount(self) -> None:
        if self.watcher is not None:
            self.watcher.stop()


if __name__ == "__main__":
    WatchDesk(Path(sys.argv[1]) if len(sys.argv) > 1 else Path.cwd()).run()
