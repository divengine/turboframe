# SPDX-License-Identifier: GPL-3.0-or-later
"""Commands defined once (turboframe.ui.commands): their keys, menus, status line, hints, palette and local menus
follow whether they can run (disabled, scope, a dialog over them, the application's say) and whether they are
checked; keys change by name, refused when they clash; the window brought up gets its focus back."""

from __future__ import annotations

import pytest
from textual.binding import Binding
from textual.widgets import Input
from textual_vision.constants import Command
from textual_vision.events import CommandMessage
from textual_vision.menus import Menu, MenuBox, Separator, SubMenu
from textual_vision.status_line import StatusDef

from turboframe.testing import dialog_ready, wait_for
from turboframe.ui.app import DesktopApp
from turboframe.ui.commands import CHECK, CommandDef, key_label, scopes_overlap
from turboframe.ui.dialogs import information
from turboframe.ui.palette import PaletteMixin
from turboframe.ui.windows import TVWindow

SIZE = (100, 30)
CM_SAVE, CM_WRAP, CM_EDIT_ONLY, CM_LOG_ONLY, CM_HIDDEN, CM_ANY_TIME, CM_FREE = (Command.USER + n for n in range(1, 8))


class EditWindow(TVWindow):
    def compose_content(self):
        yield Input(id=f"{self.title}-a")
        yield Input(id=f"{self.title}-b")


class LogWindow(TVWindow):
    def compose_content(self):
        yield Input(id="log")


class App(PaletteMixin, DesktopApp):
    COMMAND_DEFS = [
        CommandDef(CM_SAVE, "file.save", "~S~ave", "f2", "Save the file"),
        CommandDef(CM_WRAP, "view.wrap", "~W~ord wrap", "ctrl+w", "Wrap long lines", checkable=True),
        CommandDef(CM_EDIT_ONLY, "edit.only", "~E~dit thing", "f5", "Only in an editor", scope=EditWindow),
        CommandDef(CM_LOG_ONLY, "log.only", "~L~og thing", "f5", "Only in the log", scope=LogWindow),
        CommandDef(CM_HIDDEN, "hidden", "Hidden command", "f7", "On no menu"),
        CommandDef(CM_ANY_TIME, "any.time", "~A~ny time", "f8", "Over dialogs too", modal=True),
        CommandDef(CM_FREE, "free", "~F~ree", "", "No key"),
    ]

    def __init__(self) -> None:
        super().__init__()
        self.ran: list[int] = []
        self.dirty = True

    def init_menu_bar(self) -> Menu:
        return Menu([SubMenu("~F~ile", self.menu_item(CM_SAVE), Separator(), self.menu_item(CM_FREE)),
                     SubMenu("~V~iew", self.menu_item(CM_WRAP), self.menu_item(CM_EDIT_ONLY),
                             self.menu_item(CM_LOG_ONLY), self.menu_item(CM_ANY_TIME))])

    def init_status_line(self) -> list[StatusDef]:
        return [StatusDef(0, 0xFFFF, [self.status_item(CM_SAVE), self.status_item(CM_FREE)])]

    def command_available(self, command: int) -> bool:
        return self.dirty if command == CM_SAVE else True

    def on_mount(self) -> None:
        self.insert_window(EditWindow("one", number=1))

    def on_command_message(self, message: CommandMessage) -> None:
        if message.command in self.command_defs():
            self.ran.append(int(message.command))
            message.prevent_default()


async def started(pilot, app: App) -> None:
    await wait_for(pilot, lambda: getattr(app.focused, "id", None) == "one-a", what="the first input")


def menu_entries(app: App, title: str) -> dict[str, bool]:
    """The open menu box's items: their text and whether they can be chosen."""
    box = app.screen.query_one(MenuBox)
    return {item.name: not item.disabled for item in box.menu.items if not item.is_separator}


def test_keys_as_menus_write_them():
    assert [key_label(k) for k in ("f2", "ctrl+shift+f", "alt+x", "delete", "pageup", "ctrl+a", "")] == [
        "F2", "Ctrl+Shift+F", "Alt+X", "Del", "PgUp", "Ctrl+A", ""]


def test_scopes_overlap_when_one_class_derives_from_the_other():
    class Sub(EditWindow):
        pass

    assert scopes_overlap(None, EditWindow) and scopes_overlap(EditWindow, Sub)
    assert not scopes_overlap(EditWindow, LogWindow) and not scopes_overlap((EditWindow,), (LogWindow,))


