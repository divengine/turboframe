# SPDX-License-Identifier: GPL-3.0-or-later
"""Records from a data source in Textual's ``DataTable`` and ``Tree``, a page at a time (#16).

Textual's ``DataTable`` holds every row in memory and ``Tree`` every node: right for hundreds of rows, not for a
query that answers millions. These adapters keep the controls as they are (a ``RecordTable`` is a
``DataTable``, a ``RecordTree`` a ``Tree``) and feed them from a source:

- ``DataSource``: what a table asks for, all async so that a database, a file or a server can answer:
  ``count(query)``, ``fetch(query, offset, limit)``, ``key(record)`` (the record's stable identity) and, for
  editable cells, ``update(record, column, value)``. ``Query`` holds the filter text and the sort.
  ``ListSource`` is one over records held in a list.
- ``Column``: a column's title, how to read its value from a record (an attribute name or a function), how
  to show it, whether it sorts, and whether it is edited (with ``parse``).
- ``RecordTable``: loads the first page, and the next one when the cursor or the scroll comes near the
  last row loaded: the rows held are the rows seen. A new query (``set_filter``, ``sort_by``, a click on a
  header, ``reload``) cancels a load still running, whose answer is then dropped; the cursor stays on the
  same record when it comes within as many rows as were loaded (else it goes to the top). Space marks records (``marked``, by key); Enter or F2 on an editable
  cell asks for its new value; Alt+F10 or a right click opens a local menu of the application's ``actions``.
- ``TreeSource`` and ``RecordTree``: a tree whose children are asked for when a node is first expanded;
  collapsing and expanding again keeps them, ``reload_node`` asks again (and drops an answer still coming).
"""

from __future__ import annotations

import asyncio
import operator
from functools import partial
from collections.abc import Callable, Hashable, Sequence
from dataclasses import dataclass, field, replace
from typing import Any, Generic, Protocol, TypeVar

from rich.text import Text
from textual import events
from textual.binding import Binding
from textual.message import Message
from textual.widgets import DataTable, Tree
from textual.widgets.tree import TreeNode
from textual_vision.constants import Command

from turboframe.i18n import _

__all__ = ["Column", "DataSource", "ListSource", "Query", "RecordTable", "RecordTree", "TreeSource"]

R = TypeVar("R")


@dataclass(frozen=True)
class Query:
    """What a table asks its source for: the records whose text holds ``filter`` (as the source reads it), in
    the order of column ``sort`` (its name; None: the source's own order), ``descending`` or not."""

    filter: str = ""
    sort: str | None = None
    descending: bool = False


@dataclass
class Column(Generic[R]):
    """A column of a ``RecordTable``.

    ``value``: an attribute name, or a function of the record (default: the attribute ``name``).
    ``show``: the value as text (default ``str``; None shows as empty). ``sortable``: a click on the header
    sorts by it. ``editable``: Enter or F2 asks for a new value, which ``parse`` turns from text into the
    value (a ValueError's message is shown and the old value kept)."""

    name: str
    title: str = ""
    value: str | Callable[[R], Any] | None = None
    show: Callable[[Any], str] | None = None
    width: int | None = None
    sortable: bool = True
    editable: bool = False
    parse: Callable[[str], Any] = str

    def read(self, record: R) -> Any:
        getter = self.value if self.value is not None else self.name
        return getter(record) if callable(getter) else operator.attrgetter(getter)(record)

    def text(self, record: R) -> str:
        value = self.read(record)
        if value is None:
            return ""
        return self.show(value) if self.show is not None else str(value)


class DataSource(Protocol[R]):
    """Where a ``RecordTable`` takes its records from."""

    async def count(self, query: Query) -> int:
        """How many records the query answers."""

    async def fetch(self, query: Query, offset: int, limit: int) -> Sequence[R]:
        """The records ``offset`` to ``offset + limit`` (fewer at the end) of the query, in its order."""

    def key(self, record: R) -> Hashable:
        """The record's identity: the same record has the same key in every query."""

    async def update(self, record: R, column: Column[R], value: Any) -> R:
        """Store ``value`` in the record's ``column`` and return the record as it is now (ValueError: refused,
        with the message to show)."""


