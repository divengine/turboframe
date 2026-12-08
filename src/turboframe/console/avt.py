# SPDX-License-Identifier: GPL-3.0-or-later
"""The emulator, on pyavt (asciinema's avt engine), in the ``console`` extra (docs/console.md, 4.2 and 8).

The only module of TurboFrame that imports ``avt``. It turns the program's bytes into the cells of the
``Emulator`` protocol:

- the bytes are decoded as UTF-8 incrementally (a character split between two calls stays whole; invalid bytes
  become U+FFFD) and put in composed form (NFC), so a letter and its accent written apart take one cell, as the
  program counted them;
- the second half of a wide character is ``Cell("", 0)``;
- ``alternate_screen`` follows modes 47, 1047 and 1049, which the engine does not report;
- the history is read only when a row of it is asked for, and kept until the next ``feed``.

What the engine does not do is not hidden: a combining mark with no composed form takes a cell of its own, and
joined emoji may take more cells than in other terminals.
"""

from __future__ import annotations

import codecs
import re
import unicodedata
from collections.abc import Sequence

import avt

from turboframe.console.emulator import Cell, Color, Cursor, Style

__all__ = ["AvtEmulator"]

_ALTERNATE = re.compile(r"\x1b\[\?([0-9;]*)([hl])|\x1bc")
_ALTERNATE_MODES = {"47", "1047", "1049"}
_CARRY = 32  # a mode sequence split between two feeds is seen whole


def _color(color: object) -> Color:
    if color is None:
        return None
    if isinstance(color, avt.Color.Indexed):
        return int(color[0])
    return (int(color[0]), int(color[1]), int(color[2]))


def _style(pen: avt.Pen) -> Style:
    if pen.is_default():
        return Style()
    return Style(_color(pen.foreground), _color(pen.background), pen.bold, pen.faint, pen.italic, pen.underline,
                 pen.strikethrough, pen.inverse)


def _cells(line: avt.Line) -> list[Cell]:
    cells: list[Cell] = []
    pen, style, wide = None, Style(), False
    for cell in line.cells:
        if cell.pen != pen:  # runs of one pen share one Style
            pen = cell.pen
            style = _style(pen)
        width = cell.width
        if wide and width == 0:
            cells.append(Cell("", 0, style))
        else:
            cells.append(Cell(cell.char, width or 1, style))
        wide = width == 2
    return cells


class AvtEmulator:
    """A screen of ``cols`` by ``rows`` with ``scrollback`` rows of history, on pyavt."""

    def __init__(self, cols: int = 80, rows: int = 24, scrollback: int = 1000) -> None:
        if cols < 1 or rows < 1 or scrollback < 0:
            raise ValueError(f"not a size: {cols}x{rows}, history {scrollback}")
        self.cols, self.rows, self.scrollback = cols, rows, scrollback
        self._vt = avt.Vt(cols, rows, scrollback)
        self._vt.feed_str("")  # a new engine counts every row as changed once: nothing has been drawn yet
        self._decode = codecs.getincrementaldecoder("utf-8")("replace").decode
        self._alternate = False
        self._carry = ""
        self._lines: list[avt.Line] | None = None  # the whole buffer, read when the history is asked for
        self._view: list[avt.Line] | None = None  # the view, read once between two feeds

    def feed(self, data: bytes) -> set[int]:
        text = self._decode(data)
        if not text:
            return set()
        if not text.isascii():
            text = unicodedata.normalize("NFC", text)
        if "\x1b" in text or "\x1b" in self._carry:
            self._follow_modes(self._carry + text)
        self._carry = text[-_CARRY:] if "\x1b" in text[-_CARRY:] else ""
        self._lines = self._view = None
        changed, _ = self._vt.feed_str(text)
        return set(changed)

    def _follow_modes(self, text: str) -> None:
        start = len(self._carry)
        for found in _ALTERNATE.finditer(text):
            if found.end() <= start:  # seen in the previous feed
                continue
            if found.group(0) == "\x1bc":
                self._alternate = False
            elif _ALTERNATE_MODES & set(found[1].split(";")):
                self._alternate = found[2] == "h"

    def resize(self, cols: int, rows: int) -> None:
        if cols < 1 or rows < 1:
            raise ValueError(f"not a size: {cols}x{rows}")
        self._vt.resize(cols, rows)
        self.cols, self.rows = cols, rows
        self._lines = self._view = None

    @property
    def cursor(self) -> Cursor:
        cursor = self._vt.cursor
        return Cursor(min(cursor.col, self.cols - 1), cursor.row, bool(cursor.visible))

    @property
    def app_cursor_keys(self) -> bool:
        return bool(self._vt.cursor_key_app_mode)

    @property
    def alternate_screen(self) -> bool:
        return self._alternate

    def _screen(self) -> list[avt.Line]:
        if self._view is None:
            self._view = list(self._vt.view())
        return self._view

    def _buffer(self) -> list[avt.Line]:
        if self._lines is None:
            self._lines = list(self._vt.lines())
        return self._lines

    def history_size(self) -> int:
        return max(len(self._buffer()) - self.rows, 0)

    def row(self, index: int, back: int = 0) -> Sequence[Cell]:
        if not 0 <= index < self.rows:
            raise IndexError(index)
        if back <= 0:
            return _cells(self._screen()[index])
        lines = self._buffer()
        back = min(back, len(lines) - self.rows)
        return _cells(lines[len(lines) - self.rows - back + index])

    def text(self, back: int = 0) -> str:
        if back <= 0:
            lines = self._screen()
        else:
            buffer = self._buffer()
            back = min(back, len(buffer) - self.rows)
            lines = buffer[len(buffer) - self.rows - back:len(buffer) - back]
        return "\n".join("".join(c.char for c in line.cells if c.width).rstrip() for line in lines)
