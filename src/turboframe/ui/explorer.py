# SPDX-License-Identifier: GPL-3.0-or-later
# Adapted from divengine/divide, src/divide/ui/windows.py (FileEntry, MemberEntry, MEMBERS_MAX_BYTES,
# shown_entries, disk_entries, ProjectTree, find_in_project, ProjectWindow),
# 44f714b131395d3528155268cfb4ebc6fb877e01, and src/divide/ui/explorer.py (local_menu, _bad_name, ExplorerMixin),
# 2ead023d1c25a2e59441f83aa1a0688380fcc153; and divengine/turbodoo, src/turbodoo/tui/explorer.py (ExplorerTree,
# ExplorerWindow), 7de5bc78b56da688133e04ee2d4700bcc15afea1, and src/turbodoo/tui/explorer_ops.py (ExplorerMixin),
# d3e92f8d8683ce493726d0947dcc60ef7f07119b, both adapted from divide at ecad7e0;
# changes: divide's tree (folder watching, the reload fixes of divide#16, the deep filter) with turbodoo's fixes
# merged (members skipped where a path is looked for, every unfolded node of a file refreshed, Space, the theme
# repainted, members filtered by their label, its hidden suffixes, a window that zooms and is not tiled, a delete
# that refuses the open folder and warns about unsaved windows, its text translated); what a file unfolds into, a
# folder's mark, the hidden names and the watcher are hooks of the tree, the application's parts hooks of the
# mixin, with defaults; the git marks' colours a class attribute; the commands in TurboFrame's range; plurals
# with ngettext; the outlines, Div includes, data files, breakpoints, Odoo addons and RAD stay in the apps.
"""The file explorer: the open folder as a tree, its file operations, and files that unfold into their members.

``ExplorerTree`` is a Textual ``DirectoryTree`` in Turbo Vision's style:

- Enter (or a double click) on a file opens it; on a folder, opens or closes it. A click puts the bar on a file.
- Right (or Space, or a click on the arrow) unfolds a folder, or a file that has members (its classes, methods,
  headings: the application says which); Left folds it, or goes up. Enter on a member opens its file there.
- Typing filters the tree (Backspace, Esc), in the whole folder: folders never opened are read for a match.
- Ins new file, F7 new folder, F2 rename, Del delete, Ctrl+X / Ctrl+C / Ctrl+V cut, copy, paste, Ctrl+R refresh,
  Alt+F10 or a right click the local menu (``turboframe.ui.localmenu``). A file or a folder dragged onto a
  folder moves there, after asking.
- The folders shown open are watched for changes made outside the application (``turboframe.watch``, with
  watchdog): only a folder whose entries changed is read again, and the bar and the scroll stay where they were.
- Git's state of each file (``set_git``, from ``turboframe.git.marks``) is drawn beside its name.

What a file unfolds into is the application's: an ``ExplorerTree`` subclass says which files unfold
(``unfolds``), their members (``members``), a member's label (``member_label``), a folder's mark
(``folder_mark``), the names it hides (``HIDDEN_NAMES``, ``HIDDEN_SUFFIXES``) and what watches the folders
(``watcher_factory``). A member is any object with ``children`` (its own members) and, to be told apart when the
file is read again, a ``key``; the default ``go_to_member`` selects its ``start`` to ``end`` offsets.

``ExplorerWindow`` holds the tree (``TREE``, the class). ``ExplorerMixin`` is the application's side: it does
the operations the tree asks for, and nothing is created, moved or deleted outside the open folder; open
editors follow a renamed or moved file, and a file with unsaved changes is never replaced or closed by an
operation. Its hooks (the folder, the editors, opening a file...) have defaults for ``turboframe.ui.editor``.
"""

from __future__ import annotations

import asyncio
import importlib.util
import shutil
import threading
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from rich.style import Style
from rich.text import Text
from textual import events, work
from textual.app import ComposeResult
from textual.await_complete import AwaitComplete
from textual.binding import Binding
from textual.message import Message
from textual.widgets import DirectoryTree
from textual.widgets._directory_tree import DirEntry
from textual.widgets._tree import TOGGLE_STYLE
from textual.widgets.text_area import Selection
from textual_vision.constants import Command, OptionFlag, WindowFlag
from textual_vision.events import CommandMessage
from textual_vision.group import TVViewMixin
from textual_vision.menus import Menu, MenuItem, Separator

from turboframe import files, workspace
from turboframe.files import FileProblem, read_source
from turboframe.i18n import N_, _, ngettext
from turboframe.ui import icons as icons_mod
from turboframe.ui import themes
from turboframe.ui.desktop import FRAMEWORK_COMMANDS
from turboframe.ui.dialogs import InputDialog, confirm, information
from turboframe.ui.editor import EditorWindow
from turboframe.ui.filter import Filtered, FilteredTree
from turboframe.ui.localmenu import LocalMenu
from turboframe.ui.windows import TVWindow

__all__ = ["CM_TREE_OPEN", "CM_TREE_NEW_FILE", "CM_TREE_NEW_FOLDER", "CM_TREE_RENAME", "CM_TREE_DELETE",
           "CM_TREE_REFRESH", "CM_TREE_CUT", "CM_TREE_COPY", "CM_TREE_PASTE", "CM_TREE_MOVE", "LOCAL_ACTIONS",
           "TREE_HINT", "MEMBERS_MAX_BYTES", "GIT_COLOURS", "FileEntry", "MemberEntry", "shown_entries",
           "disk_entries", "find_in_tree", "default_watcher_factory", "ExplorerTree", "ProjectTree",
           "ExplorerWindow", "local_menu", "bad_name", "ExplorerMixin"]

# TurboFrame's commands, in its range (turboframe.ui.desktop.FRAMEWORK_COMMANDS): an application's never clash.
CM_TREE_OPEN = FRAMEWORK_COMMANDS[2]
CM_TREE_NEW_FILE = FRAMEWORK_COMMANDS[3]
CM_TREE_NEW_FOLDER = FRAMEWORK_COMMANDS[4]
CM_TREE_RENAME = FRAMEWORK_COMMANDS[5]
CM_TREE_DELETE = FRAMEWORK_COMMANDS[6]
CM_TREE_REFRESH = FRAMEWORK_COMMANDS[7]
CM_TREE_CUT = FRAMEWORK_COMMANDS[8]
CM_TREE_COPY = FRAMEWORK_COMMANDS[9]
CM_TREE_PASTE = FRAMEWORK_COMMANDS[10]
CM_TREE_MOVE = FRAMEWORK_COMMANDS[11]

LOCAL_ACTIONS = {
    CM_TREE_OPEN: "open",
    CM_TREE_NEW_FILE: "new_file",
    CM_TREE_NEW_FOLDER: "new_folder",
    CM_TREE_RENAME: "rename",
    CM_TREE_DELETE: "delete",
    CM_TREE_REFRESH: "refresh",
    CM_TREE_CUT: "cut",
    CM_TREE_COPY: "copy",
    CM_TREE_PASTE: "paste",
    CM_TREE_MOVE: "move",
}

TREE_HINT = N_('Ins new file · F7 folder · F2 rename · Del delete · Alt+F10 menu')  # a msgid: show _(TREE_HINT)
MEMBERS_MAX_BYTES = 2_000_000  # a bigger file unfolds into nothing
# git's letter of a changed file, as a colour slot (turboframe.ui.themes); "M" also marks a folder holding changes
GIT_COLOURS = {"M": "yellow", "A": "lightgreen", "D": "lightred", "R": "lightcyan", "C": "lightcyan", "T": "yellow",
               "U": "lightmagenta", "?": "lightgray"}


@dataclass
class FileEntry(DirEntry):
    """A file the explorer can unfold into its members."""


@dataclass
class MemberEntry(DirEntry):
    """A part of a file (a class, a method, a heading...): ``path`` is the file."""

    member: Any = None


def shown_entries(node) -> frozenset[tuple[str, bool]]:
    """What a folder's node shows, as (name, is a folder) pairs: read on the UI thread, a snapshot."""
    return frozenset((c.data.path.name, bool(c.allow_expand) and type(c.data) is DirEntry)
                     for c in list(node.children) if c.data is not None)