@pytest.mark.parametrize("defs, said", [
    ([CommandDef(CM_SAVE, "a", "A", "f2"), CommandDef(CM_SAVE, "b", "B", "f3")], "is a's too"),
    ([CommandDef(CM_SAVE, "a", "A", "f2"), CommandDef(CM_WRAP, "a", "B", "f3")], "name is used twice"),
    ([CommandDef(CM_SAVE, "a", "A", "f2"), CommandDef(CM_WRAP, "b", "B", "f2")], "F2 is a's too"),
    ([CommandDef(CM_SAVE, "a", "A", "f2", scope=EditWindow), CommandDef(CM_WRAP, "b", "B", "f2")], "F2 is a's"),
    ([CommandDef(CM_SAVE, "a", "A", "f10")], "menu bar's"),
    ([CommandDef(CM_SAVE, "a", "A", "alt+3")], "window number's"),
])
def test_a_class_with_clashing_commands_is_refused(defs, said):
    with pytest.raises(ValueError, match=said):
        type("Bad", (DesktopApp,), {"COMMAND_DEFS": defs})


def test_a_subclass_changes_keys_by_name_not_by_redefining():
    with pytest.raises(ValueError, match="set_command_keys"):
        type("Bad", (App,), {"COMMAND_DEFS": [CommandDef(CM_SAVE, "file.save", "~S~ave", "f3")]})


async def test_a_key_runs_its_command_only_when_it_can_run():
    app = App()
    async with app.run_test(size=SIZE) as pilot:
        await started(pilot, app)
        await pilot.press("f2", "ctrl+w")
        await wait_for(pilot, lambda: app.ran == [CM_SAVE, CM_WRAP], what="both")
        app.dirty = False  # command_available: nothing to save
        app.disable_commands(CM_WRAP)
        await pilot.press("f2", "ctrl+w", "x")
        await pilot.pause()
        assert app.ran == [CM_SAVE, CM_WRAP]
        assert app.query_one("#one-a", Input).value == "x"  # the keys went on to the input
        app.enable_commands(CM_WRAP)
        await pilot.press("ctrl+w")
        await wait_for(pilot, lambda: app.ran[-1] == CM_WRAP, what="enabled again")


async def test_one_key_two_scopes_the_focus_chooses():
    app = App()
    async with app.run_test(size=SIZE) as pilot:
        await started(pilot, app)
        await pilot.press("f5")
        await wait_for(pilot, lambda: app.ran == [CM_EDIT_ONLY], what="the editor's")
        app.insert_window(LogWindow("log", number=2))
        await wait_for(pilot, lambda: getattr(app.focused, "id", None) == "log", what="the log's input")
        await pilot.press("f5")
        await wait_for(pilot, lambda: app.ran == [CM_EDIT_ONLY, CM_LOG_ONLY], what="the log's")


async def test_a_dialog_over_the_desktop_keeps_the_keys_unless_the_command_is_modal():
    app = App()
    async with app.run_test(size=SIZE) as pilot:
        await started(pilot, app)
        app.run_worker(app.run_dialog(information("Note", "A dialog")))
        await wait_for(pilot, lambda: dialog_ready(app), what="the dialog")
        await pilot.press("f2", "f7")
        await pilot.pause()
        assert app.ran == []
        assert not app.command_enabled(CM_SAVE) and app.command_enabled(CM_ANY_TIME)
        await pilot.press("f8")
        await wait_for(pilot, lambda: app.ran == [CM_ANY_TIME], what="the modal command")


async def test_the_menu_greys_what_cannot_run_checks_and_keeps_its_keys():
    app = App()
    async with app.run_test(size=SIZE) as pilot:
        await started(pilot, app)
        app.set_checked(CM_WRAP)
        await pilot.press("alt+v")
        await wait_for(pilot, lambda: app.screen.query(MenuBox), what="the View menu")
        assert menu_entries(app, "View") == {f"{CHECK} ~W~ord wrap": True, "~E~dit thing": True,
                                             "~L~og thing": False, "~A~ny time": True}
        assert app.status_line._shown() == "Wrap long lines"  # the hint of the item under the bar
        await pilot.press("down")
        await wait_for(pilot, lambda: app.status_line._shown() == "Only in an editor", what="the next hint")
        await pilot.press("f7")  # the keys belong to the open menu: one it does not have closes it
        await wait_for(pilot, lambda: not app.screen.query(MenuBox), what="the menu closed")
        assert CM_HIDDEN not in app.ran
        assert app.status_line._shown() == ""
        app.set_checked(CM_WRAP, False)
        app.dirty = False
        await pilot.press("alt+f")
        await wait_for(pilot, lambda: app.screen.query(MenuBox), what="the File menu")
        assert menu_entries(app, "File") == {"~S~ave": False, "~F~ree": True}
        await pilot.press("escape", "alt+v")
        await wait_for(pilot, lambda: app.screen.query(MenuBox), what="the View menu")
        assert f"  ~W~ord wrap" in menu_entries(app, "View")


