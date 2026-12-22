# SPDX-License-Identifier: GPL-3.0-or-later
"""Typed fields and the calendar (#14): what each line accepts, reads and says is wrong; spinning; the calendar
with the keys and the mouse; a date chosen in the calendar from its field."""

from __future__ import annotations

from datetime import date, time
from decimal import Decimal

from textual.app import ComposeResult
from textual.containers import Horizontal
from textual_vision.app import Application
from textual_vision.button import Button
from textual_vision.constants import Command

from turboframe.ui import themes
from turboframe.ui.dialogs import DialogScreen, TVDialog
from turboframe.ui.fields import Calendar, CalendarDialog, DateField, NumberField, TimeField


class Desk(Application):
    def __init__(self) -> None:
        super().__init__()
        for palette in themes.THEMES.values():
            self.register_theme(palette.textual_theme())
        self.theme = themes.DEFAULT
        self.results: list = []

    def run_dialog(self, dialog: TVDialog) -> None:
        self.push_screen(DialogScreen(dialog), callback=self.results.append)


class FieldsDialog(TVDialog):
    DEFAULT_CSS = "FieldsDialog { width: 40; height: 12; }"

    def __init__(self) -> None:
        super().__init__(title="Fields")
        self.number = NumberField(5, minimum=0, maximum=7)
        self.day = DateField(date(2026, 12, 22), maximum=date(2026, 12, 31))
        self.time = TimeField(time(23, 59))

    def compose_content(self) -> ComposeResult:
        yield self.number
        yield self.day
        yield self.time
        with Horizontal(classes="dlg-buttons"):
            yield Button("O~K~", Command.OK, is_default=True, id="ok")
            yield Button("Cancel", Command.CANCEL, id="cancel")


async def settle(pilot, times: int = 6) -> None:
    for _ in range(times):
        await pilot.pause()


def test_a_number_reads_its_type_and_says_what_is_wrong():
    field = NumberField(minimum=-5, maximum=10)
    assert field.value is None and field.error is None  # empty: no value and nothing wrong
    field.data = "7"
    assert field.value == 7 and type(field.value) is int and field.error is None
    for text, error in [("x", "Not a number"), ("1.5", "Not a whole number"), ("11", "At most 10"),
                        ("-6", "At least -5"), ("NaN", "Not a number")]:
        field.data = text
        assert field.value is None and field.error == error, text
    money = NumberField(Decimal("2.5"), decimals=2, maximum=Decimal("99.99"))
    assert money.data == "2.50" and money.value == Decimal("2.50")
    money.data = "1.234"
    assert money.error == "At most 2 decimals"
    money.data = "100"
    assert money.error == "At most 99.99"


def test_a_number_spins_inside_its_range():
    field = NumberField(minimum=0, maximum=3)
    field.spin(1)
    assert field.value == 0  # an empty line starts at 0, or at the nearest end of the range
    field.spin(1)
    field.spin(10)
    assert field.value == 3
    field.data = "oops"
    field.spin(-1)
    assert field.value == 0
    above = NumberField(minimum=5)
    above.spin(1)
    assert above.value == 5
    price = NumberField(Decimal("1.00"), decimals=2, step=Decimal("0.25"))
    price.spin(-1)
    assert price.data == "0.75"


def test_a_date_reads_iso_and_spins_by_day_and_month():
    field = DateField(minimum=date(2026, 1, 1), maximum=date(2026, 12, 31))
    field.data = "2026-02-30"
    assert field.value is None and field.error == "Not a date (YYYY-MM-DD)"
    field.data = "2025-12-31"
    assert field.error == "Not before 2026-01-01"
    field.data = "2026-01-31"
    field.spin(10)
    assert field.value == date(2026, 2, 28)  # a month on, on the month's last day
    field.spin(1)
    assert field.value == date(2026, 3, 1)
    field.value = date(2026, 12, 31)
    field.spin(1)
    assert field.value == date(2026, 12, 31)  # never past the maximum
    empty = DateField()
    empty.spin(1)
    assert empty.value == date.today()


