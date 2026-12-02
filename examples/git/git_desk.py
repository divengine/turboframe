# SPDX-License-Identifier: GPL-3.0-or-later
"""The Git windows on a repository: Changes (stage, unstage, discard, commit), History, Branches and stashes,
Blame, the diff of a file, pull, push and fetch; the explorer marks what changed, the editors' gutters too.

    python examples/git/git_desk.py [REPOSITORY]
    python examples/git/git_desk.py --demo          (a small repository made for the example, in a temporary folder)

It needs the git program on the PATH, and nothing else. GIT_FEATURES says what is offered: set it to
frozenset() for a reading-only Git menu (Changes, History, Branches, Commit, Pull, Push, Fetch, the file's
diff and history), or to a subset of turboframe.ui.git.FEATURES.
"""

from __future__ import annotations

import argparse
import subprocess
import tempfile
from pathlib import Path

from textual import work
from textual.binding import Binding
from textual_vision.constants import Command
from textual_vision.events import CommandMessage
from textual_vision.menus import Menu, MenuItem, Separator, SubMenu
from textual_vision.status_line import StatusDef, StatusItem

from turboframe.config import JsonStore
from turboframe.ui import history
from turboframe.ui.app import DesktopApp
from turboframe.ui.diffview import DiffView
from turboframe.ui.editing import EDITOR_COMMANDS, EditorMixin
from turboframe.ui.explorer import ExplorerMixin
from turboframe.ui.git import CM_GIT_CHANGES, CM_GIT_HISTORY, FEATURES, GIT_COMMANDS, GitMixin


EXPLORER_WIDTH = 28


def key(binding: str, command: int) -> Binding:
    return Binding(binding, f"cmd({int(command)})", show=False, priority=True)


class GitDesk(GitMixin, EditorMixin, ExplorerMixin, DesktopApp):
    TITLE = "Git"
    GIT_FEATURES = FEATURES  # everything: blame, branches, discard, amend, stash, merge, remotes, new branch
    BINDINGS = [key("f2", Command.SAVE), key("alt+f3", Command.CLOSE), key("alt+g", CM_GIT_CHANGES),
                key("alt+h", CM_GIT_HISTORY), key("alt+x", Command.QUIT)]

    def __init__(self, folder: Path, store=None) -> None:
        store = store if store is not None else JsonStore("turboframe-git-example")
        self.colors_store = store
        history.set_store(store)  # the commit message's history
        DiffView.store = store  # unified or side by side (S), remembered
        super().__init__()
        self.folder = Path(folder).resolve()

    def init_menu_bar(self) -> Menu:
        return Menu([
            SubMenu("~F~ile", MenuItem("~S~ave", Command.SAVE, "F2"), MenuItem("~C~lose", Command.CLOSE, "Alt+F3"),
                    Separator(), MenuItem("E~x~it", Command.QUIT, "Alt+X")),
            SubMenu("~G~it", *self.git_menu_items()),  # only what GIT_FEATURES offers
        ])

    def init_status_line(self) -> list[StatusDef]:
        return [StatusDef(0, 0xFFFF, [
            StatusItem("~Alt+G~ Changes", "alt+g", CM_GIT_CHANGES), StatusItem("~Alt+H~ History", "alt+h", CM_GIT_HISTORY),
            StatusItem("~F10~ Menu", "f10", Command.MENU), StatusItem("~Alt+X~ Exit", "alt+x", Command.QUIT)])]

    def on_mount(self) -> None:
        self.call_after_refresh(self.start)

    def start(self) -> None:
        explorer = self.show_explorer(focus=True)
        if explorer is not None:
            explorer.styles.offset = (0, 0)
            explorer.styles.width = EXPLORER_WIDTH
            explorer.styles.height = self.desktop.size.height
        self.start_git_watch()  # the explorer's marks and border, the editors' gutters, every GIT_REFRESH seconds

    def action_cmd(self, command: int) -> None:
        if not self.dialog_open():
            self.post_message(CommandMessage(command))

    def on_command_message(self, message: CommandMessage) -> None:
        if message.command in GIT_COMMANDS or message.command in EDITOR_COMMANDS or message.command == Command.QUIT:
            message.stop()
            message.prevent_default()
            self.run_command(message.command, message.info)

    @work(group="command")
    async def run_command(self, command: int, info: object = None) -> None:
        if command == Command.QUIT:
            if await self.close_all():
                self.exit()
        elif command in GIT_COMMANDS:
            await self.git_command(command)
        else:
            await self.editor_command(command, info)

    def place_git_window(self, window) -> None:
        """GitMixin: Changes, History, Branches, a diff and Blame take the desktop beside the explorer."""
        super().place_git_window(window)
        self.beside_explorer(window)

    def place_editor(self, window) -> None:
        """EditorMixin: an editor too."""
        super().place_editor(window)
        self.beside_explorer(window)

    def beside_explorer(self, window) -> None:
        size = self.desktop.size
        window.styles.offset = (EXPLORER_WIDTH, 0)
        window.styles.width = size.width - EXPLORER_WIDTH
        window.styles.height = size.height

    def show_git_status(self, state) -> None:
        """GitMixin: the repository's state changed; the status line says the branch."""
        super().show_git_status(state)
        if state is not None:
            self.hint(f"On {state.branch or 'a detached HEAD'}: {len(state.changes)} changed")


def demo_repository(folder: Path) -> Path:
    """A repository with two commits, a branch and a change in its working tree."""
    def git(*args: str) -> None:
        subprocess.run(["git", *args], cwd=folder, check=True, capture_output=True)

    (folder / "src").mkdir(parents=True)
    (folder / "src" / "shop.py").write_text(
        'def total(items):\n    """The sum of the prices."""\n    return sum(i.price for i in items)\n', encoding="utf-8")
    (folder / "README.md").write_text("# Shop\n\nA small shop.\n", encoding="utf-8")
    git("init", "-q", "-b", "main")
    git("config", "user.email", "example@example.org")
    git("config", "user.name", "Example")
    git("add", ".")
    git("commit", "-q", "-m", "A shop that adds up prices")
    (folder / "src" / "tax.py").write_text("RATE = 0.21\n", encoding="utf-8")
    git("add", ".")
    git("commit", "-q", "-m", "The tax rate")
    git("branch", "discounts")
    (folder / "src" / "shop.py").write_text(
        'from tax import RATE\n\n\ndef total(items):\n    """The sum of the prices, with the tax."""\n'
        '    return sum(i.price for i in items) * (1 + RATE)\n', encoding="utf-8")
    (folder / "notes.txt").write_text("Remember the discounts.\n", encoding="utf-8")
    return folder


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="TurboFrame's Git windows on a repository.")
    parser.add_argument("folder", nargs="?", type=Path, default=Path.cwd())
    parser.add_argument("--demo", action="store_true", help="a small repository made for the example")
    args = parser.parse_args()
    if args.demo:
        with tempfile.TemporaryDirectory() as temp:
            GitDesk(demo_repository(Path(temp) / "shop")).run()
    else:
        GitDesk(args.folder).run()
