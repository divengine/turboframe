# SPDX-License-Identifier: GPL-3.0-or-later
"""The hex viewer (#18): a file read a page at a time, changes that only overwrite bytes until saved, undo and
redo, an atomic save refused when the file changed on disk, and a view that changes nothing until asked."""

from __future__ import annotations

import os

import pytest

from turboframe import files
from turboframe.testing import wait_for
from turboframe.ui.app import DesktopApp
from turboframe.ui.hexview import PAGE, HexDocument, HexView, HexWindow, printable


def test_a_large_file_is_read_a_page_at_a_time(tmp_path):
    path = tmp_path / "big.bin"
    with open(path, "wb") as handle:
        handle.truncate(64 * 1024 * 1024)  # 64 MiB, sparse where the system can
        handle.seek(40 * 1024 * 1024)
        handle.write(b"TurboFrame")
    doc = HexDocument(path)
    try:
        assert doc.size == 64 * 1024 * 1024
        assert doc.read(40 * 1024 * 1024, 10) == b"TurboFrame"
        assert doc.read(doc.size - 2, 10) == b"\0\0"  # fewer at the end
        assert doc.reads == 2
    finally:
        doc.close()


def test_changes_overwrite_bytes_and_undo_redo_walks_them():
    doc = HexDocument(data=b"\x00\x01\x02\x03")
    assert doc.set_byte(1, 0xAA) and doc.modified
    assert not doc.set_byte(1, 0xAA)  # the same value: nothing to undo
    doc.set_byte(2, 0xBB)
    assert doc.read(0, 4) == b"\x00\xaa\xbb\x03" and doc.size == 4
    assert doc.undo() == 2 and doc.read(0, 4) == b"\x00\xaa\x02\x03"
    assert doc.undo() == 1 and not doc.modified
    assert doc.undo() is None
    assert doc.redo() == 1 and doc.redo() == 2 and doc.redo() is None
    doc.set_byte(2, 0x02)  # back to what the file has: no longer a change
    assert doc.changes == {1: 0xAA}
    with pytest.raises(IndexError):
        doc.set_byte(4, 0)
    with pytest.raises(ValueError):
        doc.set_byte(0, 256)


def test_save_writes_the_changes_atomically_and_keeps_the_size(tmp_path):
    path = tmp_path / "data.bin"
    content = bytes(range(256)) * 40  # more than two pages
    path.write_bytes(content)
    if os.name != "nt":
        path.chmod(0o640)
    doc = HexDocument(path)
    try:
        doc.set_byte(0, 0xFF)
        doc.set_byte(PAGE + 5, 0x41)
        doc.save()
        expected = bytearray(content)
        expected[0], expected[PAGE + 5] = 0xFF, 0x41
        assert path.read_bytes() == bytes(expected)
        assert not doc.modified and not doc.can_undo and doc.read(0, 1) == b"\xff"
        if os.name != "nt":
            assert path.stat().st_mode & 0o777 == 0o640
        assert [p.name for p in tmp_path.iterdir()] == ["data.bin"]  # no temporary file left
    finally:
        doc.close()


def test_save_is_refused_when_the_file_changed_on_disk(tmp_path):
    path = tmp_path / "data.bin"
    path.write_bytes(b"abcd")
    doc = HexDocument(path)
    try:
        doc.set_byte(0, ord("X"))
        doc.close()
        path.write_bytes(b"other program")
        os.utime(path, ns=(1, 1))  # a different stamp even on a coarse clock
        with pytest.raises(files.ChangedOnDisk):
            doc.save()
        assert path.read_bytes() == b"other program"
        doc.save(overwrite=True)  # the user chose to replace it: the original bytes it had, with the change
        assert path.read_bytes()[:1] == b"X"
    finally:
        doc.close()


def test_printable_is_ascii_only():
    assert printable(0x41) == "A" and printable(0x0A) == "." and printable(0xE9) == "." and printable(0x7F) == "."


class HexApp(DesktopApp):
    def __init__(self, document: HexDocument) -> None:
        super().__init__()
        self.document = document
        self.moves: list[int] = []

    def on_mount(self) -> None:
        self.window = HexWindow(document=self.document)
        self.insert_window(self.window)
        self.window.zoom()

    def on_hex_view_moved(self, message: HexView.Moved) -> None:
        self.moves.append(message.offset)


def row_text(view: HexView, y: int) -> str:
    return "".join(segment.text for segment in view.render_line(y))


async def test_the_view_shows_rows_and_changes_nothing_until_editing():
    doc = HexDocument(data=b"Hello, world!\n" + bytes(range(20)))
    app = HexApp(doc)
    async with app.run_test(size=(90, 10)) as pilot:
        view = app.query_one(HexView)
        await wait_for(pilot, lambda: view.has_focus and view.size.width > 70, what="the view, focused")
        assert row_text(view, 0).startswith("00000000  48 65 6C 6C 6F 2C 20 77  6F 72 6C 64 21 0A 00 01  Hello, world!...")
        assert row_text(view, 1).startswith("00000010  02 03")
        await pilot.press("4", "1")
        assert not doc.modified  # a viewer until asked
        await pilot.press("ctrl+e")
        assert view.editing
        await pilot.press("4", "1", "4")  # 'A' in byte 0, then the first half of byte 1
        assert doc.read(0, 2) == bytes([0x41, 0x45]) and view.cursor == 1 and view.low_nibble
        await pilot.press("tab", "Z")  # the text column: a character is a byte
        assert doc.read(1, 1) == b"Z" and view.cursor == 2
        await pilot.press("ctrl+z")
        assert doc.read(1, 1) == b"E" and view.cursor == 1
        await pilot.press("ctrl+z", "ctrl+z")
        assert not doc.modified
        await pilot.press("ctrl+y")
        assert doc.read(0, 1) == b"A"
        await pilot.press("ctrl+e")
        await pilot.press("ctrl+z")  # not while viewing
        assert doc.read(0, 1) == b"A"


async def test_moving_selecting_and_copying():
    doc = HexDocument(data=bytes(range(256)) * 4)  # 64 rows
    app = HexApp(doc)
    async with app.run_test(size=(90, 10)) as pilot:
        view = app.query_one(HexView)
        await wait_for(pilot, lambda: view.has_focus and view.size.width > 70, what="the view, focused")
        await pilot.press("down", "right", "right")
        assert view.cursor == 18
        await pilot.press("shift+right", "shift+right")
        assert view.selection() == (18, 21) and view.selected_bytes() == bytes([18, 19, 20])
        await pilot.press("ctrl+c")
        assert app.clipboard == "12 13 14"
        await pilot.press("tab", "ctrl+c")
        assert app.clipboard == "..."  # bytes 18 to 20 are not printable
        await pilot.press("ctrl+end")
        assert view.cursor == 1023 and view.selection() is None
        await wait_for(pilot, lambda: view.scroll_offset.y > 0, what="the view scrolled to the end")
        assert row_text(view, view.scrollable_content_region.height - 1).startswith("000003F0")
        await pilot.press("home")
        assert view.cursor == 1008
        await pilot.press("ctrl+home", "pagedown")
        assert view.cursor > 16 and app.moves[-1] == view.cursor


async def test_a_narrow_view_shows_8_bytes_a_row():
    app = HexApp(HexDocument(data=bytes(range(32))))
    async with app.run_test(size=(50, 6)) as pilot:
        view = app.query_one(HexView)
        await wait_for(pilot, lambda: view.has_focus and view.columns == 8, what="8 bytes a row")
        assert row_text(view, 1).startswith("00000008  08 09 0A 0B 0C 0D 0E 0F  ........")
