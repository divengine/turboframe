# SPDX-License-Identifier: GPL-3.0-or-later
"""Typed input lines and a calendar, with the Turbo Vision look (#14).

Each field is a textual-vision ``InputLine`` that knows its type: it accepts only the characters its type can
hold, ``value`` reads the text as that type (``None`` when the line is empty or wrong), ``error`` says what is
wrong with it, and Up and Down change it by a step (Page Up and Page Down by a bigger one), as a spin box does.

- ``NumberField``: a whole number (``int``), or a ``Decimal`` with ``decimals`` places; ``minimum``,
  ``maximum`` and ``step``. The mouse wheel turns it too.
- ``DateField``: a ``datetime.date`` written as ISO 8601 (2026-12-22), whatever the language, so that what
  is typed means one date only; Up and Down change the day, Page Up and Page Down the month; Ctrl+Down or
  Alt+Down open the calendar.
- ``TimeField``: a ``datetime.time`` (14:30, or 14:30:15 with ``seconds``); Up and Down change the minute,
  Page Up and Page Down the hour, round the clock.
- ``Calendar``: a month to choose a day from; ``CalendarDialog`` puts it in a dialog and ``pick_date()``
  runs that dialog.

Textual has ``MaskedInput`` and ``Input(type="integer")``; these are TurboFrame's because a Turbo Vision
dialog is made of ``InputLine``s, and because a form (``turboframe.ui.forms``) needs a typed value and its
error from each control.
"""

from __future__ import annotations

import calendar
from datetime import date, datetime, time, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any, Generic, TypeVar

from rich.text import Text
from textual import events
from textual.app import ComposeResult
from textual.containers import Horizontal
from textual.message import Message
from textual.strip import Strip
from textual.widget import Widget
from textual_vision.button import Button
from textual_vision.constants import Command, OptionFlag, StateFlag
from textual_vision.group import TVViewMixin
from textual_vision.input_line import InputLine

from turboframe.i18n import _
from turboframe.ui.dialogs import DialogScreen, TVDialog

__all__ = ["Calendar", "CalendarDialog", "DateField", "NumberField", "TimeField", "TypedField", "pick_date"]

T = TypeVar("T")


class TypedField(InputLine, Generic[T]):
    """An input line that holds one value of a type. Subclasses define ``parse``, ``format`` and ``spin``."""

    allowed: str | None = None  # the characters the line accepts; None: any
    SPIN_KEYS = {"up": 1, "down": -1, "pageup": 10, "pagedown": -10}

    def __init__(self, value: T | None = None, *, max_len: int = 40, **kwargs: Any) -> None:
        super().__init__(max_len=max_len, **kwargs)
        if value is not None:
            self.data = self.format(value)
            self._cursor_pos = len(self.data)

    # --------------------------------------------------------------- type
    def parse(self, text: str) -> T:
        """The value ``text`` stands for; ValueError, with the message to show, when it stands for none."""
        raise NotImplementedError

    def format(self, value: T) -> str:
        return str(value)

    def spin(self, steps: int) -> None:
        """Change the value by ``steps`` (negative: down)."""

    # -------------------------------------------------------------- value
    @property
    def value(self) -> T | None:
        """The value the line holds; None when it is empty or does not hold one (``error`` says why)."""
        text = self.data.strip()
        if not text:
            return None
        try:
            return self.parse(text)
        except ValueError:
            return None

    @value.setter
    def value(self, value: T | None) -> None:
        self.data = "" if value is None else self.format(value)
        self._cursor_pos = len(self.data)
        self._sel_start = self._sel_end = -1
        self._first_pos = 0
        self.refresh()
        self.post_message(InputLine.Changed(self.data))

    @property
    def error(self) -> str | None:
        """What is wrong with the text; None when it is empty or right."""
        text = self.data.strip()
        if not text:
            return None
        try:
            self.parse(text)
        except ValueError as exc:
            return str(exc)
        return None

    # --------------------------------------------------------------- keys
    def _insert_char(self, ch: str) -> None:
        if self.allowed is not None and ch not in self.allowed:
            self.app.bell()
            return
        super()._insert_char(ch)

    def tv_handle_key(self, event: events.Key) -> bool:
        steps = self.SPIN_KEYS.get(event.key)
        if steps is not None:
            if not self.read_only:
                self.spin(steps)
            return True
        return super().tv_handle_key(event)