async def test_the_status_line_runs_only_what_can_run():
    app = App()
    async with app.run_test(size=SIZE) as pilot:
        await started(pilot, app)
        assert [item.text for item in app.status_line.current_items] == ["~F2~ Save", "Free"]
        app.disable_commands(CM_SAVE)
        app.status_line.tv_handle_key(type("Key", (), {"key": "f2"})())
        await pilot.pause()
        assert app.ran == []


async def test_keys_change_by_name_and_the_menus_follow():
    app = App()
    async with app.run_test(size=SIZE) as pilot:
        await started(pilot, app)
        problems = app.set_command_keys({"file.save": "ctrl+s", "nothing": "f9", "view.wrap": "f10",
                                         "edit.only": "alt+f", "hidden": "ctrl+s", "free": "f11",
                                         "any.time": "f3,f4"})
        assert problems == ["nothing: no such command", "view.wrap: F10 is the menu bar's or a window number's",
                            "edit.only: Alt+F is the menu bar's or a window number's",
                            "hidden: Ctrl+S is file.save's",
                            "free: defined without a key, it has no binding to move (give it one in COMMAND_DEFS)",
                            "any.time: one key only"]
        assert app.command_key(CM_SAVE) == "ctrl+s" and app.command_problems() == []
        assert app.status_line.current_items[0].text == "~Ctrl+S~ Save"
        await pilot.press("f2")
        await pilot.press("ctrl+s")
        await wait_for(pilot, lambda: app.ran == [CM_SAVE], what="the new key only")
        await pilot.press("alt+f")
        await wait_for(pilot, lambda: app.screen.query(MenuBox), what="the File menu")
        assert app.screen.query_one(MenuBox).menu.items[0].key_code == "Ctrl+S"
        await pilot.press("escape")

        # moving one of two commands that share a key in other scopes leaves the other its key
        assert app.set_command_keys({"log.only": "f6"}) == []
        await pilot.press("f5")
        await wait_for(pilot, lambda: app.ran[-1] == CM_EDIT_ONLY, what="F5 still the editor's")

        assert app.set_command_keys({"view.wrap": ""}) == []  # a key taken away
        await pilot.press("ctrl+w")
        await pilot.pause()
        assert CM_WRAP not in app.ran


async def test_a_local_menu_of_commands_and_the_palette_follow_the_state():
    app = App()
    async with app.run_test(size=SIZE) as pilot:
        await started(pilot, app)
        app.dirty = False
        menu = app.command_menu(CM_SAVE, Separator(), CM_EDIT_ONLY, CM_LOG_ONLY)
        assert [(i.name, i.disabled, i.key_code) for i in menu.items if not i.is_separator] == [
            ("~S~ave", True, "F2"), ("~E~dit thing", False, "F5"), ("~L~og thing", True, "F5")]
        texts = [item.text for item in app.palette_items(commands=True)]
        assert "File > Save" not in texts and "View > Log thing" not in texts
        assert "View > Edit thing" in texts and "Hidden command" in texts  # off every menu, by its key only


async def test_the_window_brought_up_gets_its_focus_back():
    app = App()
    async with app.run_test(size=SIZE) as pilot:
        await started(pilot, app)
        app.query_one("#one-b", Input).focus()
        app.insert_window(EditWindow("two", number=2))
        await wait_for(pilot, lambda: getattr(app.focused, "id", None) == "two-a", what="the new window's")
        await pilot.press("alt+1")
        await wait_for(pilot, lambda: getattr(app.focused, "id", None) == "one-b", what="back where it was")
        await pilot.press("alt+2")
        await wait_for(pilot, lambda: getattr(app.focused, "id", None) == "two-a", what="the second's")
        app.active_window().post_message(CommandMessage(Command.CLOSE))
        await wait_for(pilot, lambda: len(app.windows()) == 1, what="closed")
        await wait_for(pilot, lambda: getattr(app.focused, "id", None) == "one-b", what="the one left")
        await pilot.press("f10", "escape")  # a menu opened and closed leaves it where it was
        await wait_for(pilot, lambda: getattr(app.focused, "id", None) == "one-b", what="after the menu")


class NamedCommandsApp(DesktopApp):
    """An application with commands of its own, by name (divide's way): its bindings, its action_command and its
    check_action calling super(). The mixin leaves them alone, the menu open or not."""

    BINDINGS = [Binding("f9", "command('SAVE')", show=False, priority=True)]

    def __init__(self) -> None:
        super().__init__()
        self.ran: list[str] = []

    def action_command(self, name: str) -> None:
        self.ran.append(name)

    def check_action(self, action: str, parameters: tuple[object, ...]) -> bool | None:
        return super().check_action(action, parameters)


async def test_an_application_s_own_named_commands_are_left_to_it():
    app = NamedCommandsApp()
    async with app.run_test(size=SIZE) as pilot:
        await pilot.press("f9")
        await wait_for(pilot, lambda: app.ran == ["SAVE"], what="its own command")
        assert app.check_action("command", ("SAVE",)) is True
