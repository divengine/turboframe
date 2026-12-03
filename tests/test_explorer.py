# SPDX-License-Identifier: GPL-3.0-or-later
# Adapted from divengine/divide, tests/test_explorer.py, e1dde1be049c59df9e15fe8ddf2a03e729840cfc;
# tests/test_members.py, 6a6207d018933a53ff261f6f11f2a3a730dfdd58; tests/test_members_reload_overlap.py,
# c94eeba5566699d13b73097a2ec603709627483b; and tests/test_fswatch.py (the project window's tests),
# 568f7901ea9329b5f1e4e8fdd991842926719ba9; and divengine/turbodoo, tests/test_desktop.py (rename, move and
# delete with unsaved changes), 5aa257f5a7b343b38855f5cd519c164451d17ac0, and tests/test_ide.py (members),
# 55f26beb9ed62dc09ceb0715ad6faf8c921b6cbd;
# changes: turboframe.ui.explorer on a small DesktopApp instead of divide or turbodoo; members from a test hook
# instead of PHP outlines or Odoo symbols; a stand-in watcher where watchdog is not needed; waits bounded with
# wait_for; adds the open folder refused, the hooks, the extra local items, Space, the theme, the window's flags,
# the plurals and Spanish.
"""The file explorer: its tree, its file operations, the members a file unfolds into, and outside changes."""

from __future__ import annotations

import asyncio
import importlib.util
import os
import re
import shutil
import sys
import threading
from dataclasses import dataclass, field
from pathlib import Path

import pytest
from rich.text import Text
from textual import events, work
from textual.geometry import Region
from textual_vision.constants import Command, OptionFlag, WindowFlag
from textual_vision.events import CommandMessage
from textual_vision.menus import Menu, MenuItem, SubMenu
from textual_vision.status_line import StatusDef, StatusItem

from turboframe import i18n
from turboframe.testing import dialog_ready, wait_for
from turboframe.ui import explorer as explorer_mod
from turboframe.ui import history, icons, themes
from turboframe.ui.app import DesktopApp
from turboframe.ui.desktop import FRAMEWORK_COMMANDS
from turboframe.ui.dialogs import DialogScreen, InputDialog
from turboframe.ui.windows import TVWindow
from turboframe.ui.explorer import (
    CM_TREE_OPEN, LOCAL_ACTIONS, ExplorerMixin, ExplorerTree, ExplorerWindow, FileEntry, MemberEntry, bad_name,
    disk_entries, find_in_tree, local_menu,
)
from turboframe.ui.localmenu import LocalMenu, menu_commands

needs_watchdog = pytest.mark.skipif(importlib.util.find_spec("watchdog") is None,
                                    reason="watchdog is not installed (the watch extra)")
CM_EXTRA = Command.USER + 7  # an application's own local menu command


@pytest.fixture(autouse=True)
def memory_histories():
    history.set_store(history.MemoryStore())
    yield
    history.set_store(history.MemoryStore())


# ---------------------------------------------------------------- members, as an application gives them
@dataclass
class Part:
    """A class or a function of a file: its name, where its name is (offsets), its own parts."""

    label: str
    start: int
    end: int
    children: list = field(default_factory=list)

    @property
    def key(self) -> str:
        return self.label


def outline(text: str) -> list[Part]:
    """``class`` and ``def`` lines; an indented ``def`` belongs to the class above it."""
    parts: list[Part] = []
    current = None
    offset = 0
    for line in text.splitlines(keepends=True):
        found = re.match(r"( *)(class|def) (\w+)", line)
        if found:
            start = offset + found.start(3)
            part = Part(found.group(3), start, start + len(found.group(3)))
            if found.group(1) and current is not None:
                current.children.append(part)
            else:
                parts.append(part)
                current = part if found.group(2) == "class" else None
        offset += len(line)
    return parts


class StubWatcher:
    """What the tree asks of a watcher, without watchdog: the folders it would watch."""

    def __init__(self, on_change, on_error=None) -> None:
        self.folders: set[Path] = set()
        self.stopped = False

    def set_folders(self, folders) -> None:
        self.folders = set(folders)

    def is_current(self, batch) -> bool:
        return not self.stopped

    def stop(self) -> None:
        self.stopped = True


class OutlineTree(ExplorerTree):
    watcher_factory = StubWatcher

    def unfolds(self, path: Path) -> bool:
        return path.suffix == ".py"

    def members(self, path: Path, text: str) -> list:
        return outline(text)

    def folder_mark(self, path: Path):
        return Text("*pkg*") if (path / "__init__.py").exists() else None


class UnwatchedTree(ExplorerTree):
    watcher_factory = None


class OutlineWindow(ExplorerWindow):
    TREE = OutlineTree


class UnwatchedWindow(ExplorerWindow):
    TREE = UnwatchedTree


# ---------------------------------------------------------------- the host
class Desk(ExplorerMixin, DesktopApp):
    def __init__(self, folder: Path | None, opened: tuple[Path, ...] = (), explorer=ExplorerWindow) -> None:
        super().__init__()
        self.folder = folder
        self.opened = opened
        self.EXPLORER = explorer
        self.moved: list[tuple[Path, Path]] = []
        self.done: list[str] = []
        self.extra: list[int] = []

    def init_menu_bar(self):
        return Menu([SubMenu("~F~ile", MenuItem("E~x~it", Command.QUIT, "alt+x"))])

    def init_status_line(self):
        return [StatusDef(0, 0xFFFF, [StatusItem("~Alt+X~ Exit", "alt+x", Command.QUIT)])]

    def on_mount(self) -> None:
        self.call_after_refresh(self.start)

    @work
    async def start(self) -> None:
        for path in self.opened:
            await self.open_file(path)
        self.show_explorer()

    def paths_moved(self, old: Path, new: Path) -> None:
        super().paths_moved(old, new)
        self.moved.append((old.resolve(), new.resolve()))

    def after_tree_action(self, tree, action: str) -> None:
        self.done.append(action)

    def extra_local_items(self, tree):
        return [MenuItem("E~x~tra", CM_EXTRA, "")]

    async def extra_local_action(self, tree, command: int) -> None:
        self.extra.append(command)

    @property
    def tree(self) -> ExplorerTree:
        return self.explorer_window().explorer_tree


async def ready(pilot, app) -> ExplorerTree:
    await wait_for(pilot, lambda: app.explorer_window() is not None and app.tree.root.children
                   and len(app.editors()) == len(app.opened), what="the explorer")
    window = app.explorer_window()
    await wait_for(pilot, lambda: window.region.area > 0 and app.tree.is_mounted and app.focused is app.tree
                   and app.tree.last_line >= 0, what="the explorer laid out, its tree focused")
    return app.tree


async def on_tree(pilot, app, path: Path) -> ExplorerTree:
    """The explorer in front, its bar on ``path``."""
    app.raise_window(app.explorer_window())
    tree = app.tree
    tree.focus()
    await tree.reveal(path)
    try:
        await wait_for(pilot, lambda: tree.selected_path == path and app.focused is tree,
                       what=f"the bar on {path.name}")
    except AssertionError as failed:
        raise AssertionError(f"{failed}: bar on {tree.selected_path}, focus on {app.focused!r}, "
                             f"top window {app.active_window()!r}") from None
    return tree


