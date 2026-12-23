# SPDX-License-Identifier: GPL-3.0-or-later
"""Choosing a colour, or a colour with a background and attributes, as Turbo Vision's colour dialog did (#19).

Neither Textual nor textual-vision has a colour picker; this is TurboFrame's own:

- ``ColorGrid``: the 16 colours of the theme in force, four by four, in their BIOS order (black, blue, green,
  cyan, red, magenta, brown, light gray, then their bright ones). The arrows move, and the colour under the
  marker is the grid's ``value`` (a slot name). It draws each colour as the theme shows it, so on a terminal of
  16 colours it is the terminal's own; the name of the colour under the marker is written below, which keeps
  the choice readable on a monochrome terminal too.
- ``Attribute``: a foreground, a background (each a slot name, a ``#RRGGBB`` or ``"default"``) and bold,
  italic, underline and reverse. ``style()`` is the Rich style, through the theme in force; ``str()`` a Rich
  style string (``"bold #FFFF55 on #0000AA"``); ``Attribute.parse`` reads one back.
- ``ColorDialog``: a grid for the text, one for the background, a line for each where a slot name or a
  ``#RRGGBB`` can be typed (any colour, not only the 16), the attributes, and a sample that shows the result
  as it changes.

From a worker::

    colour = await pick_colour(app, "yellow")                       # "lightcyan", "#336699" or None
    attribute = await pick_attribute(app, Attribute("yellow", "blue"))   # an Attribute or None
"""

from __future__ import annotations

from dataclasses import dataclass, replace

from rich.segment import Segment
from rich.style import Style
from rich.text import Text
from textual import events
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.message import Message
from textual.reactive import reactive
from textual.strip import Strip
from textual.widget import Widget
from textual.widgets import Static
from textual_vision.button import Button
from textual_vision.cluster import CheckBoxes, Cluster
from textual_vision.constants import Command
from textual_vision.input_line import InputLine
from textual_vision.label import Label

from turboframe.i18n import N_, _
from turboframe.ui import themes
from turboframe.ui.dialogs import TVDialog

__all__ = ["DEFAULT", "Attribute", "ColorDialog", "ColorGrid", "pick_attribute", "pick_colour", "slot_label"]

DEFAULT = "default"  # the terminal's own colour

LABELS = dict(zip(themes.SLOTS, (
    N_("black"), N_("blue"), N_("green"), N_("cyan"), N_("red"), N_("magenta"), N_("brown"), N_("light gray"),
    N_("dark gray"), N_("light blue"), N_("light green"), N_("light cyan"), N_("light red"), N_("light magenta"),
    N_("yellow"), N_("white"))))


def slot_label(colour: str) -> str:
    """A colour as a person reads it: the slot's name translated, else the value as it is."""
    return _(LABELS[colour]) if colour in LABELS else (_("default") if colour == DEFAULT else colour)


def _colour_ok(value: str) -> bool:
    return value == DEFAULT or themes.is_colour(value)


def _normal(value: str) -> str:
    value = value.strip()
    return value.upper() if value.startswith("#") else value.lower()


@dataclass(frozen=True)
class Attribute:
    """A foreground and a background (slot names, ``#RRGGBB`` or ``"default"``) and attributes."""

    fg: str = DEFAULT
    bg: str = DEFAULT
    bold: bool = False
    italic: bool = False
    underline: bool = False
    reverse: bool = False

    def __post_init__(self) -> None:
        for value in (self.fg, self.bg):
            if not _colour_ok(value):
                raise ValueError(f"not a colour: {value!r}")

    def _hex(self, colour: str, palette: themes.Palette | None) -> str | None:
        if colour == DEFAULT:
            return None
        return (palette or themes.current()).hex(colour)

    def style(self, palette: themes.Palette | None = None) -> Style:
        """The Rich style, the slot names read in ``palette`` (the theme in force by default)."""
        return Style(color=self._hex(self.fg, palette), bgcolor=self._hex(self.bg, palette), bold=self.bold,
                     italic=self.italic, underline=self.underline, reverse=self.reverse)

    def __str__(self) -> str:
        words = [name for name in ("bold", "italic", "underline", "reverse") if getattr(self, name)]
        fg, bg = self._hex(self.fg, None), self._hex(self.bg, None)
        if fg:
            words.append(fg)
        if bg:
            words += ["on", bg]
        return " ".join(words) or "none"

    @classmethod
    def parse(cls, text: str) -> Attribute:
        """An attribute from words: ``bold``, ``italic``, ``underline``, ``reverse``, a colour, ``on`` and a
        background colour (``"bold yellow on blue"``, ``"#336699"``). ValueError for anything else."""
        words = text.split()
        values: dict = {}
        background = False
        for word in words:
            low = word.lower()
            if low in ("bold", "italic", "underline", "reverse"):
                values[low] = True
            elif low == "on":
                background = True
            elif low == "none":
                continue
            else:
                colour = _normal(word)
                if not _colour_ok(colour):
                    raise ValueError(f"not a colour: {word!r}")
                values["bg" if background else "fg"] = colour
        return cls(**values)


