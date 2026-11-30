# SPDX-License-Identifier: GPL-3.0-or-later
# Adapted from divengine/divide, src/divide/app.py (DropMenuBar, SPINNER, HintStatusLine), 1d59adf359eea5a8aab8542fba4eed00bb93542b;
# and divengine/turbodoo, src/turbodoo/tui/shell.py, a7c65ca882a3fd627f12d880a5ef6a85d03e054e;
# changes: adds FRAMEWORK_COMMANDS, the command range TurboFrame keeps for itself.
"""The desktop's bars: F10 opens the first menu; the status line shows a hint, or a spinner while
something runs in the background (Find in files over a large tree)."""

from __future__ import annotations

from textual import events
from textual_vision.menus import MenuBar
from textual_vision.constants import Command
from textual_vision.status_line import StatusLine

__all__ = ["FRAMEWORK_COMMANDS", "SPINNER", "DropMenuBar", "HintStatusLine", "check_commands"]

# TurboFrame's own commands are numbered here, far above what applications number by hand from
# Command.USER: an application never needs to renumber its commands.
FRAMEWORK_COMMANDS = range(Command.USER + 10000, Command.USER + 11000)


def check_commands(values) -> None:
    """Raise ValueError when an application command falls in ``FRAMEWORK_COMMANDS`` or two are equal."""
    seen: set[int] = set()
    for value in values:
        if int(value) in FRAMEWORK_COMMANDS:
            raise ValueError(f"command {int(value)} is in the range TurboFrame keeps ({FRAMEWORK_COMMANDS})")
        if int(value) in seen:
            raise ValueError(f"command {int(value)} is numbered twice")
        seen.add(int(value))


class DropMenuBar(MenuBar):
    """F10 opens the first menu right away.

    textual-vision only highlights the bar, leaving keyboard focus in the editor,
    which then eats Enter and the arrows. With the drop-down open, focus is in
    the menu and Left/Right still walk the bar.
    """

    # Only F10 (or the status line) opens the first menu: Alt+letter activates the
    # bar and opens its own menu right after, and a box opened by activate() would
    # not be mounted yet when that second open tries to close it, staying behind.
    def open_first(self) -> None:
        if not self.active:
            self.activate()
        if self._menu_box is None:
            self._open_menu_box()

    def tv_handle_key(self, event: events.Key) -> bool:
        opening = event.key == "f10" and not self.active
        handled = super().tv_handle_key(event)
        if opening and self.active and self._menu_box is None:
            self._open_menu_box()
        return handled


SPINNER = "|/-\\"  # ASCII: the same in every terminal and font


class HintStatusLine(StatusLine):
    """Status line with a free-form hint on the right (language / dialect).

    While something runs in the background (a render, a language server
    starting) a spinner and what is running take the hint's place."""

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self._plain = ""
        self._busy: dict[int, str] = {}  # token -> what runs
        self._next_token = 0
        self._frame = 0
        self._timer = None

    def hint(self, help_ctx: int) -> str:
        return self._shown()

    def _shown(self) -> str:
        if self._busy:
            label = list(self._busy.values())[-1]
            return f"{SPINNER[self._frame % len(SPINNER)]} {label}"
        return self._plain

    def _show(self) -> None:
        text = self._shown()
        if text != self._hint_text:
            self._hint_text = text
            self.refresh()

    def set_hint(self, text: str) -> None:
        self._plain = text
        self._show()

    def start_busy(self, label: str) -> int:
        self._next_token += 1
        self._busy[self._next_token] = label
        if self._timer is None:
            self._timer = self.set_interval(0.08, self._spin)
        self._show()
        return self._next_token

    def relabel_busy(self, token: int, label: str) -> None:
        if token in self._busy:
            self._busy[token] = label
            self._show()

    def stop_busy(self, token: int) -> None:
        self._busy.pop(token, None)
        if not self._busy and self._timer is not None:
            self._timer.stop()
            self._timer = None
        self._show()

    @property
    def busy_label(self) -> str | None:
        return list(self._busy.values())[-1] if self._busy else None

    def _spin(self) -> None:
        self._frame += 1
        self._show()
