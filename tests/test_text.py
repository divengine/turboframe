# SPDX-License-Identifier: GPL-3.0-or-later
# Adapted from divengine/divide, tests/test_glyphs.py, 44f714b131395d3528155268cfb4ebc6fb877e01;
# changes: TurboFrame's own sources checked through check_glyphs; a planted file shows what it reports.
"""Every character TurboFrame draws is ASCII or in Turbo Vision's own set (CP437); widths in cells, by grapheme
(#22)."""

from pathlib import Path

from turboframe.text import CP437, cell_width, check_glyphs, fit_cells, graphemes, screen_text

SOURCE = Path(__file__).resolve().parents[1] / "src" / "turboframe"


def test_turboframe_draws_only_ascii_and_cp437():
    assert check_glyphs(SOURCE, skip=("text.py",)) == []  # text.py: the table of what is translated


def test_check_glyphs_reports_where(tmp_path):
    (tmp_path / "pkg").mkdir()
    (tmp_path / "pkg" / "a.py").write_text('"""Docstrings may say … anything."""\nOK = "░ ►"\nBAD = "done ✓"\n',
                                            encoding="utf-8")
    assert check_glyphs(tmp_path) == ["pkg/a.py:3 '✓' U+2713"]
    assert check_glyphs(tmp_path, skip=("a.py",)) == []


def test_screen_text():
    assert screen_text("ASCII stays") == "ASCII stays"
    assert screen_text("pages “02.10 …” — ñandú, ░ ✓") == 'pages "02.10 ..." -- ñandú, ░ √'
    assert screen_text("wide 中 and 🙂") == "wide ? and ?"


def test_the_table_is_cp437():
    assert {"░", "▒", "▓", "█", "─", "│", "═", "║", "►", "◄", "↑", "↓"} <= CP437
    assert not {"…", "—", "✓", "株", "é"} & (CP437 - frozenset(bytes(range(128, 256)).decode("cp437")))


CJK = "\u65e5\u672c\u8a9e"  # three characters, two cells each
FAMILY = "\U0001f468\u200d\U0001f469\u200d\U0001f467"  # one emoji of three people joined with ZWJ
COMBINED = "e\u0301"  # e and a combining acute accent: one character on the screen


def test_cells_and_graphemes():
    assert cell_width("abc") == 3 and cell_width(CJK) == 6 and cell_width(COMBINED) == 1
    assert cell_width("a\u200bb") == 2  # a zero width space takes no cell
    assert graphemes(COMBINED + "x") == [(COMBINED, 1), ("x", 1)]
    assert graphemes(FAMILY) == [(FAMILY, 2)]


def test_fit_cells_never_cuts_a_grapheme_nor_passes_the_width():
    assert fit_cells("abcdef", 6) == "abcdef" and fit_cells("abc", 6, pad=True) == "abc   "
    assert fit_cells("abcdef", 5) == "ab..." and fit_cells("abcdef", 3) == "abc"  # no room for the dots
    assert fit_cells("abcdef", 4, ellipsis="") == "abcd"
    assert fit_cells(CJK, 5) == CJK[0] + "..."
    assert fit_cells(CJK, 3, ellipsis="", pad=True) == CJK[0] + " "  # the second does not fit whole: a space
    assert fit_cells(COMBINED * 4, 3, ellipsis="") == COMBINED * 3  # each accent stays on its letter
    assert fit_cells(FAMILY + "xyz", 3, ellipsis="") == FAMILY + "x"
    assert fit_cells("x", 0) == "" and fit_cells("x", -2) == ""
    for text in ("Plain text", CJK * 3, COMBINED * 9, FAMILY * 4, "a\u200bb" * 5):
        for width in range(12):
            assert cell_width(fit_cells(text, width)) <= width
            assert cell_width(fit_cells(text, width, pad=True)) == width
