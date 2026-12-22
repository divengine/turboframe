# SPDX-License-Identifier: GPL-3.0-or-later
"""examples/files: what its docstring says to try."""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

from turboframe.testing import dialog_ready, wait_for
from turboframe.ui import history
from turboframe.ui.dialogs import FileDialog, MessageBox

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "examples" / "files"))

import files_desk as desk  # noqa: E402

SIZE = (100, 32)


@pytest.fixture(autouse=True)
def fresh_histories():
    history.set_store(history.MemoryStore())


@pytest.fixture
def folder(tmp_path: Path):
    root = desk.demo_folder(tmp_path / "demo")
    yield root
    if (root / "locked").exists():
        (root / "locked").chmod(0o755)  # so that pytest can remove it


async def a_file_dialog(pilot, app) -> FileDialog:
    await wait_for(pilot, lambda: dialog_ready(app) and isinstance(app.screen.dialog, FileDialog)
                   and app.screen.dialog._entries, what="the file dialog")
    return app.screen.dialog


async def test_open_several_files_of_a_type(folder):
    app = desk.FilesDesk(folder)
    async with app.run_test(size=SIZE) as pilot:
        await pilot.press("f3")
        dialog = await a_file_dialog(pilot, app)
        assert dialog.pattern == "*.py;*.pyi" and dialog.multiple
        assert ".settings.py" not in dialog._entries and "setup.py" in dialog._entries
        dialog.current = dialog.type_box
        await pilot.press("down")  # Text files
        await wait_for(pilot, lambda: "readme.txt" in dialog._entries, what="the text files")
        dialog.current = dialog.list
        dialog.list.focus()
        dialog.list.focus_original(dialog._entries.index("notes.md"))
        await pilot.press("insert", "insert")
        assert dialog.marked == {"notes.md", "readme.txt"}
        dialog.current = dialog.input
        dialog.input.focus()
        await pilot.press("enter")
        await wait_for(pilot, lambda: app.chosen, what="opened")
        assert [p.name for p in app.chosen[0]] == ["notes.md", "readme.txt"]


@pytest.mark.skipif(os.name == "nt" or (hasattr(os, "geteuid") and os.geteuid() == 0),
                    reason="folder permissions: POSIX, not as root")
async def test_the_locked_folder_is_not_entered(folder):
    app = desk.FilesDesk(folder)
    async with app.run_test(size=SIZE) as pilot:
        await pilot.press("f3")
        dialog = await a_file_dialog(pilot, app)
        dialog.list.focus()
        dialog.current = dialog.list
        dialog.list.focus_original(dialog._entries.index("locked/"))
        await pilot.press("enter")
        await pilot.pause()
        assert dialog.directory == folder.resolve() and dialog.info_lines[1].startswith("Cannot read")
        await pilot.press("escape")
        await wait_for(pilot, lambda: app.chosen == [None], what="cancelled")


async def test_save_as_asks_before_replacing_and_choose_folder(folder):
    app = desk.FilesDesk(folder)
    async with app.run_test(size=SIZE) as pilot:
        await pilot.press("f2")
        dialog = await a_file_dialog(pilot, app)
        assert dialog.save and dialog.input.data == "readme.txt"
        await pilot.press("enter")
        await wait_for(pilot, lambda: isinstance(getattr(app.screen, "dialog", None), MessageBox), what="asked")
        await pilot.press("y")
        await wait_for(pilot, lambda: app.chosen, what="chosen")
        assert app.chosen[0] == (folder / "readme.txt").resolve()

        app.folder_dialog()
        dialog = await a_file_dialog(pilot, app)
        dialog.input.data = "src"
        await pilot.press("enter")
        await wait_for(pilot, lambda: dialog.directory == (folder / "src").resolve(), what="src")
        assert dialog.input.data == "."  # the name line shows "." again: Enter on it chooses the folder shown
        await pilot.press("enter")
        await wait_for(pilot, lambda: len(app.chosen) == 2, what="the folder")
        assert app.chosen[1] == (folder / "src").resolve()