async def answer(pilot, app, *keys: str) -> None:
    await wait_for(pilot, lambda: dialog_ready(app), what="the dialog")
    await pilot.press(*keys)


def message(app) -> str:
    return app.screen.dialog._text if isinstance(app.screen, DialogScreen) else ""


def project(tmp_path: Path) -> Path:
    root = tmp_path / "project"
    (root / "parts").mkdir(parents=True)
    (root / "page.tpl").write_text("x", encoding="utf-8")
    (root / "parts" / "a.tpl").write_text("a", encoding="utf-8")
    (root / ".git").mkdir()
    return root.resolve()


def node_of(tree, path):
    node = tree._node_for(path)
    assert node is not None, path
    return node


def names(node) -> list[str]:
    return sorted(c.data.path.name for c in node.children if c.data is not None)


# ---------------------------------------------------------------- pure parts
def test_bad_names_and_the_hidden_entries(tmp_path):
    assert bad_name("") and bad_name(".") and bad_name("..")
    assert bad_name("../x") == "Use a name inside the project folder." and bad_name("../x", up=True) is None
    assert bad_name(str(tmp_path.resolve() / "x")) and bad_name("a\0b") == "Invalid name."
    assert bad_name("a/b.txt") is None
    shown = ExplorerTree.shown
    assert not shown(Path(".git")) and not shown(Path("x.pyc")) and not shown(Path("pkg.egg-info"))
    assert not shown(Path(".x.swp")) and shown(Path("x.py"))


def test_find_in_tree_and_disk_entries(tmp_path):
    root = project(tmp_path)
    (root / ".git" / "invoice.tpl").write_text("", encoding="utf-8")
    (root / "parts" / "Invoice.tpl").write_text("", encoding="utf-8")
    shown = ExplorerTree.shown
    assert find_in_tree(root, "invo", shown) == [root / "parts" / "Invoice.tpl"]  # not what is hidden
    assert len(find_in_tree(root, "a", shown, limit=1)) == 1
    assert disk_entries(root, shown) == frozenset({("page.tpl", False), ("parts", True)})
    assert disk_entries(root / "gone", shown) is None


def test_the_local_menu_commands():
    menu = local_menu(False, False, [MenuItem("E~x~tra", CM_EXTRA, "")])
    commands = menu_commands(menu)
    assert CM_TREE_OPEN not in commands and CM_EXTRA in commands  # nothing under the bar: no Open
    assert all(int(c) in FRAMEWORK_COMMANDS for c in LOCAL_ACTIONS)


# ---------------------------------------------------------------- operations
async def test_new_file_rename_delete(tmp_path):
    root = project(tmp_path)
    app = Desk(root, explorer=UnwatchedWindow)  # file operations, not watching: no late notices
    async with app.run_test(size=(100, 30)) as pilot:
        tree = await ready(pilot, app)
        assert app.focused is tree and ".git" not in names(tree.root)

        await pilot.press("insert")
        await wait_for(pilot, lambda: dialog_ready(app), what="New file")
        assert isinstance(app.screen.dialog, InputDialog)
        await pilot.press(*"parts/menu.tpl", "enter")
        menu = root / "parts" / "menu.tpl"
        await wait_for(pilot, lambda: [w.path for w in app.editors()] == [menu], timeout=30,
                       what="the new file opened")  # the first file a test creates is slow on Windows CI
        await wait_for(pilot, lambda: tree.selected_path == menu, what="the new file in the tree")
        # the new editor takes the focus once it is up: only then is the tree given it back (else the late focus
        # of the editor takes it away again, seen on Windows CI)
        await wait_for(pilot, lambda: app.editors() and app.focused is app.editors()[0].editor, timeout=30,
                       what="the new editor focused")

        await on_tree(pilot, app, menu)
        await pilot.press("f2")  # the name without the extension is selected
        await answer(pilot, app, *"nav", "enter")
        nav = root / "parts" / "nav.tpl"
        await wait_for(pilot, lambda: tree.selected_path == nav, what="the bar on the renamed file")
        assert nav.is_file() and not menu.exists() and app.moved == [(menu, nav)]
        window = app.editors()[0]
        assert window.path == nav and window.title == "parts/nav.tpl"

        await pilot.press("delete")
        await wait_for(pilot, lambda: dialog_ready(app), what="the question")
        assert message(app) == "Delete parts/nav.tpl?"
        await pilot.press("y")
        await wait_for(pilot, lambda: not nav.exists() and app.editors() == [], what="the delete")
        assert app.done == ["new_file", "rename", "delete"]


async def test_local_menu_new_folder_and_bad_names(tmp_path):
    root = project(tmp_path)
    app = Desk(root, explorer=UnwatchedWindow)  # file operations, not watching: no late notices
    async with app.run_test(size=(100, 30)) as pilot:
        tree = await ready(pilot, app)
        await pilot.press("alt+f10")
        await wait_for(pilot, lambda: isinstance(app.screen, LocalMenu), what="the local menu")
        await pilot.press("d")  # New folder
        await answer(pilot, app, *"assets/css", "enter")
        await wait_for(pilot, lambda: tree.selected_path == root / "assets" / "css", what="the new folder")
        assert (root / "assets" / "css").is_dir()

        await pilot.press("insert")
        await answer(pilot, app, *"../outside.tpl", "enter")
        await wait_for(pilot, lambda: "inside the project" in message(app), what="the refusal")
        assert not (root.parent / "outside.tpl").exists()
        await pilot.press("enter")
        await on_tree(pilot, app, root / "page.tpl")
        await pilot.press("insert")
        await answer(pilot, app, *"parts", "enter")
        await wait_for(pilot, lambda: message(app) == "parts already exists.", what="the refusal")


async def test_the_application_adds_its_own_local_items(tmp_path):
    root = project(tmp_path)
    app = Desk(root, explorer=UnwatchedWindow)  # file operations, not watching: no late notices
    async with app.run_test(size=(100, 30)) as pilot:
        await ready(pilot, app)
        await pilot.press("alt+f10")
        await wait_for(pilot, lambda: isinstance(app.screen, LocalMenu), what="the local menu")
        await pilot.press("x")  # the application's Extra
        await wait_for(pilot, lambda: app.extra == [CM_EXTRA], what="the application's action")
        assert not isinstance(app.screen, LocalMenu)
        await pilot.press("alt+f10")
        await wait_for(pilot, lambda: isinstance(app.screen, LocalMenu), what="the local menu")
        await pilot.press("escape")
        await wait_for(pilot, lambda: not isinstance(app.screen, LocalMenu), what="the menu closed")
        assert app.extra == [CM_EXTRA] and app.done == []


