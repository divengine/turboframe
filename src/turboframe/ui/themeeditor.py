# SPDX-License-Identifier: GPL-3.0-or-later
"""Options > Edit theme: a theme of the user's, made from one of TurboFrame's (#17).

The list holds every colour a theme gives: the 16 ``ansi`` slots, the ``ui`` roles (``$tf-*``) and the
``syntax`` roles; typing filters it. Enter on a role puts its colour in the Colour line; a slot name
(``blue``, ``yellow``...) or a ``#RRGGBB`` there, and Enter (or Apply), changes it, and the whole desktop is
painted in the theme at once; Pick... chooses it in the colour dialog (``ui.colorpicker``). OK keeps the theme under its Name (letters, digits and dashes; never a built-in
theme's); Cancel goes back to the theme there was. The menus' and dialogs' own colours (the chrome) and the
window palettes stay the base theme's. A change that makes a text unreadable with 16 colours or without colour
(``themes.legibility_problems``, #22) is made, and the line under the list says so.

From a worker::

    palette = await edit_theme(app)                       # None: cancelled
    if palette is not None:
        kept = [t for t in settings.values.themes if t["name"] != palette.name]
        settings.set("themes", kept + [themes.theme_data(palette)])
        settings.set("theme", palette.name)

At the next start: ``themes.load_user_themes(settings.values.themes, app)`` before ``app.theme = ...``.
"""

from __future__ import annotations

import re
from functools import partial

from textual.app import ComposeResult
from textual.containers import Horizontal
from textual.widgets import Static
from textual_vision.button import Button
from textual_vision.constants import Command
from textual_vision.input_line import InputLine
from textual_vision.label import Label

from turboframe.i18n import _
from turboframe.ui import themes
from turboframe.ui.desktop import FRAMEWORK_COMMANDS
from turboframe.ui.dialogs import TVDialog
from turboframe.ui.filter import Filtered
from turboframe.ui.windows import MessageList

__all__ = ["CM_THEME_APPLY", "CM_THEME_PICK", "ThemeEditorDialog", "edit_theme"]

CM_THEME_APPLY = FRAMEWORK_COMMANDS[66]
CM_THEME_PICK = FRAMEWORK_COMMANDS[67]  # the colour dialog (ui.colorpicker) for the role chosen
PREVIEWS = ("tf-theme-preview-a", "tf-theme-preview-b")  # two names in turn: a theme set again repaints
_NAME = re.compile(r"^[a-z0-9][a-z0-9-]*$")


class _RoleLines(MessageList):
    def __init__(self, dialog: ThemeEditorDialog) -> None:
        super().__init__([])
        self.dialog = dialog

    def select_item(self, item: int) -> None:  # Enter or a double click
        self.dialog.pick(self.original(item))


