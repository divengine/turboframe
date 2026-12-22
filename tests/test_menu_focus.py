# SPDX-License-Identifier: GPL-3.0-or-later
"""While a menu is open the keys belong to it: a focus restore queued when a window came up (DeskTop.current), or a
window added in the background, does not take the focus from the menu box (#135). When the menu closes with Esc the
window on top has the focus where it had it; when it runs a command, the command decides."""

from __future__ import annotations

import pytest
from textual.widgets import Input
from textual_vision.constants import Command
from textual_vision.events import CommandMessage
from textual_vision.menus import Menu, MenuBox, MenuItem, SubMenu

from turboframe.testing import dialog_ready, wait_for
from turboframe.ui.app import DesktopApp
from turboframe.ui.desktop import restore_focus
from turboframe.ui.dialogs import DialogScreen, information
from turboframe.ui.windows import TVWindow

SIZE = (100, 30)
CM_SAVE_AS, CM_OTHER = Command.USER + 1, Command.USER + 2


class EditWindow(TVWindow):
    def compose_content(self):
        yield Input(id=f"{self.title}-a")
        yield Input(id=f"{self.title}-b")
        yield Input(id=f"{self.title}-c")


class App(DesktopApp):
    def __init__(self) -> None:
        super().__init__()
        self.ran: list[int] = []
        self.focus_on_other = None  # where the command Other puts the focus

    def init_menu_bar(self) -> Menu:
        return Menu([SubMenu("~F~ile", MenuItem("Save ~a~s...", CM_SAVE_AS), MenuItem("~O~ther", CM_OTHER))])

    def on_mount(self) -> None:
        self.window = EditWindow(title="one")
        self.insert_window(self.window)

    def on_command_message(self, message: CommandMessage) -> None:
        if message.command in (CM_SAVE_AS, CM_OTHER):
            message.stop()
            self.ran.append(message.command)
            if message.command == CM_SAVE_AS:
                self.run_worker(self.run_dialog(information("Save as", "A dialog")))
            elif self.focus_on_other is not None:
                self.focus_on_other.focus()


def menu_has_focus(app) -> bool:
    return any(b.is_mounted and b.has_focus for b in app.screen.query(MenuBox))


async def open_file_menu(app, pilot):
    second = app.query_one("#one-b", Input)
    await wait_for(pilot, lambda: app.focused is app.query_one("#one-a", Input), what="the window's focus")
    second.focus()
    await pilot.pause()
    await pilot.press("alt+f")
    await wait_for(pilot, lambda: menu_has_focus(app), what="the File menu with the focus")
    return second


async def test_a_pending_restore_leaves_the_keys_to_the_open_menu():
    app = App()
    async with app.run_test(size=SIZE) as pilot:
        second = await open_file_menu(app, pilot)
        restore_focus(app.window)  # what DeskTop.current queued when the window came up a moment earlier
        await pilot.pause()
        assert menu_has_focus(app) and app.menu_bar.active
        await pilot.press("a")
        await wait_for(pilot, lambda: app.ran == [CM_SAVE_AS], what="Save as run by its letter")
        assert second.value == ""
        await wait_for(pilot, lambda: dialog_ready(app), what="the command's dialog")
        assert not app.menu_bar.active
        for _ in range(3):
            await pilot.pause()
        assert isinstance(app.screen, DialogScreen)  # the window did not take the focus from the dialog
        assert app.focused is not None and app.focused.screen is app.screen


@pytest.mark.parametrize("pending_restore", [False, True])
async def test_esc_gives_the_focus_back_where_it_was_in_the_window_on_top(pending_restore):
    app = App()
    async with app.run_test(size=SIZE) as pilot:
        second = await open_file_menu(app, pilot)
        if pending_restore:
            restore_focus(app.window)
            await pilot.pause()
        await pilot.press("escape")
        await wait_for(pilot, lambda: not app.screen.query(MenuBox), what="the menu closed")
        await wait_for(pilot, lambda: app.focused is second, what="the focus back in the window")
        assert not app.menu_bar.active
        await pilot.press("x")
        assert second.value == "x"


async def test_a_window_added_in_the_background_does_not_take_the_focus_from_the_menu():
    app = App()
    async with app.run_test(size=SIZE) as pilot:
        await open_file_menu(app, pilot)
        late = EditWindow(title="late")

        async def add() -> None:
            app.insert_window(late)

        app.run_worker(add())
        await wait_for(pilot, lambda: late.is_mounted, what="the window added")
        for _ in range(3):
            await pilot.pause()
        assert menu_has_focus(app) and app.menu_bar.active
        await pilot.press("o")
        await wait_for(pilot, lambda: app.ran == [CM_OTHER], what="Other run by its letter")
        assert app.query_one("#late-a", Input).value == ""
        # The command did not move the focus: the window on top (the one added) gets it.
        await wait_for(pilot, lambda: app.focused is app.query_one("#late-a", Input),
                       what="the new window's focus")


async def test_a_window_raised_while_a_menu_is_open_leaves_it_the_focus_and_a_command_decides_after():
    app = App()
    async with app.run_test(size=SIZE) as pilot:
        other = EditWindow(title="two")
        app.insert_window(other)
        await wait_for(pilot, lambda: other.is_mounted and app.focused is other.query_one("#two-a", Input),
                       what="the second window")
        app.desktop.current = app.window
        await open_file_menu(app, pilot)
        app.desktop.current = other  # raised from code (a background job) while the menu is open
        for _ in range(3):
            await pilot.pause()
        assert menu_has_focus(app) and app.menu_bar.active
        app.focus_on_other = app.query_one("#two-c", Input)
        await pilot.press("o")
        await wait_for(pilot, lambda: app.ran == [CM_OTHER], what="Other run by its letter")
        await wait_for(pilot, lambda: app.focused is app.focus_on_other, what="the focus where the command put it")
        for _ in range(3):
            await pilot.pause()
        assert app.focused is app.focus_on_other