async def test_delete_warns_about_unsaved_windows_and_keeps_them(tmp_path):
    root = project(tmp_path)
    page = root / "page.tpl"
    app = Desk(root, (page,))
    async with app.run_test(size=(100, 30)) as pilot:
        await ready(pilot, app)
        window = app.editors()[0]
        window.editor.insert("changed ")
        tree = await on_tree(pilot, app, page)
        await pilot.press("delete")
        await wait_for(pilot, lambda: dialog_ready(app), what="the question")
        assert message(app) == ("Delete page.tpl?\n1 open window has unsaved changes to it: they would only stay "
                                "in that window.")
        await pilot.press("y")
        await wait_for(pilot, lambda: not page.exists() and "page.tpl" not in names(tree.root), what="the delete")
        assert app.editors() == [window] and window.editor.text == "changed x"  # unsaved work is kept
        assert window.stamp is None  # saving it writes the file anew


async def test_the_open_folder_is_not_deleted_and_folders_say_what_they_hold(tmp_path):
    root = project(tmp_path)
    app = Desk(root, explorer=UnwatchedWindow)  # file operations, not watching: no late notices
    async with app.run_test(size=(100, 30)) as pilot:
        await ready(pilot, app)
        tree = await on_tree(pilot, app, root / "parts")
        await pilot.press("delete")
        await wait_for(pilot, lambda: dialog_ready(app), what="the question")
        assert message(app) == "Delete the folder parts and the 1 item in it?"
        await pilot.press("n")
        (root / "parts" / "b.tpl").write_text("", encoding="utf-8")
        await wait_for(pilot, lambda: not isinstance(app.screen, DialogScreen), what="the answer")
        await pilot.press("delete")
        await wait_for(pilot, lambda: dialog_ready(app), what="the question")
        assert message(app) == "Delete the folder parts and the 2 items in it?"
        await pilot.press("n")
        await wait_for(pilot, lambda: not isinstance(app.screen, DialogScreen), what="the answer")

        app.folder = root / "parts"  # the tree shows more than the open folder: the bar is on that folder
        await pilot.press("delete")
        await wait_for(pilot, lambda: dialog_ready(app), what="the refusal")
        assert message(app) == "The open folder itself is not deleted from here."
        await pilot.press("enter")
        await wait_for(pilot, lambda: not isinstance(app.screen, DialogScreen), what="the answer")
        assert (root / "parts" / "a.tpl").exists() and tree.selected_path == root / "parts"


async def test_right_click_opens_the_local_menu_not_the_file(tmp_path):
    root = project(tmp_path)
    app = Desk(root, explorer=UnwatchedWindow)  # file operations, not watching: no late notices
    async with app.run_test(size=(100, 30)) as pilot:
        tree = await ready(pilot, app)
        line = node_of(tree, root / "page.tpl").line
        await pilot.click(tree, offset=(8, line), button=3)
        await wait_for(pilot, lambda: isinstance(app.screen, LocalMenu), what="the local menu")
        assert app.editors() == [] and tree.selected_path == root / "page.tpl"
        await pilot.press("o")  # Open
        await wait_for(pilot, lambda: [w.path for w in app.editors()] == [root / "page.tpl"], what="the file")


async def test_a_click_puts_the_bar_on_a_file_a_double_click_opens_it(tmp_path):
    root = project(tmp_path)
    app = Desk(root, explorer=UnwatchedWindow)  # file operations, not watching: no late notices
    async with app.run_test(size=(100, 30)) as pilot:
        tree = await ready(pilot, app)
        line = node_of(tree, root / "page.tpl").line
        await pilot.click(tree, offset=(8, line))
        await wait_for(pilot, lambda: tree.cursor_line == line, what="the bar")
        await pilot.pause(0.1)
        assert app.editors() == []
        await pilot.click(tree, offset=(8, line), times=2)
        await wait_for(pilot, lambda: [w.path for w in app.editors()] == [root / "page.tpl"], what="the file")


async def test_the_window_zooms_is_not_tiled_and_its_close_asks_the_application(tmp_path):
    root = project(tmp_path)
    app = Desk(root, (root / "page.tpl", root / "parts" / "a.tpl"))
    async with app.run_test(size=(120, 34)) as pilot:
        await ready(pilot, app)
        window = app.explorer_window()
        assert WindowFlag.ZOOM in window._window_flags and OptionFlag.TILEABLE not in window.tv_options
        before = window.region
        app.desktop.tile()
        await wait_for(pilot, lambda: len({(w.region.x, w.region.y) for w in app.editors()}) == 2,
                       what="the editors tiled")
        assert window.region == before
        closing = []
        app.request_close = closing.append
        window.post_message(CommandMessage(Command.CLOSE))
        await wait_for(pilot, lambda: closing == [window], what="the close asked")
        assert window.is_attached


async def test_tile_arranges_the_editors_beside_the_explorer(tmp_path):
    """#59: Window > Tile (desktop.tile()) put the editors over the explorer, which is not tileable."""
    root = project(tmp_path)
    app = Desk(root, (root / "page.tpl", root / "parts" / "a.tpl"))
    async with app.run_test(size=(120, 34)) as pilot:
        await ready(pilot, app)
        explorer = app.explorer_window()
        desk = app.desktop.region
        assert explorer.region.x == desk.x  # against the left edge: docked
        app.desktop.tile()
        await wait_for(pilot, lambda: len({w.region.x for w in app.editors()}) == 2, what="the editors tiled")
        for editor in app.editors():
            assert not editor.region.overlaps(explorer.region), editor.region
            assert editor.region.x >= explorer.region.right and editor.region.right <= desk.right
        assert sum(w.region.width for w in app.editors()) == desk.width - explorer.region.width  # the rest, all
        # zoomed, the explorer is not docked: the editors take the whole desktop
        explorer.toggle_zoom()
        await pilot.pause()
        assert app.desktop.tile_region() == Region(0, 0, desk.width, desk.height)
        explorer.toggle_zoom()
        await pilot.pause()
        # a window kept out of tiling against the right edge is docked too; one that floats is not
        right = TVWindow("Watches", number=7)
        right.tv_options &= ~OptionFlag.TILEABLE
        floating = TVWindow("Notes", number=8)
        floating.tv_options &= ~OptionFlag.TILEABLE
        app.insert_window(right)
        app.insert_window(floating)
        right.styles.offset, right.styles.width = (desk.width - 20, 0), 20
        floating.styles.offset, floating.styles.width = (50, 5), 20
        await pilot.pause()
        left = explorer.region.right - desk.x
        assert app.desktop.tile_region() == Region(left, 0, desk.width - 20 - left, desk.height)
        right.remove()
        floating.remove()
        await pilot.pause()
        # a region given is used as it is
        app.desktop.tile(Region(0, 0, 60, desk.height))
        await wait_for(pilot, lambda: max(w.region.right for w in app.editors()) == desk.x + 60, what="the region")


