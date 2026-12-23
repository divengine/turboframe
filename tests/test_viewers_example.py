# SPDX-License-Identifier: GPL-3.0-or-later
"""examples/viewers: what its docstring says to try."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from turboframe.testing import dialog_ready, wait_for
from turboframe.ui import clipboard, history
from turboframe.ui.editor import EditorWindow
from turboframe.ui.hexview import HexWindow
from turboframe.ui.textview import TextFileWindow

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "examples" / "viewers"))

import viewers_desk as desk  # noqa: E402

SIZE = (110, 34)


@pytest.fixture(autouse=True)
def quiet(monkeypatch):
    history.set_store(history.MemoryStore())
    copied: list[str] = []
    monkeypatch.setattr(clipboard, "system_copy", lambda text: copied.append(text) or True)
    monkeypatch.setattr(clipboard, "system_paste", lambda: None)
    return copied


def window_of(app, kind):
    return next(w for w in app.query(kind))


async def test_the_samples_open_and_the_log_is_searched(tmp_path):
    paths = desk.make_samples(tmp_path, lines=160_000)
    app = desk.ViewersDesk(paths, tmp_path)
    async with app.run_test(size=SIZE) as pilot:
        await wait_for(pilot, lambda: len(app.query(TextFileWindow)) == 1 and len(app.query(HexWindow)) == 1
                       and len(app.query(EditorWindow)) == 1 and len(app.query(desk.MarkdownWindow)) == 1,
                       what="the four samples")
        log = window_of(app, TextFileWindow)
        assert window_of(app, EditorWindow).editor.read_only
        await wait_for(pilot, lambda: log.view.index.done, what="the log counted")
        assert log.view.index.lines == 160_001  # and the line with wide characters
        app.desktop.current = log
        await wait_for(pilot, lambda: log.view.has_focus, what="the log on top")
        await pilot.press("ctrl+f")
        await wait_for(pilot, lambda: dialog_ready(app), what="Find")
        await pilot.press(*"café", "enter")
        await wait_for(pilot, lambda: log.view.bar == 150_001, what="the line found")
        found = log.view.index.line(150_001).index("café")
        assert log.view.match == (150_001, found, found + 4)
        await pilot.press("ctrl+g")
        await wait_for(pilot, lambda: dialog_ready(app), what="Go to line")
        await pilot.press(*"10", "enter")
        await wait_for(pilot, lambda: log.view.bar == 9, what="line 10")


async def test_bytes_change_only_when_editing_and_are_saved(tmp_path, quiet):
    paths = desk.make_samples(tmp_path, lines=100)
    binary = tmp_path / "sample.bin"
    before = binary.read_bytes()
    app = desk.ViewersDesk([binary], tmp_path)
    async with app.run_test(size=SIZE) as pilot:
        await wait_for(pilot, lambda: app.query(HexWindow) and window_of(app, HexWindow).view.has_focus,
                       what="the bytes")
        window = window_of(app, HexWindow)
        await pilot.press("4", "2")
        assert not window.document.modified
        await pilot.press("ctrl+e", "4", "2")
        await wait_for(pilot, lambda: window.title.endswith("*"), what="the title marked")
        assert app.is_checked(desk.CM_EDITING)
        await pilot.press("shift+right", "ctrl+c")
        assert quiet[-1] == "46 48"  # "FH": the cursor moved on to byte 1 after the byte typed
        await pilot.press("f2")
        await wait_for(pilot, lambda: binary.read_bytes()[0] == 0x42, what="the bytes saved")
        after = binary.read_bytes()
        assert len(after) == len(before) and after[1:] == before[1:]
        await wait_for(pilot, lambda: not window.title.endswith("*"), what="the title unmarked")
    assert paths
