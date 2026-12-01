# SPDX-License-Identifier: GPL-3.0-or-later
# Adapted from divengine/divide, src/divide/ui/icons.py, 44f714b131395d3528155268cfb4ebc6fb877e01;
# and divengine/turbodoo, src/turbodoo/tui/icons.py, 1b0171c4e7b3bf3cba7124116f01ccca42d3d9b1;
# changes: the marks both applications give the same file kind; each application adds its own
# (BY_EXTENSION.update, BY_NAME.update) and any lookup of its own around mark_for().
"""File marks for a file tree: one ASCII character, coloured by type.

A Turbo Vision screen is a grid of cells: a character the terminal draws two
cells wide shifts the rest of its line and breaks the frames. So every mark is
plain ASCII, the same width in every terminal, font and platform, and it goes
in the blank cell files already have where folders show their ► ▼: the tree
keeps its width. The plain style (``PLAIN``) leaves that cell blank.

A mark's colour is a slot (``lightcyan``...), so it follows the theme. The
tables hold the kinds every application shares; an application adds its own
with ``BY_EXTENSION.update({...})`` and ``BY_NAME.update({...})``.
"""

from __future__ import annotations

from pathlib import Path

from turboframe.ui import themes

__all__ = ["BY_EXTENSION", "BY_NAME", "FILE", "MARKS", "MODES", "PLAIN", "mark_for"]

PLAIN = "plain"
MARKS = "marks"
MODES = (PLAIN, MARKS)

FILE = ("-", "lightgray")  # a file of no known type

# by extension: (mark, colour slot), a hint of the language where there is one
BY_EXTENSION: dict[str, tuple[str, str]] = {
    ".json": (":", "yellow"),  # "key": value
    ".md": ("#", "white"),  # a heading
    ".html": ("<", "lightred"),
    ".css": ("*", "lightblue"),
    ".js": (";", "yellow"),
    ".py": ("@", "yellow"),  # a decorator
    ".sh": ("$", "lightgreen"),  # the prompt
    ".txt": ("=", "lightgray"),
    ".png": ("^", "lightmagenta"),  # a mountain: a picture
    ".jpg": ("^", "lightmagenta"),
    ".gif": ("^", "lightmagenta"),
    ".svg": ("^", "lightmagenta"),
}
BY_NAME: dict[str, tuple[str, str]] = {
    ".gitignore": ("!", "lightred"),
    "LICENSE": ("c", "lightgray"),  # (c)
}


def mark_for(path: Path, palette: themes.Palette | None = None) -> tuple[str, str]:
    """``(mark, colour)`` of a file, by its name, else its extension; the colour is the slot's ``#RRGGBB`` in
    the palette (the current one by default)."""
    mark, slot = BY_NAME.get(path.name) or BY_EXTENSION.get(path.suffix.lower()) or FILE
    return mark, (palette or themes.current()).hex(slot)