async def test_the_filter_finds_files_in_folders_never_opened(tmp_path):
    root = tmp_path / "project"
    (root / "src" / "deep").mkdir(parents=True)
    (root / "src" / "deep" / "Invoice.tpl").write_text("x", encoding="utf-8")
    (root / "src" / "other.tpl").write_text("x", encoding="utf-8")
    (root / "readme.md").write_text("x", encoding="utf-8")
    app = Desk(root.resolve())
    async with app.run_test(size=(100, 30)) as pilot:
        tree = await ready(pilot, app)
        await pilot.press(*"invo")
        shown = lambda: [line.node.data.path.name for line in tree._tree_lines]  # noqa: E731
        await wait_for(pilot, lambda: shown() == ["src", "deep", "Invoice.tpl"], what="the match")
        await wait_for(pilot, lambda: tree.cursor_node is not None and tree.cursor_node.data.path.name == "Invoice.tpl",
                       what="the bar on it")
        await pilot.press("escape")
        await wait_for(pilot, lambda: "readme.md" in shown(), what="everything again")


async def test_cut_and_paste_moves_a_file_with_its_window(tmp_path):
    root = project(tmp_path)
    page = root / "page.tpl"
    app = Desk(root, (page,))
    async with app.run_test(size=(100, 30)) as pilot:
        await ready(pilot, app)
        tree = await on_tree(pilot, app, page)
        await pilot.press("ctrl+x")
        await wait_for(pilot, lambda: tree.clipboard == (page, True), what="cut")
        await pilot.press("escape")  # never mind
        await wait_for(pilot, lambda: tree.clipboard is None, what="forgotten")
        await pilot.press("ctrl+x")
        await wait_for(pilot, lambda: tree.clipboard == (page, True), what="cut")

        await on_tree(pilot, app, root / "parts")
        await pilot.press("ctrl+v")
        moved = root / "parts" / "page.tpl"
        await wait_for(pilot, lambda: tree.selected_path == moved, what="the bar on the moved file")
        assert moved.read_text(encoding="utf-8") == "x" and not page.exists()
        assert [w.path for w in app.editors()] == [moved] and app.editors()[0].title == "parts/page.tpl"
        assert app.moved == [(page, moved)] and tree.clipboard is None


async def test_copy_paste_makes_a_copy_and_asks_before_replacing(tmp_path):
    root = project(tmp_path)
    page = root / "page.tpl"
    (root / "a.tpl").write_text("old", encoding="utf-8")
    app = Desk(root, explorer=UnwatchedWindow)  # file operations, not watching: no late notices
    async with app.run_test(size=(100, 30)) as pilot:
        await ready(pilot, app)
        tree = await on_tree(pilot, app, page)
        await pilot.press("ctrl+c", "ctrl+v")  # in its own folder: a copy beside it
        await wait_for(pilot, lambda: tree.selected_path == root / "page copy.tpl", what="the copy")
        assert page.read_text(encoding="utf-8") == "x" and tree.clipboard == (page, False)  # pasted again later

        await on_tree(pilot, app, root / "parts" / "a.tpl")
        await pilot.press("ctrl+x")
        await on_tree(pilot, app, page)
        await pilot.press("ctrl+v")
        await wait_for(pilot, lambda: dialog_ready(app), what="the question")
        assert message(app) == "a.tpl already exists. Replace it?"
        await pilot.press("y")
        await wait_for(pilot, lambda: not (root / "parts" / "a.tpl").exists(), what="the move")
        assert (root / "a.tpl").read_text(encoding="utf-8") == "a"


async def test_a_file_with_unsaved_changes_is_not_replaced(tmp_path):
    root = project(tmp_path)
    (root / "a.tpl").write_text("old", encoding="utf-8")
    app = Desk(root, (root / "a.tpl",))
    async with app.run_test(size=(100, 30)) as pilot:
        await ready(pilot, app)
        app.editors()[0].editor.insert("mine ")
        worker = app.run_worker(app.transfer(app.tree, root / "parts" / "a.tpl", root, copy=False))
        await wait_for(pilot, lambda: dialog_ready(app), what="the refusal")
        assert message(app) == "a.tpl has unsaved changes in a window: save or close it first."
        await pilot.press("enter")
        await wait_for(pilot, lambda: worker.is_finished, what="the transfer to end")
        assert worker.result is None
        assert (root / "a.tpl").read_text(encoding="utf-8") == "old" and (root / "parts" / "a.tpl").exists()


async def test_a_paste_from_the_terminal_pastes_what_was_cut(tmp_path):
    """Ctrl+V, in some terminals, never arrives as a key: the terminal sends its clipboard as a paste, and on
    the tree that is Ctrl+V too."""
    root = project(tmp_path)
    page = root / "page.tpl"
    app = Desk(root, explorer=UnwatchedWindow)  # file operations, not watching: no late notices
    async with app.run_test(size=(100, 30)) as pilot:
        await ready(pilot, app)
        tree = await on_tree(pilot, app, page)
        tree.post_message(events.Paste("whatever the terminal holds"))  # nothing cut: nothing done
        await pilot.pause(0.1)
        assert page.exists() and not (root / "parts" / "page.tpl").exists()
        await pilot.press("ctrl+x")
        await on_tree(pilot, app, root / "parts")
        tree.post_message(events.Paste("whatever the terminal holds"))
        await wait_for(pilot, lambda: (root / "parts" / "page.tpl").is_file(), what="the paste")
        assert not page.exists()


async def test_the_window_closed_while_a_paste_shows_where_it_went(tmp_path):
    """A paste reloads the tree to put the bar on what it moved; if the tree goes meanwhile there is nothing
    left to show, and the application goes on."""
    root = project(tmp_path)
    page = root / "page.tpl"
    app = Desk(root, explorer=UnwatchedWindow)  # file operations, not watching: no late notices
    async with app.run_test(size=(100, 30)) as pilot:
        await ready(pilot, app)
        tree = await on_tree(pilot, app, page)
        await pilot.press("ctrl+x")
        await on_tree(pilot, app, root / "parts")
        held, gate, reload = [], asyncio.Event(), tree._reload

        async def held_reload(node):  # the paste's reload waits until the tree has gone
            held.append(node)
            await gate.wait()
            return await reload(node)
        tree._reload = held_reload
        tree.post_message(events.Paste("whatever the terminal holds"))
        await wait_for(pilot, lambda: held and (root / "parts" / "page.tpl").is_file(), what="the move")
        app.explorer_window().close()
        await wait_for(pilot, lambda: not tree.is_attached, what="the tree gone")
        gate.set()
        await wait_for(pilot, lambda: not any(w.group == "explorer" and not w.is_finished for w in app.workers),
                       what="the paste to end")
        assert app.is_running and app.explorer_window() is None


async def test_a_tree_taken_off_has_no_lines_to_show(tmp_path):
    root = project(tmp_path)
    app = Desk(root, explorer=UnwatchedWindow)  # file operations, not watching: no late notices
    async with app.run_test(size=(100, 30)) as pilot:
        tree = await ready(pilot, app)
        await wait_for(pilot, lambda: tree.last_line > 0, what="the lines")
        node = tree.root.children[0]
        app.explorer_window().close()
        await wait_for(pilot, lambda: not tree.is_attached, what="the tree gone")
        tree.refresh()
        tree._clear_line_cache()
        assert tree._tree_lines == [] and tree.get_node_at_line(0) is None
        tree.move_cursor(node, animate=False)
        await pilot.pause()
        assert app.is_running


