# SPDX-License-Identifier: GPL-3.0-or-later
"""Options > Language: the languages of an application's domain, the choice kept in its store."""

from __future__ import annotations

import pytest
from textual import work
from textual_vision.constants import Command
from textual_vision.menus import Menu, MenuItem, SubMenu
from textual_vision.status_line import StatusDef, StatusItem

from turboframe import i18n
from turboframe.testing import dialog_ready, wait_for
from turboframe.ui.app import DesktopApp
from turboframe.ui.desktop import FRAMEWORK_COMMANDS
from turboframe.ui.dialogs import MessageBox
from turboframe.ui.history import MemoryStore
from turboframe.ui.language import AUTO, CM_LANGUAGE, LANGUAGES, LanguageDialog, LanguageMixin, hotkey_label

SIZE = (100, 30)


@pytest.fixture(autouse=True)
def english():
    yield
    i18n.use("en")


class Desk(LanguageMixin, DesktopApp):
    LANGUAGES = {"en": "~E~nglish", "es": "E~s~pañol", "fr": "Français"}

    def __init__(self, store=None, domain=None) -> None:
        super().__init__()
        self.language_store = store
        self.language_domain = domain
        self.ran: list[bool] = []

    def init_menu_bar(self):
        return Menu([SubMenu("~O~ptions", MenuItem("Lan~g~uage...", CM_LANGUAGE))])

    def init_status_line(self):
        return [StatusDef(0, 0xFFFF, [StatusItem("~Alt+X~ Exit", "", Command.QUIT)])]

    @work
    async def language(self) -> None:
        self.ran.append(await self.language_command(CM_LANGUAGE))


class Broken(MemoryStore):
    def save(self, data: dict) -> None:
        raise PermissionError(13, "Permission denied")


def make_domain(tmp_path, *codes: str) -> i18n.Domain:
    for code in codes:
        folder = tmp_path / "locale" / code / "LC_MESSAGES"
        folder.mkdir(parents=True)
        (folder / "myapp.mo").write_bytes(b"")
    return i18n.Domain("myapp", tmp_path / "locale")


async def dialog_up(pilot, app) -> LanguageDialog:
    await wait_for(pilot, lambda: dialog_ready(app) and isinstance(app.screen.dialog, LanguageDialog),
                   what="the language dialog")
    return app.screen.dialog


def test_labels_and_choices(tmp_path):
    assert hotkey_label("Français") == "~F~rançais" and hotkey_label("E~s~pañol") == "E~s~pañol"
    assert CM_LANGUAGE in FRAMEWORK_COMMANDS
    app = Desk(domain=make_domain(tmp_path, "es", "fr"))
    assert app.language_choices() == [AUTO, "en", "es", "fr"]
    # "auto" is TurboFrame's when the application does not name it; a language it does not name, its code
    assert [app.language_label(c) for c in ("auto", "es", "fr", "de")] == [
        "~A~utomatic (the system's)", "E~s~pañol", "~F~rançais", "~d~e"]
    assert Desk().language_choices() == [AUTO, *i18n.available()]  # no domain: TurboFrame's languages
    assert LanguageMixin.LANGUAGES is LANGUAGES and LANGUAGES["es"] == "E~s~pañol"


async def test_the_choice_is_kept_in_the_store(tmp_path):
    store = MemoryStore()
    store.save({"other": 1})
    app = Desk(store, make_domain(tmp_path, "es"))
    async with app.run_test(size=SIZE) as pilot:
        assert app.language_setting() == AUTO
        app.language()
        dialog = await dialog_up(pilot, app)
        assert dialog.codes == [AUTO, "en", "es"] and dialog.radio.value == 1  # auto, the stored setting
        await pilot.press("down", "down", "space", "enter")
        await wait_for(pilot, lambda: isinstance(getattr(app.screen, "dialog", None), MessageBox), what="the note")
        assert store.load() == {"other": 1, "language": "es"}
        await pilot.press("enter")
        await wait_for(pilot, lambda: app.ran == [True], what="the command to end")
        # the stored one is chosen; choosing it again keeps it and says nothing
        app.language()
        dialog = await dialog_up(pilot, app)
        assert dialog.radio.value == 1 << 2
        await pilot.press("enter")
        await wait_for(pilot, lambda: app.ran == [True, True], what="the command to end")
        assert not app.dialog_open()
        # Cancel keeps what there was
        app.language()
        await dialog_up(pilot, app)
        await pilot.press("up", "space", "escape")
        await wait_for(pilot, lambda: len(app.ran) == 3, what="the command to end")
        assert store.load()["language"] == "es"
    assert await Desk().language_command(Command.OK) is False


async def test_a_store_that_cannot_save_is_told(tmp_path):
    app = Desk(Broken(), make_domain(tmp_path, "es"))
    async with app.run_test(size=SIZE) as pilot:
        app.language()
        await dialog_up(pilot, app)
        await pilot.press("down", "space", "enter")
        await wait_for(pilot, lambda: app.ran == [True], what="the command to end")
        assert not app.dialog_open()  # no note: a warning instead
        assert any("could not be kept" in str(n.message) for n in app._notifications)


async def test_no_store_keeps_it_for_the_session():
    app = Desk()
    async with app.run_test(size=SIZE) as pilot:
        app.language()
        await dialog_up(pilot, app)
        await pilot.press("down", "space", "enter")
        await wait_for(pilot, lambda: app.dialog_open() and isinstance(app.screen.dialog, MessageBox), what="note")
        assert app.language_setting() == "en"
        await pilot.press("enter")
        await wait_for(pilot, lambda: app.ran == [True], what="the command to end")


async def test_the_dialog_in_spanish(tmp_path):
    i18n.use("es")
    app = Desk(MemoryStore(), make_domain(tmp_path, "es"))
    async with app.run_test(size=SIZE) as pilot:
        app.language()
        dialog = await dialog_up(pilot, app)
        assert dialog.title == "Idioma de la interfaz"
        assert app.language_label(AUTO) == "~A~utomático (el del sistema)"
        await pilot.press("down", "space", "enter")
        await wait_for(pilot, lambda: isinstance(getattr(app.screen, "dialog", None), MessageBox), what="the note")
        assert "próxima vez" in str(app.screen.dialog.query_one(".dlg-text").content)
        await pilot.press("enter")
        await wait_for(pilot, lambda: app.ran == [True], what="the command to end")
