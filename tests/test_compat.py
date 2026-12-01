# SPDX-License-Identifier: GPL-3.0-or-later
# Adapted from divengine/turbodoo, tests/test_alt_keys.py, a7c65ca882a3fd627f12d880a5ef6a85d03e054e
# (itself adapted from divengine/divide, tests/test_alt_keys.py);
# changes: turboframe.ui.compat instead of turbodoo.tui.compat;
# and divengine/divide, tests/test_glyphs.py (test_scrollbars_snap_to_cells), 705453d2bf4dceed35bb7ccd3987052057042675;
# changes: the renderer installed by install_cell_scrollbars(), which is idempotent and DesktopApp's default.
"""Alt+letter reaches the menus as ``alt+<letter>`` with no character, Alt+F and Alt+B too; Textual's scroll
bars draw their thumbs in whole cells.

These tests feed raw escape sequences to Textual's parser, as a real terminal
sends them: Pilot sends key names and would not see the problem.
"""

from __future__ import annotations

from textual._xterm_parser import XTermParser

from turboframe.ui.compat import fix_alt_keys

fix_alt_keys()


def events(data: str) -> list:
    parser = XTermParser()
    return [e for e in list(parser.feed(data)) + list(parser.feed("")) if hasattr(e, "key")]


def keys(data: str) -> list[str]:
    return [event.key for event in events(data)]


def test_alt_f_and_alt_b_are_alt_keys():
    assert keys("\x1bf") == ["alt+f"]
    assert keys("\x1bb") == ["alt+b"]
    assert keys("\x1bx") == ["alt+x"]


def test_alt_letters_type_nothing():
    """Without a character, no input line types the letter: the menus get it."""
    assert [(e.key, e.character, e.is_printable) for e in events("\x1bh")] == [("alt+h", None, False)]


def test_plain_letters_still_type():
    assert [(e.key, e.character) for e in events("c")] == [("c", "c")]


def test_the_fix_is_applied_once():
    assert fix_alt_keys() is False
    assert keys("\x1bw") == ["alt+w"]


def test_alt_digits_are_alt_keys():
    """Alt+1..9 select windows: ESC 4 is not the cent sign."""
    assert [(e.key, e.character) for e in events("\x1b4")] == [("alt+4", None)]
    assert keys("\x1b1") == ["alt+1"]


def test_scrollbars_snap_to_cells():
    """Thumbs in whole cells once installed, not Textual's eighths (not CP437)."""
    from textual.scrollbar import ScrollBar, ScrollBarRender

    from turboframe.ui.compat import CellScrollBarRender, install_cell_scrollbars

    before = ScrollBar.renderer
    try:
        ScrollBar.renderer = ScrollBarRender
        eighths = ScrollBar.renderer.render_bar(size=10, virtual_size=37, window_size=10, position=3.3)
        assert any(ch not in " " for seg in eighths.segments for ch in seg.text)  # Textual's own: eighths
        assert install_cell_scrollbars() is True
        assert install_cell_scrollbars() is False  # idempotent
        assert ScrollBar.renderer is CellScrollBarRender
        bars = ScrollBar.renderer.render_bar(size=10, virtual_size=37, window_size=10, position=3.3)
        assert all(ch in " " for seg in bars.segments for ch in seg.text)
    finally:
        ScrollBar.renderer = before


def test_desktop_app_installs_the_cell_scrollbars():
    from textual.scrollbar import ScrollBar, ScrollBarRender

    from turboframe.ui.app import DesktopApp
    from turboframe.ui.compat import CellScrollBarRender

    class Plain(DesktopApp):
        CELL_SCROLLBARS = False

    before = ScrollBar.renderer
    try:
        ScrollBar.renderer = ScrollBarRender
        Plain()
        assert ScrollBar.renderer is ScrollBarRender  # an application may keep Textual's eighths
        DesktopApp()
        assert ScrollBar.renderer is CellScrollBarRender
    finally:
        ScrollBar.renderer = before
