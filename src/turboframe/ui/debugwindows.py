# SPDX-License-Identifier: GPL-3.0-or-later
# Adapted from divengine/turbodoo, src/turbodoo/tui/debug.py (PickList, DEBUG_CSS, _ListWindow,
# CallStackWindow), 7de5bc78b56da688133e04ee2d4700bcc15afea1; and divengine/divide, src/divide/ui/runner.py (the
# same windows), bdb5697d5c0a11f6ea02786bf2dd50faddd160d7;
# changes: $tf- roles; the list window public (ListWindow) with turbodoo's EMPTY, HINT and show(keep=); the
# call stack asks the application's select_frame, in the group the application names; an empty first show
# shows EMPTY.
"""Turbo Pascal's debugger windows: cyan, black text, the chosen line white on red.

``ListWindow`` is a window of lines a debugger shows (watches, variables,
breakpoints): filtered by typing, Enter (or a double click) calls its
``activate(index)``. ``CallStackWindow`` is the call stack, innermost call
first: Enter asks the application's ``select_frame(index)``. The colours are
the palette's ``debug-*`` roles (``debug_css(name)`` for a window of the
application's own).

What a debugger is (DAP, DBGp, a tracer) and what its windows hold stay in
the application.
"""

from __future__ import annotations

from textual.app import ComposeResult
from textual_vision.list_box import ListBox

from turboframe.i18n import N_, _
from turboframe.ui.filter import Filtered, FilteredList
from turboframe.ui.windows import TVWindow, WheelList

__all__ = ["PickList", "ListWindow", "CallStackWindow", "debug_css"]


def debug_css(name: str) -> str:
    """The CSS of a debugger window named ``name`` (its class): the palette's debug roles."""
    return f"""
    {name} {{ background: $tf-debug-bg; }}
    {name} IndicatorFrame .frame--active {{ color: $tf-debug-frame; }}
    {name} IndicatorFrame .frame--passive {{ color: $tf-debug-frame-passive; }}
    {name} IndicatorFrame .frame--title {{ color: $tf-debug-title; }}
"""


class PickList(WheelList, FilteredList, ListBox):
    """A debugger window's lines: Enter or a double click activates one in its window."""

    DEFAULT_CSS = """
    PickList { background: $tf-debug-bg; }
    PickList > .list-viewer--normal { color: $tf-debug-text !important; background: $tf-debug-bg !important; }
    PickList > .list-viewer--focused {
        color: $tf-debug-selected !important; background: $tf-debug-selected-bg !important;
    }
    """
    can_focus = True

    def select_item(self, item: int) -> None:
        super().select_item(item)
        window = next((a for a in self.ancestors if isinstance(a, ListWindow)), None)
        if window is not None:
            window.activate(self.original(item))

    def on_click(self, event) -> None:
        if event.chain >= 2:
            self.select_item(self.focused)


class ListWindow(TVWindow):
    """Lines in a debugger window; ``show(lines)`` keeps the chosen line when only the lines' text changes.
    ``EMPTY`` is what an empty window says (through ``empty_text()``), ``HINT`` what the status line says while
    it is active."""

    DEFAULT_CSS = debug_css("ListWindow")  # the same colours as its palette's: for an application's own CSS
    PALETTE = "cyan"  # the window palette made from the debugger's roles (themes.WINDOW_PALETTES)
    EMPTY = N_("(not running)")
    HINT = ""

    def __init__(self, title: str, number: int = 0) -> None:
        super().__init__(title, number=number)
        self.list = PickList([])
        self.lines: list[str] = []

    def compose_content(self) -> ComposeResult:
        yield Filtered(self.list)

    def empty_text(self) -> str:
        """What an empty window says: ``EMPTY``, looked up in TurboFrame's catalogue (where an application's text
        is not, so it is shown as it is). An application's subclass with its own ``EMPTY`` translates it here,
        in its own domain: ``return DOMAIN.gettext(self.EMPTY)``."""
        return _(self.EMPTY)

    def show(self, lines: list[str], keep: int | None = None) -> None:
        """Show ``lines``; ``keep`` the line to choose (by default the chosen one, when the count is the same)."""
        lines = lines or [self.empty_text()]  # compared as shown: a new window's first empty show says so
        if lines == self.lines and keep is None:
            return
        if keep is None:
            keep = self.list.current if self.lines and len(lines) == len(self.lines) else 0
        self.lines = lines
        self.list.set_list(self.lines)
        if keep > 0:
            self.list.focus_original(min(keep, len(self.lines) - 1))

    def activate(self, index: int) -> None:
        """Line ``index`` was chosen (Enter, a double click); nothing by default."""


class CallStackWindow(ListWindow):
    """Where the program is: the innermost call first. Enter shows a frame: the application's
    ``select_frame(index)`` (a coroutine), run as a worker in ``GROUP``."""

    DEFAULT_CSS = debug_css("CallStackWindow")
    HINT = N_("Enter show the call and its variables")
    GROUP = "debug-view"

    def __init__(self, number: int = 0) -> None:
        super().__init__(_("Call stack"), number=number)

    def activate(self, index: int) -> None:
        select = getattr(self.app, "select_frame", None)
        if select is not None:
            self.app.run_worker(select(index), group=self.GROUP)
