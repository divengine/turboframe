# SPDX-License-Identifier: GPL-3.0-or-later
"""The file dialog's options (#15): hidden files, sorting, file types, the folder as breadcrumbs, Backspace up a
folder, several files marked, Save's checks and its question before replacing a file, Open's file that must
exist, folders that cannot be read, links, names Windows refuses, and the helpers that run each kind."""

from __future__ import annotations

import functools
import os
import sys
from pathlib import Path

import pytest
from textual_vision.app import Application
from textual_vision.constants import Command

from turboframe.testing import dialog_ready, wait_for
from turboframe.ui import dialogs, history, themes
from turboframe.ui.desktop import FRAMEWORK_COMMANDS
from turboframe.ui.dialogs import (CM_SHOW_HIDDEN, CM_SORT_DATE, CM_SORT_NAME, DialogScreen, FileDialog,
                                   MessageBox, PathBar, choose_folder, name_problem, open_file, open_files,
                                   save_file)
from turboframe.ui.localmenu import LocalMenu


@pytest.fixture(autouse=True)
def fresh_histories():
    history.set_store(history.MemoryStore())


class Desk(Application):
    def __init__(self) -> None:
        super().__init__()
        for palette in themes.THEMES.values():
            self.register_theme(palette.textual_theme())
        self.theme = themes.DEFAULT
        self.results: list = []

    def run_dialog(self, dialog) -> None:
        self.push_screen(DialogScreen(dialog), callback=self.results.append)


@pytest.fixture
def folder(tmp_path: Path) -> Path:
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "deep").mkdir()
    (tmp_path / "b.py").write_text("x" * 300)
    (tmp_path / "a.txt").write_text("x" * 10)
    (tmp_path / "c.pyi").write_text("x" * 50)
    (tmp_path / ".hidden.py").write_text("")
    os.utime(tmp_path / "a.txt", (1_000_000_000, 1_000_000_000))
    os.utime(tmp_path / "c.pyi", (1_500_000_000, 1_500_000_000))
    return tmp_path


async def opened(pilot, app, dialog) -> None:
    app.run_dialog(dialog)
    await wait_for(pilot, lambda: dialog_ready(app) and dialog._entries, what="the files")


def test_commands_are_in_turboframes_range():
    commands = {CM_SORT_NAME, CM_SORT_DATE, CM_SHOW_HIDDEN}
    assert commands <= set(FRAMEWORK_COMMANDS) and len(commands) == 3


def test_names_windows_refuses():
    assert name_problem("notes.md", windows=True) is None
    assert name_problem("", windows=False) == "A file needs a name"
    assert name_problem("..", windows=False) == "A file needs a name"
    assert name_problem("a/b", windows=False) == "A name cannot hold /"
    assert name_problem("what?.txt", windows=False) is None  # a valid name on Linux and macOS
    assert name_problem("what?.txt", windows=True) == "A name cannot hold ?"
    assert name_problem("tab\there", windows=True) == "A name cannot hold 0x09"
    assert name_problem("notes.", windows=True) == "A name cannot end with a dot or a space"
    assert name_problem("con.txt", windows=True) == "con.txt is a name Windows keeps for a device"
    assert name_problem("COM1", windows=True) and name_problem("console.txt", windows=True) is None
    assert name_problem("x" * 256, windows=False) == "A name has at most 255 bytes"


async def test_hidden_files_sorting_and_wildcards(folder):
    app = Desk()
    async with app.run_test(size=(100, 30)) as pilot:
        dialog = FileDialog("Open", folder, pattern="*.py;*.pyi")
        await opened(pilot, app, dialog)
        assert dialog._entries == ["..", "src/", "b.py", "c.pyi"]  # two wildcards; no hidden file
        await pilot.press("ctrl+h")
        assert dialog._entries == ["..", "src/", ".hidden.py", "b.py", "c.pyi"] and dialog.show_hidden
        await pilot.press("ctrl+h")
        dialog.sort_by("size")
        assert dialog._entries == ["..", "src/", "b.py", "c.pyi"]  # folders first, then the largest
        dialog.pattern = "*"
        dialog.sort_by("date")
        assert dialog._entries[2:] == ["b.py", "c.pyi", "a.txt"]  # the newest first
        dialog.sort_by("extension")
        assert dialog._entries[2:] == ["b.py", "c.pyi", "a.txt"]
        with pytest.raises(ValueError):
            dialog.sort_by("colour")


