# SPDX-License-Identifier: GPL-3.0-or-later
"""examples/designer (#21): what its docstring says to try."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from textual_vision.menus import MenuBox

from turboframe import i18n
from turboframe.testing import dialog_ready, wait_for
from turboframe.ui import contract, history
from turboframe.ui.designer import SourceWindow
from turboframe.ui.forms import FormDialog
from turboframe.ui.inspector import InspectorWindow

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "examples" / "designer"))

import designer_desk as desk  # noqa: E402

SIZE = (110, 34)


@pytest.fixture(autouse=True)
def fresh(isolated_config):
    history.set_store(history.MemoryStore())
    yield
    i18n.use("en")


async def started(pilot, app) -> None:
    await wait_for(pilot, lambda: app.designer.is_mounted and app.designer.fields.items, what="the designer")
    app.designer.fields.focus()
    await pilot.pause()


async def test_it_starts_with_a_form_that_keeps_the_contract():
    app = desk.DesignerDesk()
    async with app.run_test(size=SIZE) as pilot:
        await started(pilot, app)
        assert app.designer.problems() == []
        assert contract.contract_problems(app) == []
        assert await contract.resize_problems(pilot) == []


async def test_try_the_form_and_get_its_value():
    app = desk.DesignerDesk()
    async with app.run_test(size=SIZE) as pilot:
        await started(pilot, app)
        await pilot.press("f9")
        await wait_for(pilot, lambda: dialog_ready(app) and isinstance(app.screen.dialog, FormDialog), what="try")
        dialog = app.screen.dialog
        assert contract.hotkey_problems(dialog) == []
        hints: list[str] = []
        app.hint = hints.append
        await pilot.press(*"Ada")
        await pilot.press("enter")
        await wait_for(pilot, lambda: not app.dialog_open(), what="OK")
        await wait_for(pilot, lambda: hints, what="the value")
        assert hints[-1] == ("Contact(name='Ada', email='', born=None, kind='person', credit=Decimal('1000.00'), "
                             "active=True)")


async def test_by_keyboard_the_menus_the_source_and_saving_it(tmp_path):
    app = desk.DesignerDesk()
    app.folder = tmp_path
    async with app.run_test(size=SIZE) as pilot:
        await started(pilot, app)
        await pilot.press("alt+r")
        await wait_for(pilot, lambda: app.screen.query(MenuBox), what="the Form menu")
        await pilot.press("s")  # Form > Source
        await wait_for(pilot, lambda: app.screen.query(SourceWindow), what="the source")
        source = app.screen.query_one(SourceWindow)
        assert "class Contact:" in source.lines.items
        await pilot.press("f2")
        await wait_for(pilot, lambda: dialog_ready(app), what="Save as")
        await pilot.press("enter")
        await wait_for(pilot, lambda: (tmp_path / "contact_form.py").exists(), what="written")
        assert (tmp_path / "contact_form.py").read_text(encoding="utf-8") == app.designer.source()


async def test_the_field_dialog_in_spanish():
    i18n.use("es")
    app = desk.DesignerDesk()
    async with app.run_test(size=SIZE) as pilot:
        await started(pilot, app)
        await pilot.press("enter")  # edit the field under the bar
        await wait_for(pilot, lambda: dialog_ready(app) and isinstance(app.screen.dialog, FormDialog), what="edit")
        dialog = app.screen.dialog
        labels = [field.label for field in dialog.form.fields]
        assert labels[0] != "~N~ame"  # TurboFrame's own labels come from its catalogue
        assert contract.hotkey_problems(dialog) == []


async def test_the_inspector_from_the_window_menu():
    app = desk.DesignerDesk()
    async with app.run_test(size=SIZE) as pilot:
        await started(pilot, app)
        await pilot.press("ctrl+f12")
        await wait_for(pilot, lambda: app.screen.query(InspectorWindow), what="the inspector")
        window = app.screen.query_one(InspectorWindow)
        await wait_for(pilot, lambda: window.nodes, what="its tree")
        assert any(node.label.startswith("FormDesigner") for node in window.nodes)
        assert window.last_focus is app.designer.fields
