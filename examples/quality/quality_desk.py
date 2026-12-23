# SPDX-License-Identifier: GPL-3.0-or-later
"""The interaction contract (#22): an application that checks itself, and text of every width in cells.

    python examples/quality/quality_desk.py [--language es]   (or ... --web)
    NO_COLOR=1 python examples/quality/quality_desk.py        (the theme made for greys)

What to try:

- The Contract window (Window > Contract, F3) lists each rule of docs/interaction-contract.md and whether it
  holds right now: every command reached from the keyboard, no hotkey twice, nothing only the mouse reaches,
  the focus where it can be seen, the theme readable with 16 colours (and in greys under NO_COLOR); then the
  clipboard's route, the colours the terminal gets, the terminal's size and the language. Check > Check again
  (F5) runs the checks again; so does a resize of the terminal.
- Resize the terminal, down to 40 by 12: the windows stay inside the desktop, the size line follows.
- The Text in cells window (F4): accents, combining marks, CJK, emoji joined with ZWJ, flags, right-to-left
  text and a zero width space, each with its width in cells and cut to 12 cells between two bars that stay
  in one column (``turboframe.text.fit_cells``).
- Edit > Copy (F7) copies the sample under the bar; Edit > Paste (F8) says what the clipboard holds, and by
  which route it came.
- Options > Colors: another theme; the Contract window checks it at once.
- Everything by keyboard (F10, the letters, Tab, F6 between windows) and by mouse.
- ``--language es``: TurboFrame's own texts in Spanish; the hotkeys are checked in Spanish too.
"""

from __future__ import annotations

import sys

from textual import events, work
from textual.app import ComposeResult
from textual_vision.constants import Command
from textual_vision.menus import Menu, Separator, SubMenu
from textual_vision.status_line import StatusDef

from turboframe import i18n, web
from turboframe.text import cell_width, fit_cells
from turboframe.ui import contract, themes
from turboframe.ui.app import DesktopApp
from turboframe.ui.clipboard import ClipboardMixin
from turboframe.ui.commands import CommandDef
from turboframe.ui.dialogs import information
from turboframe.ui.history import MemoryStore
from turboframe.ui.windows import MessageList, TVWindow

i18n.use(i18n.choose_language(env="TURBOFRAME_LANGUAGE", program="quality_desk", setting="en"))

CM_CHECK, CM_COPY, CM_PASTE, CM_COLORS, CM_CONTRACT, CM_TEXT = (Command.USER + n for n in range(1, 7))

FIT = 12  # the cells each sample is cut to
SAMPLES = [  # (what it is, the text): user data keeps its Unicode; the escapes keep this file's glyphs plain
    ("ASCII", "Plain ASCII text"),
    ("Accents", "Café crème brûlée"),
    ("Combining", "Café crème brûlée"),
    ("CJK", "日本語のテキスト"),
    ("Emoji (ZWJ)", "\U0001f469‍\U0001f4bb at work, \U0001f468‍\U0001f469‍\U0001f467 at home"),
    ("Flags", "\U0001f1ea\U0001f1f8 \U0001f1eb\U0001f1f7 \U0001f1ef\U0001f1f5"),
    ("Right to left", "שלום עולם"),
    ("Zero width", "zero​width​space"),
    ("Box drawing", "┌─┐ CP437 ╔═╗"),
]


def sample_line(name: str, text: str) -> str:
    """``name``, the text's width in cells, and the text cut to ``FIT`` cells between bars."""
    return f"{name:<14}{cell_width(text):>3}  |{fit_cells(text, FIT, pad=True)}|"


class ContractWindow(TVWindow):
    """Each rule and whether it holds; then what the application found about where it runs."""

    def __init__(self) -> None:
        super().__init__("Contract", number=1)
        self.list = MessageList([])
        self.lines: list[str] = []

    def compose_content(self) -> ComposeResult:
        yield self.list

    def show(self, lines: list[str]) -> None:
        self.lines = lines
        keep = self.list.current if self.list.range else 0
        self.list.set_list(lines)
        if 0 < keep < len(lines):
            self.list.focus_original(keep)


class TextWindow(TVWindow):
    """The samples, each with its cells and cut to ``FIT`` cells."""

    def __init__(self) -> None:
        super().__init__("Text in cells", number=2)
        self.list = MessageList([sample_line(name, text) for name, text in SAMPLES])

    def compose_content(self) -> ComposeResult:
        yield self.list

    def sample(self) -> str:
        index = self.list.original(self.list.current)
        return SAMPLES[index][1] if 0 <= index < len(SAMPLES) else ""


def rule(name: str, problems: list[str]) -> list[str]:
    if not problems:
        return [f"√ {name}"]  # Turbo Vision's check mark (CP437)
    return [f"x {name}: {len(problems)} problem(s)", *(f"    {problem}" for problem in problems)]


