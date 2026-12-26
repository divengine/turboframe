# SPDX-License-Identifier: GPL-3.0-or-later
"""examples/data: what its docstring says to try."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from turboframe.testing import wait_for
from turboframe.ui import history

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "examples" / "data"))

import data_desk as desk  # noqa: E402

SIZE = (110, 34)


@pytest.fixture(autouse=True)
def fresh_histories():
    history.set_store(history.MemoryStore())


async def test_orders_a_page_at_a_time_actions_and_regions():
    app = desk.DataDesk(rows=20_000, delay=0.0)
    async with app.run_test(size=SIZE) as pilot:
        table = app.table
        await wait_for(pilot, lambda: table.row_count == 200 and not table.fetching, what="the first page")
        assert table.total == 20_000
        # the desktop tiles its windows and focuses the last one (the regions) first
        await wait_for(pilot, lambda: app.focused is app.regions, what="the desktop settled")
        table.focus()
        await wait_for(pilot, lambda: app.focused is table, what="the table focused")
        await pilot.press("space", "space")
        assert table.marked == {1, 2}, table.marked
        app.act(desk.CM_SHIP, table.marked_records())
        assert [o.status for o in table.records[:2]] == ["shipped", "shipped"]
        app.act(desk.CM_DELETE, table.marked_records())
        await wait_for(pilot, lambda: table.total == 19_998 and not table.fetching, what="deleted")
        assert table.records[0].id == 3 and not table.marked

        table.set_filter("customer 0042")
        await wait_for(pilot, lambda: table.query_now.filter and not table.fetching, what="filtered")
        assert table.records and all(o.customer == "customer 0042" for o in table.records)

        tree = app.regions
        await wait_for(pilot, lambda: tree.loaded(tree.root), what="regions")
        south = tree.root.children[1]
        south.expand()
        await wait_for(pilot, lambda: tree.loaded(south), what="cities")
        cove = south.children[0]
        cove.expand()
        await wait_for(pilot, lambda: tree.loaded(cove), what="customers")
        assert cove.children and not cove.children[0].allow_expand


async def test_a_status_must_be_known():
    with pytest.raises(ValueError):
        desk.parse_status("lost")
    assert desk.parse_status(" paid ") == "paid"