def _number_text(value: Decimal | int) -> str:
    return format(value, "f") if isinstance(value, Decimal) else str(value)


class NumberField(TypedField[int | Decimal]):
    """A number: ``int`` when ``decimals`` is 0, otherwise a ``Decimal`` with that many places."""

    DEFAULT_CSS = "NumberField { width: 12; }"

    def __init__(self, value: int | Decimal | None = None, *, minimum: int | Decimal | None = None,
                 maximum: int | Decimal | None = None, step: int | Decimal = 1, decimals: int = 0,
                 **kwargs: Any) -> None:
        self.minimum = minimum
        self.maximum = maximum
        self.step = step
        self.decimals = decimals
        self.allowed = "0123456789-+" + ("." if decimals else "")
        super().__init__(value, **kwargs)

    def parse(self, text: str) -> int | Decimal:
        try:
            number = Decimal(text)
        except InvalidOperation:
            raise ValueError(_('Not a number')) from None
        if not number.is_finite():
            raise ValueError(_('Not a number'))
        if self.decimals == 0:
            if number != number.to_integral_value():
                raise ValueError(_('Not a whole number'))
            value: int | Decimal = int(number)
        else:
            if -number.as_tuple().exponent > self.decimals:  # type: ignore[operator]
                raise ValueError(_('At most {decimals} decimals').format(decimals=self.decimals))
            value = number.quantize(Decimal(1).scaleb(-self.decimals))
        if self.minimum is not None and value < self.minimum:
            raise ValueError(_('At least {minimum}').format(minimum=_number_text(self.minimum)))
        if self.maximum is not None and value > self.maximum:
            raise ValueError(_('At most {maximum}').format(maximum=_number_text(self.maximum)))
        return value

    def format(self, value: int | Decimal) -> str:
        if self.decimals == 0:
            return str(int(value))
        return format(Decimal(value).quantize(Decimal(1).scaleb(-self.decimals)), "f")

    def clamp(self, value: int | Decimal) -> int | Decimal:
        if self.minimum is not None and value < self.minimum:
            return self.minimum
        if self.maximum is not None and value > self.maximum:
            return self.maximum
        return value

    def spin(self, steps: int) -> None:
        current = self.value
        if current is None:
            current = self.clamp(0)
        else:
            current = self.clamp(current + self.step * steps)
        self.value = current

    def on_mouse_scroll_up(self, event: events.MouseScrollUp) -> None:
        event.stop()
        if not self.read_only:
            self.spin(1)

    def on_mouse_scroll_down(self, event: events.MouseScrollDown) -> None:
        event.stop()
        if not self.read_only:
            self.spin(-1)


def _add_months(day: date, months: int) -> date:
    month = day.month - 1 + months
    year = day.year + month // 12
    month = month % 12 + 1
    if not date.min.year <= year <= date.max.year:
        return day
    return day.replace(year=year, month=month, day=min(day.day, calendar.monthrange(year, month)[1]))