def test_a_time_reads_and_turns_round_the_clock():
    field = TimeField(time(23, 59))
    assert field.data == "23:59"
    field.spin(1)
    assert field.value == time(0, 0)
    field.spin(-10)
    assert field.value == time(23, 0)
    field.data = "24:00"
    assert field.error == "Not a time (HH:MM)"
    precise = TimeField(time(8, 0, 5), seconds=True)
    assert precise.data == "08:00:05" and precise.value == time(8, 0, 5)


def test_the_calendar_weeks_and_the_day_under_the_mouse():
    cal = Calendar(date(2026, 12, 22))
    weeks = cal._weeks()
    assert weeks[0][0] == date(2026, 11, 30)  # weeks start on Monday
    assert cal.day_at(1, 2) == date(2026, 11, 30)
    assert cal.day_at(4, 2) == date(2026, 12, 1)
    assert cal.day_at(3, 2) is None  # the space between two days
    assert cal.day_at(1, 1) is None  # the names of the days
    sunday_first = Calendar(date(2026, 12, 22), first_weekday=6)
    assert sunday_first._weeks()[0][0] == date(2026, 11, 29)


async def test_fields_in_a_dialog_take_keys_and_the_calendar():
    app = Desk()
    async with app.run_test(size=(80, 25)) as pilot:
        dialog = FieldsDialog()
        app.run_dialog(dialog)
        await settle(pilot)
        dialog.current = dialog.number
        await pilot.press("up", "up", "up")
        assert dialog.number.value == 7  # stops at the maximum
        await pilot.press("end", "a", "1")  # a letter is refused
        assert dialog.number.data == "71" and dialog.number.error == "At most 7"
        await pilot.press("tab")
        assert dialog.current is dialog.day
        await pilot.press("pagedown")  # Up and Page Up add, Down and Page Down take away
        assert dialog.day.value == date(2026, 11, 22)
        await pilot.press("ctrl+down")
        await settle(pilot)
        calendar_dialog = app.screen.dialog
        assert isinstance(calendar_dialog, CalendarDialog)
        assert calendar_dialog.calendar.day == date(2026, 11, 22)
        await pilot.press("down", "right", "pagedown", "pagedown")  # 30 Nov, then two months: past the maximum
        assert calendar_dialog.calendar.day == date(2026, 12, 31)
        await pilot.press("home", "enter")
        await settle(pilot)
        assert app.screen.dialog is dialog and dialog.day.value == date(2026, 12, 1)
        await pilot.press("tab", "pagedown")
        assert dialog.time.value == time(22, 59)


async def test_the_calendar_dialog_with_the_mouse_and_escape():
    app = Desk()
    async with app.run_test(size=(80, 25)) as pilot:
        dialog = CalendarDialog(date(2026, 12, 22), maximum=date(2026, 12, 24))
        app.run_dialog(dialog)
        await settle(pilot)
        cal = dialog.calendar
        await pilot.click(cal, offset=(1 + 3 * 2, 2 + 3))  # Wednesday of the fourth week: 23 December
        assert cal.day == date(2026, 12, 23) and app.results == []
        await pilot.click(cal, offset=(1 + 3 * 4, 2 + 3))  # 25 December: after the maximum, refused
        assert cal.day == date(2026, 12, 23)
        await pilot.click(cal, offset=(1 + 3 * 2, 2 + 3))  # the chosen day again: chosen
        await settle(pilot)
        assert app.results == [Command.OK] and dialog.value == date(2026, 12, 23)
        again = CalendarDialog(date(2026, 12, 22))
        app.run_dialog(again)
        await settle(pilot)
        await pilot.press("escape")
        await settle(pilot)
        assert app.results[-1] == Command.CANCEL and again.value is None
