# SPDX-License-Identifier: GPL-3.0-or-later
"""A text file of any size, read only, a screen at a time (#18).

``CodeEditor`` (a ``TextArea``) holds the whole text and its syntax tree: right for a source file, not for a log
of gigabytes. This viewer never reads the file whole:

- ``LineIndex``: where each line starts, found a megabyte at a time (``step``) by the view in the background,
  so the first lines show at once and the rest come while the user reads. Lines end in ``\\n`` (a ``\\r``
  before it is dropped); the text is decoded line by line (UTF-8 by default; a byte that does not decode shows
  as U+FFFD).
- ``TextFileView``: the lines, with their numbers. Up, Down, PgUp, PgDn, Ctrl+Home and Ctrl+End move the line
  bar; Left, Right, Home and End scroll sideways. Shift with Up, Down, PgUp or PgDn selects lines, and Ctrl+C
  copies them (or the line under the bar). Tabs are every 8 columns; a wide character (CJK, most emoji) takes
  two columns and a combining mark none, as the terminal draws them; a control character shows as ``·``.
  ``goto_line(n)`` and ``await find(pattern)`` (a pattern of ``turboframe.search``: the Find dialog's
  options) move the bar; the match found is highlighted.
- ``TextFileWindow``: a window with the view, its title the file's name, and ``await find_dialog()``,
  ``await search_again()`` and ``await goto_dialog()`` to call from a worker with the Find and Go to line
  dialogs every TurboFrame application has.

``TextFileView.Moved`` (the line under the bar) and ``TextFileView.Indexed`` (lines found so far, and whether
the whole file was read) let an application keep a status line.
"""

from __future__ import annotations

import asyncio
import re
from array import array
from collections import OrderedDict
from pathlib import Path

from rich.segment import Segment
from rich.text import Text
from textual import events
from textual.binding import Binding
from textual.geometry import Size
from textual.message import Message
from textual.scroll_view import ScrollView
from textual.strip import Strip
from textual_vision.constants import Command

from turboframe import files
from turboframe.i18n import _
from turboframe.search import SearchError, SearchOptions, compile_pattern
from turboframe.ui.dialogs import GotoLineDialog, SearchDialog, information
from turboframe.ui.windows import TVWindow

__all__ = ["LineIndex", "TextFileView", "TextFileWindow", "cells", "shown"]

CHUNK = 1 << 20  # bytes read at a time while indexing and searching
LINE_CACHE = 1024  # decoded lines kept
CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")
TAB = 8


def shown(line: str) -> str:
    """A line as the viewer draws it: control characters as ``·`` (a tab stays a tab)."""
    return CONTROL.sub("·", line)


def cells(line: str) -> int:
    """The columns ``line`` takes on screen: tabs to the next stop and characters as wide as the terminal draws
    them (two for CJK, none for a combining mark)."""
    text = Text(shown(line), end="")
    text.expand_tabs(TAB)
    return text.cell_len