class QualityDesk(ClipboardMixin, DesktopApp):
    TITLE = "Quality"
    COMMAND_DEFS = [
        CommandDef(CM_CHECK, "check.again", "Check ~a~gain", "f5", "Run the contract's checks again"),
        CommandDef(Command.QUIT, "app.quit", "E~x~it", "alt+x", "Leave"),
        CommandDef(CM_COPY, "edit.copy", "~C~opy sample", "f7", "Copy the sample under the bar"),
        CommandDef(CM_PASTE, "edit.paste", "~P~aste", "f8", "What the clipboard holds"),
        CommandDef(CM_COLORS, "options.colors", "~C~olors...", "", "The theme and the colour depth"),
        CommandDef(CM_CONTRACT, "window.contract", "C~o~ntract", "f3", "The contract's rules"),
        CommandDef(CM_TEXT, "window.text", "~T~ext in cells", "f4", "Text of every width"),
    ]

    def __init__(self, **kwargs) -> None:
        self.colors_store = MemoryStore()  # Options > Colors for this session only
        super().__init__(**kwargs)
        self.contract_window = ContractWindow()
        self.text_window = TextWindow()

    def init_menu_bar(self) -> Menu:
        item = self.menu_item
        return Menu([
            SubMenu("~C~heck", item(CM_CHECK), Separator(), item(Command.QUIT)),
            SubMenu("~E~dit", item(CM_COPY), item(CM_PASTE)),
            SubMenu("~O~ptions", item(CM_COLORS)),
            SubMenu("~W~indow", item(CM_CONTRACT), item(CM_TEXT)),
        ])

    def init_status_line(self) -> list[StatusDef]:
        return [StatusDef(0, 0xFFFF, [self.status_item(c) for c in (CM_CHECK, CM_CONTRACT, CM_TEXT, Command.QUIT)])]

    def on_mount(self) -> None:
        self.insert_window(self.text_window)
        self.insert_window(self.contract_window)
        self.call_after_refresh(self.desktop.tile)
        self.call_after_refresh(self.check)

    def on_resize(self, event: events.Resize) -> None:
        self.call_after_refresh(self.check)

    def watch_theme(self, name: str) -> None:
        super().watch_theme(name)
        if self.is_mounted:
            self.call_after_refresh(self.check)

    # ------------------------------------------------------------------ the checks
    def report(self) -> list[str]:
        windows = [w for w in (self.contract_window, self.text_window) if w.is_mounted]
        theme = themes.get(self.theme)
        lines = rule("Keyboard: every command has a key, a menu item or a status item",
                     contract.keyboard_problems(self))
        lines += rule("Hotkeys: none twice in a window", [p for w in windows for p in contract.hotkey_problems(w)])
        lines += rule("Mouse: nothing only the mouse reaches", [p for w in windows for p in contract.mouse_problems(w)])
        lines += rule("Focus: on a widget that can be seen", contract.focus_problems(self.screen))
        greys = " and in greys" if self.no_color else ""
        lines += rule(f"Theme {theme.name}: readable with 16 colours{greys}",
                      themes.legibility_problems(theme, no_colour=self.no_color))
        width, height = self.size
        lines += [
            "",
            f"Clipboard: {self.clipboard_route()}",
            f"Colours: {self.console.color_system or 'none'}{', NO_COLOR' if self.no_color else ''}",
            f"Terminal: {width}x{height}",
            f"Language: {i18n.current}",
            f"Platform: {sys.platform}",
        ]
        return lines

    def check(self) -> None:
        if self.contract_window.is_mounted:
            self.contract_window.show(self.report())

    # ------------------------------------------------------------------ the commands
    @work(group="dialog", exclusive=True)
    async def paste(self) -> None:
        text = self.clipboard
        shown = fit_cells(text.replace("\n", " "), 40) if text else "(nothing)"
        await self.run_dialog(information("Clipboard", f"By {self.clipboard_route()}: {shown}"))

    @work(group="dialog", exclusive=True)
    async def colors(self) -> None:
        await self.choose_colors()

    def show_window(self, window: TVWindow) -> None:
        if window.is_mounted:
            self.desktop.current = window
        else:
            self.insert_window(window)

    def on_command_message(self, message) -> None:
        command = message.command
        if command == CM_CHECK:
            self.check()
            self.hint("Checked")
        elif command == CM_COPY:
            sample = self.text_window.sample()
            self.copy_to_clipboard(sample)
            self.hint(f"Copied by {self.clipboard_route()}: {fit_cells(sample, 30)}")
        elif command == CM_PASTE:
            self.paste()
        elif command == CM_COLORS:
            self.colors()
        elif command == CM_CONTRACT:
            self.show_window(self.contract_window)
        elif command == CM_TEXT:
            self.show_window(self.text_window)
        else:
            return
        message.prevent_default()


def main() -> None:
    if not web.launch(title="Quality"):
        QualityDesk().run()


if __name__ == "__main__":
    sys.exit(main())
