# SPDX-License-Identifier: GPL-3.0-or-later
"""The interaction contract (#22): its checks (``ui.contract``), the themes' legibility, NO_COLOR, the
clipboard's route, and TurboFrame's own dialogs checked in English and in Spanish."""

from __future__ import annotations

import dataclasses
import os

import pytest
from textual import work
from textual_vision.button import Button
from textual_vision.cluster import CheckBoxes
from textual_vision.constants import Command, OptionFlag
from textual_vision.menus import Menu, MenuItem, SubMenu

from turboframe import i18n
from turboframe.search import SearchOptions
from turboframe.testing import dialog_ready, wait_for
from turboframe.ui import clipboard, contract, history, themes
from turboframe.ui.app import DesktopApp
from turboframe.ui.colorpicker import ColorDialog
from turboframe.ui.colors import ColorsDialog
from turboframe.ui.commands import CommandDef
from turboframe.ui.designer import FieldDraft
from turboframe.ui.dialogs import FileDialog, GotoLineDialog, InputDialog, SearchDialog, TVDialog, confirm, information
from turboframe.ui.fields import CalendarDialog
from turboframe.ui.findfiles import FindInFilesDialog
from turboframe.ui.forms import FormDialog
from turboframe.ui.keymap import KeyCaptureDialog, KeymapDialog
from turboframe.ui.language import LanguageDialog
from turboframe.ui.login import LoginDialog
from turboframe.ui.tasks import ErrorDialog
from turboframe.ui.themeeditor import ThemeEditorDialog, edit_theme
from turboframe.ui.windows import TVWindow

SIZE = (100, 30)
CM_ONE, CM_TWO, CM_LOST = (Command.USER + n for n in (1, 2, 3))


@pytest.fixture(autouse=True)
def fresh(isolated_config):
    history.set_store(history.MemoryStore())
    yield
    i18n.use("en")
    for name in [n for n in themes.THEMES if n not in themes.BUILT_IN]:
        themes.unregister(name)


class Desk(DesktopApp):
    COMMAND_DEFS = [
        CommandDef(CM_ONE, "file.one", "~O~ne", "f5"),
        CommandDef(CM_TWO, "file.two", "~T~wo"),
        CommandDef(CM_LOST, "file.lost", "~L~ost", "f6"),  # in no menu: its key is the only way
        CommandDef(Command.QUIT, "app.quit", "E~x~it", "alt+x"),
    ]

    def __init__(self, **kwargs) -> None:
        super().__init__(**kwargs)
        self.results: list = []

    def init_menu_bar(self) -> Menu:
        item = self.menu_item
        return Menu([SubMenu("~F~ile", item(CM_ONE), item(CM_TWO), item(Command.QUIT))])

    @work(group="dialog")
    async def show(self, dialog) -> None:
        self.results.append(await self.run_dialog(dialog))

    @work(group="dialog")
    async def theme_editor(self) -> None:
        self.results.append(await edit_theme(self))


async def a_dialog(pilot, app, kind=TVDialog):
    await wait_for(pilot, lambda: dialog_ready(app) and isinstance(app.screen.dialog, kind), what=kind.__name__)
    return app.screen.dialog


# ---------------------------------------------------------------- the keyboard
def test_menu_problems():
    menu = Menu([SubMenu("File", MenuItem("~O~pen", Command.USER + 1), MenuItem("~O~ptions", Command.USER + 2),
                         SubMenu("~R~ecent", MenuItem("~A~", Command.USER + 3), MenuItem("~a~ again", Command.USER + 4))),
                 SubMenu("~E~dit")])
    assert contract.menu_problems(menu) == [
        "File: no hotkey on the menu bar",
        "File > Options: hotkey O is File > Open's too",
        "File > Recent > a again: hotkey A is File > Recent > A's too",
    ]
    assert contract.menu_problems(None) == []


async def test_keyboard_problems_find_a_command_nothing_reaches():
    app = Desk()
    async with app.run_test(size=SIZE) as pilot:
        await pilot.pause()
        assert contract.keyboard_problems(app) == []
        assert app.set_command_keys({"file.lost": ""}) == []  # its key taken away
        assert contract.keyboard_problems(app) == ["file.lost: no key, menu item or status line item reaches it"]
        assert contract.keyboard_problems(app, elsewhere=[CM_LOST]) == []  # a local menu, say