class LineIndex:
    """The offsets where the lines of ``path`` start; ``step()`` reads the next megabyte."""

    def __init__(self, path: Path, *, encoding: str = "utf-8") -> None:
        self.path = path
        self.encoding = encoding
        try:
            self._file = open(path, "rb")  # noqa: SIM115 - kept open while the view lives
            self.size = path.stat().st_size
        except OSError as exc:
            raise files.FileProblem(_("{name} cannot be read: {reason}").format(
                name=path.name, reason=exc.strerror or exc)) from exc
        self.starts = array("Q", [0])
        self.scanned = 0
        self.done = self.size == 0
        self._lines: OrderedDict[int, str] = OrderedDict()

    def close(self) -> None:
        self._file.close()

    def step(self) -> bool:
        """Index the next megabyte; True once the whole file is indexed."""
        if self.done:
            return True
        self._file.seek(self.scanned)
        data = self._file.read(CHUNK)
        if not data:
            self.size = self.scanned  # the file got shorter while it was read
            self.done = True
            return True
        base, starts, find = self.scanned, self.starts, data.find
        at = find(b"\n")
        while at >= 0:
            starts.append(base + at + 1)
            at = find(b"\n", at + 1)
        self.scanned += len(data)
        if self.scanned >= self.size:
            self.done = True
        return self.done

    @property
    def lines(self) -> int:
        """Lines known: while indexing, the complete ones; then all (a last ``\\n`` starts no line)."""
        count = len(self.starts)
        if self.done:
            return count - 1 if count > 1 and self.starts[-1] >= self.size else count
        return count - 1

    def line(self, number: int) -> str:
        """Line ``number`` (from 0), without its end; '' past the lines known."""
        text = self._lines.get(number)
        if text is not None:
            self._lines.move_to_end(number)
            return text
        if not 0 <= number < self.lines:
            return ""
        start = self.starts[number]
        end = self.starts[number + 1] if number + 1 < len(self.starts) else self.size
        self._file.seek(start)
        raw = self._file.read(end - start)
        if raw.endswith(b"\n"):
            raw = raw[:-1]
        if raw.endswith(b"\r"):
            raw = raw[:-1]
        text = raw.decode(self.encoding, errors="replace")
        self._lines[number] = text
        if len(self._lines) > LINE_CACHE:
            self._lines.popitem(last=False)
        return text