class ColorGrid(Widget, can_focus=True):
    """The theme's 16 colours, four by four; ``value`` is the slot under the marker (None: a colour that is
    not one of them, typed in its line)."""

    DEFAULT_CSS = """
    ColorGrid { width: 16; height: 5; }
    ColorGrid:focus { text-style: none; }
    """

    BINDINGS = [Binding("up", "move(-4)", show=False), Binding("down", "move(4)", show=False),
                Binding("left", "move(-1)", show=False), Binding("right", "move(1)", show=False)]

    value: reactive[str | None] = reactive("black")

    class Changed(Message):
        def __init__(self, grid: ColorGrid, value: str) -> None:
            super().__init__()
            self.grid = grid
            self.value = value

        @property
        def control(self) -> ColorGrid:
            return self.grid

    def __init__(self, value: str | None = None, *, id: str | None = None) -> None:
        super().__init__(id=id)
        self.set_reactive(ColorGrid.value, value if value in themes.SLOTS else None)

    def render_line(self, y: int) -> Strip:
        base = self.rich_style
        width = self.size.width
        palette = themes.current()
        if y == 4:
            label = slot_label(self.value) if self.value else ""
            return Strip([Segment(label[:width].ljust(width), base)], width)
        segments = []
        for column in range(4):
            slot = themes.SLOTS[y * 4 + column]
            colour = palette.hex(slot)
            chosen = slot == self.value
            mark = ("[", "]") if chosen else (" ", " ")
            mark_style = base + Style(reverse=self.has_focus) if chosen else base
            segments += [Segment(mark[0], mark_style), Segment("  ", Style(bgcolor=colour)),
                         Segment(mark[1], mark_style)]
        return Strip(segments, 16).crop_extend(0, width, base)

    def _set(self, value: str) -> None:
        self.value = value
        self.refresh()
        self.post_message(self.Changed(self, value))

    def action_move(self, step: int) -> None:
        index = themes.SLOTS.index(self.value) if self.value in themes.SLOTS else 0
        self._set(themes.SLOTS[(index + step) % 16])

    def on_click(self, event: events.Click) -> None:
        if 0 <= event.y < 4 and 0 <= event.x < 16:
            self._set(themes.SLOTS[event.y * 4 + event.x // 4])

    def on_focus(self) -> None:
        self.refresh()

    def on_blur(self) -> None:
        self.refresh()


class ColorDialog(TVDialog):
    """A colour for the text and, unless ``background`` is False, one for the background, with the attributes
    unless ``attributes`` is False. ``attribute`` is the result (the one given until OK)."""

    DEFAULT_CSS = """
    ColorDialog { width: 58; height: 21; }
    ColorDialog .colour-columns { height: 9; }
    ColorDialog .colour-column { width: 1fr; height: 9; padding: 0 1; }
    ColorDialog .colour-column InputLine { width: 22; }
    ColorDialog CheckBoxes { height: 4; width: 20; margin: 0 1; }
    ColorDialog .colour-sample { height: 1; margin: 1 1 0 1; width: auto; min-width: 20; }
    """

    ATTRIBUTES = ("bold", "italic", "underline", "reverse")

    def __init__(self, attribute: Attribute = Attribute(), *, title: str = "", background: bool = True,
                 attributes: bool = True) -> None:
        super().__init__(title=title or _("Colours"))
        self.attribute = attribute
        self.shown = attribute
        self.background = background
        self.with_attributes = attributes
        self.fg_grid = ColorGrid(attribute.fg if attribute.fg in themes.SLOTS else None, id="fg")
        self.fg_line = InputLine(max_len=12)
        self.fg_line.data = attribute.fg
        self.bg_grid = ColorGrid(attribute.bg if attribute.bg in themes.SLOTS else None, id="bg")
        self.bg_line = InputLine(max_len=12)
        self.bg_line.data = attribute.bg
        self.flags = CheckBoxes([_("~B~old"), _("~I~talic"), _("~U~nderline"), _("~R~everse")])
        self.flags.value = sum(1 << i for i, name in enumerate(self.ATTRIBUTES) if getattr(attribute, name))
        self.sample = Static(classes="colour-sample")

    def compose_content(self) -> ComposeResult:
        with Horizontal(classes="colour-columns"):
            with Vertical(classes="colour-column"):
                yield Label(_("~T~ext"), link=self.fg_grid)
                yield self.fg_grid
                yield self.fg_line
            if self.background:
                with Vertical(classes="colour-column"):
                    yield Label(_("Bac~k~ground"), link=self.bg_grid)
                    yield self.bg_grid
                    yield self.bg_line
        if self.with_attributes:
            yield self.flags
        yield self.sample
        with Horizontal(classes="dlg-buttons"):
            yield Button(_("O~K~"), Command.OK, is_default=True, id="ok")
            yield Button(_("Cancel"), Command.CANCEL, id="cancel")

    def on_mount(self) -> None:
        self._show()
        self.call_after_refresh(self._focus_grid)

    def _focus_grid(self) -> None:
        self.current = self.fg_grid
        self.fg_grid.focus()

    # ---------------------------------------------------------------- what is shown
    def read(self) -> Attribute | None:
        """What the controls say now, or None while a line holds something that is not a colour."""
        fg = _normal(self.fg_line.data) or DEFAULT
        bg = (_normal(self.bg_line.data) or DEFAULT) if self.background else self.attribute.bg
        if not (_colour_ok(fg) and _colour_ok(bg)):
            return None
        flags = self.flags.value if self.with_attributes else 0
        return replace(self.attribute, fg=fg, bg=bg, **{name: bool(flags & (1 << i))
                                                         for i, name in enumerate(self.ATTRIBUTES)})

    def _show(self) -> None:
        attribute = self.read()
        if attribute is not None:
            self.shown = attribute
        self.sample.update(Text(_(" Sample text "), style=self.shown.style()))

    def on_color_grid_changed(self, message: ColorGrid.Changed) -> None:
        line = self.fg_line if message.grid is self.fg_grid else self.bg_line
        line.data = message.value
        line.refresh()
        self._show()

    def on_cluster_changed(self, message: Cluster.Changed) -> None:
        self._show()

    def on_key(self, event: events.Key) -> None:
        # Enter on a grid presses OK, as in a line or a cluster (TVDialog.on_key)
        if event.key == "enter" and isinstance(self.screen.focused, ColorGrid):
            default = next((b for b in self.query(Button) if b.is_default), None)
            if default is not None:
                event.stop()
                event.prevent_default()
                default.press()
                return
        super().on_key(event)
        self.call_after_refresh(self._typed)

    def _typed(self) -> None:
        for line, grid in ((self.fg_line, self.fg_grid), (self.bg_line, self.bg_grid)):
            value = _normal(line.data)
            if value in themes.SLOTS and grid.value != value:
                grid.value = value
                grid.refresh()
            elif themes.is_colour(value) and value.startswith("#") and grid.value is not None:
                grid.value = None
                grid.refresh()
        self._show()

    def valid(self, command: Command) -> bool:
        if command != Command.OK:
            return True
        attribute = self.read()
        if attribute is None:
            self.app.notify(_("A colour is a name of the 16 or #RRGGBB"), severity="error")
            return False
        self.attribute = attribute
        return True


async def pick_attribute(app, attribute: Attribute = Attribute(), *, title: str = "") -> Attribute | None:
    """A colour, a background and attributes, or None when cancelled. Call from a worker."""
    dialog = ColorDialog(attribute, title=title)
    if await app.run_dialog(dialog) != Command.OK:
        return None
    return dialog.attribute


async def pick_colour(app, colour: str = DEFAULT, *, title: str = "") -> str | None:
    """One colour (a slot name or ``#RRGGBB``), or None when cancelled. Call from a worker."""
    dialog = ColorDialog(Attribute(colour if _colour_ok(colour) else DEFAULT), title=title or _("Colour"),
                         background=False, attributes=False)
    if await app.run_dialog(dialog) != Command.OK:
        return None
    return dialog.attribute.fg
