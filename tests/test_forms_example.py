# SPDX-License-Identifier: GPL-3.0-or-later
"""examples/forms: what its docstring says to try."""

from __future__ import annotations

import sys
from datetime import date
from decimal import Decimal
from pathlib import Path

from turboframe.testing import dialog_ready, wait_for
from turboframe.ui.fields import CalendarDialog
from turboframe.ui.forms import FormDialog, Wizard

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "examples" / "forms"))

import forms_desk as desk  # noqa: E402

SIZE = (100, 32)


def lines(app) -> list[str]:
    return list(app.list_window.list.all_items)


async def a_dialog(pilot, app, kind):
    await wait_for(pilot, lambda: dialog_ready(app) and isinstance(app.screen.dialog, kind), what=kind.__name__)
    return app.screen.dialog


async def test_a_booking_is_made_checked_and_edited():
    app = desk.FormsDesk()
    async with app.run_test(size=SIZE) as pilot:
        await wait_for(pilot, lambda: len(lines(app)) == 1, what="the first booking")
        await pilot.press("insert")
        dialog = await a_dialog(pilot, app, FormDialog)
        controls = dialog.form.controls
        await pilot.press("enter")  # no guest: OK stays
        await pilot.pause()
        assert app.screen.dialog is dialog and dialog.form.errors == {"guest": "Required"}
        await pilot.press(*"Grace Hopper")
        dialog.current = controls["room"]
        await pilot.press("right", "space")  # from Double to Suite, with one night
        await pilot.press("enter")
        await pilot.pause()
        assert dialog.form.errors == {"nights": "A suite is booked for two nights at least"}
        assert dialog.current is controls["nights"]
        await pilot.press("up", "tab")  # two nights; then the arrival date
        assert dialog.current is controls["arrival"]
        await pilot.press("ctrl+down")
        calendar = await a_dialog(pilot, app, CalendarDialog)
        await pilot.press("pagedown", "enter")  # a month on
        await wait_for(pilot, lambda: app.screen.dialog is dialog, what="back in the form")
        assert controls["arrival"].value == date(2027, 1, 22) and calendar.value == date(2027, 1, 22)
        await pilot.press("enter")
        await wait_for(pilot, lambda: len(lines(app)) == 2, what="the booking")
        booking = app.bookings[1]
        assert (booking.guest, booking.room, booking.nights, booking.arrival) == \
            ("Grace Hopper", desk.Room.SUITE, 2, date(2027, 1, 22))

        app.list_window.list.focus()
        app.list_window.list.focus_original(1)
        await pilot.press("enter")  # Enter edits the booking under the bar
        dialog = await a_dialog(pilot, app, FormDialog)
        assert dialog.form.controls["guest"].data == "Grace Hopper"
        dialog.form.controls["price"].data = "95.5"
        await pilot.press("enter")
        await wait_for(pilot, lambda: app.bookings[1].price == Decimal("95.50"), what="edited")
        assert "95.50 a night" in lines(app)[1]


async def test_the_wizard_registers_a_guest_for_a_company():
    app = desk.FormsDesk()
    async with app.run_test(size=SIZE) as pilot:
        await wait_for(pilot, lambda: len(lines(app)) == 1, what="started")
        await pilot.press("f7")
        wizard = await a_dialog(pilot, app, Wizard)
        await pilot.press(*"Linus")
        wizard.current = wizard.steps[0].form.controls["comes_for"]
        await pilot.press("right", "space", "enter")  # A company; Enter is Next
        await wait_for(pilot, lambda: wizard.index == 1, what="the company step")
        await pilot.press(*"Kernel Ltd", "tab", *"12a", "enter")
        await pilot.pause()
        assert wizard.index == 1 and wizard.steps[1].form.errors == {"tax_number": "Digits only"}
        await pilot.press("backspace", "enter")
        await wait_for(pilot, lambda: wizard.index == 2, what="the contact step")
        await pilot.press("enter")  # neither an email nor a phone
        await pilot.pause()
        assert wizard.steps[2].form.errors == {"": "An email or a phone, at least"}
        await pilot.press(*"linus@example.org", "enter")
        await wait_for(pilot, lambda: wizard.index == 3, what="the summary")
        assert "Company: Kernel Ltd" in str(wizard.steps[3].view.render())
        await pilot.press("enter")  # Finish
        await wait_for(pilot, lambda: app.guests, what="registered")
        assert [type(v).__name__ for v in app.guests[0]] == ["Guest", "Company", "Contact", "NoneType"]


async def test_a_guest_on_leisure_skips_the_company_and_escape_cancels():
    app = desk.FormsDesk()
    async with app.run_test(size=SIZE) as pilot:
        await wait_for(pilot, lambda: len(lines(app)) == 1, what="started")
        await pilot.press("f7")
        wizard = await a_dialog(pilot, app, Wizard)
        await pilot.press(*"Ada", "enter")
        await wait_for(pilot, lambda: wizard.index == 2, what="the contact step, the company skipped")
        await pilot.press("escape")
        await wait_for(pilot, lambda: not dialog_ready(app), what="cancelled")
        assert app.guests == []
