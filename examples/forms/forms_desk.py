# SPDX-License-Identifier: GPL-3.0-or-later
"""Typed forms, the form dialog and a wizard (#14): bookings made from a dataclass, checked field by field and as
a whole, and a wizard that registers a guest in three or four steps.

    python examples/forms/forms_desk.py     (or ... --web 127.0.0.1:9090)

What to try:

- Ins (or Booking > New): a booking in a form dialog. Each control comes from a field's type: the guest's name
  (required), the nights (Up and Down), the arrival date (Ctrl+Down opens the calendar), the arrival time, the
  room (radio buttons), breakfast (a check box) and the price per night (a decimal). OK with something wrong
  stays: the summary under the fields says what, and the first wrong control gets the focus. A suite needs two
  nights at least: a check of the whole booking.
- Enter on a booking edits it; Del deletes it.
- F7 (or Guest > Register): a wizard. The guest, then the company (only when the guest comes for a company),
  then how to reach them, then a summary. Next checks the step; Back keeps what was typed; Finish registers.
"""

from __future__ import annotations

import enum
import sys
from dataclasses import dataclass
from datetime import date, time
from decimal import Decimal
from typing import Literal

from textual import work
from textual.widgets import Log, Static
from textual_vision.constants import Command
from textual_vision.menus import Menu, Separator, SubMenu
from textual_vision.status_line import StatusDef

from turboframe import web
from turboframe.ui.app import DesktopApp
from turboframe.ui.commands import CommandDef
from turboframe.ui.dialogs import confirm
from turboframe.ui.forms import FormStep, WizardStep, form_field, prompt, run_wizard
from turboframe.ui.windows import LocationsWindow, MessageItem, TVWindow

CM_NEW, CM_EDIT, CM_DELETE, CM_REGISTER = (Command.USER + n for n in range(1, 5))
TODAY = date(2026, 12, 22)  # the examples' day: the same dates every time they run


class Room(enum.Enum):
    SINGLE = "Single"
    DOUBLE = "Double"
    SUITE = "Suite"


@dataclass
class Booking:
    guest: str = form_field("~G~uest", required=True, width=30)
    nights: int = form_field("~N~ights", default=1, minimum=1, maximum=30)
    arrival: date = form_field("~A~rrival", default=TODAY, minimum=TODAY)
    at: time = form_field("~T~ime", default=time(15, 0))
    room: Room = form_field("~R~oom", default=Room.DOUBLE, columns=3)
    breakfast: bool = form_field("~B~reakfast", default=True)
    price: Decimal = form_field("~P~rice a night", default=Decimal("80.00"), minimum=Decimal("0"),
                                step=Decimal("5"))

    def line(self) -> str:
        return (f"{self.guest}: {self.room.value}, {self.nights} night{'s' if self.nights > 1 else ''} from "
                f"{self.arrival.isoformat()} {self.at.strftime('%H:%M')}, {self.price} a night"
                f"{', breakfast' if self.breakfast else ''}")


def check_booking(booking: Booking) -> dict[str, str] | None:
    """A check of the whole booking, after each field's own."""
    if booking.room is Room.SUITE and booking.nights < 2:
        return {"nights": "A suite is booked for two nights at least"}
    return None


@dataclass
class Guest:
    name: str = form_field("~N~ame", required=True, width=30)
    comes_for: Literal["Leisure", "A company"] = form_field("~C~omes for", default="Leisure", columns=2)


@dataclass
class Company:
    company: str = form_field("~C~ompany", required=True, width=30)
    tax_number: str = form_field("~T~ax number", default="", width=16,
                                 validators=[lambda v: None if v.isdigit() else "Digits only"])


@dataclass
class Contact:
    email: str = form_field("~E~mail", default="", width=30,
                            validators=[lambda v: None if "@" in v else "Not an email"])
    phone: str = form_field("~P~hone", default="", width=20)
    call_after: time | None = form_field("C~a~ll after", default=None)

    def __post_init__(self) -> None:
        if not self.email and not self.phone:
            raise ValueError("An email or a phone, at least")


class CompanyStep(FormStep):
    """Shown only when the guest comes for a company."""

    def active(self, wizard) -> bool:
        guest = wizard.steps[0].value
        return guest is not None and guest.comes_for == "A company"


class SummaryStep(WizardStep):
    def __init__(self) -> None:
        super().__init__("Summary", text="Finish registers the guest; Back changes anything.")
        self.view = Static("", markup=False)

    def compose(self):
        yield self.view

    def entered(self, wizard) -> None:
        lines = []
        for step in wizard.steps[:-1]:
            if step.active(wizard) and step.value is not None:
                lines += [f"{name.replace('_', ' ').capitalize()}: {value if value not in ('', None) else '-'}"
                          for name, value in vars(step.value).items()]
        self.view.update("\n".join(lines))


