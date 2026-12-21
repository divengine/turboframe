# SPDX-License-Identifier: GPL-3.0-or-later
# Adapted from divengine/turbodoo, src/turbodoo/tui/findfiles.py, d3e92f8d8683ce493726d0947dcc60ef7f07119b; and
# divengine/divide, src/divide/ui/findfiles.py (the same code without the time budget),
# 303f798bc2e6ffb1e021edcbf8c885ab80777eb7; changes: project_files and read_text from turboframe.files; the
# dialog's mask hint is a class attribute; the application's parts are hooks of the mixin (the folder, the
# edited texts, the selection, no folder, where the results go), with defaults; divide's untitled editors
# guard; TurboFrame's i18n.
"""Find in files (Borland Pascal's Tools > Grep): a text in every file of a folder.

Search > Find looks in the file being edited; this looks in all of the
folder's files (``turboframe.files.project_files``: git's list when the folder
is a repository, else a walk that skips caches, virtual environments and
``node_modules``), or the ones a mask names (``*.py;*.md``), with the Find
dialog's options: case sensitive, whole words only, regular expression. The
files open in editors are searched as they are being edited, saved or not.

It is bounded for large source trees: at most ``MAX_FILES`` files,
``MAX_MATCHES`` matches and ``MAX_SECONDS`` seconds, files over
``MAX_TEXT_BYTES`` skipped; it runs in a thread, so the desktop stays
responsive, and the application is told when a bound stopped it.

What it finds goes to a window, as Turbo Pascal's grep put it in the Messages
window: ``parts/header.tpl(12): <the line>``, a row per line with a match;
Enter (or a double click) calls the application's ``goto_location`` with the
match.

An application mixes ``FindInFilesMixin`` into its ``DesktopApp`` and calls
``find_in_files()`` from a worker (a menu command). The mixin's hooks say
where to look and where the results go; their defaults suit an application
whose editor windows have ``path`` and ``editor`` (a ``TextArea``).
"""

from __future__ import annotations

import asyncio
import fnmatch
import re
import time
from dataclasses import dataclass
from pathlib import Path

from textual.app import ComposeResult
from textual.containers import Horizontal
from textual_vision.button import Button
from textual_vision.cluster import CheckBoxes
from textual_vision.constants import Command
from textual_vision.input_line import InputLine
from textual_vision.label import Label

from turboframe import workspace
from turboframe.files import MAX_FILES, project_files, read_text
from turboframe.i18n import _, ngettext
from turboframe.search import SearchError, SearchOptions, compile_pattern
from turboframe.ui.dialogs import TVDialog, _select_for_typing, information
from turboframe.ui.history import HistoryInput
from turboframe.ui.windows import LocationsWindow, MessageItem

__all__ = ["MAX_MATCHES", "MAX_SECONDS", "MAX_SHOWN_LINE", "Hit", "masks", "wanted", "search", "FindInFilesDialog",
           "FindResultsWindow", "result_items", "FindInFilesMixin"]

MAX_SECONDS = 20.0  # a search stops then, with what it found
MAX_MATCHES = 2000
MAX_SHOWN_LINE = 200


@dataclass(frozen=True)
class Hit:
    """A match: the file (relative, with ``/``), its line (1-based), its offsets in the file's text, and the
    line, trimmed."""

    rel: str
    line: int
    start: int
    end: int
    text: str

    @property
    def label(self) -> str:
        return f"{self.rel}({self.line}): {self.text}"


def masks(text: str) -> list[str]:
    """The masks of ``*.py;*.md`` (separated by ``;``, ``,`` or spaces); ``*`` when there is none."""
    return [m for m in re.split(r"[;,\s]+", text.strip()) if m] or ["*"]


def wanted(rel: str, patterns: list[str]) -> bool:
    """A mask matches the file's name or its relative path."""
    name = rel.rsplit("/", 1)[-1]
    return any(fnmatch.fnmatch(name, p) or fnmatch.fnmatch(rel, p) for p in patterns)