async def test_the_local_menu_sorts_and_shows_hidden_files(folder):
    app = Desk()
    async with app.run_test(size=(100, 30)) as pilot:
        dialog = FileDialog("Open", folder)
        await opened(pilot, app, dialog)
        await pilot.press("alt+f10")
        await wait_for(pilot, lambda: isinstance(app.screen, LocalMenu), what="the local menu")
        await pilot.press("d")  # Sort by date
        await wait_for(pilot, lambda: dialog.sort == "date", what="sorted by date")
        await pilot.click(dialog.list, offset=(3, 1), button=3)
        await wait_for(pilot, lambda: isinstance(app.screen, LocalMenu), what="the menu on a right click")
        await pilot.press("h")
        await wait_for(pilot, lambda: dialog.show_hidden, what="hidden files shown")


async def test_file_types_change_the_wildcard(folder):
    app = Desk()
    async with app.run_test(size=(100, 30)) as pilot:
        dialog = FileDialog("Open", folder, filters=[("Python files", "*.py;*.pyi"), ("Text", "*.txt")])
        await opened(pilot, app, dialog)
        assert dialog.pattern == "*.py;*.pyi" and dialog.input.data == "*.py;*.pyi"
        assert dialog._entries == ["..", "src/", "b.py", "c.pyi"] and dialog.has_class("-filters")
        dialog.current = dialog.type_box
        await pilot.press("down")
        await wait_for(pilot, lambda: dialog._entries == ["..", "src/", "a.txt"], what="the text files")
        assert dialog.input.data == "*.txt" and dialog.type_box.value == "Text"


async def test_the_folder_as_breadcrumbs_and_backspace(folder):
    app = Desk()
    async with app.run_test(size=(100, 30)) as pilot:
        dialog = FileDialog("Open", folder / "src" / "deep")
        await opened(pilot, app, dialog)
        dialog.list.focus()
        bar: PathBar = dialog.path_bar
        assert bar.text.endswith("src/deep/*") or bar.text.endswith("src\\deep\\*")
        start = bar.text.rindex("src")
        assert bar.folder_at(start) == (folder / "src").resolve() and bar.folder_at(start + 3) is None
        await pilot.click(bar, offset=(start + 1, 0))
        await wait_for(pilot, lambda: dialog.directory == (folder / "src").resolve(), what="up by a click")
        dialog.current = dialog.list
        await pilot.press("backspace")  # no filter typed: up a folder, the bar on the one we came from
        await wait_for(pilot, lambda: dialog.directory == folder.resolve(), what="up by Backspace")
        assert dialog._entries[dialog.list.current] == "src/"
        await pilot.press("b", "backspace")  # with a filter typed, Backspace edits it
        assert dialog.directory == folder.resolve()


def test_a_long_folder_keeps_its_end():
    bar = PathBar()
    deep = Path("/a-very-long-folder-name/another-long-one/and-the-last")
    text = bar.show(deep, "*", 30)
    assert len(text) == 30 and text.startswith("...") and text.endswith("and-the-last/*".replace("/", os.sep)
                                                                       if os.name == "nt" else "and-the-last/*")
    assert bar.folder_at(text.index("and-the-last")) == deep
    assert all(start >= 3 for start, _end, _folder in bar.parts)
    root = Path(Path.cwd().anchor)
    bar.show(root / "a" / "b", "", 30)
    assert bar.folder_at(0) == root and bar.folder_at(len(bar.text) - 1) == root / "a" / "b"


