# SPDX-License-Identifier: GPL-3.0-or-later
# Adapted from divengine/divide, tests/test_history.py (shown_path, file_info) and tests/test_search.py (the
# Find, Replace and Go to line dialogs), 44f714b131395d3528155268cfb4ebc6fb877e01;
# changes: the dialogs in a bare desktop, run on their own instead of through divide's editor.
"""The dialogs over a bare desktop: message boxes, File, Find and Replace, Go to line, one line with Browse."""

from __future__ import annotations

import os
from datetime import datetime
from pathlib import Path

import pytest
from rich.cells import cell_len
from textual_vision.app import Application
from textual_vision.constants import Command

from turboframe import i18n
from turboframe.search import SearchOptions
from turboframe.ui import history, themes
from turboframe.ui.desktop import FRAMEWORK_COMMANDS
from turboframe.ui.dialogs import (CM_BROWSE, CM_CHANGE_ALL, DialogScreen, FileDialog, GotoLineDialog, InputDialog,
                                   MessageBox, SearchDialog, TVDialog, _Dialog, confirm, file_info, information,
                                   replace_prompt, shown_path)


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

    def run_dialog(self, dialog: TVDialog) -> None:
        self.push_screen(DialogScreen(dialog), callback=self.results.append)


async def settle(pilot, times: int = 6) -> None:
    for _ in range(times):
        await pilot.pause()


def test_names_and_commands():
    assert _Dialog is TVDialog
    assert CM_CHANGE_ALL in FRAMEWORK_COMMANDS and CM_BROWSE in FRAMEWORK_COMMANDS and CM_CHANGE_ALL != CM_BROWSE


def test_shown_path(monkeypatch, tmp_path):
    monkeypatch.setattr("pathlib.Path.home", lambda: tmp_path)
    assert shown_path(tmp_path / "work" / "*") == "~/work/*"
    assert shown_path(Path("/elsewhere/x")) == str(Path("/elsewhere/x"))  # as the system writes it


def test_file_info(tmp_path):
    path = tmp_path / "about.pas"
    path.write_text("x" * 77, encoding="utf-8")
    when = datetime(2019, 5, 4, 22, 16).timestamp()
    os.utime(path, (when, when))
    line = file_info(path, "about.pas", 50)
    assert line.startswith("about.pas") and line.endswith("77  May 4, 2019  10:16pm") and len(line) <= 50
    assert "Directory" in file_info(tmp_path, "../", 50)


def test_file_info_counts_cells(tmp_path):
    name = "\u65e5\u672c\u8a9e" * 8 + ".txt"  # 24 CJK characters: 48 cells (#22)
    path = tmp_path / name
    path.write_text("x", encoding="utf-8")
    line = file_info(path, name, 50)
    assert cell_len(line) <= 50 and "..." in line and line.rstrip().endswith("m")  # the size and time still shown
    assert cell_len(file_info(tmp_path / "gone", name, 20)) <= 20


async def test_message_box_letters_default_and_own_buttons():
    app = Desk()
    async with app.run_test(size=(100, 30)) as pilot:
        app.run_dialog(confirm("Run", "Run it?"))
        await settle(pilot)
        await pilot.press("n")  # a plain letter presses its button
        await settle(pilot)
        app.run_dialog(MessageBox("Run", "Run it?", [("~R~un", Command.YES, "yes"), ("~N~o", Command.NO, "no")],
                                  default=1))
        await settle(pilot)
        await pilot.press("enter")  # the safe answer has the focus and is the default
        await settle(pilot)
        app.run_dialog(replace_prompt())
        await settle(pilot)
        await pilot.press("a")  # All: a command of the box's own
        await settle(pilot)
        app.run_dialog(information("Done", "Nothing more."))
        await settle(pilot)
        await pilot.press("escape")
        await settle(pilot)
        assert app.results == [Command.NO, Command.NO, CM_CHANGE_ALL, Command.CANCEL]


async def test_message_box_is_as_tall_as_its_wide_text():
    box = MessageBox("Wide", "字" * 46, [("O~K~", Command.OK, "ok")], width=52)  # 92 cells: two lines of 46
    assert box.styles.height.value == 2 + 7


async def test_file_dialog_chooses_a_file_and_remembers_it(tmp_path):
    (tmp_path / "a.txt").write_text("a", encoding="utf-8")
    (tmp_path / "b.py").write_text("b", encoding="utf-8")
    (tmp_path / "sub").mkdir()
    app = Desk()
    async with app.run_test(size=(100, 30)) as pilot:
        dialog = FileDialog("Open", tmp_path, pattern="*.txt")
        app.run_dialog(dialog)
        await settle(pilot)
        assert dialog.ok_label == "~O~pen" and dialog.input.data == "*.txt"
        assert "a.txt" in dialog._entries and "b.py" not in dialog._entries and "sub/" in dialog._entries
        dialog.input.data = "a.txt"
        await pilot.press("enter")
        await settle(pilot)
        assert app.results == [Command.OK] and dialog.chosen == (tmp_path / "a.txt").resolve()
        assert history.entries("file") == ["a.txt"]


async def test_file_dialog_extra_buttons_and_folders(tmp_path):
    (tmp_path / "sub").mkdir()
    (tmp_path / "a.txt").write_text("a", encoding="utf-8")
    app = Desk()
    async with app.run_test(size=(100, 30)) as pilot:
        new = Command.USER + 7
        dialog = FileDialog("Folder", tmp_path, folders=True, buttons=[("~N~ew", new, "new")])
        app.run_dialog(dialog)
        await settle(pilot)
        assert dialog._entries and all(e.endswith("/") or e in ("..", ".") for e in dialog._entries)
        await pilot.click("#new")
        await settle(pilot)
        assert app.results == [new]