def register_steps() -> list[WizardStep]:
    return [FormStep("Guest", Guest, text="Who is coming."), CompanyStep("Company", Company),
            FormStep("Contact", Contact, text="How to reach the guest."), SummaryStep()]


class BookingsWindow(LocationsWindow):
    def activate(self, index: int) -> None:  # Enter or a double click edits the booking
        if index < len(self.app.bookings):  # type: ignore[attr-defined]
            self.app.edit(index)  # type: ignore[attr-defined]


class LogWindow(TVWindow):
    def __init__(self) -> None:
        super().__init__("Log", number=2)
        self.log_view = Log()

    def compose_content(self):
        yield self.log_view


class FormsDesk(DesktopApp):
    TITLE = "Forms"
    COMMAND_DEFS = [
        CommandDef(CM_NEW, "booking.new", "~N~ew...", "insert", "A booking in a form dialog"),
        CommandDef(CM_EDIT, "booking.edit", "~E~dit...", "", "Edit the booking under the bar (or Enter on it)"),
        CommandDef(CM_DELETE, "booking.delete", "~D~elete", "delete", "Delete the booking under the bar"),
        CommandDef(CM_REGISTER, "guest.register", "~R~egister...", "f7", "Register a guest, step by step"),
        CommandDef(Command.QUIT, "app.quit", "E~x~it", "alt+x", "Leave"),
    ]

    def __init__(self) -> None:
        super().__init__()
        self.bookings: list[Booking] = [Booking("Ada Lovelace", 3, room=Room.SUITE)]
        self.guests: list[list] = []
        self.list_window = BookingsWindow("Bookings", number=1)
        self.log_window = LogWindow()

    def init_menu_bar(self) -> Menu:
        item = self.menu_item
        return Menu([SubMenu("~F~ile", item(Command.QUIT)),
                     SubMenu("~B~ooking", item(CM_NEW), item(CM_EDIT), Separator(), item(CM_DELETE)),
                     SubMenu("~G~uest", item(CM_REGISTER))])

    def init_status_line(self) -> list[StatusDef]:
        return [StatusDef(0, 0xFFFF, [self.status_item(c) for c in (CM_NEW, CM_DELETE, CM_REGISTER, Command.QUIT)])]

    def on_mount(self) -> None:
        self.insert_window(self.list_window)
        self.insert_window(self.log_window)
        self.call_after_refresh(self.start)

    def start(self) -> None:
        self.desktop.tile()
        self.show_bookings()
        self.say("Ins: a new booking; F7: register a guest")

    def say(self, text: str) -> None:
        self.log_window.log_view.write_line(text)
        self.hint(text)

    def show_bookings(self) -> None:
        self.list_window.show([MessageItem(b.line()) for b in self.bookings])

    def selected(self) -> int | None:
        index = self.list_window.list.current
        return index if 0 <= index < len(self.bookings) else None

    def command_available(self, command: int) -> bool:
        if command in (CM_EDIT, CM_DELETE):
            return bool(self.bookings)
        return True

    def on_command_message(self, message) -> None:
        command = message.command
        if command == CM_NEW:
            self.edit(None)
        elif command == CM_EDIT and self.selected() is not None:
            self.edit(self.selected())
        elif command == CM_DELETE and self.selected() is not None:
            self.delete(self.selected())
        elif command == CM_REGISTER:
            self.register()
        else:
            return
        message.prevent_default()

    @work(group="forms", exclusive=True)
    async def edit(self, index: int | None) -> None:
        current = self.bookings[index] if index is not None else None
        booking = await prompt(self, Booking, "New booking" if index is None else "Edit booking", current,
                               validate=check_booking)
        if booking is None:
            self.say("Cancelled")
            return
        if index is None:
            self.bookings.append(booking)
        else:
            self.bookings[index] = booking
        self.show_bookings()
        self.say(f"Booked: {booking.line()}")

    @work(group="forms", exclusive=True)
    async def delete(self, index: int) -> None:
        booking = self.bookings[index]
        if await self.run_dialog(confirm("Delete", f"Delete the booking of {booking.guest}?")) == Command.YES:
            del self.bookings[index]
            self.show_bookings()
            self.say(f"Deleted: {booking.guest}")

    @work(group="forms", exclusive=True)
    async def register(self) -> None:
        values = await run_wizard(self, "Register a guest", register_steps(), width=64, height=20)
        if values is None:
            self.say("Registration cancelled")
            return
        self.guests.append(values)
        guest = values[0]
        company = next((v for v in values if isinstance(v, Company)), None)
        self.say(f"Registered: {guest.name}" + (f" for {company.company}" if company else ""))


def main() -> None:
    if not web.launch(title="Forms"):
        FormsDesk().run()


if __name__ == "__main__":
    sys.exit(main())
