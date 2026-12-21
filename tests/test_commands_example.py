# SPDX-License-Identifier: GPL-3.0-or-later
"""examples/commands: what its docstring says to try."""

from __future__ import annotations

import sys
from pathlib import Path

from textual.widgets import TextArea
from textual_vision.menus import MenuBox

from turboframe.testing import dialog_ready, wait_for
from turboframe.ui.localmenu import LocalMenu
from turboframe.ui.palette import PaletteDialog

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "examples" / "commands"))

import commands_desk as desk  # noqa: E402

SIZE = (100, 30)


def log_text(app) -> str:
    return app.log_window.query_one(TextArea).text


def in_note(app) -> bool:
    return isinstance(app.focused, TextArea) and isinstance(app.active_window(), desk.NoteWindow)


async def test_save_wrap_one_key_two_scopes_and_the_focus():
    app = desk.CommandsDesk()
    async with app.run_test(size=SIZE) as pilot:
        await wait_for(pilot, lambda: in_note(app), what="the note")
        assert app.command_problems() == []
        assert not app.command_enabled(desk.CM_SAVE)  # nothing changed yet
        await pilot.press(*"hello")
        await wait_for(pilot, lambda: app.command_enabled(desk.CM_SAVE), what="Save")
        await pilot.press("f2", "f8")
        await wait_for(pilot, lambda: "notes.save in Note 1" in log_text(app) and app.note().text.soft_wrap,
                       what="saved and wrapped")
        assert app.is_checked(desk.CM_WRAP)
        await pilot.press("alt+v")
        await wait_for(pilot, lambda: app.screen.query(MenuBox), what="the View menu")
        assert app.screen.query_one(MenuBox).menu.items[0].name.startswith("√")
        await pilot.press("escape")

        await pilot.press("ctrl+l")  # in the note: empties it
        await wait_for(pilot, lambda: app.note().text.text == "", what="the note emptied")
        await pilot.press("f4")  # the log on top: the same key clears it
        await wait_for(pilot, lambda: app.active_window() is app.log_window, what="the log")
        await pilot.press("ctrl+l")
        await wait_for(pilot, lambda: log_text(app) == "", what="the log cleared")
        await pilot.press("alt+1")
        await wait_for(pilot, lambda: in_note(app), what="the note's text, focused again")


async def test_the_local_menu_and_the_palette():
    app = desk.CommandsDesk()
    async with app.run_test(size=SIZE) as pilot:
        await wait_for(pilot, lambda: in_note(app), what="the note")
        await pilot.press("alt+f10")
        await wait_for(pilot, lambda: isinstance(app.screen, LocalMenu), what="the local menu")
        box = app.screen.query_one(MenuBox)
        assert [(i.name.strip(), i.disabled) for i in box.menu.items if not i.is_separator] == [
            ("~S~ave", True), ("~E~mpty note", False), ("~W~ord wrap", False)]
        await pilot.press("escape")
        await wait_for(pilot, lambda: in_note(app), what="back in the note")
        await pilot.press("alt+p")
        await wait_for(pilot, lambda: dialog_ready(app), what="the palette")  # its line takes keys
        await pilot.press(*"hidden")
        palette = app.screen.query_one(PaletteDialog)
        await wait_for(pilot, lambda: [i.text for i in palette.list.rows][:1] == ["Hidden thing"], what="the match")
        await pilot.press("enter")
        await wait_for(pilot, lambda: "hidden" in log_text(app), what="the command off every menu")


async def test_keys_by_name_and_what_cannot_be_given(tmp_path):
    app = desk.CommandsDesk({"notes.save": "ctrl+s", "view.wrap": "alt+e", "nothing": "f9"})
    async with app.run_test(size=SIZE) as pilot:
        await wait_for(pilot, lambda: "keys: nothing: no such command" in log_text(app), what="the refusals")
        assert "keys: view.wrap: Alt+E is the menu bar's or a window number's" in log_text(app)
        assert app.status_line.current_items[0].text == "~Ctrl+S~ Save"
        await wait_for(pilot, lambda: in_note(app), what="the note")
        await pilot.press("x", "ctrl+s")
        await wait_for(pilot, lambda: "notes.save" in log_text(app), what="saved with the new key")
