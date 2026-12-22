# SPDX-License-Identifier: GPL-3.0-or-later
"""Typed forms, the form dialog and wizards (#14): controls chosen by type, reading an instance or what is
wrong, the summary and the focus, prompt() returning a dataclass, a wizard's steps checked, kept and skipped."""

from __future__ import annotations

import enum
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Literal

import pytest
from textual_vision.app import Application
from textual_vision.cluster import CheckBoxes, RadioButtons
from textual_vision.constants import Command
from textual_vision.input_line import InputLine

from turboframe.testing import dialog_ready, wait_for
from turboframe.ui import themes
from turboframe.ui.desktop import FRAMEWORK_COMMANDS
from turboframe.ui.dialogs import DialogScreen
from turboframe.ui.fields import DateField, NumberField
from turboframe.ui.forms import (CM_WIZARD_BACK, CM_WIZARD_NEXT, Form, FormDialog, FormStep, Wizard, WizardStep,
                                 form_field, prompt, run_wizard)


class Kind(enum.Enum):
    PERSON = "Person"
    COMPANY = "Company"


@dataclass
class Contact:
    name: str = form_field("~N~ame", required=True)
    age: int = form_field("~A~ge", default=30, minimum=0, maximum=150)
    born: date | None = form_field("~B~orn", default=None, maximum=date(2026, 12, 31))
    kind: Kind = form_field("~K~ind", default=Kind.PERSON)
    active: bool = form_field("Acti~v~e", default=True)
    email: str = form_field("~E~mail", default="", validators=[lambda v: None if not v or "@" in v else "Not an email"])


@dataclass
class Order:
    quantity: int = 1
    price: Decimal = form_field(default=Decimal("1.50"), decimals=2)
    size: Literal["S", "M", "L"] = "M"
    notes: str | None = None

    def __post_init__(self) -> None:
        if self.quantity == 13:
            raise ValueError("13 is never sold")


class Desk(Application):
    def __init__(self) -> None:
        super().__init__()
        for palette in themes.THEMES.values():
            self.register_theme(palette.textual_theme())
        self.theme = themes.DEFAULT
        self.results: list = []

    def run_dialog(self, dialog) -> None:
        self.push_screen(DialogScreen(dialog), callback=self.results.append)


async def settle(pilot, times: int = 6) -> None:
    for _ in range(times):
        await pilot.pause()


def test_controls_are_chosen_by_type():
    form = Form(Contact)
    controls = form.controls
    assert isinstance(controls["name"], InputLine) and not isinstance(controls["name"], NumberField)
    assert isinstance(controls["age"], NumberField) and controls["age"].maximum == 150
    assert isinstance(controls["born"], DateField)
    assert isinstance(controls["kind"], RadioButtons) and controls["kind"].items == ["Person", "Company"]
    assert isinstance(controls["active"], CheckBoxes) and controls["active"].value == 1
    assert controls["age"].data == "30"  # the defaults are shown
    order = Form(Order).controls
    assert order["price"].data == "1.50" and order["size"].items == ["S", "M", "L"] and order["size"].value == 2
    with pytest.raises(TypeError):
        Form(dict)  # type: ignore[arg-type]

    @dataclass
    class Odd:
        where: complex = 0j
    with pytest.raises(TypeError, match="no form control"):
        Form(Odd)


def test_constants():
    assert CM_WIZARD_BACK in FRAMEWORK_COMMANDS and CM_WIZARD_NEXT in FRAMEWORK_COMMANDS
    assert CM_WIZARD_BACK != CM_WIZARD_NEXT


async def test_a_form_reads_an_instance_or_says_what_is_wrong():
    app = Desk()
    async with app.run_test(size=(80, 30)) as pilot:
        dialog = FormDialog("Contact", Contact)
        app.run_dialog(dialog)
        await settle(pilot)
        form = dialog.form
        assert form.read() is None
        assert form.errors == {"name": "Required"}
        assert dialog.current is form.controls["name"]  # the first wrong control has the focus
        assert "Name: Required" in str(form.summary.render())
        controls = form.controls
        controls["name"].data = "Ada"
        controls["age"].data = "200"
        controls["email"].data = "ada"
        assert form.read() is None
        assert form.errors == {"age": "At most 150", "email": "Not an email"}
        assert controls["age"].has_class("-invalid") and not controls["name"].has_class("-invalid")
        controls["age"].data = "36"
        controls["email"].data = ""
        controls["kind"].value = 2
        controls["active"].value = 0
        assert form.read() == Contact("Ada", 36, None, Kind.COMPANY, False, "")
        assert form.errors == {} and form.summary.has_class("-empty")
        form.write(Contact("Grace", 85, date(1906, 12, 9), Kind.PERSON, True, "g@navy"))
        assert controls["born"].data == "1906-12-09" and controls["kind"].value == 1
        assert form.read() == Contact("Grace", 85, date(1906, 12, 9), Kind.PERSON, True, "g@navy")


async def test_the_whole_instance_is_checked_too():
    app = Desk()
    async with app.run_test(size=(80, 30)) as pilot:
        dialog = FormDialog("Order", Order, validate=lambda o: {"price": "Too cheap"} if o.price < 1 else None)
        app.run_dialog(dialog)
        await settle(pilot)
        form = dialog.form
        assert form.read() == Order(1, Decimal("1.50"), "M", None)  # an optional text left empty is None
        form.controls["quantity"].data = "13"
        assert form.read() is None and form.errors == {"": "13 is never sold"}  # __post_init__'s ValueError
        assert "13 is never sold" in str(form.summary.render())
        form.controls["quantity"].data = "2"
        form.controls["price"].data = "0.50"
        assert form.read() is None and form.errors == {"price": "Too cheap"}


