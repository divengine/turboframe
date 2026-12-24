# SPDX-License-Identifier: GPL-3.0-or-later
"""The form designer (#21): drafts, their problems, the dataclass built from them, its source (which builds
the same form) and the way back from a dataclass; the window by keyboard."""

from __future__ import annotations

import dataclasses
import typing
from dataclasses import MISSING
from datetime import date, time
from decimal import Decimal

import pytest

from turboframe.testing import dialog_ready, wait_for
from turboframe.ui.app import DesktopApp
from turboframe.ui.designer import (FieldDraft, FormDesigner, Kind, SourceWindow, build_model, dataclass_source,
                                    design_problems, drafts_from_model, parse_default)
from turboframe.ui.forms import METADATA_KEY, FormDialog

SIZE = (110, 36)


def contact() -> list[FieldDraft]:
    return [
        FieldDraft("name", Kind.TEXT, "~N~ame", required=True),
        FieldDraft("age", Kind.INTEGER, "~A~ge", default="30"),
        FieldDraft("fee", Kind.DECIMAL, "~F~ee", optional=True),
        FieldDraft("active", Kind.YES_NO, "Ac~t~ive", default="yes"),
        FieldDraft("born", Kind.DATE, "~B~orn"),
        FieldDraft("meets", Kind.TIME, "~M~eets", default="09:30"),
        FieldDraft("kind", Kind.CHOICE, "~P~erson or company", choices="person, company"),
    ]


def namespace_of(source: str) -> dict:
    found: dict = {}
    exec(compile(source, "<designer>", "exec"), found)  # the test checks the source; the designer never runs it
    return found


# ------------------------------------------------------------------ drafts and problems

def test_defaults_are_read_by_kind():
    assert parse_default(FieldDraft("a", Kind.INTEGER, default=" 7 ")) == 7
    assert parse_default(FieldDraft("a", Kind.DECIMAL, default="1.50")) == Decimal("1.50")
    assert parse_default(FieldDraft("a", Kind.YES_NO, default="No")) is False
    assert parse_default(FieldDraft("a", Kind.DATE, default="2026-12-24")) == date(2026, 12, 24)
    assert parse_default(FieldDraft("a", Kind.TIME, default="9:05".zfill(5))) == time(9, 5)
    assert parse_default(FieldDraft("a", Kind.TEXT)) is MISSING
    assert parse_default(FieldDraft("a", Kind.CHOICE, choices="x, y", default="y")) == "y"


@pytest.mark.parametrize("draft", [
    dict(kind=Kind.INTEGER, default="seven"),
    dict(kind=Kind.DECIMAL, default="1,5"),
    dict(kind=Kind.YES_NO, default="maybe"),
    dict(kind=Kind.DATE, default="24/12/2026"),
    dict(kind=Kind.CHOICE, choices=""),
    dict(kind=Kind.CHOICE, choices="x, y", default="z"),
])
def test_a_default_the_kind_cannot_read_is_refused_by_the_field_dialog(draft):
    with pytest.raises(ValueError):
        FieldDraft("a", **draft)  # __post_init__: the field dialog shows the message


def test_design_problems():
    assert design_problems("Contact", contact()) == []
    assert design_problems("", contact())[0].startswith("Class -")
    assert "Class class: a Python keyword" in design_problems("class", contact())
    assert design_problems("Contact", []) == ["No fields"]
    twice = [FieldDraft("a"), FieldDraft("a")]
    assert design_problems("C", twice) == ["a: used twice"]
    assert design_problems("C", [FieldDraft("2nd")]) == ["2nd: not a Python name"]
    assert design_problems("C", [FieldDraft("_x")]) == ["_x: starts with _"]
    hotkeys = [FieldDraft("a", label="~N~ame"), FieldDraft("b", label="~N~umber"), FieldDraft("c", label="~K~ey")]
    assert design_problems("C", hotkeys) == ["b: hotkey N is a's too", "c: hotkey K is OK's too"]


# ------------------------------------------------------------------ the model and its source

def test_build_model_gives_the_form_its_types_defaults_and_specs():
    model = build_model("Contact", contact())
    assert model.__name__ == "Contact"
    fields = {f.name: f for f in dataclasses.fields(model)}
    hints = typing.get_type_hints(model)
    assert hints["name"] is str and fields["name"].default == "" and fields["name"].metadata[METADATA_KEY].required
    assert hints["age"] is int and fields["age"].default == 30
    assert hints["fee"] == Decimal | None and fields["fee"].default is None
    assert fields["active"].default is True
    assert hints["born"] == date | None and fields["born"].default is None  # a date with no default may be empty
    assert fields["meets"].default == time(9, 30)
    assert typing.get_args(hints["kind"]) == ("person", "company") and fields["kind"].default == "person"
    assert fields["name"].metadata[METADATA_KEY].label == "~N~ame"
    with pytest.raises(ValueError, match="used twice"):
        build_model("C", [FieldDraft("a"), FieldDraft("a")])