# ---------------------------------------------------------------- a dialog's controls
class Clashing(TVDialog):
    def compose_content(self):
        yield CheckBoxes(["~A~lpha", "~A~nother"])
        plain = Button("Plain", Command.USER + 9)
        plain.tv_options = OptionFlag(0)  # out of the Tab order, no hotkey: only a click
        yield plain
        yield Button("~O~K", Command.OK, is_default=True)
        yield Button("~O~pen", Command.USER + 8)


async def test_hotkey_and_mouse_problems_in_a_dialog():
    app = Desk()
    async with app.run_test(size=SIZE) as pilot:
        await pilot.pause()
        app.show(Clashing(title="Clash"))
        dialog = await a_dialog(pilot, app, Clashing)
        assert contract.hotkey_problems(dialog) == ["CheckBoxes: the letter A is on two of its items",
                                                    "Open: Alt+O is OK's too"]
        assert contract.mouse_problems(dialog) == ["Plain: only the mouse reaches it"]
        assert contract.focus_problems(app.screen) == []


async def test_focus_problems():
    app = Desk()
    async with app.run_test(size=SIZE) as pilot:
        window = TVWindow("Notes")
        app.insert_window(window)
        await pilot.pause()
        app.show(information("Done", "Nothing more."))
        await a_dialog(pilot, app)
        assert contract.focus_problems(app.screen) == []
        app.screen.set_focus(None)
        assert contract.focus_problems(app.screen) == ["nothing has the focus"]


# ---------------------------------------------------------------- the terminal's size
async def test_resize_problems_and_a_window_outside():
    app = Desk()
    async with app.run_test(size=SIZE) as pilot:
        window = TVWindow("Notes")
        app.insert_window(window)
        await pilot.pause()
        window.styles.width, window.styles.height = 70, 20
        await pilot.pause()
        assert await contract.resize_problems(pilot) == []  # down to 40x12 and up to 160x50: it is kept inside
        assert tuple(app.size) == SIZE
        window.styles.offset = (90, 25)  # moved outside by hand, not by a resize
        await pilot.pause()
        assert contract._layout_problems(app, SIZE) == ["100x30: window Notes sticks out of the desktop"]


# ---------------------------------------------------------------- colours
KNOWN_GREYS = {  # textual-vision's blue window, and one of Free Pascal's: their selection in greys (no_colour)
    *((name, f"no colour: blue window {fg} on {fg}-bg")
      for name in ("turbo-pascal", "turbo-c", "free-pascal", "modern-dark") for fg in ("selected", "selected-passive")),
    ("free-pascal", "no colour: magenta window selected-passive on selected-passive-bg"),
}


def test_every_theme_reads_with_16_colours():
    for name, palette in themes.THEMES.items():
        assert themes.legibility_problems(palette, no_colour=False) == [], name


def test_the_themes_in_greys():
    found = {(name, problem) for name, palette in themes.THEMES.items()
             for problem in themes.legibility_problems(palette)}
    assert found == KNOWN_GREYS  # a new problem fails; one fixed is taken off the list
    assert themes.legibility_problems(themes.get(themes.NO_COLOR_THEME)) == []


def test_an_unreadable_theme_is_reported():
    base = themes.get("turbo-pascal")
    bad = themes.derive(base, "bad", ui={"list-text": base.ui["list-bg"], "editor-selection-bg": base.ui["editor-bg"]})
    problems = themes.legibility_problems(bad)
    assert "16 colours: list-text on list-bg" in problems and "no colour: list-text on list-bg" in problems
    assert "selection: editor-selection-bg is editor-bg" in problems
    i18n.use("es")
    assert "16 colores: list-text on list-bg" in themes.legibility_problems(bad)