class DateField(TypedField[date]):
    """A date, written ISO 8601 (YYYY-MM-DD); Ctrl+Down or Alt+Down open the calendar."""

    DEFAULT_CSS = "DateField { width: 12; }"
    allowed = "0123456789-"
    PICK_KEYS = ("ctrl+down", "alt+down")

    def __init__(self, value: date | None = None, *, minimum: date | None = None, maximum: date | None = None,
                 **kwargs: Any) -> None:
        self.minimum = minimum
        self.maximum = maximum
        super().__init__(value, max_len=10, **kwargs)

    def parse(self, text: str) -> date:
        try:
            day = datetime.strptime(text, "%Y-%m-%d").date()
        except ValueError:
            raise ValueError(_('Not a date (YYYY-MM-DD)')) from None
        if self.minimum is not None and day < self.minimum:
            raise ValueError(_('Not before {date}').format(date=self.minimum.isoformat()))
        if self.maximum is not None and day > self.maximum:
            raise ValueError(_('Not after {date}').format(date=self.maximum.isoformat()))
        return day

    def format(self, value: date) -> str:
        return value.isoformat()

    def clamp(self, day: date) -> date:
        if self.minimum is not None and day < self.minimum:
            return self.minimum
        if self.maximum is not None and day > self.maximum:
            return self.maximum
        return day

    def spin(self, steps: int) -> None:
        current = self.value
        if current is None:
            self.value = self.clamp(date.today())
            return
        try:
            moved = _add_months(current, steps // 10) if abs(steps) >= 10 else current + timedelta(days=steps)
        except OverflowError:
            return
        self.value = self.clamp(moved)

    def tv_handle_key(self, event: events.Key) -> bool:
        if event.key in self.PICK_KEYS:
            if not self.read_only:
                self.run_worker(self.pick(), exclusive=True, group="pick-date")
            return True
        return super().tv_handle_key(event)

    async def pick(self) -> bool:
        """Choose the date in the calendar; True if one was chosen."""
        chosen = await pick_date(self.app, self.value or self.clamp(date.today()),
                                 minimum=self.minimum, maximum=self.maximum)
        if chosen is None:
            return False
        self.value = chosen
        return True


class TimeField(TypedField[time]):
    """A time of day: HH:MM, or HH:MM:SS with ``seconds``."""

    DEFAULT_CSS = "TimeField { width: 10; }"
    allowed = "0123456789:"

    def __init__(self, value: time | None = None, *, seconds: bool = False, **kwargs: Any) -> None:
        self.seconds = seconds
        super().__init__(value, max_len=8 if seconds else 5, **kwargs)

    def parse(self, text: str) -> time:
        try:
            return datetime.strptime(text, "%H:%M:%S" if self.seconds else "%H:%M").time()
        except ValueError:
            raise ValueError(_('Not a time (HH:MM:SS)') if self.seconds else _('Not a time (HH:MM)')) from None

    def format(self, value: time) -> str:
        return value.strftime("%H:%M:%S" if self.seconds else "%H:%M")

    def spin(self, steps: int) -> None:
        current = self.value
        if current is None:
            current = time(0, 0)
            steps = 0
        minutes = steps // 10 * 60 if abs(steps) >= 10 else steps
        moved = datetime.combine(date(2000, 1, 1), current) + timedelta(minutes=minutes)
        self.value = moved.time()


class Calendar(Widget, TVViewMixin):
    """One month, to choose a day from. Arrows move the day, Page Up and Page Down the month, Ctrl+Page Up and
    Ctrl+Page Down the year, Home and End go to the month's first and last day; Enter, or a click on the
    chosen day, posts ``Calendar.Chosen``. Weeks start on Monday (``first_weekday`` changes it)."""

    COMPONENT_CLASSES = {"calendar--day", "calendar--chosen", "calendar--today", "calendar--header",
                         "calendar--outside"}
    DEFAULT_CSS = """
    Calendar { width: 22; height: 8; background: $cluster-bg; }
    Calendar .calendar--day { color: $cluster-fg; background: $cluster-bg; }
    Calendar .calendar--chosen { color: $cluster-focused-fg; background: $cluster-focused-bg; }
    Calendar .calendar--today { color: $cluster-hotkey; background: $cluster-bg; text-style: bold; }
    Calendar .calendar--header { color: $cluster-hotkey; background: $cluster-bg; }
    Calendar .calendar--outside { color: $text-muted; background: $cluster-bg; }
    """

    class Chosen(Message):
        def __init__(self, calendar: "Calendar", day: date) -> None:
            super().__init__()
            self.calendar = calendar
            self.day = day

    def __init__(self, day: date | None = None, *, minimum: date | None = None, maximum: date | None = None,
                 first_weekday: int = calendar.MONDAY, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.minimum = minimum
        self.maximum = maximum
        self.first_weekday = first_weekday
        self.day = self._clamp(day or date.today())
        self.tv_options = OptionFlag.SELECTABLE
        self.can_focus = True

    def _clamp(self, day: date) -> date:
        if self.minimum is not None and day < self.minimum:
            return self.minimum
        if self.maximum is not None and day > self.maximum:
            return self.maximum
        return day

    def _weeks(self) -> list[list[date]]:
        return calendar.Calendar(self.first_weekday).monthdatescalendar(self.day.year, self.day.month)

    def allowed(self, day: date) -> bool:
        return (self.minimum is None or day >= self.minimum) and (self.maximum is None or day <= self.maximum)

    def go_to(self, day: date) -> None:
        self.day = self._clamp(day)
        self.refresh()

    def choose(self) -> None:
        self.post_message(Calendar.Chosen(self, self.day))

    def render_line(self, y: int) -> Strip:
        width = self.size.width
        day_style = self.get_component_rich_style("calendar--day")
        header = self.get_component_rich_style("calendar--header")
        line = Text(style=day_style)
        if y == 0:
            title = f"{calendar.month_name[self.day.month]} {self.day.year}"
            line.append(title.center(width), style=header)
        elif y == 1:
            names = [calendar.day_abbr[(self.first_weekday + n) % 7][:2] for n in range(7)]
            line.append(" " + " ".join(f"{name:>2}" for name in names), style=header)
        else:
            weeks = self._weeks()
            if y - 2 < len(weeks):
                focused = bool(self.tv_state & StateFlag.FOCUSED)
                chosen = self.get_component_rich_style("calendar--chosen")
                today = self.get_component_rich_style("calendar--today")
                outside = self.get_component_rich_style("calendar--outside")
                line.append(" ")
                for n, day in enumerate(weeks[y - 2]):
                    if n:
                        line.append(" ")
                    if day == self.day:
                        style = chosen if focused else today + chosen
                    elif day.month != self.day.month or not self.allowed(day):
                        style = outside
                    elif day == date.today():
                        style = today
                    else:
                        style = day_style
                    line.append(f"{day.day:>2}", style=style)
        if line.cell_len < width:
            line.append(" " * (width - line.cell_len), style=day_style)
        line.truncate(width)
        return Strip(line.render(self.app.console))

    def tv_handle_key(self, event: events.Key) -> bool:
        moves = {"left": timedelta(days=-1), "right": timedelta(days=1), "up": timedelta(days=-7),
                 "down": timedelta(days=7)}
        months = {"pageup": -1, "pagedown": 1, "ctrl+pageup": -12, "ctrl+pagedown": 12}
        key = event.key
        try:
            if key in moves:
                self.go_to(self.day + moves[key])
            elif key in months:
                self.go_to(_add_months(self.day, months[key]))
            elif key == "home":
                self.go_to(self.day.replace(day=1))
            elif key == "end":
                self.go_to(self.day.replace(day=calendar.monthrange(self.day.year, self.day.month)[1]))
            elif key == "enter":
                self.choose()
            else:
                return False
        except OverflowError:
            pass
        return True

    def day_at(self, x: int, y: int) -> date | None:
        weeks = self._weeks()
        column, rest = divmod(x - 1, 3)
        if y < 2 or y - 2 >= len(weeks) or not 0 <= column < 7 or rest == 2:
            return None
        return weeks[y - 2][column]

    def on_mouse_down(self, event: events.MouseDown) -> None:
        if event.button != 1:
            return
        event.stop()
        self.tv_select_self()
        day = self.day_at(event.x, event.y)
        if day is None or not self.allowed(day):
            return
        if day == self.day:
            self.choose()
        else:
            self.go_to(day)

    def on_mouse_scroll_up(self, event: events.MouseScrollUp) -> None:
        event.stop()
        self.go_to(_add_months(self.day, -1))

    def on_mouse_scroll_down(self, event: events.MouseScrollDown) -> None:
        event.stop()
        self.go_to(_add_months(self.day, 1))


class CalendarDialog(TVDialog):
    """A calendar with OK and Cancel; ``value`` holds the day after OK. Enter on the calendar is OK."""

    DEFAULT_CSS = """
    CalendarDialog { width: 30; height: 15; }
    CalendarDialog Calendar { margin-left: 1; }
    """

    def __init__(self, day: date | None = None, *, title: str = "", minimum: date | None = None,
                 maximum: date | None = None) -> None:
        super().__init__(title=title or _('Choose a date'))
        self.calendar = Calendar(day, minimum=minimum, maximum=maximum)
        self.value: date | None = None

    def compose_content(self) -> ComposeResult:
        yield self.calendar
        with Horizontal(classes="dlg-buttons"):
            yield Button(_('O~K~'), Command.OK, is_default=True, id="ok")
            yield Button(_('Cancel'), Command.CANCEL, id="cancel")

    def on_calendar_chosen(self, message: Calendar.Chosen) -> None:
        message.stop()
        self.end_modal(Command.OK)

    def valid(self, command: Command) -> bool:
        if command == Command.OK:
            self.value = self.calendar.day
        return True


async def pick_date(app, day: date | None = None, *, title: str = "", minimum: date | None = None,
                    maximum: date | None = None) -> date | None:
    """Run ``CalendarDialog`` and return the chosen day, or None. Call from a worker."""
    dialog = CalendarDialog(day, title=title, minimum=minimum, maximum=maximum)
    if await app.push_screen_wait(DialogScreen(dialog)) != Command.OK:
        return None
    return dialog.value