async def test_several_files_are_marked_with_ins(folder):
    app = Desk()
    async with app.run_test(size=(100, 30)) as pilot:
        dialog = FileDialog("Open", folder, multiple=True)
        await opened(pilot, app, dialog)
        dialog.current = dialog.list
        dialog.list.focus()  # Textual's focus too, as Tab gives it
        dialog.list.focus_original(dialog._entries.index("a.txt"))
        await pilot.press("insert", "insert")  # a.txt, then b.py (the bar moves down)
        dialog.list.focus_original(dialog._entries.index("src/"))
        await pilot.press("insert")  # a folder is never marked (the bar moves down all the same)
        assert dialog.marked == {"a.txt", "b.py"} and "√a.txt" in dialog.list.render_line(
            dialog._entries.index("a.txt") - dialog.list.top_item).text
        dialog.list.focus_original(dialog._entries.index("src/"))
        await pilot.press("enter")  # Enter on a folder still opens it, and the marks of this folder go
        await wait_for(pilot, lambda: dialog.directory == (folder / "src").resolve(), what="src")
        assert dialog.marked == set()
        await pilot.press("backspace")
        await wait_for(pilot, lambda: dialog.directory == folder.resolve(), what="back")
        dialog.toggle_mark(dialog._entries.index("c.pyi"))
        dialog.toggle_mark(dialog._entries.index("a.txt"))
        dialog.input.data = "b.py"  # the name line on a file not marked: OK gives the marked ones all the same
        dialog.current = dialog.input
        dialog.input.focus()
        await pilot.press("enter")
        await wait_for(pilot, lambda: app.results == [Command.OK], what="OK")
        assert dialog.chosen_all == [(folder / "a.txt").resolve(), (folder / "c.pyi").resolve()]  # list order
        assert dialog.chosen == dialog.chosen_all[0]


async def test_save_checks_the_name_and_asks_before_replacing(folder, monkeypatch):
    app = Desk()
    async with app.run_test(size=(100, 30)) as pilot:
        dialog = FileDialog("Save", folder, save=True)
        await opened(pilot, app, dialog)
        # Windows' rules on any system (os.name cannot be faked: pathlib follows it)
        monkeypatch.setattr(dialogs, "name_problem", functools.partial(name_problem, windows=True))
        dialog.input.data = "bad|name.txt"
        dialog.current = dialog.input
        await pilot.press("enter")
        await pilot.pause()
        monkeypatch.undo()
        assert app.results == [] and dialog.info_lines[1] == "A name cannot hold |"
        dialog.input.data = "a.txt"
        await pilot.press("enter")
        await wait_for(pilot, lambda: isinstance(getattr(app.screen, "dialog", None), MessageBox), what="the question")
        await pilot.press("n")
        await wait_for(pilot, lambda: app.screen.dialog is dialog, what="back in the dialog")
        assert app.results == [] and dialog.chosen is None
        await pilot.press("enter")
        await wait_for(pilot, lambda: isinstance(getattr(app.screen, "dialog", None), MessageBox), what="again")
        await pilot.press("y")
        await wait_for(pilot, lambda: app.results == [Command.OK], what="replaced")
        assert dialog.chosen == (folder / "a.txt").resolve()


async def test_open_needs_a_file_that_exists_and_cancel_chooses_nothing(folder):
    app = Desk()
    async with app.run_test(size=(100, 30)) as pilot:
        dialog = FileDialog("Open", folder, must_exist=True)
        await opened(pilot, app, dialog)
        dialog.input.data = "missing.txt"
        dialog.current = dialog.input
        await pilot.press("enter")
        await pilot.pause()
        assert app.results == [] and dialog.info_lines[1] == "No such file: missing.txt"
        dialog.input.data = "nowhere/missing.txt"
        await pilot.press("enter")
        await pilot.pause()
        assert app.results == [] and dialog.info_lines[1].startswith("No such folder")
        await pilot.press("escape")
        await wait_for(pilot, lambda: app.results == [Command.CANCEL], what="cancelled")
        assert dialog.chosen is None and dialog.chosen_all == []


@pytest.mark.skipif(sys.platform == "win32" or (hasattr(os, "geteuid") and os.geteuid() == 0),
                    reason="folder permissions: POSIX, not as root")
async def test_a_folder_that_cannot_be_read_is_not_entered(folder):
    locked = folder / "locked"
    locked.mkdir()
    locked.chmod(0)
    try:
        app = Desk()
        async with app.run_test(size=(100, 30)) as pilot:
            dialog = FileDialog("Open", folder)
            await opened(pilot, app, dialog)
            dialog.input.data = "locked"
            dialog.current = dialog.input
            await pilot.press("enter")
            await pilot.pause()
            assert dialog.directory == folder.resolve() and dialog.info_lines[1].startswith("Cannot read")
            assert "locked" in dialog.info_lines[1]
    finally:
        locked.chmod(0o755)