def disk_entries(folder: Path, shown: Callable[[Path], bool]) -> frozenset[tuple[str, bool]] | None:
    """What ``folder`` holds as the tree would show it (``shown``: the entries it keeps), or None when it is gone
    or unreadable. Disk only, nothing of the UI: it runs in a worker thread."""
    try:
        entries = list(folder.iterdir())
    except OSError:
        return None
    out = set()
    for path in entries:
        if not shown(path):
            continue
        try:
            is_folder = path.is_dir()
        except OSError:
            is_folder = False
        out.add((path.name, is_folder))
    return frozenset(out)


def find_in_tree(root: Path, query: str, shown: Callable[[Path], bool], limit: int = 300,
                 budget: int = 50000) -> list[Path]:
    """The files and folders under ``root`` whose name holds ``query`` (case ignored), as the tree shows them
    (``shown``): at most ``limit``, after looking at ``budget`` entries at most."""
    query = query.lower()
    found: list[Path] = []
    seen = 0
    for folder, dirs, names in workspace.walk(root, everything=True):  # (a hosted workspace's through its VFS)
        dirs[:] = sorted(d for d in dirs if shown(folder / d))
        for name in (*dirs, *sorted(names)):
            seen += 1
            if query in name.lower() and shown(folder / name):
                found.append(folder / name)
                if len(found) >= limit:
                    return found
        if seen >= budget:
            break
    return found


def default_watcher_factory():
    """``turboframe.watch.FolderWatcher`` when watchdog is installed (the ``watch`` extra), else None."""
    if importlib.util.find_spec("watchdog") is None:
        return None
    from turboframe.watch import FolderWatcher
    return FolderWatcher


