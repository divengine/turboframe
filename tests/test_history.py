# SPDX-License-Identifier: GPL-3.0-or-later
# Adapted from divengine/divide, tests/test_history.py, 44f714b131395d3528155268cfb4ebc6fb877e01;
# changes: the store is given (set_store), the line in a bare screen instead of divide's File > Open.
"""THistory: an input line remembers what was accepted in it, in the store the application gives."""

from __future__ import annotations

import pytest
from textual.screen import Screen
from textual_vision.app import Application
from textual_vision.input_line import InputLine

from turboframe.ui import history, themes
from turboframe.ui.history import HistoryInput, HistoryList, MemoryStore


class Store:
    """An application's config: load() and save() a dict, saved each time."""

    def __init__(self) -> None:
        self.data: dict = {"other": 1}
        self.saves = 0

    def load(self) -> dict:
        return dict(self.data)

    def save(self, data: dict) -> None:
        self.data = data
        self.saves += 1


@pytest.fixture
def store():
    found = Store()
    history.set_store(found)
    yield found
    history.set_store(MemoryStore())


def test_history_store(store):
    assert history.entries("file") == []
    for text in ("a.tpl", "b.tpl", "a.tpl", "  ", *(f"{n}.php" for n in range(30))):
        history.add("file", text)
    found = history.entries("file")
    assert found[0] == "29.php" and len(found) == history.MAX_ENTRIES
    assert found.count("a.tpl") <= 1 and "" not in found
    history.add("find", "needle")
    assert history.entries("find") == ["needle"]  # each line its own history
    assert set(store.data["history"]) == {"file", "find"} and store.data["other"] == 1  # the rest is kept


def test_what_the_store_holds_that_is_not_a_history(store):
    store.data["history"] = {"file": ["a", 3, None, "b"], "find": "not a list"}
    assert history.entries("file") == ["a", "b"] and history.entries("find") == []
    store.data["history"] = "broken"
    assert history.entries("file") == []
    history.add("file", "c")
    assert store.data["history"] == {"file": ["c"]}


def test_in_memory_until_the_application_gives_a_store():
    history.set_store(MemoryStore())
    history.add("file", "x")
    assert history.entries("file") == ["x"]


class LineScreen(Screen):
    def compose(self):
        self.line = InputLine(id="line")
        yield HistoryInput(self.line, "file")


class Lines(Application):
    def __init__(self) -> None:
        super().__init__()
        for palette in themes.THEMES.values():  # the list's colours are $tf-history-* roles
            self.register_theme(palette.textual_theme())
        self.theme = themes.DEFAULT

    def on_mount(self) -> None:
        self.push_screen(LineScreen())


async def settle(pilot, times: int = 6) -> None:
    for _ in range(times):
        await pilot.pause()


async def test_the_popup_filters_in_its_title_and_puts_one_back(store):
    for name in ("alpha.tpl", "beta.tpl", "gamma.tpl"):
        history.add("file", name)
    app = Lines()
    async with app.run_test(size=(80, 24)) as pilot:
        await settle(pilot)
        screen = app.screen
        screen.line.focus()
        await pilot.press("down")
        await settle(pilot, 3)
        popup = screen.query_one(HistoryList)
        assert popup.items == ["gamma.tpl", "beta.tpl", "alpha.tpl"]  # newest first
        await pilot.press(*"ET")
        await settle(pilot, 3)
        assert popup.items == ["beta.tpl"] and "ET" in str(popup.border_title)
        await pilot.press("escape")  # the filter first
        await settle(pilot, 3)
        assert screen.query(HistoryList) and len(popup.items) == 3
        await pilot.press(*"gam", "enter")
        await settle(pilot, 3)
        assert not screen.query(HistoryList) and screen.line.data == "gamma.tpl"
        screen.line.data = "delta.tpl"
        screen.query_one(HistoryInput).remember()
        assert history.entries("file")[0] == "delta.tpl"


async def test_an_offer_instead_of_the_history(store):
    app = Lines()
    async with app.run_test(size=(80, 24)) as pilot:
        await settle(pilot)
        box = app.screen.query_one(HistoryInput)
        box.offer = lambda: ["one", "two"]
        box.line.focus()
        await pilot.press("down")
        await settle(pilot, 3)
        assert app.screen.query_one(HistoryList).items == ["one", "two"]
        await pilot.press("escape")
        await settle(pilot, 3)
        assert not app.screen.query(HistoryList)
        box.remember()  # what is offered is not remembered
        assert history.entries("file") == []


def test_a_store_that_cannot_be_written_keeps_nothing_and_goes_on():
    """#50: add() raised the store's OSError (a read-only or full disk) into the dialog that kept a history."""

    class ReadOnly:
        def load(self) -> dict:
            return {"history": {"find": ["old"]}}

        def save(self, data: dict) -> None:
            raise PermissionError(13, "Permission denied")

    history.set_store(ReadOnly())
    try:
        history.add("find", "new")  # no error
        assert history.entries("find") == ["old"]
    finally:
        history.set_store(MemoryStore())
