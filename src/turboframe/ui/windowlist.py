# SPDX-License-Identifier: GPL-3.0-or-later
"""Borland's Window > List (Alt+0): the desktop's windows, the one on top first, each with its number; type to
filter, Enter (or OK) brings the one under the bar up.

From a worker::

    await choose_window(app)          # the window brought up, or None

An application offers it as a command: ``CM_WINDOW_LIST`` (in TurboFrame's range), Alt+0 as Borland had it,
``CommandDef(CM_WINDOW_LIST, "window.list", _("~L~ist..."), "alt+0", ...)`` with ``turboframe.ui.commands``.
"""

from __future__ import annotations

from textual.app import ComposeResult
from textual.containers import Horizontal
from textual_vision.button import Button
from textual_vision.constants import Command
from textual_vision.window import Window

from turboframe.i18n import _
from turboframe.ui.desktop import FRAMEWORK_COMMANDS
from turboframe.ui.dialogs import TVDialog
from turboframe.ui.filter import Filtered
from turboframe.ui.windows import MessageList

__all__ = ["CM_WINDOW_LIST", "WindowListDialog", "choose_window", "window_line"]

CM_WINDOW_LIST = FRAMEWORK_COMMANDS[52]


def window_line(window: Window) -> str:
    """A window's line: its number (Alt+number brings it up) and its title."""
    number = window.number
    return f"{number}  {window.title}" if number else f"   {window.title}"


class _WindowLines(MessageList):
    def __init__(self, dialog: WindowListDialog) -> None:
        super().__init__([])
        self.dialog = dialog

    def select_item(self, item: int) -> None:  # Enter or a double click
        self.dialog.accept(self.original(item))


class WindowListDialog(TVDialog):
    """The windows (``windows``, the one on top first); ``chosen`` is the window chosen, None until then."""

    DEFAULT_CSS = """
    WindowListDialog { width: 60; height: 18; }
    WindowListDialog Filtered { height: 1fr; margin: 0 1; }
    """

    def __init__(self, windows: list[Window]) -> None:
        super().__init__(title=_("Windows"))
        self.windows = windows
        self.list = _WindowLines(self)
        self.chosen: Window | None = None

    def compose_content(self) -> ComposeResult:
        yield Filtered(self.list)
        with Horizontal(classes="dlg-buttons"):
            yield Button(_("O~K~"), Command.OK, is_default=True, id="ok")
            yield Button(_("Cancel"), Command.CANCEL, id="cancel")

    def on_mount(self) -> None:
        self.list.set_list([window_line(w) for w in self.windows])  # through the filter
        self.list.focus()

    def accept(self, index: int) -> None:
        if 0 <= index < len(self.windows):
            self.chosen = self.windows[index]
            self.end_modal(Command.OK)

    def valid(self, command: Command) -> bool:
        if command != Command.OK:
            return True
        index = self.list.current
        if 0 <= index < len(self.windows):
            self.chosen = self.windows[index]
        return self.chosen is not None


async def choose_window(app) -> Window | None:
    """The window list, then the window chosen brought up (``app.raise_window``). Call from a worker."""
    windows = list(reversed(app.windows()))
    if not windows:
        return None
    dialog = WindowListDialog(windows)
    if await app.run_dialog(dialog) != Command.OK or dialog.chosen is None or not dialog.chosen.is_attached:
        return None
    app.raise_window(dialog.chosen)
    return dialog.chosen