class ListSource(Generic[R]):
    """A source over records held in a list. ``key``: the identity (an attribute name or a function; default:
    the record itself). ``columns``: what the filter looks into and what sorting reads (by default, the
    columns of the table that uses the source)."""

    def __init__(self, records: Sequence[R], key: str | Callable[[R], Hashable] | None = None,
                 columns: Sequence[Column[R]] = ()) -> None:
        self.records = list(records)
        self._key = key
        self.columns: list[Column[R]] = list(columns)
        self._cache: tuple[Query, list[R]] | None = None

    def key(self, record: R) -> Hashable:
        if self._key is None:
            return record  # type: ignore[return-value]
        return self._key(record) if callable(self._key) else operator.attrgetter(self._key)(record)

    def changed(self) -> None:
        """The records changed outside the source: the next query reads them again."""
        self._cache = None

    def _answer(self, query: Query) -> list[R]:
        if self._cache is not None and self._cache[0] == query:
            return self._cache[1]
        rows = self.records
        if query.filter:
            needle = query.filter.lower()
            rows = [r for r in rows if any(needle in c.text(r).lower() for c in self.columns)]
        if query.sort is not None:
            column = next(c for c in self.columns if c.name == query.sort)

            def order(record: R) -> tuple[bool, Any]:
                value = column.read(record)
                return (value is None, value if value is not None else 0)
            rows = sorted(rows, key=order, reverse=query.descending)
        rows = list(rows)
        self._cache = (query, rows)
        return rows

    async def count(self, query: Query) -> int:
        return len(self._answer(query))

    async def fetch(self, query: Query, offset: int, limit: int) -> Sequence[R]:
        return self._answer(query)[offset:offset + limit]

    async def update(self, record: R, column: Column[R], value: Any) -> R:
        getter = column.value if column.value is not None else column.name
        if callable(getter):
            raise ValueError(_('{column} cannot be changed').format(column=column.title or column.name))
        try:
            updated = replace(record, **{getter: value})  # type: ignore[type-var]
        except TypeError:
            setattr(record, getter, value)
            updated = record
        index = next(i for i, r in enumerate(self.records) if self.key(r) == self.key(record))
        self.records[index] = updated
        self._cache = None
        return updated


MARK = "√"  # Turbo Vision's check mark, in the first column of a marked record


