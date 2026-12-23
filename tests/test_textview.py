# SPDX-License-Identifier: GPL-3.0-or-later
"""The large text viewer (#18): lines indexed a megabyte at a time, read a screen at a time, Unicode widths as
the terminal draws them, find and go to line; and the system clipboard (``ui.clipboard``)."""

from __future__ import annotations

import pytest

from turboframe.search import SearchOptions, compile_pattern
from turboframe.testing import dialog_ready, wait_for
from turboframe.ui import clipboard
from turboframe.ui.app import DesktopApp
from turboframe.ui.clipboard import ClipboardMixin
from turboframe.ui.textview import CHUNK, LineIndex, TextFileView, TextFileWindow, cells, shown


def test_the_index_finds_lines_a_megabyte_at_a_time(tmp_path):
    path = tmp_path / "log.txt"
    line = "x" * 99 + "\n"
    path.write_text(line * 30000 + "last without end", encoding="utf-8")  # about 3 MB
    index = LineIndex(path)
    try:
        steps = 1
        while not index.step():
            steps += 1
        assert steps == 3 and index.done
        assert index.lines == 30001
        assert index.line(0) == "x" * 99 and index.line(30000) == "last without end" and index.line(30001) == ""
    finally:
        index.close()


def test_line_ends_and_undecodable_bytes(tmp_path):
    path = tmp_path / "mixed.txt"
    path.write_bytes(b"dos\r\nunix\n\xff bad\n")
    index = LineIndex(path)
    try:
        index.step()
        assert index.lines == 3  # the last \n starts no line
        assert [index.line(n) for n in range(3)] == ["dos", "unix", "� bad"]
    finally:
        index.close()
    empty = tmp_path / "empty.txt"
    empty.write_bytes(b"")
    index = LineIndex(empty)
    assert index.done and index.lines == 1 and index.line(0) == ""
    index.close()


def test_control_characters_show_as_dots():
    assert shown("a\x00b\tc\x1b") == "a·b\tc·"


class ViewApp(ClipboardMixin, DesktopApp):
    def __init__(self, path) -> None:
        super().__init__()
        self.path = path

    def on_mount(self) -> None:
        self.window = TextFileWindow(self.path)
        self.insert_window(self.window)
        self.window.zoom()


def row(view: TextFileView, y: int) -> str:
    return "".join(segment.text for segment in view.render_line(y))


@pytest.fixture
def no_system_clipboard(monkeypatch):
    copied: list[str] = []
    monkeypatch.setattr(clipboard, "system_copy", lambda text: copied.append(text) or True)
    monkeypatch.setattr(clipboard, "system_paste", lambda: "from another program")
    return copied


async def test_the_view_draws_wide_characters_and_moves(tmp_path, no_system_clipboard):
    path = tmp_path / "text.txt"
    lines = [f"line {n}" for n in range(1, 101)]
    lines[1] = "漢字 and é ok\tend"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    app = ViewApp(path)
    async with app.run_test(size=(80, 20)) as pilot:
        view = app.window.view
        await wait_for(pilot, lambda: view.index.done and view.has_focus and view.size.width > 60, what="the file indexed")
        assert row(view, 0).startswith("  1 line 1")
        second = row(view, 1)
        assert second.startswith("  2 漢字 and e\u0301 ok   end")  # the tab stop counts cells: 漢字 take 4, the accent 0
        await pilot.press("down", "shift+down")
        assert view.selection() == (1, 3)
        await pilot.press("ctrl+c")
        assert no_system_clipboard[-1] == lines[1] + "\n" + lines[2]
        assert app.clipboard == "from another program"  # a paste reads the system's clipboard
        await pilot.press("ctrl+end")
        assert view.bar == 99
        await wait_for(pilot, lambda: view.scroll_offset.y > 0, what="the view at the end")
        view.goto_line(9)
        assert view.bar == 9 and view.selection() is None


async def test_find_goes_from_the_bar_and_through_the_file(tmp_path, no_system_clipboard):
    path = tmp_path / "big.txt"
    with open(path, "w", encoding="utf-8") as handle:
        for n in range(130000):
            handle.write(f"record {n:06d} ok\n")
        handle.write("the needle is here, Needle again\n")
    assert path.stat().st_size > 2 * CHUNK
    app = ViewApp(path)
    async with app.run_test(size=(80, 20)) as pilot:
        view = app.window.view
        await wait_for(pilot, lambda: view.has_focus, what="the view")
        pattern = compile_pattern("needle", SearchOptions())
        assert await view.find(pattern)  # waits for the lines still being indexed
        assert view.bar == 130000 and view.match == (130000, 4, 10)
        assert await view.find(pattern)  # the second match in the same line
        assert view.match == (130000, 20, 26)
        assert not await view.find(pattern)
        assert await view.find(compile_pattern(r"record 0+12 ", SearchOptions(regex=True)), backward=True)
        assert view.bar == 12