def test_no_color_starts_in_the_theme_for_greys(monkeypatch):
    monkeypatch.setenv("NO_COLOR", "1")
    assert DesktopApp().theme == themes.NO_COLOR_THEME
    monkeypatch.setenv("NO_COLOR", "1")  # Textual takes it out of the environment
    assert DesktopApp(palette="turbo-c").theme == "turbo-c"  # one chosen wins
    monkeypatch.delenv("NO_COLOR", raising=False)
    assert DesktopApp().theme == themes.DEFAULT


async def test_the_theme_editor_warns_of_an_unreadable_colour():
    app = Desk()
    async with app.run_test(size=SIZE) as pilot:
        await pilot.pause()
        app.theme_editor()
        dialog = await a_dialog(pilot, app, ThemeEditorDialog)
        dialog.pick(dialog.roles.index(("ui", "list-text")))
        dialog.colour_line.data = themes.get("turbo-pascal").ui["list-bg"]
        await pilot.press("enter")
        said = str(dialog.said.render())
        assert "hard to read with 16 colours: list-text on list-bg" in said
        assert dialog.colours["ui"]["list-text"] == themes.get("turbo-pascal").ui["list-bg"]  # made all the same
        await pilot.press("escape")
        await wait_for(pilot, lambda: app.results == [None], what="cancelled")


# ---------------------------------------------------------------- the clipboard
class Clip(clipboard.ClipboardMixin):
    is_web = False


def test_the_clipboard_route(monkeypatch):
    monkeypatch.setattr(clipboard.workspace, "hosted", lambda: False)
    monkeypatch.setattr(clipboard, "system_tools", lambda: None)
    assert Clip().clipboard_route() == ("system" if os.name == "nt" else "terminal")
    monkeypatch.setattr(clipboard, "system_tools", lambda: (["copy"], ["paste"]))
    assert Clip().clipboard_route() == "system"
    web = Clip()
    web.is_web = True
    assert web.clipboard_route() == "browser"
    monkeypatch.setattr(clipboard.workspace, "hosted", lambda: True)
    assert Clip().clipboard_route() == "browser"
    assert set(clipboard.ROUTES) == {"system", "terminal", "browser"}


# ---------------------------------------------------------------- TurboFrame's dialogs, in each language
@dataclasses.dataclass
class Contact:
    name: str = ""
    age: int = 0
    active: bool = True


def dialogs(app, folder):
    """A TurboFrame dialog of each kind, made in the language in force."""
    codes = ["auto", "en", "es"]
    return [
        confirm("Run", "Run it?"),
        information("Done", "Nothing more."),
        InputDialog("Rename", "~N~ame", "x"),
        GotoLineDialog(1),
        SearchDialog(replace=True, query="", replacement="", options=SearchOptions()),
        FindInFilesDialog("", SearchOptions()),
        FileDialog("Open", folder),
        FileDialog("Save as", folder, save=True),
        ColorsDialog(themes.DEFAULT, None),
        ColorDialog(),
        CalendarDialog(),
        FormDialog("Contact", Contact),
        FormDialog("Field", FieldDraft),  # the form designer's field dialog: its labels are TurboFrame's
        KeymapDialog(app),
        KeyCaptureDialog("Key", "f5"),
        LanguageDialog(codes, codes, "auto"),
        LoginDialog(),
        ErrorDialog("Failed", "It failed.", "Traceback..."),
        ThemeEditorDialog(app),
    ]


@pytest.mark.parametrize("language", ["en", "es"])
async def test_turboframes_dialogs_keep_the_contract(language, tmp_path):
    i18n.use(language)
    app = Desk()
    found = []
    async with app.run_test(size=SIZE) as pilot:
        await pilot.pause()
        for dialog in dialogs(app, tmp_path):
            app.show(dialog)
            await a_dialog(pilot, app, type(dialog))
            await pilot.pause()
            name = type(dialog).__name__
            found += [f"{name}: {problem}" for problem in contract.hotkey_problems(dialog)
                      + contract.mouse_problems(dialog) + contract.focus_problems(app.screen)]
            count = len(app.results)
            app.screen.dismiss(Command.CANCEL)  # past valid(): the login dialog refuses Cancel
            await wait_for(pilot, lambda: len(app.results) > count, what=f"{name} closed")
        assert contract.keyboard_problems(app) == []
    assert found == []
