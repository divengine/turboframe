# SPDX-License-Identifier: GPL-3.0-or-later
"""Starter: an inline picker. It draws below the prompt, in the terminal's own scroll, instead of taking the
whole screen; type to filter, Enter prints the line chosen, Escape prints nothing.

    python examples/starters/inline.py                 (the files of the current folder)
    ls | python examples/starters/inline.py -          (or the lines it reads; on Windows, only the folder)

The desktop (DesktopApp: windows, menus, a status line) needs the whole screen, so this is a Textual App run
with inline=True; it takes TurboFrame's list filtered by typing and a TurboFrame theme (issue #20 is the
desktop's own inline mode).
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

from textual.app import App, ComposeResult
from textual.binding import Binding

from turboframe.ui import themes
from turboframe.ui.filter import Filtered
from turboframe.ui.windows import MessageList


class PickList(MessageList):
    def on_key(self, event) -> None:
        # textual-vision's application hands keys to its views; a plain App does not, so the list takes its own
        if self.tv_handle_key(event):
            event.stop()
            event.prevent_default()

    def select_item(self, item: int) -> None:  # Enter or a double click
        self.app.exit(self.app.lines[self.original(item)])  # type: ignore[attr-defined]


class Picker(App[str]):
    CSS = "Screen { height: 12; } Filtered { height: 1fr; }"
    BINDINGS = [Binding("escape", "quit", "Cancel")]

    def __init__(self, lines: list[str]) -> None:
        super().__init__()
        self.lines = lines
        self.list = PickList([])

    def compose(self) -> ComposeResult:
        yield Filtered(self.list, fill=True)

    def on_mount(self) -> None:
        for palette in themes.THEMES.values():
            self.register_theme(palette.textual_theme())
        self.theme = themes.DEFAULT
        self.list.set_list(self.lines)  # through the filter
        self.list.focus()


def main() -> None:
    if sys.argv[1:] == ["-"]:
        lines = sys.stdin.read().splitlines()
        if os.name == "posix":  # the keys come from the terminal, as fzf's do: stdin was the pipe
            os.dup2(os.open("/dev/tty", os.O_RDONLY), 0)
    else:
        lines = sorted(p.name for p in Path.cwd().iterdir())
    chosen = Picker(lines).run(inline=True)
    if chosen is not None:
        print(chosen)


if __name__ == "__main__":
    main()
