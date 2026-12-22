# SPDX-License-Identifier: GPL-3.0-or-later
"""ui.keymap and ui.themeeditor (#17): keys and themes changed by the user."""

from __future__ import annotations

import pytest
from textual import work
from textual_vision.constants import Command
from textual_vision.menus import Menu, SubMenu

from turboframe.testing import dialog_ready, wait_for
from turboframe.ui import history, themes
from turboframe.ui.app import DesktopApp
from turboframe.ui.commands import CommandDef
from turboframe.ui.keymap import KeyCaptureDialog, KeymapDialog, edit_keys, key_overrides
from turboframe.ui.themeeditor import PREVIEWS, ThemeEditorDialog, edit_theme

SIZE = (100, 30)
CM_SAVE, CM_WRAP, CM_FIND = (Command.USER + n for n in range(1, 4))


@pytest.fixture(autouse=True)
def fresh():
    history.set_store(history.MemoryStore())
    yield
    for name in [n for n in themes.THEMES if n not in themes.BUILT_IN]:
        themes.unregister(name)


class Desk(DesktopApp):
    COMMAND_DEFS = [
        CommandDef(CM_SAVE, "file.save", "~S~ave", "f2"),
        CommandDef(CM_WRAP, "view.wrap", "~W~ord wrap", "f8"),
        CommandDef(CM_FIND, "search.find", "~F~ind...", "ctrl+f"),
        CommandDef(Command.QUIT, "app.quit", "E~x~it", "alt+x"),
    ]

    def __init__(self) -> None:
        super().__init__()
        self.results: list = []
        self.ran: list = []

    def init_menu_bar(self) -> Menu:
        item = self.menu_item
        return Menu([SubMenu("~F~ile", item(CM_SAVE), item(CM_WRAP), item(CM_FIND), item(Command.QUIT))])

    def on_command_message(self, message) -> None:
        if message.command in (CM_SAVE, CM_WRAP, CM_FIND):
            self.ran.append(message.command)
            message.prevent_default()

    @work(group="keys")
    async def keys(self) -> None:
        self.results.append(await edit_keys(self))

    @work(group="theme")
    async def theme_editor(self) -> None:
        self.results.append(await edit_theme(self))


async def a_dialog(pilot, app, kind):
    await wait_for(pilot, lambda: dialog_ready(app) and isinstance(app.screen.dialog, kind), what=kind.__name__)
    return app.screen.dialog


async def test_a_key_changed_removed_and_given_back():
    app = Desk()
    async with app.run_test(size=SIZE) as pilot:
        await pilot.pause()
        app.keys()
        dialog = await a_dialog(pilot, app, KeymapDialog)
        names = [d.name for d in dialog.defs]
        dialog.list.focus_original(names.index("file.save"))
        await pilot.press("enter")
        capture = await a_dialog(pilot, app, KeyCaptureDialog)
        await pilot.press("ctrl+f")  # Find's
        dialog = await a_dialog(pilot, app, KeymapDialog)
        assert "is Find's" in str(dialog.said.render()) and dialog.keys["file.save"] == "f2"
        await pilot.press("enter")
        await a_dialog(pilot, app, KeyCaptureDialog)
        await pilot.press("f10")  # the menu bar's
        dialog = await a_dialog(pilot, app, KeymapDialog)
        assert "menu bar" in str(dialog.said.render())
        await pilot.press("enter")
        await a_dialog(pilot, app, KeyCaptureDialog)
        await pilot.press("ctrl+s")
        dialog = await a_dialog(pilot, app, KeymapDialog)
        assert dialog.keys["file.save"] == "ctrl+s"
        assert any(line.startswith("Save") and "*Ctrl+S" in line for line in dialog.list.all_items)
        dialog.list.focus_original(names.index("view.wrap"))
        await pilot.press("alt+r")  # Remove
        assert dialog.keys["view.wrap"] == ""
        await pilot.press("alt+k")
        await wait_for(pilot, lambda: app.results, what="OK")
        assert app.results[0] == {"file.save": "ctrl+s", "view.wrap": ""} == key_overrides(app)
        await pilot.press("ctrl+s", "f2", "f8")
        await pilot.pause()
        assert app.ran == [CM_SAVE]  # F2 and F8 run nothing now

        app.keys()  # Default gives F2 back; Cancel would have left Ctrl+S
        dialog = await a_dialog(pilot, app, KeymapDialog)
        dialog.list.focus_original(names.index("file.save"))
        await pilot.press("alt+d", "alt+k")
        await wait_for(pilot, lambda: len(app.results) == 2, what="OK")
        assert app.results[1] == {"view.wrap": ""} and app.command_key(CM_SAVE) == "f2"


