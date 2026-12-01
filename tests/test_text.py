# SPDX-License-Identifier: GPL-3.0-or-later
# Adapted from divengine/divide, tests/test_glyphs.py, 44f714b131395d3528155268cfb4ebc6fb877e01;
# changes: TurboFrame's own sources checked through check_glyphs; a planted file shows what it reports.
"""Every character TurboFrame draws is ASCII or in Turbo Vision's own set (CP437)."""

from pathlib import Path

from turboframe.text import CP437, check_glyphs, screen_text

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