class RecordTable(DataTable, Generic[R]):
    """A ``DataTable`` fed by a ``DataSource``, a page at a time (see the module's description)."""

    BINDINGS = [
        Binding("space", "toggle_mark", _("Mark"), show=False),
        Binding("f2", "edit_cell", _("Edit"), show=False),
        Binding("alt+f10", "actions", _("Actions"), show=False),
    ]

    class Loaded(Message):
        """A page came: ``loaded`` rows of ``total`` are in the table."""

        def __init__(self, table: "RecordTable", loaded: int, total: int) -> None:
            super().__init__()
            self.table = table
            self.loaded = loaded
            self.total = total

        @property
        def control(self) -> "RecordTable":
            return self.table

    class Action(Message):
        """An action of the local menu was chosen: its ``command`` for the ``records`` (the marked ones, or the
        one under the cursor)."""

        def __init__(self, table: "RecordTable", command: int, records: list) -> None:
            super().__init__()
            self.table = table
            self.command = command
            self.records = records

        @property
        def control(self) -> "RecordTable":
            return self.table

    def __init__(self, source: DataSource[R], columns: Sequence[Column[R]], *, page_size: int = 200,
                 marks: bool = True, actions: Sequence[tuple[str, int]] = (), id: str | None = None,
                 classes: str | None = None) -> None:
        # before DataTable's own start-up: built inside a running app it scrolls the cursor into view, and that
        # asks Textual's _check_disabled, which must not meet a half-built table
        self._loading = False
        super().__init__(id=id, classes=classes, cursor_type="cell" if any(c.editable for c in columns) else "row",
                         zebra_stripes=False)
        self.source = source
        self.columns_def = list(columns)
        if isinstance(source, ListSource) and not source.columns:
            source.columns = self.columns_def
        self.page_size = max(1, page_size)
        self.marks = marks
        self.actions = list(actions)
        self.query_now = Query()
        self.total = 0
        self.marked: set[Hashable] = set()
        self._records: list[R] = []
        self._generation = 0  # each new query; a page that comes for an older one is dropped
        self._loading = False

    # ------------------------------------------------------------ loading
    def on_mount(self) -> None:
        if self.marks:
            self.add_column(" ", width=1, key="__mark__")
        for column in self.columns_def:
            self.add_column(column.title or column.name, width=column.width, key=column.name)
        self.reload()

    @property
    def records(self) -> list[R]:
        """The records loaded, in the table's order."""
        return list(self._records)

    @property
    def fetching(self) -> bool:
        """A page is being asked of the source. Not Textual's ``loading``, which would take the table out of the
        focus chain and stop its scrolling while a page comes."""
        return self._loading

    def reload(self, query: Query | None = None) -> None:
        """Ask the source again (with ``query``, or the one in force): a load still running is dropped."""
        self.query_now = query or self.query_now
        self._generation += 1
        self._loading = True
        self.run_worker(partial(self._reload, self._generation), group=f"record-table-{id(self)}", exclusive=True)

    def set_filter(self, text: str) -> None:
        if text != self.query_now.filter:
            self.reload(replace(self.query_now, filter=text))

    def sort_by(self, column: str, descending: bool | None = None) -> None:
        """Sort by ``column``; again on the same column, the other way (unless ``descending`` says)."""
        if descending is None:
            descending = self.query_now.sort == column and not self.query_now.descending
        self.reload(replace(self.query_now, sort=column, descending=descending))

    async def _reload(self, generation: int) -> None:
        keep = self.cursor_key()
        reach = max(self.page_size, len(self._records))  # how far to look for the cursor's record
        self._loading = True
        try:
            total = await self.source.count(self.query_now)
            if generation != self._generation:
                return
            rows = await self.source.fetch(self.query_now, 0, self.page_size)
            if generation != self._generation:
                return
            self.total = total
            self._records = []
            self.clear()
            self._add(rows)
            self._show_sort()
            if self.marks and self.cursor_type == "cell" and self.cursor_column == 0:
                self.move_cursor(column=1)
            if keep is not None:
                await self._go_to_key(keep, generation, reach)
        finally:
            if generation == self._generation:
                self._loading = False
        self.post_message(self.Loaded(self, len(self._records), self.total))

    async def load_more(self) -> bool:
        """Load the next page (False: everything is loaded, or another load runs)."""
        if self._loading or len(self._records) >= self.total:
            return False
        self._loading = True
        return await self._fetch_more(self._generation)

    async def _fetch_more(self, generation: int) -> bool:
        try:
            rows = await self.source.fetch(self.query_now, len(self._records), self.page_size)
        finally:
            if generation == self._generation:
                self._loading = False
        if generation != self._generation:
            return False
        self._add(rows)
        self.post_message(self.Loaded(self, len(self._records), self.total))
        return bool(rows)

    def _add(self, rows: Sequence[R]) -> None:
        for record in rows:
            key = self.source.key(record)
            cells = [column.text(record) for column in self.columns_def]
            if self.marks:
                cells.insert(0, MARK if key in self.marked else " ")
            self.add_row(*cells, key=_row_key(key))
            self._records.append(record)

    def _near_the_end(self) -> bool:
        rows = len(self._records)
        return rows < self.total and (self.cursor_row >= rows - 2
                                      or self.scroll_y + self.size.height >= rows - 2)

    def _more_if_needed(self) -> None:
        if not self._loading and self._near_the_end():
            self._loading = True
            self.run_worker(partial(self._fetch_more, self._generation), group=f"record-table-more-{id(self)}")

    def watch_scroll_y(self, old: float, new: float) -> None:
        super().watch_scroll_y(old, new)
        self._more_if_needed()

    def on_data_table_cell_highlighted(self, message: DataTable.CellHighlighted) -> None:
        if self.marks and message.coordinate.column == 0:  # the mark column is not a cell to stand on
            self.move_cursor(column=1)
        self._more_if_needed()

    def on_data_table_row_highlighted(self, message: DataTable.RowHighlighted) -> None:
        self._more_if_needed()

    def on_data_table_header_selected(self, message: DataTable.HeaderSelected) -> None:
        name = str(message.column_key.value)
        column = next((c for c in self.columns_def if c.name == name), None)
        if column is not None and column.sortable:
            message.stop()
            self.sort_by(name)

    def _show_sort(self) -> None:
        for column in self.columns_def:
            label = column.title or column.name
            if column.name == self.query_now.sort:
                label += " ▼" if self.query_now.descending else " ▲"
            self.columns[column.name].label = Text(label)  # type: ignore[index]
        self.refresh()

    # ------------------------------------------------------------ records
    def cursor_record(self) -> R | None:
        row = self.cursor_row
        return self._records[row] if 0 <= row < len(self._records) else None

    def cursor_key(self) -> Hashable | None:
        record = self.cursor_record()
        return self.source.key(record) if record is not None else None

    def index_of(self, key: Hashable) -> int:
        """The row of the record with ``key`` among those loaded (-1: not loaded)."""
        return next((n for n, r in enumerate(self._records) if self.source.key(r) == key), -1)

    async def go_to_key(self, key: Hashable, reach: int | None = None) -> bool:
        """The cursor on the record with ``key``, loading pages until it comes, at most ``reach`` rows (None:
        all; False: not found)."""
        return await self._go_to_key(key, self._generation, reach)

    async def _go_to_key(self, key: Hashable, generation: int, reach: int | None) -> bool:
        while True:
            index = self.index_of(key)
            if index >= 0:
                self.move_cursor(row=index)
                return True
            if (generation != self._generation or len(self._records) >= self.total
                    or (reach is not None and len(self._records) >= reach)):
                return False
            rows = await self.source.fetch(self.query_now, len(self._records), self.page_size)
            if generation != self._generation or not rows:
                return False
            self._add(rows)

    # -------------------------------------------------------------- marks
    def action_toggle_mark(self) -> None:
        key = self.cursor_key()
        if key is None or not self.marks:
            return
        self.marked ^= {key}
        self.update_cell(_row_key(key), "__mark__", MARK if key in self.marked else " ")
        if self.cursor_row < len(self._records) - 1:
            self.move_cursor(row=self.cursor_row + 1)

    def marked_records(self) -> list[R]:
        """The marked records among those loaded, in the table's order."""
        return [r for r in self._records if self.source.key(r) in self.marked]

    # -------------------------------------------------------------- edits
    def _column_at_cursor(self) -> Column[R] | None:
        if self.cursor_type != "cell":
            return None
        index = self.cursor_column - (1 if self.marks else 0)
        return self.columns_def[index] if 0 <= index < len(self.columns_def) else None

    def action_edit_cell(self) -> None:
        record, column = self.cursor_record(), self._column_at_cursor()
        if record is None or column is None or not column.editable:
            return
        self.run_worker(partial(self._edit, record, column), group=f"record-table-edit-{id(self)}", exclusive=True)

    def on_data_table_cell_selected(self, message: DataTable.CellSelected) -> None:
        column = self._column_at_cursor()
        if column is not None and column.editable:
            message.stop()
            self.action_edit_cell()

    async def _edit(self, record: R, column: Column[R]) -> None:
        from turboframe.ui.dialogs import DialogScreen, InputDialog
        dialog = InputDialog(_('Edit'), column.title or column.name, column.text(record), allow_empty=True,
                             history=f"record-table:{column.name}")
        while True:
            if await self.app.push_screen_wait(DialogScreen(dialog)) != Command.OK:
                return
            try:
                value = column.parse(dialog.value or "")
                updated = await self.source.update(record, column, value)
            except ValueError as exc:
                self.app.notify(str(exc) or _('Not a valid value'), severity="error")
                dialog = InputDialog(_('Edit'), column.title or column.name, dialog.value or "", allow_empty=True,
                                     history=f"record-table:{column.name}")
                continue
            break
        self.replace_record(updated)

    def replace_record(self, record: R) -> None:
        """Show ``record`` again in its row (found by its key), as it is now."""
        key = self.source.key(record)
        index = self.index_of(key)
        if index < 0:
            return
        self._records[index] = record
        for column in self.columns_def:
            self.update_cell(_row_key(key), column.name, column.text(record))

    # ------------------------------------------------------------ actions
    def action_actions(self) -> None:
        region = self.region
        row = self.cursor_row - int(self.scroll_y) + (1 if self.show_header else 0)
        self._pop_actions((region.x + 2, region.y + max(0, row) + 1))

    def on_mouse_down(self, event: events.MouseDown) -> None:
        if event.button == 3 and self.actions:
            event.stop()
            self._pop_actions((event.screen_x, event.screen_y))

    def _pop_actions(self, at: tuple[int, int]) -> None:
        if not self.actions:
            return
        self.run_worker(partial(self._actions, at), group=f"record-table-actions-{id(self)}", exclusive=True)

    async def _actions(self, at: tuple[int, int]) -> None:
        from textual_vision.menus import Menu, MenuItem

        from turboframe.ui.localmenu import pop_local_menu
        command = await pop_local_menu(self.app, Menu([MenuItem(label, cmd) for label, cmd in self.actions]), at)
        if command is None:
            return
        records = self.marked_records() or ([self.cursor_record()] if self.cursor_record() is not None else [])
        self.post_message(self.Action(self, command, records))


