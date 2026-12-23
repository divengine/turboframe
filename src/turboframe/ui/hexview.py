# SPDX-License-Identifier: GPL-3.0-or-later
"""A file's bytes in hexadecimal and as text, viewed and, when asked for, changed in place (#18).

Textual has nothing for binary files; this is TurboFrame's own, small and in three parts:

- ``HexDocument``: the bytes of a file (or of a ``bytes`` value), read a page at a time as they are shown, so a
  file of gigabytes opens at once. Changes are kept apart from the file (``changes``) until ``save``: they only
  overwrite bytes, never insert or delete, so the file keeps its size and every offset stays where it was.
  ``undo`` and ``redo`` walk them back and forth. ``save`` writes a new file beside the old one, byte for byte
  with the changes, and replaces it (as ``turboframe.files.write_source`` does): a failed save leaves the file as
  it was; a file changed on disk by another program since it was opened is refused (``ChangedOnDisk``) unless
  ``overwrite`` is given.
- ``HexView``: the widget. Each row is the offset, the bytes in hexadecimal and the same bytes as text (ASCII;
  a byte that is not a printable ASCII character shows as ``.``). 16 bytes a row when they fit, 8 otherwise.
  The arrows, PgUp/PgDn, Home/End (the row), Ctrl+Home/Ctrl+End move; with Shift they select; Tab goes from
  the hexadecimal column to the text one and back. It only views: Ctrl+E (``editing``) lets it change bytes,
  and the application can show that state. While editing, a hexadecimal digit changes the half byte under the
  cursor, and a printable ASCII character the byte in the text column; Ctrl+Z and Ctrl+Y undo and redo;
  changed bytes are shown in another colour. Ctrl+C copies the selection (or the byte under the cursor): as
  hexadecimal from the hexadecimal column, as text from the other.
- ``HexWindow``: a window with a ``HexView`` of a file, its title marked while it has unsaved changes.

From an application::

    window = HexWindow(Path("firmware.bin"))
    app.insert_window(window)
    window.view.goto(0x1F0)
    ...
    window.document.save()              # FileProblem / ChangedOnDisk to report

``HexView.Moved`` (the cursor's offset) and ``HexView.Changed`` (the document's changes) let an application keep
a status line.
"""

from __future__ import annotations

import os
import stat
import tempfile
from collections import OrderedDict
from pathlib import Path

from rich.segment import Segment
from rich.style import Style
from textual import events
from textual.binding import Binding
from textual.geometry import Size
from textual.message import Message
from textual.reactive import reactive
from textual.scroll_view import ScrollView
from textual.strip import Strip

from turboframe import files, workspace
from turboframe.i18n import _
from turboframe.ui.windows import TVWindow

__all__ = ["HexDocument", "HexView", "HexWindow", "printable"]

PAGE = 4096  # bytes read from the file at a time
CACHE_PAGES = 64  # pages kept (256 KiB): what is on screen and around it
HEX_DIGITS = "0123456789abcdef"


def printable(byte: int) -> str:
    """How a byte shows in the text column: itself when it is printable ASCII, else ``.``."""
    return chr(byte) if 0x20 <= byte < 0x7F else "."