def search(root: Path, files: list[str], pattern: re.Pattern[str], *, edited: dict[str, str] | None = None,
           limit: int = MAX_MATCHES, seconds: float = MAX_SECONDS) -> tuple[list[Hit], int]:
    """Every match of ``pattern`` in ``files`` (relative to ``root``); ``edited`` holds the
    texts of the files open in editors. Returns the hits (at most ``limit``, found within
    ``seconds``) and how many files had one."""
    edited = edited or {}
    hits: list[Hit] = []
    in_files = 0
    deadline = time.monotonic() + seconds
    for rel in files:
        if time.monotonic() > deadline:
            break
        text = edited.get(rel)
        if text is None:
            text = read_text(root / rel)
        if not text:
            continue
        line, counted = 1, 0
        found = False
        for m in pattern.finditer(text):
            if m.end() == m.start():
                continue
            line += text.count("\n", counted, m.start())
            counted = m.start()
            line_start = text.rfind("\n", 0, m.start()) + 1
            line_end = text.find("\n", m.start())
            shown = text[line_start: line_end if line_end != -1 else len(text)].strip()
            if len(shown) > MAX_SHOWN_LINE:
                shown = shown[:MAX_SHOWN_LINE - 3] + "..."
            hits.append(Hit(rel, line, m.start(), m.end(), shown))
            found = True
            if len(hits) >= limit:
                return hits, in_files + 1
        in_files += found
    return hits, in_files


class FindInFilesDialog(TVDialog):
    """The text, the files to look in and the Find dialog's options. ``MASK_HINT`` is the example of masks its
    label shows: an application sets the kinds of files it works with."""

    MASK_HINT = "*.py;*.md"
    DEFAULT_CSS = """
    FindInFilesDialog { width: 62; height: 15; }
    FindInFilesDialog HistoryInput { margin-bottom: 1; }
    FindInFilesDialog CheckBoxes { width: 1fr; }
    """

    def __init__(self, query: str, options: SearchOptions) -> None:
        super().__init__(title=_('Find in files'))
        self.query_input = InputLine(max_len=1024)
        self.query_input.data = query
        self.mask_input = InputLine(max_len=256)
        self.mask_input.data = "*"
        self.flags = CheckBoxes([_('~C~ase sensitive'), _('~W~hole words only'), _('~R~egular expression')])
        self.flags.value = int(options.case_sensitive) | int(options.whole_words) << 1 | int(options.regex) << 2
        self.search_text = query
        self.mask = "*"
        self.options = options

    def compose_content(self) -> ComposeResult:
        yield Label(_('~T~ext to find'), link=self.query_input)
        yield HistoryInput(self.query_input, "find")
        yield Label(_('~F~iles ({masks})').format(masks=self.MASK_HINT), link=self.mask_input)
        yield HistoryInput(self.mask_input, "find-files")
        yield Label(_('Options'), link=self.flags)
        yield self.flags
        with Horizontal(classes="dlg-buttons"):
            yield Button(_('O~K~'), Command.OK, is_default=True, id="ok")
            yield Button(_('Cancel'), Command.CANCEL, id="cancel")

    def on_mount(self) -> None:
        _select_for_typing(self, self.query_input)

    def valid(self, command: Command) -> bool:
        if command != Command.OK:
            return True
        bits = self.flags.value
        self.search_text = self.query_input.data
        self.mask = self.mask_input.data.strip() or "*"
        self.options = SearchOptions(case_sensitive=bool(bits & 1), whole_words=bool(bits & 2), regex=bool(bits & 4))
        return bool(self.search_text)


class FindResultsWindow(LocationsWindow):
    """What Find in files found, one row per line with a match."""

    def __init__(self, number: int = 0) -> None:
        super().__init__(_('Find in files'), number=number)
        self.EMPTY = _('(nothing found)')  # translated when made, in the language of the moment
        self.HINT = _('Enter go to the match')


def result_items(root: Path, query: str, mask: str, hits: list[Hit], in_files: int) -> list[MessageItem]:
    """The heading, then a row per line with a match (the first one on it is the one selected)."""
    many = len(hits) >= MAX_MATCHES
    count = ngettext("{n} match", "{n} matches", len(hits)).format(n=f"{len(hits)}{'+' if many else ''}")
    files = ngettext("{n} file", "{n} files", in_files).format(n=in_files)
    head = _('"{query}" in {mask}: {count} in {files}').format(query=query, mask=mask, count=count, files=files)
    rows, seen = [MessageItem(head)], set()
    for h in hits:
        if (h.rel, h.line) not in seen:
            seen.add((h.rel, h.line))
            rows.append(MessageItem(h.label, root / h.rel, h.start, h.end))
    return rows