def _row_key(key: Hashable) -> str:
    return repr(key)


# ------------------------------------------------------------------ trees

class TreeSource(Protocol[R]):
    """Where a ``RecordTree`` takes its nodes from."""

    async def children(self, parent: R | None) -> Sequence[R]:
        """The children of ``parent`` (None: the tree's roots)."""

    def label(self, record: R) -> str:
        """The node's text."""

    def has_children(self, record: R) -> bool:
        """Whether the node can be expanded (its children are asked for when it is)."""


@dataclass
class _NodeState:
    loaded: bool = False
    generation: int = 0
    task: asyncio.Task | None = field(default=None, repr=False)


class RecordTree(Tree, Generic[R]):
    """A ``Tree`` whose children come from a ``TreeSource`` when a node is first expanded. ``node.data`` is
    the record. A node shows "..." while its children come."""

    class ChildrenLoaded(Message):
        def __init__(self, tree: "RecordTree", node: TreeNode) -> None:
            super().__init__()
            self.tree = tree
            self.node = node

        @property
        def control(self) -> "RecordTree":
            return self.tree

    def __init__(self, source: TreeSource[R], label: str = "", *, id: str | None = None,
                 classes: str | None = None) -> None:
        super().__init__(label, id=id, classes=classes)
        self.source = source
        self.show_root = bool(label)
        self._states: dict[int, _NodeState] = {}

    def on_mount(self) -> None:
        self.reload_node(self.root)

    def _state(self, node: TreeNode) -> _NodeState:
        return self._states.setdefault(node.id, _NodeState())

    def _add_children(self, node: TreeNode, records: Sequence[R]) -> None:
        for record in records:
            if self.source.has_children(record):
                node.add(self.source.label(record), data=record, allow_expand=True)
            else:
                node.add_leaf(self.source.label(record), data=record)

    def reload_node(self, node: TreeNode) -> None:
        """Ask for ``node``'s children again (an answer still coming for it is dropped)."""
        state = self._state(node)
        state.generation += 1
        state.loaded = False
        node.remove_children()
        node.add_leaf("...", data=None)
        generation = state.generation
        self.run_worker(partial(self._load, node, generation), group=f"record-tree-{id(self)}-{node.id}", exclusive=True)
        if node is self.root:
            node.expand()

    async def _load(self, node: TreeNode, generation: int) -> None:
        records = await self.source.children(node.data if node is not self.root else None)
        state = self._state(node)
        if generation != state.generation:
            return
        node.remove_children()
        self._add_children(node, records)
        state.loaded = True
        self.post_message(self.ChildrenLoaded(self, node))

    def on_tree_node_expanded(self, event: Tree.NodeExpanded) -> None:
        node = event.node
        if node is not self.root and self._state(node).generation == 0:  # never asked: ask now
            self.reload_node(node)

    def loaded(self, node: TreeNode) -> bool:
        return self._state(node).loaded
