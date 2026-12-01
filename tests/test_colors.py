# SPDX-License-Identifier: GPL-3.0-or-later
"""Options > Colors: each theme previewed as it is reached, Cancel goes back, OK keeps theme and depth in the
application's store, a store that cannot keep them is told."""

from __future__ import annotations

from textual import work
from textual.widgets import Static
from textual_vision.app import Application

from turboframe import i18n
from turboframe.ui import themes
from turboframe.ui.colors import ColorsDialog, ColorsMixin, depth_setting
from turboframe.ui.history import MemoryStore


class Broken(MemoryStore):
    def save(self, data: dict) -> None:
        raise PermissionError(13, "Permission denied")


class Desk(ColorsMixin, Application):
    def __init__(self, store) -> None:
        super().__init__()
        for palette in themes.THEMES.values():
            self.register_theme(palette.textual_theme())
        self.theme = themes.DEFAULT
        self.colors_store = store
        self.told: list[str] = []

    def watch_theme(self, name: str) -> None:
        themes.use(name)

    def colors_sample(self):
        return Static("keyword = 42", id="sample")

    def notify(self, message, **kwargs) -> None:
        self.told.append(str(message))

    @work
    async def open_colors(self) -> None:
        await self.choose_colors()


async def settle(pilot, times: int = 6) -> None:
    for _ in range(times):
        await pilot.pause()


def test_depth_setting():
    store = MemoryStore()
    assert depth_setting(store) == "auto" and depth_setting(None) == "auto"
    store.save({"colors": "256"})
    assert depth_setting(store) == "256"
    store.save({"colors": "a million"})
    assert depth_setting(store) == "auto"


async def test_a_theme_is_seen_as_it_is_reached_and_cancel_goes_back():
    app = Desk(MemoryStore())
    async with app.run_test(size=(100, 32)) as pilot:
        app.open_colors()
        await settle(pilot)
        dialog = app.screen.query_one(ColorsDialog)
        assert app.screen.query_one("#sample").has_class("colors-sample")
        dialog.themes.focus()
        await pilot.press("down")
        await settle(pilot)
        assert app.theme == dialog.choice != themes.DEFAULT  # the whole desktop in it, at once
        await pilot.press("escape")
        await settle(pilot)
        assert app.theme == themes.DEFAULT and "palette" not in app.colors_store.load()


async def test_ok_keeps_theme_and_depth_in_the_store():
    store = MemoryStore()
    store.save({"other": 1, "colors": "16"})
    app = Desk(store)
    async with app.run_test(size=(100, 32)) as pilot:
        app.open_colors()
        await settle(pilot)
        dialog = app.screen.query_one(ColorsDialog)
        assert dialog.depth == "16"
        dialog.themes.focus()
        await pilot.press("down")
        await settle(pilot)
        chosen = dialog.choice
        await pilot.click("#ok")
        await settle(pilot)
        assert store.load() == {"other": 1, "colors": "16", "palette": chosen} and app.theme == chosen


async def test_a_store_that_cannot_keep_the_choice_is_told():
    app = Desk(Broken())
    async with app.run_test(size=(100, 32)) as pilot:
        app.open_colors()
        await settle(pilot)
        await pilot.click("#ok")
        await settle(pilot)
        assert app.told and "Permission denied" in app.told[0]


async def test_the_dialog_in_spanish():
    i18n.use("es")
    try:
        dialog = ColorsDialog("turbo-pascal", "256")
        white = list(themes.THEMES).index("phosphor-white")
        assert dialog.title != "Colors" and dialog.themes._items[white] != "Phosphor ~W~hite"
    finally:
        i18n.use("en")
