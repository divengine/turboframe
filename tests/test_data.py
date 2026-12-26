# SPDX-License-Identifier: GPL-3.0-or-later
"""ui.data (#16): records from a source in a DataTable and a Tree, a page at a time."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass

import pytest
from textual.app import App, ComposeResult

from turboframe.testing import wait_for
from turboframe.ui import history, themes
from turboframe.ui.data import Column, ListSource, Query, RecordTable, RecordTree

SIZE = (80, 24)


@dataclass(frozen=True)
class Person:
    id: int
    name: str
    age: int


PEOPLE = [Person(n, f"person {n:05}", 20 + n % 50) for n in range(10_000)]
COLUMNS = [Column("id", "Id", width=6), Column("name", "Name", width=14),
           Column("age", "Age", width=5, editable=True, parse=int)]


@pytest.fixture(autouse=True)
def fresh_histories():
    history.set_store(history.MemoryStore())


class Counting(ListSource):
    """A list source that counts what it is asked, and can be slowed down."""

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self.fetched: list[tuple[Query, int, int]] = []
        self.delay = 0.0

    async def fetch(self, query, offset, limit):
        self.fetched.append((query, offset, limit))
        if self.delay:
            await asyncio.sleep(self.delay)
        return await super().fetch(query, offset, limit)


class Host(App):
    def __init__(self, table) -> None:
        super().__init__()
        for palette in themes.THEMES.values():  # TurboFrame's dialogs (the edit one) need its themes
            self.register_theme(palette.textual_theme())
        self.theme = themes.DEFAULT
        self.table = table

    def compose(self) -> ComposeResult:
        yield self.table


def a_table(page_size=50, **kwargs):
    source = Counting(PEOPLE, key="id")
    return source, RecordTable(source, COLUMNS, page_size=page_size, **kwargs)


async def loaded(pilot, table, rows=None):
    await wait_for(pilot, lambda: not table.fetching and table.row_count and (rows is None or table.row_count == rows),
                   what=f"{rows} rows")


async def test_only_the_pages_seen_are_loaded():
    source, table = a_table()
    async with Host(table).run_test(size=SIZE) as pilot:
        await loaded(pilot, table, 50)
        assert table.total == 10_000 and len(source.fetched) == 1
        table.focus()
        table.move_cursor(row=49)
        await loaded(pilot, table, 100)
        assert [f[1] for f in source.fetched] == [0, 50]
        await pilot.press("ctrl+end")  # DataTable's own key: the last row loaded, which loads one more page
        await loaded(pilot, table, 150)
        assert table.row_count < 10_000


async def test_sort_filter_and_the_cursor_keeps_its_record():
    source, table = a_table()
    async with Host(table).run_test(size=SIZE) as pilot:
        await loaded(pilot, table)
        table.move_cursor(row=7)
        table.sort_by("age", descending=True)
        await wait_for(pilot, lambda: table.query_now.sort == "age" and not table.fetching, what="sorted")
        assert table.records[0].age == 69 and table.row_count == 50
        assert table.cursor_row == 0  # person 7 is not within the 50 rows loaded: the cursor goes to the top
        await table.go_to_key(7)  # loads pages until it comes
        assert table.cursor_record().id == 7 and table.row_count > 50
        table.sort_by("age", descending=False)
        await wait_for(pilot, lambda: not table.query_now.descending and not table.fetching, what="sorted again")
        assert table.cursor_record().id == 7  # within the rows loaded: kept
        assert "Age ▲" in str(table.columns["age"].label)
        table.set_filter("person 0999")
        await wait_for(pilot, lambda: table.total == 10 and not table.fetching, what="filtered")
        assert {p.id for p in table.records} == set(range(9990, 10_000))
        table.sort_by("age")  # the same column again: the other way
        await wait_for(pilot, lambda: table.query_now.descending and not table.fetching, what="descending")
        assert table.records[0].age >= table.records[-1].age


async def test_a_header_click_sorts():
    source, table = a_table()
    async with Host(table).run_test(size=SIZE) as pilot:
        await loaded(pilot, table)
        await pilot.click(RecordTable, offset=(14, 0))  # the Name header (after the mark and Id columns)
        await wait_for(pilot, lambda: table.query_now.sort == "name", what="sorted by name")


async def test_a_stale_load_is_dropped():
    source, table = a_table()
    async with Host(table).run_test(size=SIZE) as pilot:
        await loaded(pilot, table)
        source.delay = 0.3
        table.set_filter("person 0001")  # slow
        await pilot.pause(0.05)
        source.delay = 0.0
        table.set_filter("person 00002")  # fast, and the last word
        await wait_for(pilot, lambda: table.total == 1 and not table.fetching, what="the last query")
        await pilot.pause(0.5)  # the slow answer has come by now: it must not show
        assert [p.id for p in table.records] == [2] and table.row_count == 1


async def test_marks_survive_reloads():
    source, table = a_table()
    async with Host(table).run_test(size=SIZE) as pilot:
        await loaded(pilot, table)
        table.focus()
        await pilot.press("space", "space")
        assert table.marked == {0, 1} and table.cursor_row == 2
        assert table.get_cell_at((0, 0)) == "√"
        table.sort_by("id", descending=True)
        await wait_for(pilot, lambda: table.query_now.descending and not table.fetching, what="sorted")
        table.sort_by("id", descending=False)
        await wait_for(pilot, lambda: not table.query_now.descending and not table.fetching, what="sorted back")
        assert [p.id for p in table.marked_records()] == [0, 1] and table.get_cell_at((1, 0)) == "√"


async def test_an_editable_cell():
    source, table = a_table()
    async with Host(table).run_test(size=SIZE) as pilot:
        await loaded(pilot, table)
        table.focus()
        assert table.cursor_column == 1  # the cursor starts after the mark column
        table.move_cursor(row=3, column=3)  # Age
        await pilot.press("f2")
        await wait_for(pilot, lambda: hasattr(pilot.app.screen, "dialog"), what="the edit dialog")
        dialog = pilot.app.screen.dialog
        dialog.input.data = "old"
        await pilot.press("enter")
        await wait_for(pilot, lambda: hasattr(pilot.app.screen, "dialog") and pilot.app.screen.dialog is not dialog,
                       what="asked again")  # not a number: the message, and the question again
        pilot.app.screen.dialog.input.data = "99"
        await pilot.press("enter")
        await wait_for(pilot, lambda: table.records[3].age == 99, what="edited")
        assert source.records[3].age == 99 and table.get_cell_at((3, 3)) == "99"


async def test_the_actions_menu():
    actions = [("~D~elete", 7001), ("E~x~port", 7002)]
    source, table = a_table(actions=actions)
    got = []

    class ActionHost(Host):
        def on_record_table_action(self, message):
            got.append((message.command, [p.id for p in message.records]))

    async with ActionHost(table).run_test(size=SIZE) as pilot:
        await loaded(pilot, table)
        table.focus()
        table.move_cursor(row=4)
        await pilot.press("alt+f10")
        await pilot.pause()
        await pilot.press("x")
        await wait_for(pilot, lambda: got, what="the action")
        assert got == [(7002, [4])]
        await pilot.press("space")  # row 4 marked
        await pilot.click(RecordTable, offset=(14, 5), button=3)
        await pilot.pause()
        await pilot.press("d")
        await wait_for(pilot, lambda: len(got) == 2, what="the second action")
        assert got[1] == (7001, [4])


async def test_a_large_table_loads_fast():
    import time
    source = Counting([Person(n, f"p{n}", n % 90) for n in range(1_000_000)], key="id")
    table = RecordTable(source, COLUMNS, page_size=100)
    async with Host(table).run_test(size=SIZE) as pilot:
        start = time.perf_counter()
        await loaded(pilot, table, 100)
        assert table.total == 1_000_000
        assert time.perf_counter() - start < 5  # a million records, a hundred rows in the table


# ------------------------------------------------------------------ trees

class Folders:
    def __init__(self) -> None:
        self.asked: list = []
        self.delay = 0.0

    async def children(self, parent):
        self.asked.append(parent)
        if self.delay:
            await asyncio.sleep(self.delay)
        if parent is None:
            return ["a", "b"]
        return [f"{parent}/{n}" for n in range(3)] if parent.count("/") < 2 else []

    def label(self, record):
        return record.rsplit("/", 1)[-1]

    def has_children(self, record):
        return record.count("/") < 2


async def test_a_tree_asks_for_children_when_expanded():
    source = Folders()
    tree = RecordTree(source)
    async with Host(tree).run_test(size=SIZE) as pilot:
        await wait_for(pilot, lambda: tree.loaded(tree.root), what="the roots")
        assert [n.data for n in tree.root.children] == ["a", "b"] and source.asked == [None]
        a = tree.root.children[0]
        a.expand()
        await wait_for(pilot, lambda: tree.loaded(a), what="a's children")
        assert [n.data for n in a.children] == ["a/0", "a/1", "a/2"]
        a.collapse()
        a.expand()
        await pilot.pause()
        assert source.asked == [None, "a"]  # kept
        leaf = a.children[0]
        leaf.expand()
        await wait_for(pilot, lambda: tree.loaded(leaf), what="a/0's children")
        assert all(not n.allow_expand for n in leaf.children)


async def test_a_tree_drops_a_stale_answer():
    source = Folders()
    tree = RecordTree(source)
    async with Host(tree).run_test(size=SIZE) as pilot:
        await wait_for(pilot, lambda: tree.loaded(tree.root), what="the roots")
        b = tree.root.children[1]
        source.delay = 0.3
        b.expand()
        await pilot.pause(0.05)
        source.delay = 0.0
        tree.reload_node(b)
        await wait_for(pilot, lambda: tree.loaded(b), what="b again")
        await pilot.pause(0.5)
        assert [n.data for n in b.children] == ["b/0", "b/1", "b/2"]


class Empty(App):
    pass


async def test_a_table_built_inside_a_running_app():
    """DataTable's start-up scrolls the cursor into view, which asks whether the table is disabled: the table
    built after the app started must answer (it raised AttributeError on _loading until v0.8.0)."""
    async with Empty().run_test(size=SIZE) as pilot:
        source, table = a_table()
        await pilot.app.mount(table)
        await loaded(pilot, table, 50)
        assert not table.loading  # Textual's own, untouched


async def test_a_table_keeps_the_focus_and_scrolls_while_a_page_comes():
    source, table = a_table()
    async with Host(table).run_test(size=SIZE) as pilot:
        await loaded(pilot, table, 50)
        table.focus()
        source.delay = 0.5
        table.reload()
        await wait_for(pilot, lambda: table.fetching, what="a page asked for")
        assert table.focusable and not table.loading
        assert table in pilot.app.screen.focus_chain
        assert table.allow_vertical_scroll
        source.delay = 0.0
        await loaded(pilot, table)
        assert pilot.app.focused is table


def test_filterable_is_public():
    from turboframe.ui import filter as filtering
    assert "Filterable" in filtering.__all__
    assert filtering._Filter is filtering.Filterable  # the old name still imports
    assert issubclass(filtering.FilteredList, filtering.Filterable)
    assert issubclass(filtering.FilteredTree, filtering.Filterable)