class HexDocument:
    """The bytes of ``path`` (or ``data``, kept in memory), with changes that overwrite bytes until saved."""

    def __init__(self, path: Path | None = None, data: bytes | None = None) -> None:
        if (path is None) == (data is None):
            raise ValueError("give a path or data")
        self.path = path
        self._data = data
        self._file = None
        self._pages: OrderedDict[int, bytes] = OrderedDict()
        self.changes: dict[int, int] = {}  # offset -> the byte it now has (only where it differs from the file)
        self._undo: list[tuple[int, int, int]] = []  # (offset, before, after)
        self._redo: list[tuple[int, int, int]] = []
        self.reads = 0  # pages read from the file (tests: a large file is not read whole)
        self.stamp: files.Stamp | None = None
        self.size = len(data) if data is not None else 0
        if path is not None:
            self._open()

    # ------------------------------------------------------------------ the file
    def _open(self) -> None:
        path = self.path
        assert path is not None
        try:
            if isinstance(path, workspace.WorkspacePath):  # a hosted workspace: the VFS has no handles
                self._data = path.read_bytes()
                self.size = len(self._data)
            else:
                self._file = open(path, "rb")  # noqa: SIM115 - kept open while the document lives
                self.size = os.fstat(self._file.fileno()).st_size
        except OSError as exc:
            raise files.FileProblem(_("{name} cannot be read: {reason}").format(
                name=path.name, reason=exc.strerror or exc)) from exc
        self.stamp = files._stamp(path)
        self._pages.clear()

    def close(self) -> None:
        """Let go of the file (the changes not saved are kept, and lost with the document)."""
        if self._file is not None:
            self._file.close()
            self._file = None

    def _page(self, number: int) -> bytes:
        page = self._pages.get(number)
        if page is not None:
            self._pages.move_to_end(number)
            return page
        start = number * PAGE
        if self._data is not None:
            page = self._data[start:start + PAGE]
        else:
            if self._file is None:
                self._open()
            assert self._file is not None
            self._file.seek(start)
            page = self._file.read(PAGE)
            self.reads += 1
        self._pages[number] = page
        if len(self._pages) > CACHE_PAGES:
            self._pages.popitem(last=False)
        return page

    def original(self, offset: int, length: int) -> bytes:
        """The bytes as the file has them, without the changes."""
        end = min(self.size, offset + length)
        out = bytearray()
        while offset < end:
            number, start = divmod(offset, PAGE)
            chunk = self._page(number)[start:start + end - offset]
            if not chunk:
                break
            out += chunk
            offset += len(chunk)
        return bytes(out)

    def read(self, offset: int, length: int) -> bytes:
        """The bytes from ``offset`` (at most ``length``, fewer at the end), with the changes."""
        data = bytearray(self.original(offset, length))
        if self.changes:
            for i in range(len(data)):
                value = self.changes.get(offset + i)
                if value is not None:
                    data[i] = value
        return bytes(data)

    def byte(self, offset: int) -> int:
        if not 0 <= offset < self.size:
            raise IndexError(offset)
        return self.read(offset, 1)[0]

    # ------------------------------------------------------------------ changes
    @property
    def modified(self) -> bool:
        return bool(self.changes)

    def _put(self, offset: int, value: int) -> None:
        if value == self.original(offset, 1)[0]:
            self.changes.pop(offset, None)
        else:
            self.changes[offset] = value

    def set_byte(self, offset: int, value: int) -> bool:
        """Overwrite the byte at ``offset``; False when it already has that value (nothing to undo)."""
        if not 0 <= offset < self.size:
            raise IndexError(offset)
        if not 0 <= value <= 0xFF:
            raise ValueError(value)
        before = self.byte(offset)
        if before == value:
            return False
        self._put(offset, value)
        self._undo.append((offset, before, value))
        self._redo.clear()
        return True

    def undo(self) -> int | None:
        """Undo the last change; the offset it was at, or None when there is nothing to undo."""
        if not self._undo:
            return None
        offset, before, after = self._undo.pop()
        self._put(offset, before)
        self._redo.append((offset, before, after))
        return offset

    def redo(self) -> int | None:
        if not self._redo:
            return None
        offset, before, after = self._redo.pop()
        self._put(offset, after)
        self._undo.append((offset, before, after))
        return offset

    @property
    def can_undo(self) -> bool:
        return bool(self._undo)

    @property
    def can_redo(self) -> bool:
        return bool(self._redo)

    def revert(self) -> None:
        """Drop every change (and what undo and redo had)."""
        self.changes.clear()
        self._undo.clear()
        self._redo.clear()

    # ------------------------------------------------------------------ saving
    def save(self, *, overwrite: bool = False) -> None:
        """Write the changes to the file, atomically. ``ChangedOnDisk`` when another program changed it since it
        was opened (unless ``overwrite``); ``FileProblem`` when it cannot be written (the file is then as it was).
        The changes become the file's bytes: undo no longer goes back past them."""
        path = self.path
        if path is None:
            raise files.FileProblem(_("The bytes have no file to be saved to"))
        if not overwrite and files.changed_on_disk(path, self.stamp):
            raise files.ChangedOnDisk(_("{name} was changed on disk by another program since it was opened").format(
                name=path.name))
        if isinstance(path, workspace.WorkspacePath):
            data = self.read(0, self.size)
            try:
                workspace.WorkspacePath._fs().write_bytes(str(path.resolve()), data, expected=self.stamp,
                                                          overwrite=overwrite)
            except OSError as exc:
                raise files.FileProblem(_("{name} cannot be saved: {reason}").format(
                    name=path.name, reason=exc.strerror or exc)) from exc
            self._data = data
        else:
            self._save_local(path)
        self._undo.clear()
        self._redo.clear()
        self.changes.clear()
        self._pages.clear()
        if not isinstance(path, workspace.WorkspacePath):
            self.close()
            self._open()
        else:
            self.stamp = files._stamp(path)

    def _save_local(self, path: Path) -> None:
        try:
            mode = stat.S_IMODE(path.stat().st_mode)
            fd, temporary = tempfile.mkstemp(prefix=f".{path.name}.", suffix=files.SAVE_SUFFIX, dir=path.parent)
        except OSError as exc:
            raise files.FileProblem(_("{name} cannot be saved: {reason}").format(
                name=path.name, reason=exc.strerror or exc)) from exc
        try:
            with os.fdopen(fd, "wb") as handle:
                offset = 0
                while offset < self.size:
                    chunk = self.read(offset, 16 * PAGE)
                    handle.write(chunk)
                    offset += len(chunk)
                handle.flush()
                os.fsync(handle.fileno())
            os.chmod(temporary, mode)
            self.close()  # Windows does not replace a file that is open
            files._replace(temporary, path)
        except OSError as exc:
            try:
                os.unlink(temporary)
            except OSError:
                pass
            raise files.FileProblem(_("{name} cannot be saved: {reason}").format(
                name=path.name, reason=exc.strerror or exc)) from exc