class TextFileView(ScrollView, can_focus=True):
    """The lines of a ``LineIndex``, read only, a screen at a time."""

    COMPONENT_CLASSES = {"textfileview--gutter", "textfileview--bar", "textfileview--selection",
                         "textfileview--match"}

    DEFAULT_CSS = """
    TextFileView { background: $tf-editor-bg; color: $tf-editor-text; }
    TextFileView > .textfileview--gutter { color: $tf-editor-gutter; }
    TextFileView > .textfileview--bar { text-style: reverse; }
    TextFileView > .textfileview--selection { color: $tf-editor-selection; background: $tf-editor-selection-bg; }
    TextFileView > .textfileview--match { color: $tf-editor-selection; background: $tf-editor-selection-bg;
                                           text-style: bold; }
    """

    BINDINGS = [
        Binding("up", "move(-1)", show=False), Binding("down", "move(1)", show=False),
        Binding("shift+up", "move(-1, True)", show=False), Binding("shift+down", "move(1, True)", show=False),
        Binding("pageup", "page(-1)", show=False), Binding("pagedown", "page(1)", show=False),
        Binding("shift+pageup", "page(-1, True)", show=False), Binding("shift+pagedown", "page(1, True)", show=False),
        Binding("ctrl+home", "edge(False)", show=False), Binding("ctrl+end", "edge(True)", show=False),
        Binding("left", "side(-1)", show=False), Binding("right", "side(1)", show=False),
        Binding("home", "line_edge(False)", show=False), Binding("end", "line_edge(True)", show=False),
        Binding("ctrl+c", "copy", show=False),
    ]

    class Moved(Message):
        """The bar moved to ``line`` (from 0)."""

        def __init__(self, view: TextFileView, line: int) -> None:
            super().__init__()
            self.view = view
            self.line = line

    class Indexed(Message):
        """``lines`` known so far; ``done`` once the whole file was read."""

        def __init__(self, view: TextFileView, lines: int, done: bool) -> None:
            super().__init__()
            self.view = view
            self.lines = lines
            self.done = done

    def __init__(self, index: LineIndex, *, line_numbers: bool = True, name: str | None = None,
                 id: str | None = None, classes: str | None = None) -> None:
        super().__init__(name=name, id=id, classes=classes)
        self.index = index
        self.line_numbers = line_numbers
        self.bar = 0
        self.anchor: int | None = None
        self.match: tuple[int, int, int] | None = None  # (line, start, end) of the match found, in characters
        self._width = 1  # the widest line drawn so far, in cells

    # ------------------------------------------------------------------ indexing
    def on_mount(self) -> None:
        self._resize()
        self.run_worker(self._index(), group="index", exclusive=True)

    async def _index(self) -> None:
        index = self.index
        while not index.step():
            self._resize()
            self.post_message(self.Indexed(self, index.lines, False))
            await asyncio.sleep(0)  # the screen and the keys between megabytes
        self._resize()
        self.post_message(self.Indexed(self, index.lines, True))

    async def wait_indexed(self, line: int | None = None) -> None:
        """Until the whole file is indexed, or line ``line`` is known."""
        while not self.index.done and (line is None or self.index.lines <= line):
            await asyncio.sleep(0.01)

    def on_unmount(self) -> None:
        self.index.close()

    # ------------------------------------------------------------------ layout
    @property
    def number_width(self) -> int:
        return len(str(max(self.index.lines, 1))) + 1 if self.line_numbers else 0

    def _resize(self) -> None:
        self.virtual_size = Size(self.number_width + self._width + 1, max(self.index.lines, 1))
        self.refresh()

    def selection(self) -> tuple[int, int] | None:
        """The selected lines as (first, after last), or None."""
        if self.anchor is None or self.anchor == self.bar:
            return None
        return (min(self.anchor, self.bar), max(self.anchor, self.bar) + 1)

    def render_line(self, y: int) -> Strip:
        scroll_x, scroll_y = self.scroll_offset
        number = scroll_y + y
        width = self.scrollable_content_region.width
        base = self.rich_style
        if number >= self.index.lines:
            return Strip.blank(width, base)
        style = base
        selection = self.selection()
        if selection is not None and selection[0] <= number < selection[1]:
            style = base + self.get_component_rich_style("textfileview--selection", partial=True)
        elif number == self.bar:
            style = base + self.get_component_rich_style("textfileview--bar", partial=True)
        raw = self.index.line(number)
        text = Text(shown(raw), style=style, end="")
        if self.match is not None and self.match[0] == number:
            text.stylize(self.get_component_rich_style("textfileview--match", partial=True), *self.match[1:])
        text.expand_tabs(TAB)
        width_cells = text.cell_len
        if width_cells > self._width:
            self._width = width_cells
            self.call_later(self._resize)
        body = Strip(text.render(self.app.console), width_cells).crop_extend(scroll_x, scroll_x + width - self.number_width,
                                                                        style)
        if not self.line_numbers:
            return body
        gutter_style = base + self.get_component_rich_style("textfileview--gutter", partial=True)
        label = f"{number + 1:>{self.number_width - 1}} "
        return Strip.join([Strip([Segment(label, gutter_style)], len(label)), body])

    # ------------------------------------------------------------------ moving
    def goto_line(self, line: int, *, select: bool = False) -> None:
        """Put the bar on line ``line`` (from 0; kept within the lines known), the selection grown with
        ``select``."""
        line = max(0, min(line, max(self.index.lines - 1, 0)))
        if select:
            if self.anchor is None:
                self.anchor = self.bar
        else:
            self.anchor = None
        self.bar = line
        height = self.scrollable_content_region.height
        if line < self.scroll_offset.y:
            self.scroll_to(y=line, animate=False)
        elif height and line >= self.scroll_offset.y + height:
            self.scroll_to(y=line - height + 1, animate=False)
        self.refresh()
        self.post_message(self.Moved(self, line))

    def action_move(self, lines: int, select: bool = False) -> None:
        self.goto_line(self.bar + lines, select=select)

    def action_page(self, pages: int, select: bool = False) -> None:
        self.goto_line(self.bar + pages * max(1, self.scrollable_content_region.height - 1), select=select)

    def action_edge(self, end: bool) -> None:
        self.goto_line(self.index.lines - 1 if end else 0)

    def action_side(self, columns: int) -> None:
        self.scroll_to(x=max(0, self.scroll_offset.x + columns * TAB), animate=False)

    def action_line_edge(self, end: bool) -> None:
        if not end:
            self.scroll_to(x=0, animate=False)
            return
        width = cells(self.index.line(self.bar))
        self.scroll_to(x=max(0, width - self.scrollable_content_region.width + self.number_width + 1), animate=False)

    # ------------------------------------------------------------------ copying and finding
    def selected_text(self) -> str:
        """The selected lines, or the line under the bar, joined by ``\\n``."""
        first, end = self.selection() or (self.bar, self.bar + 1)
        return "\n".join(self.index.line(n) for n in range(first, end))

    def action_copy(self) -> None:
        self.app.copy_to_clipboard(self.selected_text())

    async def find(self, pattern: re.Pattern[str], *, backward: bool = False, start: int | None = None) -> bool:
        """Find ``pattern`` from the line after the bar (before it, ``backward``; or from line ``start``); put
        the bar on the first line that has it and highlight the match. False when no line has it."""
        if start is None:
            start = self.bar - 1 if backward else self.bar + 1
            if self.match is not None and self.match[0] == self.bar and not backward:
                found = pattern.search(self.index.line(self.bar), self.match[2] if self.match[2] > self.match[1]
                                       else self.match[2] + 1)
                if found:  # another match further in the same line
                    self._found(self.bar, found)
                    return True
        line, checked = start, 0
        while True:
            if backward:
                if line < 0:
                    return False
            else:
                if line >= self.index.lines:
                    if self.index.done:
                        return False
                    await self.wait_indexed(line)
                    if line >= self.index.lines:
                        return False
            text = self.index.line(line)
            if backward:
                found = None
                for found in pattern.finditer(text):
                    pass
            else:
                found = pattern.search(text)
            if found:
                self._found(line, found)
                return True
            line += -1 if backward else 1
            checked += 1
            if checked % 2000 == 0:
                await asyncio.sleep(0)

    def _found(self, line: int, match: re.Match[str]) -> None:
        self.match = (line, match.start(), match.end())
        self.goto_line(line)
        start_cells = cells(self.index.line(line)[:match.start()])
        width = self.scrollable_content_region.width - self.number_width
        if not self.scroll_offset.x <= start_cells < self.scroll_offset.x + width:
            self.scroll_to(x=max(0, start_cells - width // 2), animate=False)


class TextFileWindow(TVWindow):
    """A window with a ``TextFileView`` of ``path``."""

    def __init__(self, path: Path, *, encoding: str = "utf-8", line_numbers: bool = True, title: str = "",
                 number: int = 0, **kwargs) -> None:
        super().__init__(title=title or path.name, number=number, **kwargs)
        self.path = path
        self.view = TextFileView(LineIndex(path, encoding=encoding), line_numbers=line_numbers)
        self.search_text = ""
        self.search_options = SearchOptions()

    def compose_content(self):
        yield self.view

    def on_mount(self) -> None:
        self.view.focus()

    async def find_dialog(self) -> bool:
        """Ask for the text with the Find dialog, then find it (call from a worker). False: cancelled or not
        found (the user was told)."""
        dialog = SearchDialog(replace=False, query=self.search_text, replacement="", options=self.search_options)
        if await self.app.run_dialog(dialog) != Command.OK:  # type: ignore[attr-defined]
            return False
        self.search_text, self.search_options = dialog.search_text, dialog.options
        start = (self.view.index.lines - 1 if self.search_options.backward else 0) \
            if self.search_options.entire_scope else None
        return await self._find(start)

    async def search_again(self) -> bool:
        """Find the same text again, from the bar (call from a worker); the Find dialog when nothing was
        searched yet."""
        if not self.search_text:
            return await self.find_dialog()
        return await self._find(None)

    async def _find(self, start: int | None) -> bool:
        try:
            pattern = compile_pattern(self.search_text, self.search_options)
        except SearchError as exc:
            await self.app.run_dialog(information(_("Find"), str(exc)))  # type: ignore[attr-defined]
            return False
        if await self.view.find(pattern, backward=self.search_options.backward, start=start):
            return True
        await self.app.run_dialog(information(_("Find"), _("Search string not found: {text}").format(
            text=self.search_text)))  # type: ignore[attr-defined]
        return False

    async def goto_dialog(self) -> bool:
        """Ask for a line number and go there (call from a worker)."""
        dialog = GotoLineDialog(self.view.bar + 1)
        if await self.app.run_dialog(dialog) != Command.OK or dialog.line is None:  # type: ignore[attr-defined]
            return False
        await self.view.wait_indexed(dialog.line - 1)
        self.view.goto_line(dialog.line - 1)
        return True