class ThemeEditorDialog(TVDialog):
    """Edits the colours of a theme made from ``base`` (the theme in force by default). After OK, ``palette``
    is the theme, named; ``edit_theme`` registers it."""

    DEFAULT_CSS = """
    ThemeEditorDialog { width: 72; height: 24; max-height: 100%; }
    ThemeEditorDialog Filtered { height: 1fr; margin: 0 1; }
    ThemeEditorDialog .theme-row { height: 1; margin: 0 1; }
    ThemeEditorDialog .theme-row Label { width: 10; }
    ThemeEditorDialog .theme-row InputLine { width: 1fr; }
    ThemeEditorDialog .theme-swatch { width: 6; height: 1; margin-left: 1; }
    ThemeEditorDialog .theme-say { height: 1; margin: 0 1; color: $text-muted; background: $surface; }
    """

    def __init__(self, app, base: str | None = None) -> None:
        super().__init__(title=_("Edit theme"))
        self.original_theme = app.theme
        start = themes.get(base or app.theme)
        self.base = themes.base_of(start.name)
        self.colours = {part: dict(getattr(start, part)) for part in ("ansi", "ui", "syntax")}
        self.roles = [(part, role) for part, names in (("ansi", themes.SLOTS), ("ui", themes.UI_ROLES),
                                                       ("syntax", themes.SYNTAX_ROLES)) for role in names]
        self.name_line = InputLine(max_len=40)
        self.name_line.data = start.name if start.name not in themes.BUILT_IN else f"{start.name}-mine"
        self.colour_line = InputLine(max_len=20)
        self.list = _RoleLines(self)
        self.swatch = Static("", classes="theme-swatch")
        self.said = Static("", classes="theme-say", markup=False)
        self.chosen = 0  # the role the Colour line changes
        self.palette: themes.Palette | None = None
        self._preview = 0

    def compose_content(self) -> ComposeResult:
        with Horizontal(classes="theme-row"):
            yield Label(_("~N~ame"), link=self.name_line)
            yield self.name_line
        yield Filtered(self.list)
        with Horizontal(classes="theme-row"):
            yield Label(_("~C~olour"), link=self.colour_line)
            yield self.colour_line
            yield self.swatch
        yield self.said
        with Horizontal(classes="dlg-buttons"):
            yield Button(_("~A~pply"), CM_THEME_APPLY, is_default=True, id="apply")
            yield Button(_("~P~ick..."), CM_THEME_PICK, id="pick")
            yield Button(_("O~K~"), Command.OK, id="ok")
            yield Button(_("Cancel"), Command.CANCEL, id="cancel")

    def on_mount(self) -> None:
        self.list.set_list(self.lines())
        self.call_after_refresh(self._focus_list)  # after textual-vision's start, which focuses the first line
        self.say(_("Made from {base}. Enter on a colour to change it").format(base=_(themes.get(self.base).label)
                                                                                .replace("~", "")))

    def _focus_list(self) -> None:
        self.current = self.list
        self.list.focus()

    def lines(self) -> list[str]:
        return [f"{part:<7}{role:<24}{self.colours[part][role]}" for part, role in self.roles]

    def say(self, text: str) -> None:
        self.said.update(text)

    def theme(self, name: str) -> themes.Palette:
        """The theme as it stands, named ``name``."""
        base = themes.get(self.base)
        changed = {part: {k: v for k, v in self.colours[part].items() if getattr(base, part).get(k) != v}
                   for part in self.colours}
        return themes.derive(base, name, name, **changed)

    def pick(self, index: int) -> None:
        """Role ``index`` to change: its colour in the Colour line, the focus there."""
        if not 0 <= index < len(self.roles):
            return
        self.chosen = index
        if self.list.original(self.list.current) != index:
            self.list.focus_original(index)
        part, role = self.roles[index]
        self.colour_line.data = self.colours[part][role]
        self._show_swatch()
        self.current = self.colour_line
        self.colour_line.focus()
        self.say(_("{role}: a slot name or #RRGGBB, then Enter").format(role=f"{part}.{role}"))

    def _show_swatch(self) -> None:
        part, role = self.roles[self.chosen]
        value = self.colours[part][role]
        hex_value = value if value.startswith("#") else self.colours["ansi"].get(value, "#000000")
        self.swatch.styles.background = hex_value

    def apply(self) -> bool:
        part, role = self.roles[self.chosen]
        value = self.colour_line.data.strip()
        if value.startswith("#"):
            value = value.upper()
        if not themes.is_colour(value) or (part == "ansi" and not value.startswith("#")):
            self.say(_("{value} is not a colour: a slot name or #RRGGBB").format(value=value or '""')
                     if part != "ansi" else _("{value} is not a colour: #RRGGBB").format(value=value or '""'))
            return False
        before = set(themes.legibility_problems(self.theme("check")))
        self.colours[part][role] = value
        new = [problem for problem in themes.legibility_problems(self.theme("check")) if problem not in before]
        self._show_swatch()
        keep = self.chosen
        self.list.set_list(self.lines())
        self.list.focus_original(keep)
        self.preview()
        if new:  # unreadable in a colour mode it was readable in (#22): said, not refused
            self.say(_("{role} is {value}; hard to read with {problem}").format(
                role=f"{part}.{role}", value=value, problem=new[0]))
        else:
            self.say(_("{role} is {value}").format(role=f"{part}.{role}", value=value))
        return True

    def preview(self) -> None:
        """The whole desktop in the theme as it stands."""
        self._preview = 1 - self._preview
        name = PREVIEWS[self._preview]
        themes.register(self.theme(name), self.app, base=self.base)
        self.app.theme = name

    def on_command_message(self, message) -> None:
        if message.command == CM_THEME_PICK:
            message.stop()
            self.app.run_worker(partial(self.pick_colour), group="theme-pick", exclusive=True)
            return
        if message.command != CM_THEME_APPLY:
            super().on_command_message(message)
            return
        message.stop()
        if self.apply():
            self._focus_list()

    async def pick_colour(self) -> None:
        """The colour dialog for the role chosen; its colour applied (a slot as its #RRGGBB for an ansi slot)."""
        from turboframe.ui.colorpicker import pick_colour

        part, role = self.roles[self.chosen]
        value = await pick_colour(self.app, self.colours[part][role], title=f"{part}.{role}")
        if value is None:
            return
        if part == "ansi" and value in themes.SLOTS:
            value = self.colours["ansi"][value]
        self.colour_line.data = value
        if self.apply():
            self._focus_list()

    def valid(self, command: Command) -> bool:
        if command != Command.OK:
            return True
        name = self.name_line.data.strip()
        if not _NAME.match(name):
            self.say(_("A theme's name has small letters, digits and dashes"))
            return False
        if name in themes.BUILT_IN:
            self.say(_("{name} is one of TurboFrame's themes: choose another name").format(name=name))
            return False
        self.palette = self.theme(name)
        return True


async def edit_theme(app, base: str | None = None) -> themes.Palette | None:
    """The theme editor; OK registers the theme, puts it in force and returns it (``themes.theme_data`` makes it
    something to keep), Cancel puts back the theme there was and returns None. Call from a worker."""
    dialog = ThemeEditorDialog(app, base)
    result = await app.run_dialog(dialog)
    if result == Command.OK and dialog.palette is not None:
        themes.register(dialog.palette, app, base=dialog.base)
        app.theme = dialog.palette.name
    else:
        app.theme = dialog.original_theme
    for name in PREVIEWS:
        themes.unregister(name, app)
    return dialog.palette if result == Command.OK else None