async def test_a_folder_does_not_go_inside_itself_and_move_to(tmp_path):
    root = project(tmp_path)
    app = Desk(root, explorer=UnwatchedWindow)  # file operations, not watching: no late notices
    async with app.run_test(size=(100, 30)) as pilot:
        await ready(pilot, app)
        tree = await on_tree(pilot, app, root / "parts")
        await pilot.press("ctrl+x")
        await on_tree(pilot, app, root / "parts" / "a.tpl")
        await pilot.press("ctrl+v")
        await wait_for(pilot, lambda: dialog_ready(app), what="the refusal")
        assert message(app) == "A folder cannot go inside itself."
        await pilot.press("enter")
        await wait_for(pilot, lambda: not isinstance(app.screen, DialogScreen), what="the answer")
        assert (root / "parts" / "a.tpl").is_file()

        await on_tree(pilot, app, root / "page.tpl")
        await pilot.press("alt+f10")
        await wait_for(pilot, lambda: isinstance(app.screen, LocalMenu), what="the local menu")
        await pilot.press("m")  # Move to...
        await wait_for(pilot, lambda: dialog_ready(app), what="Move to")
        dialog = app.screen.dialog
        assert isinstance(dialog, InputDialog) and dialog.browse_folders
        dialog.input.data = "deep/er"  # made if missing
        await pilot.press("enter")
        moved = root / "deep" / "er" / "page.tpl"
        await wait_for(pilot, lambda: tree.selected_path == moved, what="the moved file")
        assert not (root / "page.tpl").exists()


async def test_rename_with_a_path_moves_it(tmp_path):
    root = project(tmp_path)
    app = Desk(root, explorer=UnwatchedWindow)  # file operations, not watching: no late notices
    async with app.run_test(size=(100, 30)) as pilot:
        await ready(pilot, app)
        tree = await on_tree(pilot, app, root / "parts" / "a.tpl")
        await pilot.press("f2")  # the name without the extension is selected
        await answer(pilot, app, *"../b", "enter")
        await wait_for(pilot, lambda: tree.selected_path == root / "b.tpl", what="the moved file")
        assert not (root / "parts" / "a.tpl").exists()
        await pilot.press("f2")
        await answer(pilot, app, *"../../x", "enter")
        await wait_for(pilot, lambda: "inside the project" in message(app), what="the refusal")


async def test_drag_a_file_onto_a_folder(tmp_path):
    root = project(tmp_path)
    app = Desk(root, explorer=UnwatchedWindow)  # file operations, not watching: no late notices
    async with app.run_test(size=(100, 30)) as pilot:
        await ready(pilot, app)
        tree = await on_tree(pilot, app, root / "page.tpl")

        def mouse(kind, line, button=1):
            return kind(tree, 8, line, 0, 0, button, False, False, False)

        page, parts = node_of(tree, root / "page.tpl"), node_of(tree, root / "parts")
        tree.on_mouse_down(mouse(events.MouseDown, page.line))
        tree.on_mouse_move(mouse(events.MouseMove, page.line))  # no row moved: no drag yet
        assert tree._drag is None
        tree.on_mouse_move(mouse(events.MouseMove, tree.root.line))  # its own folder: nowhere to go
        assert tree._drag is page and tree._drop is None
        tree.on_mouse_move(mouse(events.MouseMove, parts.line))
        assert tree._drop is parts
        tree.on_mouse_up(mouse(events.MouseUp, parts.line))
        await wait_for(pilot, lambda: dialog_ready(app), what="the question")
        assert message(app) == "Move page.tpl to parts/?"
        await pilot.press("y")
        await wait_for(pilot, lambda: (root / "parts" / "page.tpl").is_file(), what="the move")
        assert not (root / "page.tpl").exists() and tree._drag is None and tree._drop is None


async def test_marks_git_and_the_theme(tmp_path, monkeypatch):
    root = project(tmp_path)
    (root / "pkg").mkdir()
    (root / "pkg" / "__init__.py").write_text("", encoding="utf-8")
    app = Desk(root, explorer=OutlineWindow)
    async with app.run_test(size=(100, 30)) as pilot:
        tree = await ready(pilot, app)
        rows = lambda: [tree.render_line(y).text.rstrip() for y in range(tree.last_line + 1)]  # noqa: E731
        await wait_for(pilot, lambda: any(r.endswith("pkg *pkg*") for r in rows()), what="the folder's mark")
        plain = rows()
        tree.set_icons(icons.MARKS)
        await pilot.pause()
        marked = rows()
        assert any(r.endswith(" - page.tpl") for r in marked) and [len(r) for r in marked] == [len(r) for r in plain]
        tree.set_git({root / "page.tpl": "M"}, {root / "parts"}, set())
        await pilot.pause()
        assert any(r.endswith("page.tpl M") for r in rows()) and any(r.endswith("parts •") for r in rows())

        repaints = []
        monkeypatch.setattr(tree, "_repaint", lambda: repaints.append(app.theme))
        app.theme = next(name for name in themes.THEMES if name != app.theme)
        await wait_for(pilot, lambda: repaints, what="the repaint")


# ---------------------------------------------------------------- members
CART = b"""class Cart:
    def add(self, name):
        return self

    def remove(self, name):
        return self


def total():
    return 0
"""


async def put_bar(pilot, tree, node) -> None:
    """The bar on ``node``, once the tree has its lines (they are rebuilt after a fold changes)."""
    await wait_for(pilot, lambda: node.line >= 0, what="the node's line")
    tree.move_cursor(node)
    await wait_for(pilot, lambda: tree.cursor_node is node, what="the bar on the node")


def labels(node, depth: int = 0) -> list[str]:
    out = []
    for child in node.children:
        data = child.data
        text = data.member.label if isinstance(data, MemberEntry) else child.label.plain
        out.append("  " * depth + text)
        if child.is_expanded:
            out += labels(child, depth + 1)
    return out


def shop(tmp_path: Path) -> Path:
    root = tmp_path / "shop"
    root.mkdir()
    (root / "cart.py").write_bytes(CART)  # (the offsets are the bytes': no newline translation)
    (root / "notes.txt").write_bytes(b"plain\n")
    return root.resolve()


async def unfolded(pilot, app) -> ExplorerTree:
    tree = await ready(pilot, app)
    await wait_for(pilot, lambda: len(tree.root.children) == 2, what="the files")
    cart = tree._node_for(tree.root.data.path / "cart.py")
    await put_bar(pilot, tree, cart)
    await pilot.press("right")
    await wait_for(pilot, lambda: labels(tree.root) == ["cart.py", "  Cart", "  total", "notes.txt"], what="members")
    cart.children[0].expand()
    await wait_for(pilot, lambda: labels(tree.root)[:4] == ["cart.py", "  Cart", "    add", "    remove"],
                   what="the class unfolded")
    return tree


