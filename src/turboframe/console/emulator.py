# SPDX-License-Identifier: GPL-3.0-or-later
"""The emulator's protocol: bytes in, a screen of cells out (docs/console.md, 4.2).

An engine implements ``Emulator`` (``console.avt`` with pyavt, in the ``console`` extra). Nothing else in the
console knows the engine, so another one can replace it by passing the same conformance tests.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import NamedTuple, Protocol, runtime_checkable

__all__ = ["Cell", "Cursor", "Emulator", "Style"]

Color = int | tuple[int, int, int] | None  # the default colour, a 0-255 index, or (r, g, b)


class Style(NamedTuple):
    """A cell's colours and attributes; the default style is ``Style()``."""

    fg: Color = None
    bg: Color = None
    bold: bool = False
    faint: bool = False
    italic: bool = False
    underline: bool = False
    strike: bool = False
    inverse: bool = False


class Cell(NamedTuple):
    """One cell: its character (``""`` for the second half of a wide one), its width (1, 2, or 0 for that second
    half) and its style."""

    char: str
    width: int = 1
    style: Style = Style()


class Cursor(NamedTuple):
    """The cursor: column and row from 0, in the view, and whether the program shows it."""

    col: int
    row: int
    visible: bool = True


@runtime_checkable
class Emulator(Protocol):
    """A terminal's screen, fed with the program's output."""

    cols: int
    rows: int

    def feed(self, data: bytes) -> set[int]:
        """Take the program's bytes (UTF-8, a character may be split between two calls); the rows of the view that
        changed."""
        ...

    def resize(self, cols: int, rows: int) -> None:
        ...

    @property
    def cursor(self) -> Cursor:
        ...

    @property
    def app_cursor_keys(self) -> bool:
        """Whether the program asked for application cursor keys (DECCKM)."""
        ...

    @property
    def alternate_screen(self) -> bool:
        """Whether the program is on the alternate screen (full-screen programs)."""
        ...

    def history_size(self) -> int:
        """Rows kept above the view."""
        ...

    def row(self, index: int, back: int = 0) -> Sequence[Cell]:
        """Row ``index`` of the view, looking ``back`` rows into the history (0: the view itself)."""
        ...

    def text(self, back: int = 0) -> str:
        """The view as text, a line per row, trailing spaces removed."""
        ...
