# SPDX-License-Identifier: GPL-3.0-or-later
"""Large data (#16): a million orders in a table fed a page at a time, and a tree whose branches come when
opened.

    python examples/data/data_desk.py [--rows N]      (or ... --web 127.0.0.1:9090)

What to try:

- Orders: only the rows seen are loaded (the status line says how many of the total); Ctrl+End or Page Down
  loads more. A click on a header sorts by it (again: the other way); F7 filters (the source answers a little
  late, as a database would: type fast and only the last filter shows). The cursor stays on its order.
- Space marks orders; Alt+F10 (or a right click) opens the actions: Mark as shipped, Delete.
- F2 or Enter on Qty or Status changes it (Qty must be a whole number).
- Regions: a tree of regions, cities and customers, each branch asked for when it is first opened.
"""

from __future__ import annotations

import argparse
import asyncio
import random
import sys
from dataclasses import dataclass

from textual import work
from textual_vision.constants import Command
from textual_vision.menus import Menu, Separator, SubMenu
from textual_vision.status_line import StatusDef

from turboframe import web
from turboframe.ui.app import DesktopApp
from turboframe.ui.commands import CommandDef
from turboframe.ui.data import Column, ListSource, RecordTable, RecordTree
from turboframe.ui.dialogs import DialogScreen, InputDialog
from turboframe.ui.windows import TVWindow

CM_FILTER, CM_SHIP, CM_DELETE = (Command.USER + n for n in range(1, 4))
STATUSES = ("new", "paid", "shipped")
REGIONS = {"North": ["Avon", "Brook"], "South": ["Cove", "Dale", "Elm"], "West": ["Fern"]}


@dataclass(frozen=True)
class Order:
    id: int
    customer: str
    city: str
    qty: int
    status: str


def make_orders(count: int, seed: int = 16) -> list[Order]:
    rand = random.Random(seed)
    cities = [c for cs in REGIONS.values() for c in cs]
    return [Order(n + 1, f"customer {rand.randrange(5000):04}", rand.choice(cities), rand.randrange(1, 100),
                  rand.choice(STATUSES)) for n in range(count)]


def parse_status(text: str) -> str:
    if text.strip() not in STATUSES:
        raise ValueError(f"A status is one of: {', '.join(STATUSES)}")
    return text.strip()


COLUMNS = [Column("id", "Order", width=8), Column("customer", "Customer", width=14),
           Column("city", "City", width=8), Column("qty", "Qty", width=5, editable=True, parse=int),
           Column("status", "Status", width=8, editable=True, parse=parse_status)]


class SlowSource(ListSource):
    """The orders, answered a little late, as a database or a server would."""

    delay = 0.05

    async def count(self, query):
        await asyncio.sleep(self.delay)
        return await super().count(query)

    async def fetch(self, query, offset, limit):
        await asyncio.sleep(self.delay)
        return await super().fetch(query, offset, limit)


class Regions:
    """Regions, their cities and the customers there, each level asked for when it is opened."""

    def __init__(self, orders: list[Order]) -> None:
        self.orders = orders

    async def children(self, parent):
        await asyncio.sleep(0.05)
        if parent is None:
            return [("region", r) for r in REGIONS]
        kind, name = parent
        if kind == "region":
            return [("city", c) for c in REGIONS[name]]
        customers = sorted({o.customer for o in self.orders[:20_000] if o.city == name})
        return [("customer", c) for c in customers[:50]]

    def label(self, record) -> str:
        return record[1]

    def has_children(self, record) -> bool:
        return record[0] != "customer"


class TableWindow(TVWindow):
    def __init__(self, table: RecordTable) -> None:
        super().__init__("Orders", number=1)
        self.table = table

    def compose_content(self):
        yield self.table


class TreeWindow(TVWindow):
    def __init__(self, tree: RecordTree) -> None:
        super().__init__("Regions", number=2)
        self.regions = tree

    def compose_content(self):
        yield self.regions


class DataDesk(DesktopApp):
    TITLE = "Data"
    COMMAND_DEFS = [
        CommandDef(CM_FILTER, "orders.filter", "~F~ilter...", "f7", "Show the orders whose text holds a word"),
        CommandDef(CM_SHIP, "orders.ship", "Mark as ~s~hipped", "", "The marked orders, or the one under the cursor"),
        CommandDef(CM_DELETE, "orders.delete", "~D~elete", "", "The marked orders, or the one under the cursor"),
        CommandDef(Command.QUIT, "app.quit", "E~x~it", "alt+x", "Leave"),
    ]

    def __init__(self, rows: int = 1_000_000, delay: float = 0.05) -> None:
        super().__init__()
        self.orders = make_orders(rows)
        self.source = SlowSource(self.orders, key="id")
        self.source.delay = delay
        self.table = RecordTable(self.source, COLUMNS, page_size=200,
                                 actions=[("Mark as ~s~hipped", CM_SHIP), ("~D~elete", CM_DELETE)])
        self.regions = RecordTree(Regions(self.orders))
        self.table_window = TableWindow(self.table)
        self.tree_window = TreeWindow(self.regions)

    def init_menu_bar(self) -> Menu:
        item = self.menu_item
        return Menu([SubMenu("~O~rders", item(CM_FILTER), Separator(), item(CM_SHIP), item(CM_DELETE),
                             Separator(), item(Command.QUIT))])

    def init_status_line(self) -> list[StatusDef]:
        return [StatusDef(0, 0xFFFF, [self.status_item(c) for c in (CM_FILTER, Command.QUIT)])]

    def on_mount(self) -> None:
        self.insert_window(self.table_window)
        self.insert_window(self.tree_window)
        self.call_after_refresh(self.desktop.tile)

    def on_record_table_loaded(self, message: RecordTable.Loaded) -> None:
        self.hint(f"{message.loaded:,} of {message.total:,} orders loaded")

    def on_record_table_action(self, message: RecordTable.Action) -> None:
        self.act(message.command, message.records)

    def on_command_message(self, message) -> None:
        if message.command == CM_FILTER:
            self.ask_filter()
        elif message.command in (CM_SHIP, CM_DELETE):
            records = self.table.marked_records() or [r for r in [self.table.cursor_record()] if r]
            self.act(message.command, records)
        else:
            return
        message.prevent_default()

    def act(self, command: int, records: list[Order]) -> None:
        keys = {o.id for o in records}
        if command == CM_SHIP:
            for order in records:
                shipped = Order(order.id, order.customer, order.city, order.qty, "shipped")
                self.source.records[self.source.records.index(order)] = shipped
                self.table.replace_record(shipped)
            self.source.changed()
            self.hint(f"{len(records)} shipped")
        elif command == CM_DELETE:
            self.source.records = [o for o in self.source.records if o.id not in keys]
            self.source.changed()
            self.table.marked -= keys
            self.table.reload()
            self.hint(f"{len(records)} deleted")

    @work(group="filter", exclusive=True)
    async def ask_filter(self) -> None:
        dialog = InputDialog("Filter", "Orders whose text holds", self.table.query_now.filter, allow_empty=True)
        if await self.push_screen_wait(DialogScreen(dialog)) == Command.OK:
            self.table.set_filter(dialog.value or "")


def main() -> None:
    parser = argparse.ArgumentParser(description="Large data")
    parser.add_argument("--rows", type=int, default=1_000_000)
    args, _ = parser.parse_known_args()
    if not web.launch(title="Data"):
        DataDesk(args.rows).run()


if __name__ == "__main__":
    sys.exit(main())