async def test_a_file_unfolds_into_its_members_and_enter_goes_there(tmp_path):
    root = shop(tmp_path)
    app = Desk(root, explorer=OutlineWindow)
    async with app.run_test(size=(100, 30)) as pilot:
        tree = await unfolded(pilot, app)
        cart = tree._node_for(root / "cart.py")
        assert isinstance(cart.data, FileEntry) and not tree._node_for(root / "notes.txt").allow_expand
        assert tree._node_for(root / "cart.py") is cart  # a path finds its file, never one of its members
        assert not app.editors()  # unfolding does not open the file

        # Enter on a member: the file opens with the member selected
        await put_bar(pilot, tree, cart.children[0].children[0])
        await pilot.press("enter")
        await wait_for(pilot, lambda: app.editors() and app.editors()[0].editor.selected_text == "add",
                       what="the member selected")
        window = app.editors()[0]
        assert window.path == root / "cart.py"

        # edited in its editor: the unfolded file shows it, and its class stays unfolded
        window.editor.insert("def extra():\n    pass\n", (8, 0))
        tree.refresh_members(root / "cart.py")
        assert labels(tree.root)[:6] == ["cart.py", "  Cart", "    add", "    remove", "  extra", "  total"]

        # the filter matches a member by its label
        app.raise_window(app.explorer_window())
        tree.focus()
        await wait_for(pilot, lambda: app.focused is tree, what="the focus")
        await pilot.press(*"remo")
        await wait_for(pilot, lambda: tree.cursor_node is not None and tree.member is not None
                       and tree.member.label == "remove", what="the member found")
        await pilot.press("escape")

        # Ctrl+R reloads the tree: the file and its class stay unfolded
        await pilot.press("ctrl+r")
        await wait_for(pilot, lambda: "    remove" in labels(tree.root), what="unfolded again")

        # Del on a member deletes nothing
        cart = tree._node_for(root / "cart.py")
        await put_bar(pilot, tree, cart.children[0])
        await pilot.press("delete")
        await pilot.pause(0.2)
        assert (root / "cart.py").exists() and not isinstance(app.screen, DialogScreen)


async def test_space_folds_and_unfolds_and_left_goes_up(tmp_path):
    root = shop(tmp_path)
    app = Desk(root, explorer=OutlineWindow)
    async with app.run_test(size=(100, 30)) as pilot:
        tree = await unfolded(pilot, app)
        cart = tree._node_for(root / "cart.py")
        await put_bar(pilot, tree, cart)
        await pilot.press("space")
        await wait_for(pilot, lambda: not cart.is_expanded, what="folded")
        await pilot.press("space")
        await wait_for(pilot, lambda: cart.is_expanded, what="unfolded")
        await put_bar(pilot, tree, cart.children[1])
        await pilot.press("left")
        await wait_for(pilot, lambda: tree.cursor_node is cart, what="the bar on the file")
        await pilot.press("left")
        await wait_for(pilot, lambda: not cart.is_expanded, what="folded")


async def test_enter_on_a_file_that_unfolds_opens_it(tmp_path):
    root = shop(tmp_path)
    app = Desk(root, explorer=OutlineWindow)
    async with app.run_test(size=(100, 30)) as pilot:
        tree = await ready(pilot, app)
        cart = node_of(tree, root / "cart.py")
        await put_bar(pilot, tree, cart)
        await pilot.press("enter")
        await wait_for(pilot, lambda: [w.path for w in app.editors()] == [root / "cart.py"], what="the file")
        assert not cart.is_expanded  # it opens, it does not unfold


# divide#16: a folder read again (an outside change, the save's own notice) while Ctrl+R is still reloading it
# must not throw away the files and members the reload unfolds again; a folder that really changed is still
# reloaded. No fixed waits: the reload is held on an event while it reads the folder, and let go only once the
# folder read again has reached its comparison.
UNFOLDED = ["cart.py", "  Cart", "    add", "    remove", "  total"]
LIMIT = 10  # seconds: a step not reached by then has not happened


def hold_root_load(monkeypatch):
    """Ctrl+R's reload held while it reads the folder: the tree is half rebuilt."""
    reading, go_on = asyncio.Event(), asyncio.Event()
    load = OutlineTree._load_directory

    def held(self, node):
        worker = load(self, node)
        if node is not self.root or go_on.is_set():
            return worker

        class Held:
            async def wait(self_):
                reading.set()
                await go_on.wait()
                return await worker.wait()
        return Held()

    monkeypatch.setattr(OutlineTree, "_load_directory", held)
    return reading, go_on


def watch_refresh(tree, monkeypatch):
    """The folder read again, seen at its comparison: ``compared`` is set when its task waits for the tree's
    lock (held by the reload) or asks for a reload; ``reloads`` lists those asked."""
    compared, reloads, task = asyncio.Event(), [], {}
    acquire, reload_node = tree.lock.acquire, tree.reload_node

    async def acquiring():
        if asyncio.current_task() is task.get("refresh"):
            compared.set()
        await acquire()

    def reloading(node):
        if asyncio.current_task() is task.get("refresh"):
            reloads.append(node)
            compared.set()
        return reload_node(node)

    monkeypatch.setattr(tree.lock, "acquire", acquiring)  # RLock.__aenter__ calls self.acquire()
    monkeypatch.setattr(tree, "reload_node", reloading)

    def start(folder: Path):
        task["refresh"] = asyncio.ensure_future(tree._refresh_folders([folder]))
        return task["refresh"]
    return start, compared, reloads


async def test_a_folder_read_again_during_a_reload_keeps_what_it_unfolds(tmp_path, monkeypatch):
    root = shop(tmp_path)
    app = Desk(root, explorer=OutlineWindow)
    async with app.run_test(size=(100, 30)) as pilot:
        tree = await unfolded(pilot, app)
        reading, go_on = hold_root_load(monkeypatch)
        start, compared, reloads = watch_refresh(tree, monkeypatch)
        reload = asyncio.ensure_future(tree.reload())
        await asyncio.wait_for(reading.wait(), LIMIT)  # (not pilot.pause(): the tree's idle waits for the lock)
        refresh = start(Path(tree.path))
        await asyncio.wait_for(compared.wait(), LIMIT)  # it has read the disk and reached the tree
        assert not reload.done()  # the tree it reached is the one half rebuilt
        go_on.set()
        await asyncio.wait_for(reload, LIMIT)
        await asyncio.wait_for(refresh, LIMIT)
        await wait_for(pilot, lambda: labels(tree.root)[:5] == UNFOLDED, what="unfolded again")
        assert reloads == []  # the folder matched the disk once the reload ended: nothing reloaded twice