async def test_file_dialog_selects_the_name_when_told(tmp_path):
    app = Desk()
    async with app.run_test(size=(100, 30)) as pilot:
        dialog = FileDialog("Open", tmp_path, pattern="*.txt", select_name=True)
        app.run_dialog(dialog)
        await settle(pilot)
        await pilot.press(*"new.txt")
        await settle(pilot)
        assert dialog.input.data == "new.txt"  # typing replaced the wildcard


async def test_an_application_selects_the_name_in_all_its_file_dialogs(tmp_path, monkeypatch):
    monkeypatch.setattr(FileDialog, "SELECT_NAME", True)
    assert FileDialog("Open", tmp_path).select_name and not FileDialog("Open", tmp_path, select_name=False).select_name
    monkeypatch.setattr(FileDialog, "SELECT_NAME", False)
    assert not FileDialog("Open", tmp_path).select_name


async def test_find_and_replace_dialogs_collect_their_options():
    app = Desk()
    async with app.run_test(size=(100, 30)) as pilot:
        find = SearchDialog(replace=False, query="old", replacement="", options=SearchOptions())
        app.run_dialog(find)
        await settle(pilot)
        await pilot.press(*"needle")  # the prefill is selected: typing replaces it
        find.flags.value = 1 | 4
        await pilot.press("enter")
        await settle(pilot)
        assert find.search_text == "needle" and find.options.case_sensitive and find.options.regex
        replace = SearchDialog(replace=True, query="a", replacement="b", options=SearchOptions(prompt=True))
        app.run_dialog(replace)
        await settle(pilot)
        await pilot.click("#all")
        await settle(pilot)
        assert app.results == [Command.OK, CM_CHANGE_ALL] and replace.replacement == "b" and replace.options.prompt
        assert history.entries("find") == ["a", "needle"] and history.entries("replace") == ["b"]


async def test_goto_line_wants_a_line_number():
    app = Desk()
    async with app.run_test(size=(100, 30)) as pilot:
        dialog = GotoLineDialog(12)
        app.run_dialog(dialog)
        await settle(pilot)
        await pilot.press(*"x", "enter")
        await settle(pilot)
        assert app.results == [] and dialog.line is None  # not a number: the dialog stays
        await pilot.press("backspace", *"42", "enter")
        await settle(pilot)
        assert app.results == [Command.OK] and dialog.line == 42


async def test_input_dialog_and_its_history():
    app = Desk()
    async with app.run_test(size=(100, 30)) as pilot:
        dialog = InputDialog("Rename", "~N~ew name", "old")
        app.run_dialog(dialog)
        await settle(pilot)
        dialog.input.data = "new"
        await pilot.press("enter")
        await settle(pilot)
        assert app.results == [Command.OK] and dialog.value == "new"
        assert history.entries("input:Rename") == ["new"]


async def test_the_dialogs_in_spanish(tmp_path):
    i18n.use("es")
    try:
        app = Desk()
        async with app.run_test(size=(100, 30)) as pilot:
            dialog = FileDialog("Abrir", tmp_path)
            app.run_dialog(dialog)
            await settle(pilot)
            assert dialog.ok_label != "~O~pen"  # the default label is translated when the dialog is made
            assert "Cancel" not in [b.text for b in dialog.query("Button")]
    finally:
        i18n.use("en")


async def test_a_dialog_is_ready_once_its_text_is_selected():
    """dialog_ready waits for the dialog's own start-up: the line's text selected after the first refresh. A key
    pressed before that was selected with the text and replaced by the next one (seen as 'ad name' for 'bad
    name' on a slow machine)."""
    from turboframe.testing import dialog_ready, wait_for

    app = Desk()
    async with app.run_test(size=(80, 24)) as pilot:
        dialog = GotoLineDialog(1234)
        assert not dialog.ready
        app.run_dialog(dialog)
        await wait_for(pilot, lambda: dialog_ready(app), what="the dialog")
        assert dialog.ready and (dialog.input._sel_start, dialog.input._sel_end) == (0, 4)
        await pilot.press("5", "6")
        assert dialog.input.data == "56"



async def test_keys_typed_while_a_dialog_opens_replace_its_text():
    """The line's text was selected only after the first refresh: '4' typed before that went in front of the '1'
    and was selected with it, and '2' replaced both, so Go to line got 2 for 42 (RT-TF-1 on Windows, #119)."""
    from turboframe.testing import wait_for

    app = Desk()
    async with app.run_test(size=(80, 24)) as pilot:
        dialog = GotoLineDialog(1)
        later: list = []
        dialog.call_after_refresh = lambda callback, *args: later.append((callback, args)) or True  # not yet
        app.run_dialog(dialog)
        await wait_for(pilot, lambda: dialog.input.is_mounted and dialog.input.has_focus, what="the dialog")
        await pilot.press("4", "2")
        for callback, args in later:  # the first refresh comes after the keys
            callback(*args)
        assert dialog.input.data == "42"
        await pilot.press("enter")
        await settle(pilot)
        assert app.results == [Command.OK] and dialog.line == 42

def test_the_browse_title_is_translated():
    """#55: the Browse dialog's title said "browse" in English whatever the language."""
    dialog = InputDialog("Script", "~F~ile", "", browse=("*.py", Path(".")))
    assert dialog.title_text() == "Script: browse"
    i18n.use("es")
    try:
        assert dialog.title_text() == "Script: examinar"
    finally:
        i18n.use("en")