class ExplorerTree(FilteredTree, DirectoryTree, TVViewMixin):
    """The open folder: Ins new file, F7 new folder, F2 rename, Del delete, Ctrl+R refresh, Alt+F10 (or a right
    click) the local menu; Ctrl+X cuts, Ctrl+C copies, Ctrl+V pastes in the folder under the bar, Esc forgets
    what was cut; a file or a folder dragged onto a folder moves there (the application asks first).

    The application's parts are hooks: ``unfolds``, ``members``, ``member_label``, ``folder_mark``,
    ``forget_folder_marks``, ``HIDDEN_NAMES``, ``HIDDEN_SUFFIXES`` and ``watcher_factory`` (a callable taking
    ``on_change`` and ``on_error``, as ``FolderWatcher``; None: the folders are not watched, Ctrl+R refreshes).
    """

    PATH = staticmethod(workspace.path)  # Textual's: a hosted session's tree shows the workspace (virtual paths)
    HIDDEN_NAMES: frozenset[str] = files.HIDDEN_NAMES
    HIDDEN_SUFFIXES: tuple[str, ...] = (*files.HIDDEN_SUFFIXES, ".swp", ".egg-info")
    GIT_COLOURS: dict[str, str] = GIT_COLOURS
    watcher_factory: Callable[..., Any] | None = default_watcher_factory()

    # Single-width glyphs: Textual's default icons are emoji, two cells wide and not in Turbo Vision's style.
    ICON_NODE = "► "  # Turbo Vision's own (CP437)
    ICON_NODE_EXPANDED = "▼ "
    ICON_FILE = "  "
    BINDINGS = [
        Binding("insert", "request('new_file')", "New file", show=False),
        Binding("f7", "request('new_folder')", "New folder", show=False),
        Binding("f2", "request('rename')", "Rename", show=False),
        Binding("delete", "request('delete')", "Delete", show=False),
        Binding("ctrl+r", "request('refresh')", "Refresh", show=False),
        Binding("ctrl+x", "request('cut')", "Cut", show=False),
        Binding("ctrl+c", "request('copy')", "Copy", show=False),
        Binding("ctrl+v", "request('paste')", "Paste", show=False),
        Binding("alt+f10,shift+f10", "request('menu')", "Local menu", show=False),
        Binding("right", "unfold", "Unfold", show=False),
        Binding("left", "fold", "Fold", show=False),
        Binding("space", "toggle_node", "Fold or unfold", show=False),
    ]
    DEFAULT_CSS = """
    ExplorerTree {
        background: $window-content-background;
        color: $foreground;
        scrollbar-size: 1 1;
        scrollbar-background: $secondary;
        scrollbar-color: $background;
        scrollbar-corner-color: $secondary;
        padding: 0;
    }
    ExplorerTree > .directory-tree--folder { color: $warning; text-style: none; }
    ExplorerTree > .directory-tree--extension { text-style: none; }
    ExplorerTree > .directory-tree--hidden { color: $secondary; }
    ExplorerTree > .tree--guides, ExplorerTree > .tree--guides-hover, ExplorerTree > .tree--guides-selected {
        color: $secondary;
    }
    ExplorerTree > .tree--cursor, ExplorerTree:focus > .tree--cursor {
        color: $text; background: $secondary; text-style: none;
    }
    ExplorerTree > .tree--highlight, ExplorerTree > .tree--highlight-line { background: $window-content-background; }
    """

    class Request(Message):
        """The user asked for a file operation (the application does it)."""

        def __init__(self, tree: "ExplorerTree", action: str, screen_at: tuple[int, int] | None = None) -> None:
            super().__init__()
            self.tree, self.action, self.screen_at = tree, action, screen_at

    class Drop(Message):
        """A file or a folder dragged onto a folder (the application asks, then moves it)."""

        def __init__(self, tree: "ExplorerTree", source: Path, folder: Path) -> None:
            super().__init__()
            self.tree, self.source, self.folder = tree, source, folder

    class MemberSelected(Message):
        """Enter on a member: its file opens there."""

        def __init__(self, tree: "ExplorerTree", path: Path, member: Any) -> None:
            super().__init__()
            self.tree, self.path, self.member = tree, path, member

    def __init__(self, path: str | Path, *, icons: str = icons_mod.PLAIN, **kwargs) -> None:
        super().__init__(path, **kwargs)
        self.tv_options = OptionFlag.SELECTABLE
        self.icons = icons
        self.auto_expand = False  # Enter opens a file; a folder toggles in _on_tree_node_selected
        self.clipboard: tuple[Path, bool] | None = None  # (path, cut): what Ctrl+V pastes
        self._press = None  # (node, y) of a button-1 press: a drag once the mouse moves a row
        self._drag = None  # the node dragged
        self._drop = None  # the folder node it would go into
        self._swallow_click = False  # the click that ends a drag opens nothing
        self._renewed: dict[int, tuple] = {}  # id(old node) -> (old, new): the last folder filled again
        self._reveals = 0
        # git: a changed file's letter, the folders holding changes, what git ignores (turboframe.git.marks)
        self.git_files: dict[Path, str] = {}
        self.git_folders: set[Path] = set()
        self.git_ignored: set[Path] = set()
        # changes made outside the application: the open folders are watched
        self.watcher = None
        self.watch_problem: str | None = None  # why a folder is not watched (said once)
        self._watch_update_due = False

    # ---------------------------------------------------------- the application's hooks
    @classmethod
    def shown(cls, path: Path) -> bool:
        """The tree shows ``path`` (``HIDDEN_NAMES`` and ``HIDDEN_SUFFIXES`` are left out). Called from threads
        too: it looks at the name only."""
        return path.name not in cls.HIDDEN_NAMES and not path.name.endswith(cls.HIDDEN_SUFFIXES)

    def unfolds(self, path: Path) -> bool:
        """``path`` (a file) unfolds into its members. None does by default."""
        return False

    def members(self, path: Path, text: str) -> list:
        """The members of ``path``, whose text (from its editor, unsaved changes included, or from the disk) is
        ``text``. None by default."""
        return []

    def member_label(self, member: Any) -> Text:
        """A member's row: its ``label`` (or ``text``) by default."""
        label = getattr(member, "label", None)
        if label is None:
            label = getattr(member, "text", None)
        label = member if label is None else label
        return label.copy() if isinstance(label, Text) else Text(str(label))

    def folder_mark(self, path: Path) -> Text | str | None:
        """What follows a folder's name (an addon's version, for example), or None. None by default."""
        return None

    def forget_folder_marks(self) -> None:
        """The tree is read again: marks kept for folders may be stale."""

    def member_text(self, path: Path) -> str | None:
        """The text whose members ``path`` unfolds into: its editor's (``app.editors()``), else the file's when it
        is text of at most ``MEMBERS_MAX_BYTES`` (None: no members)."""
        editors = getattr(self.app, "editors", None)
        for window in (editors() if editors is not None else []):
            if getattr(window, "path", None) == path:
                return window.editor.text
        try:
            if path.stat().st_size > MEMBERS_MAX_BYTES:
                return None
            window_class = getattr(self.app, "EDITOR_WINDOW", None)  # its editors' text: LF or as on disk
            return read_source(path, lf=bool(getattr(window_class, "LF", False))).text
        except (OSError, FileProblem):
            return None

    def hint(self) -> str:
        """The status line's text while the tree has the focus."""
        return _(TREE_HINT)

    # ---------------------------------------------------------- outside changes
    def on_mount(self) -> None:
        self.app.theme_changed_signal.subscribe(self, lambda _theme: self._repaint())
        factory = type(self).watcher_factory
        if factory is None:
            return
        self.watcher = factory(self._changed_elsewhere, self._watch_refused)
        self.watch_update()

    def on_unmount(self) -> None:
        self.stop_watching()

    def stop_watching(self) -> None:
        watcher, self.watcher = self.watcher, None
        if watcher is not None:
            watcher.stop()

    def watched_folders(self) -> list[Path]:
        """The folder and each folder shown open, shallow ones first (they come first under the limit): what is
        watched, each alone. Closed folders are read when they open."""
        out = [self.PATH(self.path)]
        queue = list(self.root.children)
        while queue:
            node = queue.pop(0)
            if type(node.data) is DirEntry and node.allow_expand and node.is_expanded and node.data.loaded:
                out.append(node.data.path)
                queue.extend(node.children)
        return out

    def watch_update(self) -> None:
        """The watched folders follow the open ones (after the tree changed: once per refresh)."""
        if self.watcher is None or self._watch_update_due:
            return
        self._watch_update_due = True

        def update() -> None:
            self._watch_update_due = False
            if self.watcher is not None and self.is_attached:
                self.watcher.set_folders(self._real_folders(self.watched_folders()))

        self.call_after_refresh(update)

    @staticmethod
    def _real_folders(folders: list[Path]) -> list[Path]:
        """What the watcher watches: the folders themselves natively, their real paths in a hosted workspace
        (after the VFS checked them; the changes it reports are mapped back, ``_refresh_folders``)."""
        out = []
        for folder in folders:
            try:
                out.append(workspace.real(folder))
            except OSError:
                continue
        return out

    def _changed_elsewhere(self, batch) -> None:  # watchdog's or the timer's thread: nothing of the UI here
        try:
            self.app.call_from_thread(self._apply_changes, batch)
        except RuntimeError:  # the app has stopped
            pass

    def _watch_refused(self, folder: Path, why: str) -> None:  # watchdog's or the caller's thread
        def say() -> None:
            self.watch_problem = f"{folder}: {why}"
            if self.is_attached:
                self.app.notify(_("Not watched for outside changes: {name} ({why}). Ctrl+R refreshes.").format(
                    name=folder.name or str(folder), why=why), severity="warning", timeout=6)
        try:
            if threading.current_thread() is threading.main_thread():
                say()
            else:
                self.app.call_from_thread(say)
        except RuntimeError:
            pass

    def _apply_changes(self, batch) -> None:
        """The UI thread: the folders that changed outside the application, read again (only those, and only
        when what they hold is not what is shown)."""
        watcher = self.watcher
        if watcher is None or not watcher.is_current(batch) or not self.is_attached:
            return  # a stale batch: another folder, folders changed since, the window closed
        self.run_worker(self._refresh_folders(batch.folders), group="explorer-watch")

    async def _refresh_folders(self, folders) -> None:
        root = self.PATH(self.path)
        kept: list[Path] = []
        mapped = []
        for folder in folders:  # the watcher's real paths, as the tree names them
            try:
                mapped.append(workspace.path(folder))
            except OSError:
                continue
        for folder in sorted(mapped, key=lambda p: len(p.parts)):
            if not any(k == folder or k in folder.parents for k in kept):
                kept.append(folder)  # an ancestor read again reads its open folders too
        for folder in kept:
            if not self.is_attached or self.watcher is None:
                return
            node = self._open_node(folder, root)
            if node is None:
                continue
            on_disk = await asyncio.to_thread(disk_entries, folder, self.shown)  # the disk, off the UI thread
            # compared with the tree only once a reload at work (Ctrl+R, another notice) has ended: a folder half
            # rebuilt never matches the disk, and reloading it again then would throw away the files and members
            # that reload unfolds again (divide#16). Not held while reloading below: reload_node runs in a task of
            # its own, which takes the same lock.
            async with self.lock:
                node = self._open_node(folder, root)  # the tree as it is now: it may have changed meanwhile
                shown = None if node is None else shown_entries(node)
            if node is None or (on_disk is not None and on_disk == shown):
                continue  # gone or closed since, or already showing what the folder holds
            y = self.scroll_offset.y
            await self.reload_node(node)
            if self.is_attached:
                self._keep_scroll(y)
        self.watch_update()

    def _open_node(self, folder: Path, root: Path):
        """The node of ``folder`` if it is in the tree and open (the UI thread), else None."""
        if not self.is_attached:
            return None
        node = self.root if folder == root else self._node_for(folder)
        if node is None or (node is not self.root and not (node.is_expanded and type(node.data) is DirEntry)):
            return None
        return node

    def _keep_scroll(self, y: float) -> None:
        """No jump: the rows stay where they were (once the tree has its new size), unless the bar would leave
        the view."""
        def back() -> None:
            if not self.is_attached:
                return
            cursor = self.cursor_line
            height = self.scrollable_content_region.height or self.size.height
            if cursor < 0 or y <= cursor < y + height:
                self.scroll_to(y=y, animate=False, immediate=True)

        back()
        self.call_after_refresh(back)

    # ---------------------------------------------------------- labels
    def _repaint(self) -> None:
        self._invalidate()
        self.refresh()

    def set_clipboard(self, path: Path | None, cut: bool = False) -> None:
        """What Ctrl+V pastes (None: nothing); a cut one is drawn dim."""
        self.clipboard = (path, cut) if path is not None else None
        self._repaint()

    def set_icons(self, mode: str) -> None:
        """``turboframe.ui.icons.PLAIN`` or ``MARKS`` (a file's mark where a folder has its arrow)."""
        if mode != self.icons:
            self.icons = mode
            self._repaint()

    def set_git(self, files: dict[Path, str], folders: set[Path], ignored: set[Path]) -> None:
        """What git says of the files (``turboframe.git.marks``): drawn beside their names."""
        if (files, folders, ignored) != (self.git_files, self.git_folders, self.git_ignored):
            self.git_files, self.git_folders, self.git_ignored = files, folders, ignored
            self._repaint()

    def filter_paths(self, paths):
        return [p for p in paths if self.shown(p)]

    def filter_text_of(self, node) -> str:
        data = node.data
        if isinstance(data, MemberEntry) and data.member is not None:
            return self.member_label(data.member).plain
        return data.path.name if data is not None else str(node.label)

    def render_label(self, node, base_style, style):
        text = self._label(node, base_style, style)
        data = node.data
        if data is not None and not isinstance(data, MemberEntry):
            bar = style if self.cursor_node is node else Style()
            if self.clipboard is not None and self.clipboard[1] and data.path == self.clipboard[0]:
                text.stylize(Style(dim=True))  # cut: it goes where Ctrl+V says
            if node is self._drop:
                text.stylize(Style(reverse=True))  # where a drag would drop it
            if self.git_files or self.git_folders or self.git_ignored:
                self._git_mark(text, data.path, bar)
            if type(data) is DirEntry and node.allow_expand and node is not self.root:
                mark = self.folder_mark(data.path)
                if mark:
                    mark = Text(mark) if isinstance(mark, str) else mark.copy()
                    mark.stylize(bar)
                    text.append(" ")
                    text.append_text(mark)
        return text

    def _git_mark(self, text: Text, path: Path, bar: Style) -> None:
        """M, A, ?... after a changed file's name, • after a folder that holds changes; what git ignores, dimmed."""
        palette = themes.current()
        code = self.git_files.get(path)
        if code is not None:
            colour = palette.hex(self.GIT_COLOURS.get(code, "white"))
            text.append(f" {code}", Style(color=colour, bold=True) + bar)
        elif path in self.git_folders:
            text.append(" •", Style(color=palette.hex(self.GIT_COLOURS["M"]), bold=True) + bar)
        elif path in self.git_ignored or any(p in self.git_ignored for p in path.parents):
            text.stylize(Style(dim=True))

    def _label(self, node, base_style, style):
        data = node.data
        if isinstance(data, MemberEntry) and data.member is not None:
            label = self.member_label(data.member)
            if self.cursor_node is node:
                label.stylize(style)  # the bar: one colour from end to end
            prefix = (self.ICON_NODE_EXPANDED if node.is_expanded else self.ICON_NODE) if node._allow_expand else "  "
            return Text.assemble((prefix, base_style), label)
        if isinstance(data, FileEntry):
            # a file that unfolds: drawn as a file, its arrow where files have their mark
            node._allow_expand = False
            try:
                text = super().render_label(node, base_style, style)
            finally:
                node._allow_expand = True
            if not self.is_mounted:
                return text
            arrow = (self.ICON_NODE_EXPANDED if node.is_expanded else self.ICON_NODE)[0]
            colour = None
            if self.icons == icons_mod.MARKS:  # folded, its mark (a click on it unfolds); unfolded, its arrow
                mark, colour = icons_mod.mark_for(data.path)
                arrow = arrow if node.is_expanded else mark
            return Text.assemble((arrow, base_style + TOGGLE_STYLE + Style(color=colour) + style), text[1:])
        text = super().render_label(node, base_style, style)
        if self.icons != icons_mod.MARKS or data is None or node._allow_expand or not self.is_mounted:
            return text
        # the file's mark in the blank cell where a folder has its arrow: the same width
        mark, colour = icons_mod.mark_for(data.path)
        return Text.assemble((mark, base_style + Style(color=colour) + style), text[1:])

    # ---------------------------------------------------------- members
    def _populate_node(self, node, content) -> None:
        if isinstance(node.data, FileEntry):  # reloaded while unfolded: its members again
            self.fill_members(node)
            return
        if isinstance(node.data, MemberEntry):  # a reload reopens it as if it were a folder: it keeps its own
            node.expand()
            return
        # the bar on one of its entries stays on it: the loader may fill a folder again after the bar was put
        # there (a reveal, a move), and its nodes are new ones
        selected = self.selected_path
        here = node.data.path if node.data is not None else self.PATH(self.path)
        keep = selected is not None and selected.parent == here
        old = {c.data.path: c for c in node.children if c.data is not None}
        node.remove_children()
        again = None
        renewed: dict[int, tuple] = {}
        for path in content:
            folder = self._safe_is_dir(path)
            unfolds = not folder and self.unfolds(path)
            child = node.add(path.name, data=FileEntry(path) if unfolds else DirEntry(path),
                             allow_expand=folder or unfolds)
            if path in old:  # the bar was elsewhere: the loader's late move back is not followed
                renewed[id(old[path])] = (old[path], child if keep else None)
            if keep and path == selected:
                again = child
        self._renewed = renewed
        node.expand()
        self.watch_update()
        if again is not None:
            self._clear_line_cache()
            _lines = self._tree_lines
            if again._line >= 0:
                self.move_cursor(again, animate=False)

    def move_cursor(self, node, animate: bool = False) -> None:
        # Textual's loader puts the bar back on the node it was on before it filled the folder again; that node
        # is gone then: its new one takes the bar instead
        if node is not None and self._tree_nodes.get(node.id) is not node:  # a node no longer in the tree
            pair = self._renewed.get(id(node))
            if pair is None or pair[0] is not node or pair[1] is None:
                return  # gone, or the bar has gone to another folder since: it stays where it is
            node = pair[1]
            self._clear_line_cache()
            _lines = self._tree_lines
        super().move_cursor(node, animate=animate)

    def fill_members(self, node) -> None:
        """The members of the file of ``node`` (``member_text``, then ``members``); those unfolded stay so."""
        path = node.data.path
        opened: set[tuple] = set()
        stack = [(child, ()) for child in node.children]
        while stack:
            child, above = stack.pop()
            if isinstance(child.data, MemberEntry) and child.data.member is not None:
                here = above + (self._member_key(child.data.member),)
                if child.is_expanded:
                    opened.add(here)
                    stack.extend((c, here) for c in child.children)
        node.remove_children()
        text = self.member_text(path)
        members = self.members(path, text) if text is not None else []
        node.data.loaded = True
        self._add_members(node, members or [], path, opened, ())

    def _member_key(self, member: Any):
        key = getattr(member, "key", None)
        return key if key is not None else self.member_label(member).plain

    def _add_members(self, parent, members, path, opened, above) -> None:
        for member in members:
            here = above + (self._member_key(member),)
            children = list(getattr(member, "children", None) or [])
            child = parent.add(self.member_label(member).plain, data=MemberEntry(path, member=member),
                               allow_expand=bool(children),
                               expand=here in opened or len(members) == 1)  # a lone class opens at once
            self._add_members(child, children, path, opened, here)

    def refresh_members(self, path: Path | None) -> None:
        """``path`` changed (saved, or edited in its editor): every unfolded node of it shows its members as they
        are now."""
        unfolded = [node for node in list(self._tree_nodes.values())  # filling a node changes the tree
                    if isinstance(node.data, FileEntry) and node.data.path == path and node.is_expanded]
        for node in unfolded:
            self.fill_members(node)

    def on_tree_node_collapsed(self, event) -> None:
        self.watch_update()

    def _add_to_load_queue(self, node):
        """A folder is read for the first time: it is marked loaded now, so the watched folders follow it. The
        update the expansion asks for may run before this (a slow machine), and an empty folder is never
        populated, so nothing else would add it: changes in it would go unseen."""
        done = super()._add_to_load_queue(node)
        self.watch_update()
        return done

    async def _on_tree_node_expanded(self, event) -> None:
        data = event.node.data
        if (type(data) is DirEntry and data.loaded and self.watcher is not None
                and data.path not in self.watcher.folders):  # closed while things changed in it: read again if so
            self.run_worker(self._refresh_folders([data.path]), group="explorer-watch")
        self.watch_update()
        if isinstance(data, (FileEntry, MemberEntry)):
            event.stop()
            event.prevent_default()  # not DirectoryTree's: it would open the file
            if isinstance(data, FileEntry):
                self.fill_members(event.node)

    async def _on_tree_node_selected(self, event) -> None:
        data = event.node.data
        if isinstance(data, MemberEntry) and data.member is not None:
            event.stop()
            event.prevent_default()
            self.post_message(self.MemberSelected(self, data.path, data.member))
        elif data is not None and type(data) is DirEntry and event.node.allow_expand:
            event.stop()
            event.prevent_default()
            event.node.toggle()  # a folder opens and closes; Enter on a file opens the file only

    def action_unfold(self) -> None:
        """Right: a folder or a file opens (its files, its members); on an open one, to its first."""
        node = self.cursor_node
        if node is not None and node.allow_expand:
            if node.is_expanded and node.children:
                self.move_cursor(node.children[0])
            else:
                node.expand()

    def action_fold(self) -> None:
        """Left: an open folder or file closes; on anything else, to what holds it."""
        node = self.cursor_node
        if node is None:
            return
        if node.allow_expand and node.is_expanded:
            node.collapse()
        elif node.parent is not None and node.parent is not self.root:
            self.move_cursor(node.parent)

    def action_toggle_node(self) -> None:
        """Space: a folder or a file that unfolds opens or closes."""
        node = self.cursor_node
        if node is not None and node.allow_expand:
            node.toggle()

    @property
    def member(self):
        """The member under the bar, if the bar is on one."""
        node = self.cursor_node
        return node.data.member if node is not None and isinstance(node.data, MemberEntry) else None

    # ---------------------------------------------------------- the filter
    def apply_filter(self) -> None:
        super().apply_filter()
        if self.filter_text:
            self._load_matches(self.filter_text)

    @work(exclusive=True, group="explorer-filter")
    async def _load_matches(self, query: str) -> None:
        """The folders that hold a match, loaded (a folder loads when it opens: the filter looks in the whole
        folder, not only in what was opened)."""
        await asyncio.sleep(0.2)  # the next key is likely on its way
        root = self.PATH(self.path)
        found = await asyncio.to_thread(find_in_tree, root, query, self.shown)
        if query != self.filter_text:
            return
        for path in found:
            node = self.root
            for part in path.relative_to(root).parts[:-1]:
                if node.data is not None and not node.data.loaded:
                    await self._add_to_load_queue(node)
                node = next((c for c in node.children if c.data is not None and c.data.path.name == part
                             and not isinstance(c.data, MemberEntry)), None)
                if node is None:
                    break
            else:
                if node.data is not None and not node.data.loaded:
                    await self._add_to_load_queue(node)
        if query == self.filter_text:
            super().apply_filter()
            if self.filter_line is not None:
                self.filter_line.show()

    # ---------------------------------------------------------- requests and the mouse
    def watch_cursor_line(self, previous_line: int, line: int) -> None:
        super().watch_cursor_line(previous_line, line)
        hook = getattr(self.app, "explorer_cursor_moved", None) if self.is_attached else None
        if hook is not None:
            hook(self)

    def action_request(self, action: str) -> None:
        self.post_message(self.Request(self, action, self.cursor_screen_at() if action == "menu" else None))

    def on_key(self, event: events.Key) -> None:
        # before the filter's own (FilteredTree.on_key): Esc there empties the filter first
        if event.key != "escape" or self.filter_text:
            return
        if self._drag is not None:
            self._end_drag()
        elif self.clipboard is not None and self.clipboard[1]:
            self.set_clipboard(None)
        else:
            return
        event.stop()
        event.prevent_default()

    def on_paste(self, event: events.Paste) -> None:
        # Ctrl+V is taken by some terminals themselves, which send what their clipboard holds as a paste
        # instead of the key: that is Ctrl+V too
        if self.clipboard is not None:
            event.stop()
            event.prevent_default()
            self.action_request("paste")

    def on_mouse_down(self, event: events.MouseDown) -> None:
        self._swallow_click = False
        self._press = None
        if event.button == 3:
            event.stop()
            line = event.y + self.scroll_offset.y
            if 0 <= line < self.last_line + 1:
                self.cursor_line = line
            self.post_message(self.Request(self, "menu", (event.screen_x, event.screen_y)))
        elif event.button == 1:
            node = self._node_under(event.x, event.y)
            if node is not None and node is not self.root and node.data is not None \
                    and not isinstance(node.data, MemberEntry):
                self._press = (node, event.y)

    def _node_under(self, x: float, y: float):
        if not (0 <= x < self.size.width and 0 <= y < self.size.height):
            return None
        line = int(y) + self.scroll_offset.y
        return self.get_node_at_line(line) if 0 <= line <= self.last_line else None

    def _folder_node(self, node):
        """The folder node a drop on ``node`` goes into (a file's: its folder)."""
        while node is not None and not (node is self.root or (node.allow_expand and type(node.data) is DirEntry)):
            node = node.parent
        return node

    def drop_target(self, x: float, y: float):
        """The folder node a drag let go at (x, y) would go into, or None (outside, where it already is, or
        inside the folder dragged)."""
        if self._drag is None or not (0 <= x < self.size.width and 0 <= y < self.size.height):
            return None
        node = self._node_under(x, y)
        folder = self._folder_node(node) if node is not None else self.root  # below the last row: the folder
        if folder is None or folder.data is None:
            return None
        source, into = self._drag.data.path, folder.data.path
        if into == source.parent or into == source or source in into.parents:
            return None
        return folder

    def _set_drop(self, node) -> None:
        if node is not self._drop:
            self._drop = node
            self._repaint()

    def on_mouse_move(self, event: events.MouseMove) -> None:
        if self._press is None:
            return
        if event.button != 1:  # let go somewhere we did not hear of
            self._end_drag()
            self._press = None
            return
        node, y0 = self._press
        if self._drag is None:
            if int(event.y) == int(y0):
                return
            self._drag = node
            self.capture_mouse()
        if event.y < 1:  # at the edges, the tree scrolls
            self.scroll_relative(y=-1, animate=False, immediate=True)
        elif event.y >= self.size.height - 1:
            self.scroll_relative(y=1, animate=False, immediate=True)
        self._set_drop(self.drop_target(event.x, event.y))

    def on_mouse_up(self, event: events.MouseUp) -> None:
        drag, folder = self._drag, self._drop
        self._press = None
        if drag is None:
            return
        self._end_drag()
        self._swallow_click = True
        event.stop()
        if folder is not None:
            self.post_message(self.Drop(self, drag.data.path, folder.data.path))

    def _end_drag(self) -> None:
        if self._drag is not None:
            self._drag = None
            self.release_mouse()
        self._set_drop(None)

    async def _on_click(self, event: events.Click) -> None:
        if self._swallow_click:  # the end of a drag
            self._swallow_click = False
            event.stop()
            event.prevent_default()
            return
        if event.button == 3:  # the right button opens the local menu (on mouse down), not the file
            event.stop()
            event.prevent_default()
            return
        # a click puts the bar on a file or a member, a double click opens it (a folder opens with one)
        meta = event.style.meta
        if event.button == 1 and event.chain < 2 and "line" in meta and not meta.get("toggle", False):
            node = self.get_node_at_line(meta["line"])
            if node is not None and (not node.allow_expand or isinstance(node.data, (FileEntry, MemberEntry))):
                event.prevent_default()
                self.cursor_line = meta["line"]

    def cursor_screen_at(self) -> tuple[int, int]:
        region = self.content_region
        y = region.y + max(0, self.cursor_line - self.scroll_offset.y)
        return region.x + 2, min(y, region.bottom - 1)

    # ---------------------------------------------------------- where things are
    @property
    def selected_path(self) -> Path | None:
        node = self.cursor_node
        return node.data.path if node is not None and node.data is not None and node is not self.root else None

    @property
    def target_folder(self) -> Path:
        """Where new files go: the folder under the bar, or the folder of the file under it."""
        path = self.selected_path
        if path is None:
            return self.PATH(self.path)
        return path if path.is_dir() else path.parent

    def _node_for(self, path: Path):
        """The node of a file or a folder (never one of a file's members)."""
        stack = [self.root]
        while stack:
            node = stack.pop()
            if node.data is not None and node.data.path == path and not isinstance(node.data, MemberEntry):
                return node
            stack.extend(node.children)
        return None

    def reload_node(self, node) -> AwaitComplete:
        """Textual's, unless the tree has gone (its window closed, the application quitting) before or while it
        reloads: a move, a paste or a rename still at work then has nothing left to show."""
        return AwaitComplete(self._reload_if_here(node))

    async def _reload_if_here(self, node) -> None:
        if not self.is_attached:
            return
        self.forget_folder_marks()
        try:
            await self._reload(node)
        except Exception:
            if self.is_attached:  # not the tree going: a real error
                raise

    async def reveal(self, path: Path) -> None:
        """Reload the folders on the way to ``path`` and put the bar on it.

        A reload that just ended may still have its folders queued for the tree's loader, which fills them
        again (new nodes): the node found then hangs from nothing. It is looked for again once the loader is
        done; and once it is done, the bar must still be there (the loader may fill a folder again after the bar
        was put in it). For a few seconds: a busy machine takes its time."""
        loop = asyncio.get_running_loop()
        give_up = loop.time() + 3.0
        attempt = 0
        target = path.resolve()
        self._reveals = turn = self._reveals + 1  # a later reveal takes over from this one
        while True:
            if self._reveals != turn or not self.is_attached:  # (the tree may go meanwhile: see reload_node)
                return
            # the first time the folders on the way are reloaded; after that only looked at: reloading them
            # again makes the loader fill them anew, and on a slow machine that never settles
            found = await self._reveal_once(path, reload=attempt == 0)
            while not self._load_queue.empty() and loop.time() < give_up:
                await asyncio.sleep(0.02)
            await asyncio.sleep(0.05)  # (the loader's last folder, after the queue emptied)
            if not self.is_attached or self._reveals != turn:  # another reveal started: the bar is its own now
                return
            if found and (self.selected_path == target or not self._can_show(target)):
                return
            if loop.time() >= give_up:
                return
            attempt += 1
            await asyncio.sleep(min(0.05 * attempt, 0.25))

    def _can_show(self, path: Path) -> bool:
        """``path`` is a file or a folder in the tree (not its root: no bar there)."""
        return path.exists() and self.PATH(self.path).resolve() in path.parents

    async def _reveal_once(self, path: Path, reload: bool = True) -> bool:
        root = self.PATH(self.path).resolve()
        path = path.resolve()
        try:
            parts = path.relative_to(root).parts
        except ValueError:
            return True
        node = self.root
        if reload:
            await self.reload_node(node)
            if not self.is_attached:
                return True
        current = root
        for part in parts:
            current = current / part
            child = next((c for c in node.children if c.data is not None and c.data.path == current
                          and not isinstance(c.data, MemberEntry)), None)
            if child is None:
                if not current.exists():
                    return True  # not there (any more): nothing to show
                if not reload:
                    await self.reload_node(node)  # this folder alone: it does not have it yet
                return False  # else filled again meanwhile
            node = child
            if current != path and node.allow_expand:
                if reload:
                    await self.reload_node(node)
                    if not self.is_attached:
                        return True
                elif not node.is_expanded:
                    node.expand()  # the loader fills it: looked at again next time
                    return False
        self._clear_line_cache()  # lines are rebuilt lazily: node.line may be stale or -1 until then
        _lines = self._tree_lines
        if node._line < 0 and node is not self.root:
            return False
        self.move_cursor(node, animate=False)
        return True