async def test_a_folder_that_really_changed_is_reloaded(tmp_path, monkeypatch):
    root = shop(tmp_path)
    app = Desk(root, explorer=OutlineWindow)
    async with app.run_test(size=(100, 30)) as pilot:
        tree = await unfolded(pilot, app)
        start, compared, reloads = watch_refresh(tree, monkeypatch)
        (root / "orders.py").write_bytes(b"")
        await asyncio.wait_for(start(root), LIMIT)
        assert reloads == [tree.root]
        await wait_for(pilot, lambda: "orders.py" in labels(tree.root), what="the new file")


async def test_a_change_during_a_reload_is_still_shown(tmp_path, monkeypatch):
    root = shop(tmp_path)
    app = Desk(root, explorer=OutlineWindow)
    async with app.run_test(size=(100, 30)) as pilot:
        tree = await unfolded(pilot, app)
        reading, go_on = hold_root_load(monkeypatch)
        start, compared, reloads = watch_refresh(tree, monkeypatch)
        reload = asyncio.ensure_future(tree.reload())
        await asyncio.wait_for(reading.wait(), LIMIT)
        (root / "orders.py").write_bytes(b"")  # the reload may or may not list it; the folder read again does
        refresh = start(root)
        await asyncio.wait_for(compared.wait(), LIMIT)
        go_on.set()
        await asyncio.wait_for(reload, LIMIT)
        await asyncio.wait_for(refresh, LIMIT)
        await wait_for(pilot, lambda: "orders.py" in labels(tree.root), what="the new file")


async def test_a_stale_batch_is_dropped(tmp_path):
    """A batch gathered for another set of folders (or after the watcher stopped) reads nothing: the folders
    watched now have batches of their own (divide's rule)."""
    from turboframe.watch import Batch

    root = shop(tmp_path)
    app = Desk(root, explorer=OutlineWindow)
    async with app.run_test(size=(100, 30)) as pilot:
        tree = await ready(pilot, app)
        await wait_for(pilot, lambda: root in tree.watcher.folders, what="the folder watched")
        tree.watcher.is_current = lambda batch: False  # the watched set changed since it was gathered
        (root / "late.py").write_bytes(b"")
        tree._apply_changes(Batch(0, frozenset({root})))
        await pilot.pause(0.2)
        assert "late.py" not in names(tree.root)
        tree.watcher.is_current = lambda batch: True
        tree._apply_changes(Batch(0, frozenset({root})))
        await wait_for(pilot, lambda: "late.py" in names(tree.root), what="a current batch read")


# ---------------------------------------------------------------- outside changes (watchdog)
# The real watcher on a loaded Windows CI machine: notifications take longer there.
WATCH_WAIT = 30.0 if sys.platform == "win32" else 10.0


async def watch_wait(pilot, predicate, *, what: str = "") -> None:
    await wait_for(pilot, predicate, timeout=WATCH_WAIT, what=what)


@pytest.fixture
def watched(tmp_path):
    root = tmp_path / "p"
    for folder in ("a", "b", "a/deep"):
        (root / folder).mkdir(parents=True)
    (root / "a" / "x.txt").write_text("x", encoding="utf-8")
    return root.resolve()


async def watching(pilot, app) -> ExplorerTree:
    tree = await ready(pilot, app)
    await watch_wait(pilot, lambda: tree.watcher is not None and tree.watcher.folders, what="the folder watched")
    # the system's watch is in place once a change made now is heard (it may take a moment on a loaded machine)
    probe = Path(tree.path) / "probe.txt"
    probe.write_text("", encoding="utf-8")
    await watch_wait(pilot, lambda: "probe.txt" in names(tree.root), what="the watch in place")
    probe.unlink()
    await watch_wait(pilot, lambda: "probe.txt" not in names(tree.root) and names(tree.root), what="the probe gone")
    async with tree.lock:  # (a reload at work has ended)
        pass
    return tree


async def opened(pilot, tree, folder: Path):
    await watch_wait(pilot, lambda: tree._node_for(folder) is not None, what=f"{folder.name} in the tree")
    tree._node_for(folder).expand()

    def state() -> str:  # what a failure says: which of the three never came
        node = tree._node_for(folder)
        watched = sorted(p.name for p in tree.watcher.folders)
        refused = sorted(p.name for p in getattr(tree.watcher, "_refused", ()))
        return (f"node={node is not None} expanded={node is not None and node.is_expanded} "
                f"loaded={node is not None and node.data.loaded} watched={watched} refused={refused}")

    try:
        await watch_wait(pilot, lambda: tree._node_for(folder) is not None and tree._node_for(folder).data.loaded
                         and folder in tree.watcher.folders, what=f"{folder.name} open")
    except AssertionError as failed:
        raise AssertionError(f"{failed}: {state()}") from None
    return tree._node_for(folder)


@needs_watchdog
async def test_outside_changes_appear_and_moves_show_on_both_sides(watched):
    app = Desk(watched)
    async with app.run_test(size=(100, 30)) as pilot:
        t = await watching(pilot, app)
        await watch_wait(pilot, lambda: t.watcher.folders == {watched}, what="the folder watched")
        await opened(pilot, t, watched / "a")
        await opened(pilot, t, watched / "b")
        (watched / "made.txt").write_text("", encoding="utf-8")
        (watched / "newdir").mkdir()
        await watch_wait(pilot, lambda: {"made.txt", "newdir"} <= set(names(t.root)), what="the creations")
        os.replace(watched / "a" / "x.txt", watched / "b" / "x.txt")
        await watch_wait(pilot, lambda: "x.txt" not in names(t._node_for(watched / "a"))
                       and "x.txt" in names(t._node_for(watched / "b")), what="the move on both sides")
        (watched / "made.txt").rename(watched / "renamed.txt")
        await watch_wait(pilot, lambda: "renamed.txt" in names(t.root) and "made.txt" not in names(t.root),
                       what="the rename")
        shutil.rmtree(watched / "newdir")
        await watch_wait(pilot, lambda: "newdir" not in names(t.root), what="the deletion")


@needs_watchdog
async def test_the_tree_keeps_its_place(watched):
    for i in range(40):
        (watched / f"file{i:02}.txt").write_text("", encoding="utf-8")
    app = Desk(watched)
    async with app.run_test(size=(100, 20)) as pilot:
        t = await watching(pilot, app)
        await opened(pilot, t, watched / "a")
        t.move_cursor(t._node_for(watched / "file30.txt"))
        await watch_wait(pilot, lambda: t.scroll_offset.y > 0, what="the scroll")
        await pilot.pause(0.2)
        y, line = t.scroll_offset.y, t.cursor_line
        (watched / "file99.txt").write_text("", encoding="utf-8")  # below: nothing should move
        await watch_wait(pilot, lambda: "file99.txt" in names(t.root), what="the new file")
        await pilot.pause(0.2)
        assert t.selected_path == watched / "file30.txt" and t.cursor_line == line and t.scroll_offset.y == y
        assert t._node_for(watched / "a").is_expanded  # what was open stays open


