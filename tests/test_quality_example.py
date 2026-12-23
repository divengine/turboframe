# SPDX-License-Identifier: GPL-3.0-or-later
"""examples/quality (#22): what its docstring says to try."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from rich.cells import cell_len
from textual_vision.menus import MenuBox

from turboframe import i18n
from turboframe.testing import dialog_ready, wait_for
from turboframe.ui import contract, history, themes
from turboframe.ui.dialogs import MessageBox

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "examples" / "quality"))

import quality_desk as desk  # noqa: E402

SIZE = (100, 30)
RULES = 5


@pytest.fixture(autouse=True)
def fresh(isolated_config):
    history.set_store(history.MemoryStore())
    yield
    i18n.use("en")


def lines(app) -> list[str]:
    return app.contract_window.lines


async def test_every_rule_holds_when_it_starts():
    app = desk.QualityDesk()
    async with app.run_test(size=SIZE) as pilot:
        await wait_for(pilot, lambda: lines(app), what="the report")
        rules = lines(app)[:RULES]
        assert all(line.startswith("√ ") for line in rules), rules
        assert rules[-1] == "√ Theme turbo-pascal: readable with 16 colours"
        assert f"Terminal: {SIZE[0]}x{SIZE[1]}" in lines(app)
        assert any(line.startswith("Clipboard: ") and line.split(": ")[1] in ("system", "terminal")
                   for line in lines(app))
        assert contract.contract_problems(app) == []


async def test_the_samples_bars_stay_in_one_column():
    app = desk.QualityDesk()
    async with app.run_test(size=SIZE) as pilot:
        await wait_for(pilot, lambda: lines(app), what="the report")
        view = app.text_window.list
        columns = set()
        for y in range(len(desk.SAMPLES)):
            drawn = "".join(segment.text for segment in view.render_line(y))
            first, second = drawn.index("|"), drawn.rindex("|")
            columns.add((cell_len(drawn[:first]), cell_len(drawn[:second])))
        assert columns == {(19, 19 + desk.FIT + 1)}  # as drawn, cell by cell, whatever the sample's widths


async def test_by_keyboard_alone():
    app = desk.QualityDesk()
    async with app.run_test(size=SIZE) as pilot:
        await wait_for(pilot, lambda: lines(app), what="the report")
        await pilot.press("f10")  # the menu bar, its first menu open
        await wait_for(pilot, lambda: app.screen.query(MenuBox), what="F10's menu")
        await pilot.press("escape", "escape")
        await pilot.press("alt+w")
        await wait_for(pilot, lambda: app.screen.query(MenuBox), what="the Window menu")
        await pilot.press("t")  # Window > Text in cells
        await wait_for(pilot, lambda: app.desktop.current is app.text_window, what="the samples on top")
        await pilot.press("down")
        await pilot.press("f7")
        assert app._clipboard == desk.SAMPLES[1][1]
        await pilot.press("f8")
        await wait_for(pilot, lambda: dialog_ready(app) and isinstance(app.screen.dialog, MessageBox), what="paste")
        await pilot.press("enter")
        await wait_for(pilot, lambda: not app.dialog_open(), what="closed")
        await pilot.press("f3")
        await wait_for(pilot, lambda: app.desktop.current is app.contract_window, what="the contract on top")


async def test_a_resize_is_checked_again():
    app = desk.QualityDesk()
    async with app.run_test(size=SIZE) as pilot:
        await wait_for(pilot, lambda: lines(app), what="the report")
        await pilot.resize_terminal(60, 20)
        await wait_for(pilot, lambda: "Terminal: 60x20" in lines(app), what="the new size")
        assert all(line.startswith("√ ") for line in lines(app)[:RULES]), lines(app)
        assert await contract.resize_problems(pilot) == []


async def test_another_theme_is_checked_at_once():
    app = desk.QualityDesk()
    async with app.run_test(size=SIZE) as pilot:
        await wait_for(pilot, lambda: lines(app), what="the report")
        app.theme = "phosphor-amber"
        await wait_for(pilot, lambda: lines(app)[RULES - 1].endswith("phosphor-amber: readable with 16 colours"),
                       what="the theme checked")


async def test_no_color_starts_in_greys(monkeypatch):
    monkeypatch.setenv("NO_COLOR", "1")
    app = desk.QualityDesk()
    async with app.run_test(size=SIZE) as pilot:
        await wait_for(pilot, lambda: lines(app), what="the report")
        assert app.theme == themes.NO_COLOR_THEME
        assert lines(app)[RULES - 1] == f"√ Theme {themes.NO_COLOR_THEME}: readable with 16 colours and in greys"
        assert any(line.endswith(", NO_COLOR") for line in lines(app))