ProjectTree = ExplorerTree  # divide's name


class ExplorerWindow(TVWindow):
    """The open folder's tree (``TREE``, an application's ``ExplorerTree``), in a window that moves, grows and
    zooms; Window > Tile leaves it out (it arranges the editors). Its close icon asks the application,
    ``request_close(window)``, when it has that."""

    TREE: type[ExplorerTree] = ExplorerTree
    WIDTH = 32

    def __init__(self, root: Path, *, icons: str = icons_mod.PLAIN, number: int = 0) -> None:
        self.root = root
        self.explorer_tree = self.TREE(root, icons=icons)
        super().__init__(root.name or str(root), number=number,
                         flags=WindowFlag.MOVE | WindowFlag.CLOSE | WindowFlag.ZOOM | WindowFlag.GROW)
        self.tv_options &= ~OptionFlag.TILEABLE  # Window > Tile arranges the editors beside it

    def compose_content(self) -> ComposeResult:
        yield Filtered(self.explorer_tree)

    def on_command_message(self, message: CommandMessage) -> None:
        if message.command == Command.CLOSE and hasattr(self.app, "request_close"):
            message.stop()
            message.prevent_default()
            self.app.request_close(self)


def local_menu(has_selection: bool, can_paste: bool = False,
               extra: list[MenuItem | Separator] | None = None) -> Menu:
    """The explorer's local menu; ``extra``: an application's own items, after a separator."""
    items: list[MenuItem | Separator] = [
        MenuItem(_('~O~pen'), CM_TREE_OPEN, _('Enter'), disabled=not has_selection),
        Separator(),
        MenuItem(_('New ~f~ile...'), CM_TREE_NEW_FILE, _('Ins')),
        MenuItem(_('New fol~d~er...'), CM_TREE_NEW_FOLDER, "F7"),
        MenuItem(_('~R~ename...'), CM_TREE_RENAME, "F2", disabled=not has_selection),
        MenuItem(_('De~l~ete...'), CM_TREE_DELETE, _('Del'), disabled=not has_selection),
        Separator(),
        MenuItem(_('C~u~t'), CM_TREE_CUT, "Ctrl+X", disabled=not has_selection),  # (the Edit menu's letters
        MenuItem(_('Cop~y~'), CM_TREE_COPY, "Ctrl+C", disabled=not has_selection),  # are taken here)
        MenuItem(_('~P~aste'), CM_TREE_PASTE, "Ctrl+V", disabled=not can_paste),
        MenuItem(_('~M~ove to...'), CM_TREE_MOVE, "", disabled=not has_selection),
        Separator(),
        MenuItem(_('Refre~s~h'), CM_TREE_REFRESH, "Ctrl+R"),
    ]
    if extra:
        items += [Separator(), *extra]
    return Menu(items=items)