async def test_the_window_finds_and_goes_to_a_line_with_the_dialogs(tmp_path, no_system_clipboard):
    path = tmp_path / "notes.txt"
    path.write_text("\n".join(f"note {n}" for n in range(1, 51)) + "\n", encoding="utf-8")
    app = ViewApp(path)
    async with app.run_test(size=(80, 24)) as pilot:
        window = app.window
        await wait_for(pilot, lambda: window.view.index.done and window.view.has_focus, what="the file")
        worker = app.run_worker(window.goto_dialog())
        await wait_for(pilot, lambda: dialog_ready(app), what="Go to line")
        await pilot.press(*"42", "enter")
        await worker.wait()
        assert window.view.bar == 41
        worker = app.run_worker(window.find_dialog())
        await wait_for(pilot, lambda: dialog_ready(app), what="Find")
        await pilot.press(*"note 4", "enter")
        await worker.wait()
        assert worker.result and window.view.bar == 42  # from the line after the bar: "note 43"
        worker = app.run_worker(window.search_again())
        await worker.wait()
        assert worker.result and window.view.bar == 43
        window.view.goto_line(49)
        worker = app.run_worker(window.search_again())
        await wait_for(pilot, lambda: dialog_ready(app), what="not found")
        await pilot.press("enter")
        await worker.wait()
        assert worker.result is False and window.view.bar == 49


def test_system_tools_follow_the_display(monkeypatch):
    if clipboard.os.name == "nt" or clipboard.sys.platform == "darwin":
        pytest.skip("the Linux and BSD tools")
    monkeypatch.setattr(clipboard.shutil, "which", lambda name: f"/usr/bin/{name}")
    monkeypatch.setenv("WAYLAND_DISPLAY", "wayland-0")
    assert clipboard.system_tools()[0] == ["wl-copy"]
    monkeypatch.delenv("WAYLAND_DISPLAY")
    monkeypatch.setenv("DISPLAY", ":0")
    assert clipboard.system_tools()[0][0] == "xclip"
    monkeypatch.delenv("DISPLAY")
    assert clipboard.system_tools() is None
    assert clipboard.system_copy("x") is False and clipboard.system_paste() is None


def test_copy_and_paste_go_through_the_program(monkeypatch):
    if clipboard.os.name == "nt":
        pytest.skip("Windows uses its API")
    calls = []

    def run(command, **kwargs):
        calls.append((command, kwargs.get("input")))
        return clipboard.subprocess.CompletedProcess(command, 0, stdout="ñandú".encode())

    monkeypatch.setattr(clipboard, "system_tools", lambda: (["copy-it"], ["paste-it"]))
    monkeypatch.setattr(clipboard.subprocess, "run", run)
    assert clipboard.system_copy("ñandú") and calls[-1] == (["copy-it"], "ñandú".encode())
    assert clipboard.system_paste() == "ñandú"


@pytest.mark.skipif(clipboard.os.name != "nt", reason="the Windows clipboard API")
def test_windows_clipboard_round_trip():
    if not clipboard.system_copy("línea 1\nlínea 2"):
        pytest.skip("no clipboard in this session")
    assert clipboard.system_paste() == "línea 1\nlínea 2"


async def test_the_web_modes_never_use_the_computers_clipboard(tmp_path, monkeypatch):
    copied: list[str] = []
    monkeypatch.setattr(clipboard, "system_copy", lambda text: copied.append(text) or True)
    monkeypatch.setattr(clipboard.workspace, "hosted", lambda: True)
    path = tmp_path / "a.txt"
    path.write_text("one\n", encoding="utf-8")
    app = ViewApp(path)
    async with app.run_test(size=(60, 12)) as pilot:
        await wait_for(pilot, lambda: app.window.view.has_focus, what="the view")
        app.copy_to_clipboard("secret")
        assert copied == [] and app.clipboard == "secret"


def test_cells_count_tab_stops_and_wide_characters():
    assert cells("a\tb") == 9 and cells("漢\t") == 8 and cells("e\u0301") == 1 and cells("\x00") == 1