@needs_watchdog
async def test_watches_follow_folding_and_closed_folders_load_fresh(watched):
    app = Desk(watched)
    async with app.run_test(size=(100, 30)) as pilot:
        t = await watching(pilot, app)
        a = await opened(pilot, t, watched / "a")
        a.collapse()
        await watch_wait(pilot, lambda: t.watcher.folders == {watched}, what="the closed folder unwatched")
        (watched / "a" / "while-closed.txt").write_text("", encoding="utf-8")
        await opened(pilot, t, watched / "a")
        await watch_wait(pilot, lambda: "while-closed.txt" in names(t._node_for(watched / "a")),
                       what="read again when it opened")


@needs_watchdog
async def test_a_deleted_open_folder_and_the_editors_are_left_alone(watched):
    x = watched / "a" / "x.txt"
    app = Desk(watched, (x,))
    async with app.run_test(size=(100, 30)) as pilot:
        t = await watching(pilot, app)
        await opened(pilot, t, watched / "a")
        await opened(pilot, t, watched / "a" / "deep")
        editor = app.editors()[0].editor
        editor.insert("unsaved ")
        x.write_text("changed outside", encoding="utf-8")
        shutil.rmtree(watched / "a" / "deep")
        await watch_wait(pilot, lambda: "deep" not in names(t._node_for(watched / "a")), what="the deleted folder gone")
        await watch_wait(pilot, lambda: watched / "a" / "deep" not in t.watcher.folders, what="its watch dropped")
        assert editor.text == "unsaved x"  # the editor is never reloaded from the disk


@needs_watchdog
async def test_closing_the_window_stops_the_watcher(watched):
    app = Desk(watched)
    async with app.run_test(size=(100, 30)) as pilot:
        t = await watching(pilot, app)
        watcher = t.watcher
        app.explorer_window().close()
        await watch_wait(pilot, lambda: watcher.stopped and t.watcher is None, what="the watcher stopped")


async def test_ctrl_r_still_refreshes_without_a_watcher(watched):
    app = Desk(watched, explorer=UnwatchedWindow)
    async with app.run_test(size=(100, 30)) as pilot:
        t = await ready(pilot, app)
        assert t.watcher is None
        (watched / "manual.txt").write_text("", encoding="utf-8")
        await pilot.pause(0.3)
        assert "manual.txt" not in names(t.root)
        await pilot.press("ctrl+r")
        await watch_wait(pilot, lambda: "manual.txt" in names(t.root), what="Ctrl+R's refresh")
        assert app.done == ["refresh"]


@needs_watchdog
async def test_a_filter_survives_outside_changes(watched):
    app = Desk(watched)
    async with app.run_test(size=(100, 30)) as pilot:
        t = await watching(pilot, app)
        await pilot.press(*"txt")
        await watch_wait(pilot, lambda: t.filter_text == "txt", what="the filter")
        (watched / "other.txt").write_text("", encoding="utf-8")
        await watch_wait(pilot, lambda: "other.txt" in names(t.root), what="the new file under the filter")
        assert t.filter_text == "txt"


async def test_a_folder_closed_or_reloaded_while_it_is_read(watched, monkeypatch):
    gate, reading = threading.Event(), threading.Event()
    real = explorer_mod.disk_entries

    def slow(folder, shown):  # the disk is slow: the tree changes while it is read
        reading.set()
        gate.wait(5)
        return real(folder, shown)

    app = Desk(watched, explorer=OutlineWindow)
    async with app.run_test(size=(100, 30)) as pilot:
        t = await ready(pilot, app)
        await opened(pilot, t, watched / "a")
        monkeypatch.setattr(explorer_mod, "disk_entries", slow)
        reloads = []
        original = t.reload_node
        monkeypatch.setattr(t, "reload_node", lambda node: (reloads.append(node.data.path), original(node))[1])

        # 1. the folder closes while its listing is read: nothing is reloaded, nothing fails
        (watched / "a" / "one.txt").write_text("", encoding="utf-8")
        refresh = asyncio.ensure_future(t._refresh_folders([watched / "a"]))
        await watch_wait(pilot, reading.is_set, what="the listing read")
        t._node_for(watched / "a").collapse()
        gate.set()
        await asyncio.wait_for(refresh, LIMIT)
        assert watched / "a" not in reloads

        # 2. the folder is reloaded while its listing is read: shown once, no duplicates
        reading.clear()
        gate.clear()
        await opened(pilot, t, watched / "a")
        (watched / "a" / "two.txt").write_text("", encoding="utf-8")
        refresh = asyncio.ensure_future(t._refresh_folders([watched / "a"]))
        await watch_wait(pilot, reading.is_set, what="the listing read")
        await t.reload_node(t._node_for(watched / "a"))  # the tree changes under the worker
        gate.set()
        await asyncio.wait_for(refresh, LIMIT)
        await watch_wait(pilot, lambda: "two.txt" in names(t._node_for(watched / "a")), what="the new file")
        shown = names(t._node_for(watched / "a"))
        assert shown.count("two.txt") == 1 and shown.count("one.txt") == 1


# ---------------------------------------------------------------- the language
async def test_the_explorer_speaks_the_framework_language(tmp_path):
    root = project(tmp_path)
    app = Desk(root)
    i18n.use("es")
    try:
        async with app.run_test(size=(100, 30)) as pilot:
            await ready(pilot, app)
            tree = await on_tree(pilot, app, root / "page.tpl")
            assert tree.hint() == "Ins nuevo archivo · F7 carpeta · F2 renombrar · Supr eliminar · Alt+F10 menú"
            await pilot.press("delete")
            await watch_wait(pilot, lambda: dialog_ready(app), what="the question")
            assert message(app) == "¿Eliminar page.tpl?"
            await pilot.press("escape")
            await watch_wait(pilot, lambda: not isinstance(app.screen, DialogScreen), what="the answer")
            await on_tree(pilot, app, root / "parts")
            await pilot.press("delete")
            await watch_wait(pilot, lambda: dialog_ready(app), what="the question")
            assert message(app) == "¿Eliminar la carpeta parts y el 1 elemento que contiene?"
            assert local_menu(True).items[0].name == "~A~brir"
    finally:
        i18n.use("en")


async def test_a_folder_opened_is_watched_even_when_the_update_ran_first(tmp_path):
    """The watched set is asked for when a folder opens, and Textual marks the folder loaded only afterwards:
    an update that runs in between leaves it out, and an empty folder is never populated to ask again."""
    root = tmp_path / "p"
    (root / "empty").mkdir(parents=True)
    app = Desk(root, explorer=OutlineWindow)  # a stand-in watcher: the folders it is given
    async with app.run_test(size=(100, 30)) as pilot:
        tree = await ready(pilot, app)
        node = tree._node_for(root / "empty")
        assert node is not None and not node.data.loaded
        node._expanded = True  # opened: Textual's handler has not queued it yet
        tree.watcher.set_folders(tree.watched_folders())  # the expansion's update, run in between: not loaded
        assert root / "empty" not in tree.watcher.folders
        tree._add_to_load_queue(node)  # Textual's handler: loaded now
        await wait_for(pilot, lambda: root / "empty" in tree.watcher.folders, what="the empty folder watched")