class HexView(ScrollView, can_focus=True):
    """A ``HexDocument`` as rows of offset, hexadecimal and text; changes only while ``editing``."""

    COMPONENT_CLASSES = {"hexview--offset", "hexview--cursor", "hexview--twin", "hexview--selection",
                         "hexview--modified"}

    DEFAULT_CSS = """
    HexView { background: $tf-editor-bg; color: $tf-editor-text; }
    HexView > .hexview--offset { color: $tf-editor-gutter; }
    HexView > .hexview--cursor { background: $tf-editor-text; color: $tf-editor-bg; }
    HexView > .hexview--twin { text-style: underline; }
    HexView > .hexview--selection { color: $tf-editor-selection; background: $tf-editor-selection-bg; }
    HexView > .hexview--modified { color: $tf-list-match; text-style: bold underline; }
    """

    BINDINGS = [
        Binding("up", "move(-1, 0)", show=False), Binding("down", "move(1, 0)", show=False),
        Binding("left", "move(0, -1)", show=False), Binding("right", "move(0, 1)", show=False),
        Binding("shift+up", "move(-1, 0, True)", show=False), Binding("shift+down", "move(1, 0, True)", show=False),
        Binding("shift+left", "move(0, -1, True)", show=False),
        Binding("shift+right", "move(0, 1, True)", show=False),
        Binding("pageup", "page(-1)", show=False), Binding("pagedown", "page(1)", show=False),
        Binding("shift+pageup", "page(-1, True)", show=False), Binding("shift+pagedown", "page(1, True)", show=False),
        Binding("home", "row_edge(False)", show=False), Binding("end", "row_edge(True)", show=False),
        Binding("shift+home", "row_edge(False, True)", show=False),
        Binding("shift+end", "row_edge(True, True)", show=False),
        Binding("ctrl+home", "edge(False)", show=False), Binding("ctrl+end", "edge(True)", show=False),
        Binding("tab", "switch_column", show=False),
        Binding("ctrl+e", "toggle_editing", show=False),
        Binding("ctrl+z", "undo", show=False), Binding("ctrl+y", "redo", show=False),
        Binding("ctrl+c", "copy", show=False),
    ]

    editing: reactive[bool] = reactive(False)
    """Whether typing changes bytes (Ctrl+E). Off at first: a viewer until asked."""

    class Moved(Message):
        """The cursor moved to ``offset``."""

        def __init__(self, view: HexView, offset: int) -> None:
            super().__init__()
            self.view = view
            self.offset = offset

    class Changed(Message):
        """The document's changes changed (a byte typed, undo, redo, a save, editing turned on or off)."""

        def __init__(self, view: HexView) -> None:
            super().__init__()
            self.view = view

    def __init__(self, document: HexDocument, *, name: str | None = None, id: str | None = None,
                 classes: str | None = None) -> None:
        super().__init__(name=name, id=id, classes=classes)
        self.document = document
        self.cursor = 0  # the byte under the cursor
        self.anchor: int | None = None  # where a selection started
        self.in_text = False  # the cursor is in the text column
        self.low_nibble = False  # the next hexadecimal digit goes to the byte's second half
        self.columns = 16

    # ------------------------------------------------------------------ layout
    @property
    def offset_digits(self) -> int:
        return max(8, len(f"{max(self.document.size - 1, 0):x}"))

    def row_width(self, columns: int) -> int:
        """Offset, two spaces, ``columns`` bytes as ``xx `` with one more space after each 8, a space, the text."""
        return self.offset_digits + 2 + columns * 3 + (columns - 1) // 8 + 1 + columns

    @property
    def rows(self) -> int:
        return max(1, -(-self.document.size // self.columns))

    def _fit(self) -> None:
        width = self.scrollable_content_region.width or self.size.width
        self.columns = 16 if width >= self.row_width(16) or width <= 0 else 8
        self.virtual_size = Size(self.row_width(self.columns), self.rows)

    def on_mount(self) -> None:
        self._fit()

    def on_resize(self, event: events.Resize) -> None:
        self._fit()
        self._show_cursor()

    def refresh_document(self) -> None:
        """Draw again after the document changed outside the view (a save, a revert)."""
        self.cursor = min(self.cursor, max(self.document.size - 1, 0))
        self._fit()
        self.refresh()
        self.post_message(self.Changed(self))

    # ------------------------------------------------------------------ drawing
    def selection(self) -> tuple[int, int] | None:
        """The selected bytes as (first, after last), or None."""
        if self.anchor is None or self.anchor == self.cursor:
            return None
        return (min(self.anchor, self.cursor), max(self.anchor, self.cursor) + 1)

    def render_line(self, y: int) -> Strip:
        scroll_x, scroll_y = self.scroll_offset
        row = scroll_y + y
        width = self.scrollable_content_region.width
        base = self.rich_style
        if row >= self.rows or self.document.size == 0 and row > 0:
            return Strip.blank(width, base)
        start = row * self.columns
        data = self.document.read(start, self.columns)
        offset_style = base + self.get_component_rich_style("hexview--offset", partial=True)
        cursor = base + self.get_component_rich_style("hexview--cursor", partial=True)
        twin = base + self.get_component_rich_style("hexview--twin", partial=True)
        selected = base + self.get_component_rich_style("hexview--selection", partial=True)
        modified = self.get_component_rich_style("hexview--modified", partial=True)
        sel = self.selection()
        segments = [Segment(f"{start:0{self.offset_digits}x}".upper(), offset_style), Segment("  ", base)]
        text_segments: list[Segment] = []
        for column in range(self.columns):
            offset = start + column
            if column and column % 8 == 0:
                segments.append(Segment(" ", base))
            if column >= len(data):
                segments.append(Segment("   ", base))
                text_segments.append(Segment(" ", base))
                continue
            value = data[column]
            style = base
            if sel is not None and sel[0] <= offset < sel[1]:
                style = selected
            if offset in self.document.changes:
                style = style + modified
            hex_style = text_style = style
            if offset == self.cursor:
                hex_style, text_style = (twin, cursor) if self.in_text else (cursor, twin)
                if offset in self.document.changes:
                    hex_style, text_style = hex_style + modified, text_style + modified
            pair = f"{value:02X}"
            if offset == self.cursor and not self.in_text and self.editing:
                first, second = (style, hex_style) if self.low_nibble else (hex_style, style)
                segments += [Segment(pair[0], first), Segment(pair[1], second)]
            else:
                segments.append(Segment(pair, hex_style))
            segments.append(Segment(" ", base))
            text_segments.append(Segment(printable(value), text_style))
        segments.append(Segment(" ", base))
        segments += text_segments
        strip = Strip(segments)
        return strip.crop_extend(scroll_x, scroll_x + width, base)

    # ------------------------------------------------------------------ moving
    def goto(self, offset: int, *, select: bool = False) -> None:
        """Put the cursor on byte ``offset`` (kept within the document), the selection grown with ``select``."""
        size = self.document.size
        offset = max(0, min(offset, max(size - 1, 0)))
        if select:
            if self.anchor is None:
                self.anchor = self.cursor
        else:
            self.anchor = None
        self.cursor = offset
        self.low_nibble = False
        self._show_cursor()
        self.refresh()
        self.post_message(self.Moved(self, offset))

    def _show_cursor(self) -> None:
        if not self.is_mounted:
            return
        row = self.cursor // self.columns
        height = self.scrollable_content_region.height
        if row < self.scroll_offset.y:
            self.scroll_to(y=row, animate=False)
        elif height and row >= self.scroll_offset.y + height:
            self.scroll_to(y=row - height + 1, animate=False)

    def action_move(self, rows: int, columns: int, select: bool = False) -> None:
        self.goto(self.cursor + rows * self.columns + columns, select=select)

    def action_page(self, pages: int, select: bool = False) -> None:
        height = max(1, self.scrollable_content_region.height - 1)
        self.goto(self.cursor + pages * height * self.columns, select=select)

    def action_row_edge(self, end: bool, select: bool = False) -> None:
        start = self.cursor - self.cursor % self.columns
        self.goto(start + self.columns - 1 if end else start, select=select)

    def action_edge(self, end: bool) -> None:
        self.goto(self.document.size - 1 if end else 0)

    def action_switch_column(self) -> None:
        self.in_text = not self.in_text
        self.low_nibble = False
        self.refresh()

    # ------------------------------------------------------------------ changing
    def watch_editing(self, editing: bool) -> None:
        self.low_nibble = False
        self.refresh()
        self.post_message(self.Changed(self))

    def action_toggle_editing(self) -> None:
        self.editing = not self.editing

    def on_key(self, event: events.Key) -> None:
        char = event.character
        if char is None or len(char) != 1 or not char.isprintable():
            return
        if self.document.size == 0:
            return
        if self.in_text:
            if not 0x20 <= ord(char) < 0x7F:
                return  # only ASCII here: another character is not one byte
            event.stop()
            if not self.editing:
                self.app.bell()
                return
            self.document.set_byte(self.cursor, ord(char))
            self.post_message(self.Changed(self))
            self.goto(self.cursor + 1)
            return
        digit = HEX_DIGITS.find(char.lower())
        if digit < 0:
            return
        event.stop()
        if not self.editing:
            self.app.bell()
            return
        value = self.document.byte(self.cursor)
        value = (value & 0xF0) | digit if self.low_nibble else (digit << 4) | (value & 0x0F)
        self.document.set_byte(self.cursor, value)
        self.post_message(self.Changed(self))
        if self.low_nibble:
            self.goto(self.cursor + 1)  # the next byte, its first half
        else:
            self.low_nibble = True
            self.refresh()

    def action_undo(self) -> None:
        if not self.editing:
            return
        offset = self.document.undo()
        if offset is not None:
            self.goto(offset)
            self.post_message(self.Changed(self))

    def action_redo(self) -> None:
        if not self.editing:
            return
        offset = self.document.redo()
        if offset is not None:
            self.goto(offset)
            self.post_message(self.Changed(self))

    def selected_bytes(self) -> bytes:
        """The selection's bytes, or the byte under the cursor."""
        first, end = self.selection() or (self.cursor, self.cursor + 1)
        return self.document.read(first, end - first)

    def action_copy(self) -> None:
        data = self.selected_bytes()
        if not data:
            return
        text = "".join(printable(b) for b in data) if self.in_text else " ".join(f"{b:02X}" for b in data)
        self.app.copy_to_clipboard(text)


class HexWindow(TVWindow):
    """A window with a ``HexView`` of ``path`` (or of ``data``, or of a ``document`` already open); its title gets
    ``*`` while there are changes."""

    def __init__(self, path: Path | None = None, *, data: bytes | None = None, document: HexDocument | None = None,
                 title: str = "", number: int = 0, **kwargs) -> None:
        self.document = document if document is not None else HexDocument(path, data)
        path = self.document.path
        self.base_title = title or (path.name if path is not None else _("Bytes"))
        super().__init__(title=self.base_title, number=number, **kwargs)
        self.view = HexView(self.document)

    def compose_content(self):
        yield self.view

    def on_mount(self) -> None:
        self.view.focus()

    def on_hex_view_changed(self, message: HexView.Changed) -> None:
        self.title = self.base_title + (" *" if self.document.modified else "")

    def on_unmount(self) -> None:
        self.document.close()
