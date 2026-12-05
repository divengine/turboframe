# SPDX-License-Identifier: GPL-3.0-or-later
# Adapted from divengine/turbops, prototypes/embedded/test_parts.py (the adapter's tests), 0e6e883aa0051a7fa9e671f55d2a99c0b7fca896;
# changes: a small emulator written for these tests instead of pyavt; feed() returns the changed rows too; the
# answers from Answers; the parts' import rules moved to tests/test_package.py.
"""The VT adapter answers programs, encodes the user's input and survives any bytes (docs/console.md, 4.3)."""

from __future__ import annotations

import codecs
import random
import re

import pytest

from turboframe.console.emulator import Cell, Cursor, Emulator
from turboframe.console.vt import Answers, VtAdapter

_SEQ = re.compile(r"\x1b(?:\[(?P<csi>[0-?]*)(?P<inter>[ -/]*)(?P<end>[@-~])|c|[()][0-9A-Za-z]|[=>78DEHM])")


class TinyEmulator:
    """Just enough of a terminal for the adapter's tests: printing, CR, LF, backspace, cursor position (CUP),
    DECCKM, reset. Unknown sequences are dropped."""

    def __init__(self, cols: int = 20, rows: int = 5) -> None:
        self.cols, self.rows = cols, rows
        self.app_cursor_keys = False
        self.alternate_screen = False
        self._decode = codecs.getincrementaldecoder("utf-8")("replace").decode
        self._reset()

    def _reset(self) -> None:
        self.lines = [[" "] * self.cols for _ in range(self.rows)]
        self.x = self.y = 0

    def feed(self, data: bytes) -> set[int]:
        text, changed, at = self._decode(data), set(), 0
        for m in [*_SEQ.finditer(text), None]:
            chunk = text[at:m.start() if m else len(text)]
            for ch in chunk:
                if ch == "\r":
                    self.x = 0
                elif ch == "\n":
                    self.y = min(self.y + 1, self.rows - 1)
                elif ch == "\b":
                    self.x = max(self.x - 1, 0)
                elif ch >= " " and ch != "\x7f":
                    if self.x >= self.cols:
                        self.x, self.y = 0, min(self.y + 1, self.rows - 1)
                    self.lines[self.y][self.x] = ch
                    changed.add(self.y)
                    self.x += 1
            if m is None:
                break
            at = m.end()
            if m.group(0) == "\x1bc":
                self._reset()
                changed |= set(range(self.rows))
            elif m["end"] == "H" and not m["inter"]:
                parts = (m["csi"] or "").split(";")
                row, col = (int(p) if p.isdigit() else 1 for p in (parts + ["1", "1"])[:2])
                self.y, self.x = min(max(row, 1), self.rows) - 1, min(max(col, 1), self.cols) - 1
            elif m["csi"] == "?1" and m["end"] in "hl":
                self.app_cursor_keys = m["end"] == "h"
        return changed

    def resize(self, cols: int, rows: int) -> None:
        self.lines = [(line + [" "] * cols)[:cols] for line in self.lines[:rows]]
        self.lines += [[" "] * cols for _ in range(rows - len(self.lines))]
        self.cols, self.rows = cols, rows
        self.x, self.y = min(self.x, cols - 1), min(self.y, rows - 1)

    @property
    def cursor(self) -> Cursor:
        return Cursor(self.x, self.y, True)

    def history_size(self) -> int:
        return 0

    def row(self, index: int, back: int = 0) -> list[Cell]:
        return [Cell(c) for c in self.lines[index]]

    def text(self, back: int = 0) -> str:
        return "\n".join("".join(line).rstrip() for line in self.lines)


def new(cols: int = 20, rows: int = 5) -> VtAdapter:
    return VtAdapter(TinyEmulator(cols, rows))


def answers_of(v: VtAdapter, data: bytes) -> bytes:
    return v.feed(data)[1]