class FindInFilesMixin:
    """Find in files, mixed into a ``DesktopApp``: ``await self.find_in_files()`` from a worker.

    The last text and options are kept in ``search_text`` and ``search_options``, which Search > Find can
    share. The hooks below have defaults; an application overrides the ones that differ."""

    search_text: str = ""
    search_options: SearchOptions = SearchOptions()

    # ------------------------------------------------------------- hooks
    def find_files_root(self) -> Path | None:
        """The folder to look in: the application's ``folder`` by default."""
        return getattr(self, "folder", None)

    def find_files_edited(self) -> list[tuple[Path | None, str]]:
        """The open editors' files and texts, searched instead of the disk: by default every window with a
        ``path`` and an ``editor`` holding ``text``."""
        found = []
        for window in self.windows():  # type: ignore[attr-defined]
            editor = getattr(window, "editor", None)
            if hasattr(window, "path") and editor is not None and hasattr(editor, "text"):
                found.append((window.path, editor.text))
        return found

    def find_files_selection(self) -> str:
        """The text to start with: the active window's selection when it is on one line."""
        editor = getattr(self.active_window(), "editor", None)  # type: ignore[attr-defined]
        selected = getattr(editor, "selected_text", "") or ""
        return selected if "\n" not in selected else ""

    async def find_files_no_root(self) -> None:
        """There is no folder to look in."""
        await self.run_dialog(information(_('Find in files'), _('Open a folder first.')))  # type: ignore[attr-defined]

    def show_find_results(self, window: FindResultsWindow) -> FindResultsWindow:
        """Put a new results window on the desktop (an application places it, along the bottom for example)."""
        self.insert_window(window)  # type: ignore[attr-defined]
        return window

    # ------------------------------------------------------------- the command
    def find_results_window(self) -> FindResultsWindow | None:
        return next((w for w in self.windows() if isinstance(w, FindResultsWindow)), None)  # type: ignore[attr-defined]

    async def find_in_files(self) -> None:
        folder = self.find_files_root()
        if folder is None:
            await self.find_files_no_root()
            return
        dialog = FindInFilesDialog(self.find_files_selection() or self.search_text, self.search_options)
        if await self.run_dialog(dialog) != Command.OK:  # type: ignore[attr-defined]
            return
        try:
            pattern = compile_pattern(dialog.search_text, dialog.options)
        except SearchError as exc:
            await self.run_dialog(information(_('Find in files'), str(exc)))  # type: ignore[attr-defined]
            return
        self.search_text, self.search_options = dialog.search_text, dialog.options
        root = workspace.path(folder).resolve()
        patterns = masks(dialog.mask)
        edited = {}
        for path, text in self.find_files_edited():
            path = workspace.path(path).resolve() if path is not None else None  # an untitled editor has none
            if path is not None and path.is_relative_to(root):
                edited[path.relative_to(root).as_posix()] = text
        started = time.monotonic()
        with self.busy(_('Finding in files')):  # type: ignore[attr-defined]
            files = await asyncio.to_thread(project_files, root)
            if len(files) >= MAX_FILES:
                warning = _('The folder has more than {n} files: only the first {n} are searched')
                self.notify(warning.format(n=MAX_FILES), severity="warning", timeout=6)  # type: ignore[attr-defined]
            files = [f for f in files if wanted(f, patterns)]
            hits, in_files = await asyncio.to_thread(search, root, files, pattern, edited=edited)
        if time.monotonic() - started >= MAX_SECONDS:
            warning = _('Find in files stopped after {n} seconds: narrow the files or the text')
            self.notify(warning.format(n=int(MAX_SECONDS)), severity="warning", timeout=6)  # type: ignore[attr-defined]
        window = self.find_results_window()
        if window is None:
            window = self.show_find_results(FindResultsWindow(number=self.free_number()))  # type: ignore[attr-defined]
        window.show(result_items(root, dialog.search_text, dialog.mask, hits, in_files))
        window.list.focus_original(1 if hits else 0)
        self.raise_window(window)  # type: ignore[attr-defined]
        window.list.focus()