async def test_a_key_moved_from_one_command_to_another():
    app = Desk()
    async with app.run_test(size=SIZE) as pilot:
        await pilot.pause()
        app.keys()
        dialog = await a_dialog(pilot, app, KeymapDialog)
        save, find = (next(d for d in dialog.defs if d.name == n) for n in ("file.save", "search.find"))
        assert dialog.set_key(find, "") and dialog.set_key(save, "ctrl+f")
        await pilot.press("alt+k")
        await wait_for(pilot, lambda: app.results, what="OK")
        assert app.command_key(CM_SAVE) == "ctrl+f" and app.command_key(CM_FIND) == ""


async def test_cancel_leaves_the_keys():
    app = Desk()
    async with app.run_test(size=SIZE) as pilot:
        await pilot.pause()
        app.keys()
        dialog = await a_dialog(pilot, app, KeymapDialog)
        dialog.list.focus_original(0)
        await pilot.press("alt+r", "escape")
        await wait_for(pilot, lambda: app.results == [None], what="cancelled")
        assert key_overrides(app) == {}


async def test_a_theme_edited_previewed_and_kept():
    app = Desk()
    async with app.run_test(size=SIZE) as pilot:
        await pilot.pause()
        app.theme_editor()
        dialog = await a_dialog(pilot, app, ThemeEditorDialog)
        assert dialog.name_line.data == "turbo-pascal-mine" and dialog.base == "turbo-pascal"
        roles = dialog.roles
        dialog.list.focus_original(roles.index(("ui", "desktop")))
        await pilot.press("enter")
        await wait_for(pilot, lambda: app.focused is dialog.colour_line, what="the colour line")
        assert dialog.colour_line.data == themes.get("turbo-pascal").ui["desktop"]
        dialog.colour_line.data = "pink"
        await pilot.press("enter")
        assert "not a colour" in str(dialog.said.render()) and app.theme == "turbo-pascal"
        dialog.colour_line.data = "#123456"
        await pilot.press("enter")
        await wait_for(pilot, lambda: app.theme in PREVIEWS, what="the preview")
        assert themes.current().ui["desktop"] == "#123456"
        assert app.current_theme.variables["tf-desktop"] == themes.current().hex("#123456")  # 16 colours: snapped
        dialog.name_line.data = "turbo-c"
        await pilot.press("alt+k")
        await pilot.pause()
        assert "one of TurboFrame's" in str(dialog.said.render())
        dialog.name_line.data = "night"
        await pilot.press("alt+k")
        await wait_for(pilot, lambda: app.results, what="OK")
        palette = app.results[0]
        assert palette.name == "night" and app.theme == "night" and themes.current().name == "night"
        assert not set(PREVIEWS) & set(themes.THEMES) and not set(PREVIEWS) & set(app.available_themes)
        assert themes.theme_data(palette) == {"name": "night", "label": "night", "base": "turbo-pascal",
                                              "ui": {"desktop": "#123456"}}

        app.theme_editor()  # a user's theme edited again: its name and its base kept
        dialog = await a_dialog(pilot, app, ThemeEditorDialog)
        assert dialog.name_line.data == "night" and dialog.base == "turbo-pascal"
        assert dialog.colours["ui"]["desktop"] == "#123456"
        await pilot.press("escape")
        await wait_for(pilot, lambda: len(app.results) == 2, what="cancelled")
        assert app.results[1] is None and app.theme == "night"


async def test_cancel_puts_back_the_theme():
    app = Desk()
    async with app.run_test(size=SIZE) as pilot:
        await pilot.pause()
        app.theme = "turbo-c"
        before = app.theme
        app.theme_editor()
        dialog = await a_dialog(pilot, app, ThemeEditorDialog)
        dialog.pick(0)
        dialog.colour_line.data = "#FF0000"
        await pilot.press("enter")
        await wait_for(pilot, lambda: app.theme in PREVIEWS, what="the preview")
        await pilot.press("escape")
        await wait_for(pilot, lambda: app.results == [None], what="cancelled")
        assert app.theme == before and not set(PREVIEWS) & set(themes.THEMES)


def test_user_themes_from_settings():
    good = {"name": "dusk", "base": "turbo-pascal", "ui": {"desktop": "blue"}}
    problems = themes.load_user_themes([good, {"name": "x", "base": "nope"}, {"base": "turbo-pascal"},
                                        {"name": "y", "base": "turbo-pascal", "ui": {"desktop": "pink"}},
                                        {"name": "turbo-pascal", "base": "turbo-pascal"}])
    assert len(problems) == 4 and themes.THEMES["dusk"].ui["desktop"] == "blue"
    assert themes.base_of("dusk") == "turbo-pascal" and themes.theme_data(themes.THEMES["dusk"])["ui"] == {
        "desktop": "blue"}
