# SPDX-License-Identifier: GPL-3.0-or-later
"""The emulator's conformance suite (docs/console.md, 4.2 and 10.1): what any engine behind the ``Emulator``
protocol must do. It runs for ``AvtEmulator``; another engine joins ``ENGINES`` and passes the same tests."""

from __future__ import annotations

import importlib

import pytest

from turboframe.console.emulator import Cell, Cursor, Emulator, Style


def _avt(cols: int, rows: int, scrollback: int):
    return importlib.import_module("turboframe.console.avt").AvtEmulator(cols, rows, scrollback)


ENGINES = {"avt": _avt}


@pytest.fixture(params=sorted(ENGINES))
def make(request):
    if request.param == "avt":
        pytest.importorskip("avt", reason="the console extra (pyavt) is not installed")
    factory = ENGINES[request.param]

    def new(cols: int = 10, rows: int = 4, scrollback: int = 20) -> Emulator:
        return factory(cols, rows, scrollback)

    return new


def lines(emulator: Emulator) -> list[str]:
    return emulator.text().split("\n")


def test_it_follows_the_protocol(make):
    emulator = make()
    assert isinstance(emulator, Emulator)
    assert (emulator.cols, emulator.rows) == (10, 4)
    assert lines(emulator) == ["", "", "", ""] and emulator.cursor == Cursor(0, 0, True)


def test_printing_and_the_rows_that_changed(make):
    emulator = make()
    assert emulator.feed(b"hi") == {0}
    assert emulator.feed(b"\r\nyou") == {1}
    assert emulator.feed(b"") == set()
    assert lines(emulator)[:2] == ["hi", "you"] and emulator.cursor[:2] == (3, 1)
    assert [c.char for c in emulator.row(0)] == list("hi        ")


def test_long_lines_wrap(make):
    emulator = make(5, 3)
    emulator.feed(b"abcdefgh")
    assert lines(emulator)[:2] == ["abcde", "fgh"]


def test_wide_characters_take_two_cells(make):
    emulator = make()
    emulator.feed("a中b".encode())
    row = emulator.row(0)
    assert row[:4] == [Cell("a", 1, Style()), Cell("中", 2, Style()), Cell("", 0, Style()), Cell("b", 1, Style())]
    assert emulator.cursor[:2] == (4, 0) and lines(emulator)[0] == "a中b"


def test_a_letter_and_its_accent_written_apart_take_one_cell(make):
    emulator = make()
    emulator.feed("éx".encode())
    assert [c.char for c in emulator.row(0)[:2]] == ["é", "x"]


def test_utf8_split_between_pieces_and_invalid_bytes(make):
    emulator = make()
    data = "ñ中".encode()
    for byte in data:
        emulator.feed(bytes([byte]))
    emulator.feed(b"\xff!")
    assert lines(emulator)[0] == "ñ中�!"


def test_colours_and_attributes(make):
    emulator = make()
    emulator.feed(b"\x1b[1;3;4;9;7;31;42mA\x1b[0;2;38;5;200;48;2;1;2;3mB\x1b[0mC")
    a, b, c = emulator.row(0)[:3]
    assert a.style == Style(fg=1, bg=2, bold=True, italic=True, underline=True, strike=True, inverse=True)
    assert b.style == Style(fg=200, bg=(1, 2, 3), faint=True)
    assert c.style == Style()


def test_the_cursor_moves_and_hides(make):
    emulator = make()
    emulator.feed(b"\x1b[3;5H")
    assert emulator.cursor == Cursor(4, 2, True)
    emulator.feed(b"\x1b[A\x1b[2D\x1b[?25l")
    assert emulator.cursor == Cursor(2, 1, False)
    emulator.feed(b"\x1b[?25h\x1b[99;99H")
    assert emulator.cursor == Cursor(9, 3, True)


def test_erase(make):
    emulator = make()
    emulator.feed(b"aaaa\r\nbbbb\r\ncccc\x1b[2;3H\x1b[K")
    assert lines(emulator)[:3] == ["aaaa", "bb", "cccc"]
    emulator.feed(b"\x1b[2J")
    assert lines(emulator) == ["", "", "", ""]


def test_scroll_regions_insert_and_delete(make):
    emulator = make(5, 4)
    emulator.feed(b"1\r\n2\r\n3\r\n4\x1b[2;3r\x1b[3;1H\n")  # a line feed at the region's bottom scrolls it only
    assert lines(emulator) == ["1", "3", "", "4"]
    emulator.feed(b"\x1b[r\x1b[1;1H\x1b[L")  # insert a line at the top
    assert lines(emulator) == ["", "1", "3", ""]
    emulator.feed(b"\x1b[M")  # delete it again
    assert lines(emulator)[:2] == ["1", "3"]
    emulator.feed(b"\x1b[1;1Habc\x1b[1;1H\x1b[P\x1b[@")  # delete then insert a character
    assert lines(emulator)[0] == " bc"


def test_the_alternate_screen(make):
    emulator = make()
    emulator.feed(b"shell")
    assert not emulator.alternate_screen
    emulator.feed(b"\x1b[?10")  # split between two pieces
    emulator.feed(b"49h\x1b[Hfull")
    assert emulator.alternate_screen and lines(emulator)[0] == "full"
    emulator.feed(b"\x1b[?1049l")
    assert not emulator.alternate_screen and lines(emulator)[0] == "shell"
    emulator.feed(b"\x1b[?47h")
    assert emulator.alternate_screen
    emulator.feed(b"\x1bc")
    assert not emulator.alternate_screen


def test_application_cursor_keys(make):
    emulator = make()
    emulator.feed(b"\x1b[?1h")
    assert emulator.app_cursor_keys
    emulator.feed(b"\x1b[?1l")
    assert not emulator.app_cursor_keys


def test_resize_both_ways(make):
    emulator = make(10, 4)
    emulator.feed(b"0123456789\r\nab")
    emulator.resize(20, 6)
    assert (emulator.cols, emulator.rows) == (20, 6) and len(emulator.row(5)) == 20
    assert "0123456789" in emulator.text() and "ab" in emulator.text()
    emulator.resize(4, 2)
    assert (emulator.cols, emulator.rows) == (4, 2) and len(emulator.row(1)) == 4
    with pytest.raises(ValueError):
        emulator.resize(0, 2)


def test_history(make):
    emulator = make(5, 3, scrollback=4)
    emulator.feed(b"\r\n".join(b"l%d" % i for i in range(10)))
    assert lines(emulator) == ["l7", "l8", "l9"]
    assert emulator.history_size() == 4  # bounded by the scrollback
    assert emulator.text(back=1) == "l6\nl7\nl8"
    assert emulator.text(back=99) == "l3\nl4\nl5"
    assert [c.char for c in emulator.row(0, back=4)][:2] == ["l", "3"]
    with pytest.raises(IndexError):
        emulator.row(3)


def test_scrolling_changes_every_row(make):
    emulator = make(5, 3)
    emulator.feed(b"a\r\nb\r\nc")
    assert emulator.feed(b"\r\nd") == {0, 1, 2}


def test_the_alternate_screen_has_no_history(make):
    emulator = make(5, 2, scrollback=10)
    emulator.feed(b"\r\n".join(b"%d" % i for i in range(6)))
    assert emulator.history_size() == 4
    emulator.feed(b"\x1b[?1049h")
    assert emulator.history_size() == 0
    emulator.feed(b"\x1b[?1049l")
    assert emulator.history_size() == 4
