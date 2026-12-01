# SPDX-License-Identifier: GPL-3.0-or-later
# Adapted from divengine/divide, src/divide/ui/colors.py, 44f714b131395d3528155268cfb4ebc6fb877e01;
# and divengine/turbodoo, src/turbodoo/tui/colors.py, 1b0171c4e7b3bf3cba7124116f01ccca42d3d9b1;
# changes: the sample and the store are the application's (colors_sample(), colors_store); a store that
# cannot keep the choice is told, as turbodoo did; the theme labels and depth names translated where shown.
"""Options > Colors: the colour theme, seen as it is chosen, and the colour depth.

Moving through the themes paints the whole desktop in them (the dialog too, and
the application's sample below the list); OK keeps the one chosen, also for the
next start (the store's ``palette``), Cancel goes back to the one there was.

The colour depth is what the application sends to the terminal: automatic
(what the terminal says it can: ``COLORTERM``, ``TERM``, the Windows console),
or forced to true colour, 256 or 16 colours, for a terminal that says less than
it can (over ssh or tmux ``COLORTERM`` is often lost). It is kept as the store's
``colors`` and applies from the next start.

An application mixes ``ColorsMixin`` into its ``Application``, sets
``colors_store`` (an object with ``load() -> dict`` and ``save(dict)``: its
config, its preferences) and may override ``colors_sample()`` with a widget
showing its own text (an editor with code), then calls ``choose_colors()`` from
a worker.
"""

from __future__ import annotations

from textual.app import ComposeResult
from textual.containers import Horizontal
from textual.widget import Widget
from textual.widgets import Static
from textual_vision.button import Button
from textual_vision.cluster import Cluster, RadioButtons
from textual_vision.constants import Command
from textual_vision.label import Label

from turboframe.i18n import N_, _
from turboframe.ui import themes
from turboframe.ui.dialogs import DialogScreen, TVDialog

__all__ = ["DETECTED", "ColorsDialog", "ColorsMixin", "PickButtons", "depth_setting"]

# What Rich detected (console.color_system), for the hint: msgids
DETECTED = {"truecolor": N_('true colour'), "256": N_("256 colours"), "standard": N_("16 colours"),
            "windows": N_('16 colours (Windows console)')}


def depth_setting(store) -> str:
    """The colour depth kept in ``store`` (``auto`` when none, or none known)."""
    value = store.load().get("colors", "auto") if store is not None else "auto"
    return value if value in themes.DEPTHS else "auto"


class PickButtons(RadioButtons):
    """Radio buttons that choose as the cursor moves, as Turbo Vision's
    (TRadioButtons::movedTo): each theme is seen the moment it is reached."""

    def _move_sel(self, delta: int) -> None:
        super()._move_sel(delta)
        if 0 <= self.sel < len(self._items) and not self.value & (1 << self.sel):
            self.press(self.sel)
            self.post_message(Cluster.Changed(self.value))


class ColorsDialog(TVDialog):
    """The themes (each one previewed as it is chosen) and the colour depth. ``sample``: a widget the
    themes paint (an editor with the application's code), shown under them."""

    DEFAULT_CSS = """
    ColorsDialog { width: 70; height: 25; max-height: 100%; }  /* room for the buttons' shadow */
    ColorsDialog Cluster { width: 1fr; margin-bottom: 1; }
    ColorsDialog .colors-about { color: $text-muted; background: $surface; height: 2; margin-bottom: 1; }  /* two lines: the longer languages */
    ColorsDialog .colors-sample { width: 1fr; height: 4; margin-bottom: 1; scrollbar-size: 0 0; }
    ColorsDialog .dlg-hint { color: $text-muted; background: $surface; height: auto; }
    """

    def __init__(self, current: str, detected: str | None, *, depth: str = "auto",
                 sample: Widget | None = None) -> None:
        super().__init__(title=_('Colors'))
        self.names = list(themes.THEMES)
        self.original = current if current in self.names else themes.DEFAULT
        self.choice = self.original
        self.themes = PickButtons([_(p.label) for p in themes.THEMES.values()], columns=2)
        self.themes.value = 1 << self.names.index(self.original)
        self.themes.sel = self.names.index(self.original)
        self.depths = list(themes.DEPTHS)
        self.depth = depth if depth in self.depths else "auto"
        self.depth_radio = RadioButtons([_(label) for label in themes.DEPTH_LABELS.values()], columns=2)
        self.depth_radio.value = 1 << self.depths.index(self.depth)
        self.depth_radio.sel = self.depths.index(self.depth)
        self.about = Static(_(themes.get(self.original).description), classes="colors-about", markup=False)
        self.detected = detected
        self.sample = sample
        if sample is not None:
            sample.add_class("colors-sample")
            sample.can_focus = False

    def compose_content(self) -> ComposeResult:
        yield Label(_('~T~heme'), link=self.themes)
        yield self.themes
        yield self.about
        if self.sample is not None:
            yield self.sample
        yield Label(_('Colour ~d~epth (from the next start)'), link=self.depth_radio)
        yield self.depth_radio
        shown = _(DETECTED[self.detected]) if self.detected in DETECTED else _("no colours")
        yield Static(_('This terminal gets {shown} now.').format(shown=shown), classes="dlg-hint", markup=False)
        with Horizontal(classes="dlg-buttons"):
            yield Button(_('O~K~'), Command.OK, is_default=True, id="ok")
            yield Button(_('Cancel'), Command.CANCEL, id="cancel")

    def _chosen(self, radio: RadioButtons, names: list[str]) -> str:
        return names[max(0, radio.value.bit_length() - 1)]

    def on_cluster_changed(self, message: Cluster.Changed) -> None:
        name = self._chosen(self.themes, self.names)
        if name != self.choice:
            self.choice = name
            self.about.update(_(themes.get(name).description))
            self.app.theme = name  # the preview: the whole desktop in the theme

    def valid(self, command: Command) -> bool:
        if command == Command.OK:
            self.choice = self._chosen(self.themes, self.names)
            self.depth = self._chosen(self.depth_radio, self.depths)
        elif self.app.theme != self.original:
            self.app.theme = self.original  # Cancel (or Esc): the theme there was
        return True


class ColorsMixin:
    """Options > Colors, mixed into the application."""

    colors_store = None  # load() -> dict, save(dict): where "palette" and "colors" are kept

    def colors_sample(self) -> Widget | None:
        """A widget the themes paint in the dialog (an editor with the application's code); None: no sample."""
        return None

    async def choose_colors(self) -> None:
        """Run the dialog (from a worker); OK keeps the theme and the depth in ``colors_store``."""
        dialog = ColorsDialog(self.theme, self.console.color_system,  # type: ignore[attr-defined]
                              depth=depth_setting(self.colors_store), sample=self.colors_sample())
        if await self.push_screen_wait(DialogScreen(dialog)) != Command.OK:  # type: ignore[attr-defined]
            if self.theme != dialog.original:  # type: ignore[attr-defined]
                self.theme = dialog.original  # type: ignore[attr-defined]
            return
        self.theme = dialog.choice  # type: ignore[attr-defined]
        if self.colors_store is None:
            return
        data = self.colors_store.load()
        data["palette"], data["colors"] = dialog.choice, dialog.depth
        try:
            self.colors_store.save(data)
        except OSError as exc:
            self.notify(_("The colours could not be kept for the next start: {why}").format(  # type: ignore[attr-defined]
                why=exc.strerror or exc), severity="warning")