def test_the_source_builds_the_same_form():
    source = dataclass_source("Contact", contact())
    assert "from datetime import date, time" in source and "from decimal import Decimal" in source
    assert "from typing import Literal" in source
    assert "    meets: time = form_field('~M~eets', default=time(9, 30))" in source
    assert "    kind: Literal['person', 'company'] = form_field('~P~erson or company', default='person')" in source
    model = namespace_of(source)["Contact"]
    built = build_model("Contact", contact())
    assert [f.name for f in dataclasses.fields(model)] == [f.name for f in dataclasses.fields(built)]
    assert typing.get_type_hints(model, namespace_of(source)) == typing.get_type_hints(built)
    assert [f.default for f in dataclasses.fields(model)] == [f.default for f in dataclasses.fields(built)]
    assert [f.metadata[METADATA_KEY] for f in dataclasses.fields(model)] == \
        [f.metadata[METADATA_KEY] for f in dataclasses.fields(built)]


def test_the_source_imports_only_what_it_uses():
    source = dataclass_source("Note", [FieldDraft("text", label="~T~ext")])
    assert "datetime" not in source and "Decimal" not in source and "Literal" not in source


def test_a_dataclass_comes_back_as_the_same_form():
    drafts = contact()
    back = drafts_from_model(build_model("Contact", drafts))
    assert dataclass_source("Contact", back) == dataclass_source("Contact", drafts)
    assert back[4].optional  # a date with no default may be empty: said in the draft once read back
    assert [d for i, d in enumerate(back) if i != 4] == [d for i, d in enumerate(drafts) if i != 4]


def test_what_the_designer_cannot_hold_is_said():
    from turboframe.ui.forms import form_field

    @dataclasses.dataclass
    class Odd:
        size: float = form_field("~S~ize", default=1.0)

    with pytest.raises(ValueError, match="size: a type the designer does not hold: float"):
        drafts_from_model(Odd)


# ------------------------------------------------------------------ the window

class Desk(DesktopApp):
    def on_mount(self) -> None:
        self.designer = FormDesigner("Contact", contact()[:2])
        self.insert_window(self.designer)


async def test_the_window_by_keyboard():
    app = Desk()
    async with app.run_test(size=SIZE) as pilot:
        await wait_for(pilot, lambda: app.designer.is_mounted, what="the designer")
        designer = app.designer
        designer.fields.focus()
        assert "A form" in str(designer.state.render())
        await pilot.press("insert")  # a field after the one under the bar, in the field dialog
        await wait_for(pilot, lambda: dialog_ready(app) and isinstance(app.screen.dialog, FormDialog), what="add")
        await pilot.press("enter")
        await wait_for(pilot, lambda: len(designer.drafts) == 3, what="the field added")
        assert designer.drafts[1].name == "field_3" and designer.at_bar() == 1
        await pilot.press("ctrl+up")
        assert [d.name for d in designer.drafts] == ["field_3", "name", "age"]
        await pilot.press("delete")
        assert [d.name for d in designer.drafts] == ["name", "age"]
        await pilot.press("f8")
        await wait_for(pilot, lambda: app.screen.query(SourceWindow), what="the source")
        source = app.screen.query_one(SourceWindow)
        assert source.text == designer.source() and "class Contact:" in source.lines.items


async def test_preview_and_problems():
    app = Desk()
    async with app.run_test(size=SIZE) as pilot:
        await wait_for(pilot, lambda: app.designer.is_mounted, what="the designer")
        designer = app.designer
        designer.fields.focus()
        await pilot.press("f9")
        await wait_for(pilot, lambda: dialog_ready(app) and isinstance(app.screen.dialog, FormDialog), what="try")
        dialog = app.screen.dialog
        assert [f.name for f in dialog.form.fields] == ["name", "age"]
        await pilot.press("escape")
        await wait_for(pilot, lambda: not app.dialog_open(), what="closed")
        designer.add(FieldDraft("name"))
        assert "Not a form yet: name: used twice" in str(designer.state.render())
        await pilot.press("f8")
        await wait_for(pilot, lambda: dialog_ready(app), what="the problems")
        assert not app.screen_stack[0].query(SourceWindow)