def bad_name(name: str, *, up: bool = False) -> str | None:
    """Why ``name`` cannot be made (None: it can); ``up``: ``..`` is fine (the caller checks that the result stays
    in the folder)."""
    if not name or name in (".", ".."):
        return _('Type a name.')
    if Path(name).is_absolute() or (not up and ".." in Path(name).parts):
        return _('Use a name inside the project folder.')
    if "\0" in name:
        return _('Invalid name.')
    return None


class ExplorerMixin:
    """The explorer's file operations, mixed into a ``DesktopApp``.

    The application's parts are hooks with defaults: ``folder`` (the open folder), ``editors()``,
    ``open_file(path)`` (async), ``discard_editor(window)``, ``explorer_window()``, ``go_to_member(window,
    member)``, ``paths_moved(old, new)`` (extend it with ``super()``: what else follows a moved file),
    ``extra_local_items(tree)`` and ``extra_local_action(tree, command)`` (the application's own local menu
    items), ``after_tree_action(tree, action)`` and ``explorer_cursor_moved(tree)``. ``EXPLORER`` is the window's
    class and ``NEW_FILE_EXAMPLE`` the path the New file dialog shows as an example."""

    folder: Path | None = None
    EXPLORER: type[ExplorerWindow] = ExplorerWindow
    NEW_FILE_EXAMPLE = "docs/notes.md"

    # ------------------------------------------------------------- hooks
    def editors(self) -> list[EditorWindow]:
        """The editor windows (the files open): ``EditorWindow`` instances by default. Defers to another
        mixin's (``turboframe.ui.editing.EditorMixin``) when there is one."""
        parent = getattr(super(), "editors", None)
        if parent is not None:
            return parent()
        return [w for w in self.windows() if isinstance(w, EditorWindow)]  # type: ignore[attr-defined]

    def explorer_window(self) -> ExplorerWindow | None:
        return next((w for w in self.windows() if isinstance(w, ExplorerWindow)), None)  # type: ignore[attr-defined]

    def show_explorer(self, *, focus: bool = True) -> ExplorerWindow | None:
        """The explorer of ``folder``, opened if it is not (None without a folder), on top."""
        if self.folder is None:
            return None
        window = self.explorer_window()
        if window is None:
            window = self.EXPLORER(workspace.path(self.folder), number=self.free_number())  # type: ignore[attr-defined]
            self.insert_window(window)  # type: ignore[attr-defined]
        self.raise_window(window)  # type: ignore[attr-defined]
        if focus:
            self.call_after_refresh(window.explorer_tree.focus)  # type: ignore[attr-defined]
        return window

    async def open_file(self, path: Path) -> EditorWindow | None:
        """``path`` in its editor (opened if it is not), on top; None when it cannot be opened (said). Defers to
        another mixin's (``EditorMixin``) when there is one."""
        parent = getattr(super(), "open_file", None)
        if parent is not None:
            return await parent(path)
        path = workspace.path(path).resolve()
        window = next((w for w in self.editors() if w.path == path), None)
        if window is None:
            try:
                source = EditorWindow.read(path)
            except FileProblem as exc:
                await self.run_dialog(information(_('Open'), str(exc)))  # type: ignore[attr-defined]
                return None
            window = EditorWindow(source, root=self.folder, number=self.free_number())  # type: ignore[attr-defined]
            self.insert_window(window)  # type: ignore[attr-defined]
        self.raise_window(window)  # type: ignore[attr-defined]
        # focused unless a window opened over it meanwhile (#60)
        self._focus_when_active(window, window.editor)  # type: ignore[attr-defined]
        return window

    def discard_editor(self, window: EditorWindow) -> None:
        """Close ``window`` without asking (its file was deleted or replaced, and it held no changes). Defers to
        another mixin's (``EditorMixin``) when there is one."""
        parent = getattr(super(), "discard_editor", None)
        if parent is not None:
            parent(window)
            return
        window.close()

    def go_to_member(self, window: EditorWindow, member: Any) -> None:
        """Select ``member`` in ``window``: its ``start`` to ``end`` offsets in the text by default."""
        editor = window.editor
        start = getattr(member, "start", None)
        if isinstance(start, int):
            end = getattr(member, "end", None)
            document = editor.document
            first = document.get_location_from_index(start)
            last = document.get_location_from_index(end if isinstance(end, int) else start)
            editor.selection = Selection(first, last)
            reveal = getattr(editor, "reveal_cursor", None)
            if reveal is not None:
                editor.call_after_refresh(reveal)
        self.raise_window(window)  # type: ignore[attr-defined]
        editor.focus()

    def paths_moved(self, old: Path, new: Path) -> None:
        """A file or a folder was renamed or moved: the editors of it, or of what it holds, follow."""
        old, new = old.resolve(), new.resolve()
        for window in self.editors():
            if window.path is None:
                continue
            if window.path == old:
                window.moved(new)
            elif old in window.path.parents:
                window.moved(new / window.path.relative_to(old))

    def extra_local_items(self, tree: ExplorerTree) -> list[MenuItem | Separator]:
        """The application's own items for the local menu (with commands of its own), shown after the explorer's."""
        return []

    async def extra_local_action(self, tree: ExplorerTree, command: int) -> None:
        """One of ``extra_local_items`` was chosen."""

    def after_tree_action(self, tree: ExplorerTree, action: str) -> None:
        """An operation of the tree ended (the files may have changed)."""

    def explorer_cursor_moved(self, tree: ExplorerTree) -> None:
        """The bar moved in the tree (a status line can show ``tree.hint()``)."""

    # ------------------------------------------------------------- what the tree asks for
    # Plain handler names: @on() handlers of a non-widget mixin are not collected.
    def on_explorer_tree_request(self, event: ExplorerTree.Request) -> None:
        event.stop()
        self.tree_action(event.tree, event.action, event.screen_at)

    def on_explorer_tree_drop(self, event: ExplorerTree.Drop) -> None:
        event.stop()
        self.drop_entry(event.tree, event.source, event.folder)

    def on_explorer_tree_member_selected(self, event: ExplorerTree.MemberSelected) -> None:
        event.stop()
        self._open_member(event.path, event.member)

    def on_directory_tree_file_selected(self, event: DirectoryTree.FileSelected) -> None:
        if isinstance(event.control, ExplorerTree):
            event.stop()
            self._open_from_tree(event.path)

    @work(group="explorer")
    async def _open_from_tree(self, path: Path) -> None:
        await self.open_file(path)

    @work(group="explorer")
    async def _open_member(self, path: Path, member: Any) -> None:
        window = await self.open_file(path)
        if window is not None:
            self.go_to_member(window, member)

    @work(group="explorer")
    async def tree_action(self, tree: ExplorerTree, action: str, at: tuple[int, int] | None = None) -> None:
        if action == "menu":
            extra = self.extra_local_items(tree)
            menu = local_menu(tree.selected_path is not None, tree.clipboard is not None, extra)
            screen = LocalMenu(menu, at or tree.cursor_screen_at())
            command = await self.push_screen_wait(screen)  # type: ignore[attr-defined]
            if command is None:
                return
            if command not in LOCAL_ACTIONS:
                await self.extra_local_action(tree, command)
                return
            action = LOCAL_ACTIONS[command]
        member = tree.member
        if member is not None and action in ("rename", "delete", "cut", "copy", "move"):
            # a class, a method, a heading: part of a file, not a file
            text = _('Rename, Delete, Cut, Copy and Move work on files and folders: the bar is on a part of {name}')
            self.notify(text.format(name=tree.selected_path.name),  # type: ignore[attr-defined]
                        severity="warning", timeout=3)
            return
        match action:
            case "open" if member is not None:
                window = await self.open_file(tree.selected_path)
                if window is not None:
                    self.go_to_member(window, member)
                return
            case "open":
                path = tree.selected_path
                if path is not None and path.is_file():
                    await self.open_file(path)
                elif path is not None and tree.cursor_node is not None:
                    tree.cursor_node.toggle()
            case "new_file":
                await self.create_entry(tree, folder=False)
            case "new_folder":
                await self.create_entry(tree, folder=True)
            case "rename":
                await self.rename_entry(tree)
            case "delete":
                await self.delete_entry(tree)
            case "cut" | "copy":
                path = tree.selected_path
                if path is None:
                    return
                tree.set_clipboard(path, cut=action == "cut")
                text = (_('{name} cut: Ctrl+V in another folder moves it there (Esc: never mind)') if action == "cut"
                        else _('{name} copied: Ctrl+V in a folder copies it there'))
                self.notify(text.format(name=path.name), timeout=4)  # type: ignore[attr-defined]
                return
            case "paste":
                await self.paste_entry(tree)
            case "move":
                await self.move_entry(tree)
            case "refresh":
                await tree.reload()
                for window in self.editors():
                    tree.refresh_members(window.path)
        self.after_tree_action(tree, action)
        tree.focus()

    # ------------------------------------------------------------- the operations
    async def _say(self, title: str, text: str) -> None:
        await self.run_dialog(information(title, text))  # type: ignore[attr-defined]

    def relative_name(self, path: Path) -> str:
        """``path`` as the dialogs name it: relative to the folder, with ``/`` (``.`` for the folder itself)."""
        path = path.resolve()
        try:
            return path.relative_to(workspace.path(self.folder).resolve()).as_posix()  # type: ignore[arg-type]
        except (TypeError, ValueError, OSError):
            return str(path)

    def in_folder(self, path: Path) -> bool:
        """``path`` is the open folder or inside it (``..`` resolved, links followed where they exist)."""
        if self.folder is None:
            return False
        root = workspace.path(self.folder).resolve()
        path = workspace.normal(path)
        return path == root or root in path.parents

    async def create_entry(self, tree: ExplorerTree, *, folder: bool) -> Path | None:
        base = tree.target_folder
        where = self.relative_name(base)
        title = _('New folder') if folder else _('New file')
        hint = (_('Nested folders are fine (a/b/c)') if folder
                else _('Subfolders are created too ({example})').format(example=self.NEW_FILE_EXAMPLE))
        label = _('~N~ame (in {where}/)').format(where=where) if where != "." else _('~N~ame')
        dialog = InputDialog(title, label, "", hint=hint)
        if await self.run_dialog(dialog) != Command.OK or not dialog.value:  # type: ignore[attr-defined]
            return None
        if error := bad_name(dialog.value):
            await self.run_dialog(information(title, error))  # type: ignore[attr-defined]
            return None
        target = base / dialog.value
        if target.exists():
            text = _('{target} already exists.').format(target=self.relative_name(target))
            await self.run_dialog(information(title, text))  # type: ignore[attr-defined]
            return None
        try:
            if folder:
                target.mkdir(parents=True)
            else:
                target.parent.mkdir(parents=True, exist_ok=True)
                target.touch()
        except OSError as exc:
            text = _('Cannot create {value}: {exc}').format(value=dialog.value, exc=exc.strerror or exc)
            await self.run_dialog(information(title, text))  # type: ignore[attr-defined]
            return None
        await tree.reveal(target)
        if not folder:
            await self.open_file(target)
        return target

    async def rename_entry(self, tree: ExplorerTree) -> Path | None:
        path = tree.selected_path
        if path is None:
            return None
        title = _('Rename')
        stem = len(path.stem) if path.is_file() and path.suffix else len(path.name)
        hint = _('{where} · a path moves it too (../{name})').format(where=self.relative_name(path), name=path.name)
        dialog = InputDialog(title, _('New ~n~ame'), path.name, hint=hint, select=(0, stem))
        answer = await self.run_dialog(dialog)  # type: ignore[attr-defined]
        if answer != Command.OK or not dialog.value or dialog.value == path.name:
            return None
        if error := bad_name(dialog.value, up=True):
            await self.run_dialog(information(title, error))  # type: ignore[attr-defined]
            return None
        target = workspace.normal(path.parent / dialog.value)
        if not self.in_folder(target.parent) or target == path.parent:
            await self._say(title, _('Use a name inside the project folder.'))
            return None
        if path.is_dir() and (target == path or path in target.parents):
            await self._say(title, _('A folder cannot go inside itself.'))
            return None
        if target.exists() and target.resolve() != path.resolve():
            text = _('{target} already exists.').format(target=self.relative_name(target))
            await self.run_dialog(information(title, text))  # type: ignore[attr-defined]
            return None
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            path.rename(target)
        except OSError as exc:
            text = _('Cannot rename: {exc}').format(exc=exc.strerror or exc)
            await self.run_dialog(information(title, text))  # type: ignore[attr-defined]
            return None
        self.paths_moved(path, target)
        await self._show_moved(tree, path, target)
        return target

    async def _show_moved(self, tree: ExplorerTree, old: Path, new: Path) -> None:
        """The tree after a move: where it was (reloaded), and the bar where it is now."""
        if old.parent != new.parent and old.parent not in new.parents:  # off the way that reveal reloads
            node = tree._node_for(old.parent)
            if node is not None:
                await tree.reload_node(node)
        await tree.reveal(new)

    @staticmethod
    def copy_name(target: Path) -> Path:
        """``notes copy.txt``, ``notes copy 2.txt``... (a copy in its own folder)."""
        stem, suffix = (target.stem, target.suffix) if target.is_file() else (target.name, "")
        candidate, n = target.with_name(f"{stem} copy{suffix}"), 2
        while candidate.exists() or candidate.is_symlink():
            candidate, n = target.with_name(f"{stem} copy {n}{suffix}"), n + 1
        return candidate

    async def transfer(self, tree: ExplorerTree, source: Path, folder: Path, *, copy: bool) -> Path | None:
        """Move (or copy) ``source`` into ``folder``: what follows a moved file follows it (``paths_moved``).
        Asks before replacing a file; a folder is never merged into another, nor put inside itself."""
        title = _('Copy') if copy else _('Move')
        source = source.parent.resolve() / source.name  # a symbolic link moves as itself
        folder = workspace.normal(folder)
        rel = self.relative_name(source)

        async def say(text: str) -> None:
            await self.run_dialog(information(title, text))  # type: ignore[attr-defined]

        if not (source.exists() or source.is_symlink()):
            await say(_('{rel} is no longer there.').format(rel=rel))
            await tree.reload()
            return None
        if not self.in_folder(folder):
            await say(_('Use a folder inside the project.'))
            return None
        if folder.exists() and not folder.is_dir():
            await say(_('{rel} is not a folder.').format(rel=self.relative_name(folder)))
            return None
        if source.is_dir() and not source.is_symlink() and (folder == source or source in folder.parents):
            await say(_('A folder cannot go inside itself.'))
            return None
        target = folder / source.name
        if target == source:
            if not copy:
                return None  # already there
            target = self.copy_name(target)
        if target.exists() or target.is_symlink():
            there = self.relative_name(target)
            if target.is_dir() and not target.is_symlink():
                await say(_('{rel} already exists: folders are not merged.').format(rel=there))
                return None
            if any(w.dirty and w.path == target for w in self.editors()):
                await say(_('{rel} has unsaved changes in a window: save or close it first.').format(rel=there))
                return None
            question = confirm(title, _('{rel} already exists. Replace it?').format(rel=there))
            if await self.run_dialog(question) != Command.YES:  # type: ignore[attr-defined]
                return None
            for window in list(self.editors()):
                if window.path == target:
                    self.discard_editor(window)
        try:
            folder.mkdir(parents=True, exist_ok=True)
            if target.exists() or target.is_symlink():
                target.unlink()
            if not copy:
                if isinstance(source, workspace.WorkspacePath):
                    source.rename(target)  # one workspace: a rename, never a copy
                else:
                    shutil.move(str(source), str(target))
            else:
                workspace.copy(source, target)
        except OSError as exc:
            text = _('Cannot copy {rel}: {exc}') if copy else _('Cannot move {rel}: {exc}')
            await say(text.format(rel=rel, exc=exc.strerror or exc))
            await tree.reload()
            return None
        if copy:
            await tree.reveal(target)
        else:
            self.paths_moved(source, target)
            if tree.clipboard == (source, True):  # what was cut is where it goes now (by Ctrl+V or otherwise)
                tree.set_clipboard(None)
            await self._show_moved(tree, source, target)
        return target

    async def paste_entry(self, tree: ExplorerTree) -> Path | None:
        """Ctrl+V: what was cut goes to the folder under the bar (what was copied, a copy of it)."""
        if tree.clipboard is None:
            text = _('Nothing cut or copied: Ctrl+X or Ctrl+C on a file or a folder first')
            self.notify(text, timeout=3)  # type: ignore[attr-defined]
            return None
        source, cut = tree.clipboard
        return await self.transfer(tree, source, tree.target_folder, copy=not cut)

    async def move_entry(self, tree: ExplorerTree) -> Path | None:
        """Move to...: the folder typed (from the open folder's) or chosen with Browse."""
        path = tree.selected_path
        if path is None or self.folder is None:
            return None
        root = workspace.path(self.folder)
        where = self.relative_name(path.parent)
        hint = _('{rel} · a folder of the project (created if missing)').format(rel=self.relative_name(path))
        dialog = InputDialog(_('Move'), _('~T~o folder'), "" if where == "." else where, hint=hint,
                             browse=(".", root), browse_folders=True, allow_empty=True, history="move-to")
        if await self.run_dialog(dialog) != Command.OK:  # type: ignore[attr-defined]
            return None
        text = (dialog.value or "").strip()
        folder = workspace.typed(text, root) if text else root
        return await self.transfer(tree, path, folder, copy=False)

    @work(group="explorer")
    async def drop_entry(self, tree: ExplorerTree, source: Path, folder: Path) -> Path | None:
        """A drag let go on a folder: asked first (a drag in a terminal is easy to slip)."""
        into = self.relative_name(folder)
        text = _('Move {rel} to {folder}?').format(rel=self.relative_name(source),
                                                    folder=_('the project folder') if into == "." else into + "/")
        if await self.run_dialog(confirm(_('Move'), text)) != Command.YES:  # type: ignore[attr-defined]
            tree.focus()
            return None
        target = await self.transfer(tree, source, folder, copy=False)
        self.after_tree_action(tree, "drop")
        tree.focus()
        return target

    async def delete_entry(self, tree: ExplorerTree) -> bool:
        """Del: after asking (and saying which windows hold unsaved changes to it); never the open folder."""
        path = tree.selected_path
        if path is None:
            return False
        rel = self.relative_name(path)
        if self.folder is not None and path.resolve() == workspace.path(self.folder).resolve():
            await self._say(_('Delete'), _('The open folder itself is not deleted from here.'))
            return False
        if path.is_dir() and not path.is_symlink():
            count = workspace.count(path)
            text = (ngettext('Delete the folder {rel} and the {n} item in it?',
                             'Delete the folder {rel} and the {n} items in it?', count).format(rel=rel, n=count)
                    if count else _('Delete the folder {rel}?').format(rel=rel))
        else:
            text = _('Delete {rel}?').format(rel=rel)

        def inside(window) -> bool:
            return window.path is not None and (window.path == path or path in window.path.parents)

        unsaved = [w for w in self.editors() if w.dirty and inside(w)]
        if unsaved:
            text += "\n" + ngettext(
                "{n} open window has unsaved changes to it: they would only stay in that window.",
                "{n} open windows have unsaved changes to it: they would only stay in those windows.",
                len(unsaved)).format(n=len(unsaved))
        if await self.run_dialog(confirm(_('Delete'), text)) != Command.YES:  # type: ignore[attr-defined]
            return False
        try:
            if path.is_dir() and not path.is_symlink():
                workspace.rmtree(path)
            else:
                path.unlink()
        except OSError as exc:
            text = _('Cannot delete {rel}: {exc}').format(rel=rel, exc=exc.strerror or exc)
            await self.run_dialog(information(_('Delete'), text))  # type: ignore[attr-defined]
            await tree.reload()
            return False
        # Windows of deleted files close, unless they hold unsaved changes.
        kept = 0
        for window in list(self.editors()):
            if inside(window):
                if window.dirty:
                    kept += 1
                    window.stamp = None  # the file is gone: saving it writes it anew, without asking about a change
                else:
                    self.discard_editor(window)
        if kept:
            self.notify(ngettext("{n} window with unsaved changes kept open",  # type: ignore[attr-defined]
                                 "{n} windows with unsaved changes kept open", kept).format(n=kept),
                        severity="warning")
        await tree.reload()
        return True