def can_link(tmp_path: Path) -> bool:
    try:
        (tmp_path / "probe").symlink_to(tmp_path)
    except (OSError, NotImplementedError):
        return False
    (tmp_path / "probe").unlink()
    return True


async def test_links_to_folders_and_broken_links(folder):
    if not can_link(folder):
        pytest.skip("symbolic links need a privilege on this Windows")
    (folder / "to-src").symlink_to(folder / "src", target_is_directory=True)
    (folder / "gone.txt").symlink_to(folder / "nothing.txt")
    app = Desk()
    async with app.run_test(size=(100, 30)) as pilot:
        dialog = FileDialog("Open", folder, must_exist=True)
        await opened(pilot, app, dialog)
        assert "to-src/" in dialog._entries and "gone.txt" in dialog._entries  # a link to a folder is a folder
        dialog.list.focus_original(dialog._entries.index("gone.txt"))
        assert "Broken link" in dialog.info_lines[1]
        dialog.list.focus_original(dialog._entries.index("to-src/"))
        assert "Link" in dialog.info_lines[1]
        dialog.input.data = "gone.txt"
        dialog.current = dialog.input
        await pilot.press("enter")
        await pilot.pause()
        assert app.results == [] and dialog.info_lines[1] == "No such file: gone.txt"
        dialog.input.data = "to-src"
        await pilot.press("enter")
        await wait_for(pilot, lambda: dialog.directory == (folder / "src").resolve(), what="through the link")


@pytest.mark.skipif(sys.platform != "win32", reason="Windows paths")
async def test_windows_paths_with_backslashes_and_drives(folder):
    app = Desk()
    async with app.run_test(size=(100, 30)) as pilot:
        dialog = FileDialog("Open", folder)
        await opened(pilot, app, dialog)
        dialog.input.data = str(folder / "src" / "deep")  # C:\...\src\deep
        dialog.current = dialog.input
        await pilot.press("enter")
        await wait_for(pilot, lambda: dialog.directory == (folder / "src" / "deep").resolve(), what="deep")
        dialog.input.data = "..\\..\\b.py"
        await pilot.press("enter")
        await wait_for(pilot, lambda: app.results == [Command.OK], what="chosen")
        assert dialog.chosen == (folder / "b.py").resolve()


async def test_the_helpers(folder):
    app = Desk()
    async with app.run_test(size=(100, 30)) as pilot:
        answers: list = []

        async def run(coro) -> None:
            answers.append(await coro)

        app.run_worker(run(open_files(app, "Open", folder)))
        await wait_for(pilot, lambda: dialog_ready(app) and app.screen.dialog._entries, what="open_files")
        dialog = app.screen.dialog
        assert dialog.multiple and dialog.must_exist
        dialog.input.data = "b.py"
        dialog.current = dialog.input
        await pilot.press("enter")
        await wait_for(pilot, lambda: answers, what="the file")
        assert answers.pop() == [(folder / "b.py").resolve()]

        app.run_worker(run(open_file(app, "Open", folder)))
        await wait_for(pilot, lambda: dialog_ready(app) and app.screen.dialog._entries, what="open_file")
        await pilot.press("escape")
        await wait_for(pilot, lambda: answers, what="cancelled")
        assert answers.pop() is None

        app.run_worker(run(save_file(app, "Save", folder, "new.txt")))
        await wait_for(pilot, lambda: dialog_ready(app) and app.screen.dialog._entries, what="save_file")
        assert app.screen.dialog.save
        await pilot.press("enter")
        await wait_for(pilot, lambda: answers, what="saved")
        assert answers.pop() == (folder / "new.txt").resolve()

        app.run_worker(run(choose_folder(app, "Folder", folder)))
        await wait_for(pilot, lambda: dialog_ready(app) and app.screen.dialog._entries, what="choose_folder")
        app.screen.dialog.input.data = "."
        app.screen.dialog.current = app.screen.dialog.input
        await pilot.press("enter")
        await wait_for(pilot, lambda: answers, what="the folder")
        assert answers.pop() == folder.resolve()
