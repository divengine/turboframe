# SPDX-License-Identifier: GPL-3.0-or-later
# Adapted from divengine/divide, src/divide/app.py (lines 14-35), 1d59adf359eea5a8aab8542fba4eed00bb93542b;
# and divengine/turbodoo, src/turbodoo/tui/compat.py, a7c65ca882a3fd627f12d880a5ef6a85d03e054e;
# changes: turbodoo's explicit, idempotent fix_alt_keys() (with Alt+digit), the app's names left out;
# and divengine/divide, src/divide/app.py (lines 38-45, CellScrollBarRender), bdb5697d5c0a11f6ea02786bf2dd50faddd160d7;
# changes: installed by an explicit, idempotent install_cell_scrollbars() instead of at import.
"""Terminal compatibility fixes: Textual's key parser, and its scroll bars' thumbs.

Alt+letter must open a menu or reach a dialog's control. A terminal sends it as
ESC followed by the letter, and Textual's parser (``textual._xterm_parser``)
does two things with that which break the Turbo Vision model:

- ``ESC f`` and ``ESC b`` are in its table of sequences as iTerm's word moves
  (Ctrl+Right, Ctrl+Left), so Alt+F and Alt+B never arrive as Alt keys;
- ``ESC 0`` to ``ESC 9`` are in it as the characters macOS types with Option
  and a digit (``ESC 4`` is ``¢``), so Alt+1..9 never select a window;
- every Alt+letter key carries its letter as a character, so the focused input
  line types it before the menus see it.

These are **private Textual APIs**. The application applies it when its TUI
starts, so a CLI or a core never touch them; ``tests/test_compat.py``
fails if a Textual upgrade makes it stop working.

Textual's own scroll bars (an editor's, a scrolling view's) draw the thumb's
ends in eighths of a cell (``▁▂▃`` and ``▉▊▋``), which are not CP437 (see
``turboframe.text``): a font without them draws something else, or two cells.
``install_cell_scrollbars()`` makes every one of them draw the thumb in whole
cells, as Turbo Vision's, the way Textual documents (``ScrollBar.renderer``).
It changes Textual's class for the whole process; ``DesktopApp`` calls it
unless its ``CELL_SCROLLBARS`` is False.
"""

from __future__ import annotations

__all__ = ["CellScrollBarRender", "fix_alt_keys", "install_cell_scrollbars"]

from textual import events
from textual.scrollbar import ScrollBar, ScrollBarRender

_applied = False


class CellScrollBarRender(ScrollBarRender):
    """Thumbs in whole cells, as Turbo Vision's: Textual's eighths (U+2581.., U+2589..) are not CP437."""

    VERTICAL_BARS = [" "]
    HORIZONTAL_BARS = [" "]


def install_cell_scrollbars() -> bool:
    """Make every Textual scroll bar draw its thumb in whole cells. Returns True when installed now."""
    if ScrollBar.renderer is CellScrollBarRender:
        return False
    ScrollBar.renderer = CellScrollBarRender  # the way Textual documents to change every scrollbar
    return True


def fix_alt_keys() -> bool:
    """Make Alt+letter arrive as ``alt+<letter>`` with no character. Returns True when applied now."""
    global _applied
    if _applied:
        return False
    from textual._ansi_sequences import ANSI_SEQUENCES_KEYS
    from textual._xterm_parser import XTermParser

    for sequence in ("\x1bf", "\x1bb", *(f"\x1b{digit}" for digit in "0123456789")):
        ANSI_SEQUENCES_KEYS.pop(sequence, None)
    original = XTermParser._sequence_to_key_events

    def alt_keys_type_nothing(self, sequence: str, alt: bool = False):
        for event in original(self, sequence, alt):
            if event.key.startswith("alt+") and len(event.key) == 5:
                event = events.Key(event.key, None)
            yield event

    XTermParser._sequence_to_key_events = alt_keys_type_nothing
    _applied = True
    return True