def test_the_tests_emulator_follows_the_protocol():
    assert isinstance(TinyEmulator(), Emulator)


@pytest.mark.parametrize("ask,answer", [
    (b"\x1b[3;4H\x1b[6n", b"\x1b[3;4R"), (b"\x1b[?6n", b"\x1b[?1;1R"), (b"\x1b[5n", b"\x1b[0n"),
    (b"\x1b[c", b"\x1b[?62;22c"), (b"\x1b[0c", b"\x1b[?62;22c"), (b"\x1b[>c", b"\x1b[>0;1;0c"),
    (b"\x1b[?2004$p", b"\x1b[?2004;2$y"), (b"\x1b[?1234$p", b"\x1b[?1234;0$y"),
    (b"\x1b]10;?\x07", b"\x1b]10;rgb:cccc/cccc/cccc\x1b\\"), (b"\x1b]11;?\x1b\\", b"\x1b]11;rgb:0000/0000/0000\x1b\\"),
    (b"\x1b[38c", b"")])
def test_answers(ask, answer):
    assert answers_of(new(), ask) == answer
    v = new()
    assert b"".join(answers_of(v, bytes([b])) for b in ask) == answer  # one byte at a time


def test_the_cursor_answer_is_the_one_at_that_moment():
    assert answers_of(new(), b"ab\x1b[6ncd\x1b[6n") == b"\x1b[1;3R\x1b[1;5R"


def test_a_mode_set_is_reported_set():
    v = new()
    v.feed(b"\x1b[?2004h")
    assert 2004 in v.modes and answers_of(v, b"\x1b[?2004$p") == b"\x1b[?2004;1$y"


def test_the_answers_about_the_terminal_are_the_ones_given():
    v = VtAdapter(TinyEmulator(), answers=Answers(primary=b"\x1b[?1;2c", foreground=(0xAA, 0xBB, 0xCC),
                                                 background=(1, 2, 3)))
    assert answers_of(v, b"\x1b[c") == b"\x1b[?1;2c"
    assert answers_of(v, b"\x1b]10;?\x07") == b"\x1b]10;rgb:aaaa/bbbb/cccc\x1b\\"
    assert answers_of(v, b"\x1b]11;?\x07") == b"\x1b]11;rgb:0101/0202/0303\x1b\\"


def test_feed_says_which_rows_changed():
    v = new()
    assert v.feed(b"a\r\n\r\nb") == ({0, 2}, b"")
    assert v.feed(b"\x1b]0;title\x07") == (set(), b"")


def test_titles_and_clipboard_never_reach_the_screen():
    v = new()
    assert answers_of(v, b"\x1bktitle\x1b\\\x1b]0;t\x07\x1b]52;c;aGk=\x07\x1b]52;c;?\x07\x1bP+q\x1b\\X") == b""
    assert v.emulator.text().strip() == "X" and v.refused_clipboard == 2


def test_paste_is_marked_only_when_asked():
    v = new()
    assert v.paste("a\nb") == b"a\rb" and v.paste_runs("a\nb") and not v.paste_runs("a")
    assert v.paste("a\x00b\x1bc\u0085d\te") == b"abcd\te"  # control characters removed, tab kept
    v.feed(b"\x1b[?2004h")
    assert v.paste("a\x1b[201~\nb") == b"\x1b[200~a[201~\rb\x1b[201~" and not v.paste_runs("a\nb")
    v.feed(b"\x1b[?2004l")
    assert v.paste("a") == b"a"


