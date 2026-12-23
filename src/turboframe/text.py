# SPDX-License-Identifier: GPL-3.0-or-later
# Adapted from divengine/divide, src/divide/glyphs.py and tests/test_glyphs.py (drawn_strings and the check),
# 44f714b131395d3528155268cfb4ebc6fb877e01; and divengine/turbodoo, tests/test_glyphs.py,
# 1b0171c4e7b3bf3cba7124116f01ccca42d3d9b1;
# changes: the check is a function an application's test calls on its own sources (check_glyphs).
"""What a Turbo Vision screen can draw: ASCII and Turbo Vision's own characters (CP437).

A Turbo Vision screen is a grid of cells. A character some terminal or font
draws two cells wide, or not at all, shifts its line and breaks the frames, on
one platform and not on another. An application's own strings keep to ASCII
and CP437 (its test calls ``check_glyphs`` on its sources); text that comes
from elsewhere and must be drawn as it is shown goes through ``screen_text``.
Data the user owns (file names, records) keeps its Unicode.

Widths are counted as Textual draws them, in cells, by grapheme (#22): what a person sees as one character
(a letter and its accents, an emoji joined with ZWJ, a character and its variation selector) is never cut in
two. ``cell_width`` measures, ``graphemes`` splits, ``fit_cells`` cuts a text to a number of cells and pads it.
A wide character that does not fit whole is left out; padded, a space takes its cell, so the columns after it
stay where they were.
"""

from __future__ import annotations

import ast
from pathlib import Path

from rich.cells import cell_len, split_graphemes

__all__ = ["CP437", "cell_width", "check_glyphs", "drawn_strings", "fit_cells", "graphemes", "screen_text"]

# CP437's glyphs: the control range as DOS drew it, then 0x80-0xFF
CP437 = frozenset("☺☻♥♦♣♠•◘○◙♂♀♪♫☼►◄↕‼¶§▬↨↑↓→←∟↔▲▼⌂") | frozenset(bytes(range(128, 256)).decode("cp437"))

# typography outside CP437, as ASCII
_ASCII = str.maketrans({
    "…": "...", "—": "--", "–": "-", "‘": "'", "’": "'", "“": '"', "”": '"',
    "›": ">", "‹": "<", "≠": "!=", "✓": "√", "✔": "√", "✗": "x", "▶": "►", "◀": "◄",
    "​": "", "️": "",  # zero width space, emoji presentation
})


def screen_text(text: str) -> str:
    """``text`` safe for the grid: typography as ASCII, wide characters as ``?``."""
    text = text.translate(_ASCII)
    if text.isascii():
        return text
    return "".join(ch if ch in CP437 or ch.isascii() or cell_len(ch) == 1 else "?" for ch in text)


def cell_width(text: str) -> int:
    """The cells ``text`` takes on the screen (a CJK character two, a combining accent none)."""
    return cell_len(text)


def graphemes(text: str) -> list[tuple[str, int]]:
    """``text`` as what a person sees as characters, each with its width in cells."""
    spans, _ = split_graphemes(text)
    return [(text[start:end], width) for start, end, width in spans]


def fit_cells(text: str, width: int, *, ellipsis: str = "...", pad: bool = False) -> str:
    """``text`` in at most ``width`` cells: cut between graphemes, with ``ellipsis`` at the end when it was cut and
    there is room for it, and with spaces up to ``width`` when ``pad``. Never more cells than ``width``."""
    width = max(0, width)
    if cell_len(text) <= width:
        return text + " " * (width - cell_len(text)) if pad else text
    mark = ellipsis if cell_len(ellipsis) < width else ""
    room = width - cell_len(mark)
    out: list[str] = []
    used = 0
    for piece, cells in graphemes(text):
        if used + cells > room:
            break
        out.append(piece)
        used += cells
    shown = "".join(out) + mark
    shown_width = used + cell_len(mark)
    return shown + " " * (width - shown_width) if pad else shown


def drawn_strings(tree: ast.AST):
    """The string constants of a module, but not its docstrings."""
    docstrings = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and node.body:
            first = node.body[0]
            if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant):
                docstrings.add(id(first.value))
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docstrings:
            yield node


def check_glyphs(source: Path, *, skip: tuple[str, ...] = ()) -> list[str]:
    """Every character outside ASCII and CP437 in the strings of the ``*.py`` files under ``source`` (``skip``:
    file names left out, such as a translation table), as ``path:line 'c' U+XXXX``. A test asserts it is empty."""
    found = []
    for path in sorted(Path(source).rglob("*.py")):
        if path.name in skip:
            continue
        for node in drawn_strings(ast.parse(path.read_text(encoding="utf-8"), str(path))):
            for ch in node.value:
                if ord(ch) > 127 and ch not in CP437:
                    found.append(f"{path.relative_to(source).as_posix()}:{node.lineno} {ch!r} U+{ord(ch):04X}")
    return found