async def test_ok_stays_while_something_is_wrong_and_the_dialog_grows():
    app = Desk()
    async with app.run_test(size=(80, 30)) as pilot:
        dialog = FormDialog("Contact", Contact)
        app.run_dialog(dialog)
        await settle(pilot)
        height = dialog.styles.height.cells
        await pilot.press("enter")  # OK
        await settle(pilot)
        assert app.results == [] and dialog.styles.height.cells == height + 2  # the summary's line and margin
        await pilot.press(*"Ada", "enter")
        await settle(pilot)
        assert app.results == [Command.OK] and dialog.value == Contact("Ada")


async def test_prompt_returns_the_instance_or_none():
    app = Desk()
    async with app.run_test(size=(80, 30)) as pilot:
        answers: list = []

        async def ask() -> None:
            answers.append(await prompt(app, Order, "Order", Order(quantity=3)))

        app.run_worker(ask())
        await wait_for(pilot, lambda: dialog_ready(app) and isinstance(app.screen.dialog, FormDialog),
                       what="the form")
        await pilot.press("up", "enter")  # the quantity goes up by one; Enter is OK
        await wait_for(pilot, lambda: answers, what="the answer")
        assert answers == [Order(4, Decimal("1.50"), "M", None)]
        app.run_worker(ask())
        await wait_for(pilot, lambda: dialog_ready(app) and isinstance(app.screen.dialog, FormDialog),
                       what="the form again")
        await pilot.press("escape")
        await wait_for(pilot, lambda: len(answers) == 2, what="Cancel")
        assert answers[1] is None


@dataclass
class Account:
    user: str = form_field("~U~ser", required=True)
    admin: bool = form_field("~A~dministrator", default=False)


@dataclass
class Rights:
    level: int = form_field("~L~evel", default=1, minimum=1, maximum=9)


class Summary(WizardStep):
    def __init__(self) -> None:
        super().__init__("Summary", text="Finish creates the account.")
        self.seen = 0

    def entered(self, wizard) -> None:
        self.seen += 1
        self.value = wizard.steps[0].value.user


class AdminOnly(FormStep):
    def active(self, wizard) -> bool:
        account = wizard.steps[0].value
        return account is not None and account.admin


def wizard_steps() -> list:
    return [FormStep("Account", Account), AdminOnly("Rights", Rights), Summary()]


async def test_a_wizard_checks_each_step_keeps_what_was_typed_and_skips_a_step():
    app = Desk()
    async with app.run_test(size=(80, 30)) as pilot:
        steps = wizard_steps()
        wizard = Wizard("New account", steps)
        app.run_dialog(wizard)
        await settle(pilot)
        assert wizard.index == 0 and "Step 1 of 2: Account" in str(wizard.heading.render())
        assert wizard.back_button.disabled and wizard.current is steps[0].form.controls["user"]
        await pilot.press("enter")  # Next with no user: stays
        await settle(pilot)
        assert wizard.index == 0 and steps[0].form.errors == {"user": "Required"}
        await pilot.press(*"ada", "enter")
        await settle(pilot)
        assert wizard.index == 2 and steps[2].value == "ada"  # Rights skipped: not an administrator
        assert "Step 2 of 2: Summary" in str(wizard.heading.render()) and wizard.next_button.text == "~F~inish"
        await pilot.press("alt+b")  # Back
        await settle(pilot)
        assert wizard.index == 0 and steps[0].form.controls["user"].data == "ada"  # kept
        steps[0].form.controls["admin"].value = 1
        await pilot.press("alt+n")
        await settle(pilot)
        assert wizard.index == 1 and "Step 2 of 3: Rights" in str(wizard.heading.render())
        assert wizard.current is steps[1].form.controls["level"]
        await pilot.press("tab")
        assert wizard.current is wizard.back_button  # Tab skips the steps not shown
        await pilot.press("shift+tab", "up", "up", "enter")
        await settle(pilot)
        assert wizard.index == 2 and steps[2].seen == 2
        await pilot.press("enter")  # Finish
        await settle(pilot)
        assert app.results == [Command.OK]
        assert wizard.values == [Account("ada", True), Rights(3), "ada"]


async def test_run_wizard_returns_the_values_or_none():
    app = Desk()
    async with app.run_test(size=(80, 30)) as pilot:
        answers: list = []

        async def run() -> None:
            answers.append(await run_wizard(app, "New account", wizard_steps()))

        app.run_worker(run())
        await wait_for(pilot, lambda: dialog_ready(app) and isinstance(app.screen.dialog, Wizard), what="the wizard")
        await pilot.press("escape")
        await wait_for(pilot, lambda: answers, what="Cancel")
        assert answers == [None]
        app.run_worker(run())
        await wait_for(pilot, lambda: dialog_ready(app) and isinstance(app.screen.dialog, Wizard), what="again")
        await pilot.press(*"bob", "enter")
        await settle(pilot)
        await pilot.press("enter")
        await wait_for(pilot, lambda: len(answers) == 2, what="Finish")
        assert answers[1] == [Account("bob", False), "bob"]


def test_a_wizard_needs_a_step():
    with pytest.raises(ValueError):
        Wizard("Empty", [])


@dataclass
class Defaults:
    tags: list = field(default_factory=list, init=False)  # not in the form: init=False
    count: int | None = form_field("~C~ount", default_factory=lambda: 7)


def test_fields_out_of_init_are_left_out_and_factories_fill_the_controls():
    form = Form(Defaults)
    assert list(form.controls) == ["count"] and form.controls["count"].data == "7"