@pytest.mark.parametrize("key,data", [
    ("up", b"\x1b[A"), ("ctrl+right", b"\x1b[1;5C"), ("shift+up", b"\x1b[1;2A"), ("home", b"\x1b[H"),
    ("f1", b"\x1bOP"), ("shift+f1", b"\x1b[1;2P"), ("f12", b"\x1b[24~"), ("ctrl+f5", b"\x1b[15;5~"),
    ("delete", b"\x1b[3~"), ("pageup", b"\x1b[5~"), ("shift+tab", b"\x1b[Z"), ("ctrl+c", b"\x03"),
    ("ctrl+alt+c", b"\x1b\x03"), ("ctrl+left_square_bracket", b"\x1b"), ("backspace", b"\x7f"),
    ("escape", b"\x1b"), ("enter", b"\r"), ("tab", b"\t"), ("alt+x", b"\x1bx"), ("ctrl+space", b"\0")])
def test_keys(key, data):
    assert new().key(key, None) == data


def test_characters_and_keys_a_terminal_does_not_send():
    v = new()
    assert v.key("ntilde", "ñ") == "ñ".encode() and v.key("a", "a") == b"a"
    assert v.key("ctrl+f13", None) == b"" and v.key("menu", None) == b""


def test_cursor_keys_follow_the_program():
    v = new()
    v.feed(b"\x1b[?1h")
    assert v.key("up", None) == b"\x1bOA" and v.key("ctrl+up", None) == b"\x1b[1;5A"
    v.feed(b"\x1b[?1l")
    assert v.key("up", None) == b"\x1b[A"


def test_mouse():
    v = new()
    assert v.mouse("down", 1, 2, 3) == b"" and not v.wants_mouse
    v.feed(b"\x1b[?1000h")
    assert v.wants_mouse
    assert v.mouse("down", 1, 2, 3) == b"\x1b[M" + bytes([32, 35, 36]) and v.mouse("move", 1, 2, 3) == b""
    assert v.mouse("down", 1, 300, 3) == b""  # X10 cannot say it
    v.feed(b"\x1b[?1002;1006h")
    assert v.mouse("down", 1, 2, 3) == b"\x1b[<0;3;4M" and v.mouse("up", 1, 2, 3) == b"\x1b[<0;3;4m"
    assert v.mouse("move", 1, 2, 3) == b"\x1b[<32;3;4M" and v.mouse("move", 0, 2, 3) == b""
    assert v.mouse("wheel_down", 0, 0, 0) == b"\x1b[<65;1;1M"
    assert v.mouse("down", 3, 0, 0, shift=True, ctrl=True) == b"\x1b[<22;1;1M"
    v.feed(b"\x1b[?1003h")
    assert v.mouse("move", 0, 2, 3) == b"\x1b[<35;3;4M"
    v.feed(b"\x1b[?1000;1002;1003l")
    assert v.mouse("down", 1, 2, 3) == b""


def test_a_sequence_split_between_reads_is_kept_whole():
    v = new()
    assert v.feed(b"ab\x1b]0;ti")[1] == b"" and v.emulator.text().strip() == "ab"
    assert v.feed(b"tle\x07cd") == ({0}, b"") and v.emulator.text().strip() == "abcd"


def test_an_endless_sequence_is_not_held_forever():
    v = new()
    v.feed(b"\x1b]" + b"x" * 70000)  # past MAX_TAIL: not kept for the next read
    v.feed(b"\x07\x1bcOK")
    assert "OK" in v.emulator.text()


def test_hostile_bytes_never_break_it():
    r = random.Random(7)
    pieces = [b"\x1b", b"\x1b[", b"\x1b]", b"\x1bP", b"?", b";", b"999999999999", b"h", b"n", b"c", b"\x07", b"\x1b\\",
              "漢".encode(), b"\xff", b"\r\n", b"\x18", b"H", b"r", b"J", b"@", b"$", b"p"]
    v = new()
    for _ in range(300):
        v.feed(b"".join(r.choice(pieces) for _ in range(40)))
        if r.random() < .1:
            v.emulator.resize(r.randint(2, 90), r.randint(2, 40))
    v.feed(b"\x1b]" + b"x" * 200000)
    v.feed(b"\x07\x18\x1b\\\x1bcOK")
    assert "OK" in v.emulator.text()
