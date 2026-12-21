# SPDX-License-Identifier: GPL-3.0-or-later
# Adapted from divengine/divide, src/divide/ui/palette.py, 303f798bc2e6ffb1e021edcbf8c885ab80777eb7;
# changes: project_files from turboframe.files; the dialog takes items as well as paths; the application's parts
# (the folder, the items of each mode, the open files, what a chosen item does) are hooks of the mixin, with
# defaults; Go to file and the command palette are commands in TurboFrame's range; $tf- colour roles;
# TurboFrame's i18n.
"""Go to file and the command palette, as VS Code's Ctrl+P and Ctrl+Shift+P.

One dialog, two modes: a line to type in and the list of what matches, best
first, the letters that matched lit. In "Go to file" the list holds the
folder's files (``turboframe.files.project_files``: git's list when the folder
is a repository, so what git ignores stays out); a ``>`` at the start of the
line turns it into the command palette, which holds every entry of the menu
bar (``File > Open...``) with its key, and deleting the ``>`` goes back to the
files. Up/Down (PgUp/PgDn) move the bar while the keys stay in the line; Enter
opens the file or runs the command, Esc closes. With nothing typed, the files
open in windows and the commands run last come first (the ``"commands"``
history of ``turboframe.ui.history``).

The matching is fuzzy as VS Code's: the letters typed, in order, anywhere in
the text; it scores words that start with them, letters that follow one
another and, for files, the file name over its folders.

An application mixes ``PaletteMixin`` into its ``DesktopApp``, binds the keys
it wants (Ctrl+P and Alt+P work well: Windows Terminal keeps Ctrl+Shift+P)
to ``CM_GOTO_FILE`` and ``CM_COMMANDS``, and runs ``palette_command(command)``
from its ``run_command`` worker. The hooks have defaults: the folder is the
application's ``folder``, a file chosen goes to its ``open_file``, a command
chosen is posted as if chosen in the menu.
"""

from __future__ import annotations

import asyncio
import inspect
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from rich.segment import Segment
from rich.style import Style
from textual import events
from textual.app import ComposeResult
from textual.containers import Horizontal
from textual.strip import Strip
from textual.widgets import Static
from textual_vision.constants import Command
from textual_vision.events import CommandMessage
from textual_vision.input_line import InputLine
from textual_vision.list_box import ListBox
from textual_vision.menus import Menu

from turboframe import workspace
from turboframe.files import project_files
from turboframe.i18n import N_, _
from turboframe.ui import history
from turboframe.ui.commands import key_label
from turboframe.ui.desktop import FRAMEWORK_COMMANDS
from turboframe.ui.dialogs import TVDialog
from turboframe.ui.windows import PassiveScrollBar, WheelList

__all__ = ["CM_COMMANDS", "CM_GOTO_FILE", "COMMANDS_PREFIX", "COMMANDS_TITLE", "FILES_TITLE", "MAX_SHOWN",
           "PALETTE_COMMANDS", "RECENT_COMMANDS", "Item", "PaletteDialog", "PaletteList", "PaletteMixin", "file_item",
           "match", "menu_items", "rank"]

CM_GOTO_FILE = FRAMEWORK_COMMANDS[48]  # Go to file (Ctrl+P, for example)
CM_COMMANDS = FRAMEWORK_COMMANDS[49]  # the commands (Alt+P, for example)
PALETTE_COMMANDS = frozenset({CM_GOTO_FILE, CM_COMMANDS})

COMMANDS_PREFIX = ">"
FILES_TITLE = N_('Go to File')  # translated where shown
COMMANDS_TITLE = N_('Commands')
FILES_HINT = N_('Type a file name · > for the commands · Enter open · Esc close')
COMMANDS_HINT = N_('Type a command · delete the > for the files · Enter run · Esc close')
READING_HINT = N_("Reading the folder's files...")
RECENT_COMMANDS = "commands"  # the history of the commands run from here
MAX_SHOWN = 500  # rows of the list
SEPARATORS = "/\\_-. :>"


# ------------------------------------------------------------------ matching
def match(query: str, text: str, name_from: int = 0) -> tuple[float, list[int]] | None:
    """Score ``text`` for ``query`` (its letters in order, any case), or None.

    The best placement of the letters: each one scores, more at the start of
    a word (after ``/ _ - .`` or a capital after a small letter) and when it
    follows the one before; letters from ``name_from`` on (a file's name) score
    more. Linear in the places each letter occurs, so long paths cost little.
    Returns the score and the offsets of the matched letters.
    """
    query = "".join(query.split()).lower()
    if not query:
        return 0.0, []
    low = text.lower()
    positions: list[list[int]] = []
    start = 0
    for i, letter in enumerate(query):
        found = []
        last = len(low) - (len(query) - i)  # room for the letters after this one
        at = low.find(letter, start)
        while at != -1 and at <= last:
            found.append(at)
            at = low.find(letter, at + 1)
        if not found:
            return None
        positions.append(found)
        start = found[0] + 1

    def bonus(p: int) -> float:
        b = 1.0
        if p == 0 or text[p - 1] in SEPARATORS or (text[p].isupper() and text[p - 1].islower()):
            b += 2.0
        if p >= name_from:
            b += 1.0
        return b

    # best[i][k]: the best score with letter i at positions[i][k]; back: where letter i-1 was
    best: list[list[float]] = [[bonus(p) for p in positions[0]]]
    back: list[list[int]] = [[-1] * len(positions[0])]
    for i in range(1, len(query)):
        prev, prev_best = positions[i - 1], best[i - 1]
        row, row_back = [], []
        j, top, top_at = 0, float("-inf"), -1
        for p in positions[i]:
            while j < len(prev) and prev[j] < p:  # the best of the places before p
                if prev_best[j] > top:
                    top, top_at = prev_best[j], j
                j += 1
            if top_at < 0:
                row.append(float("-inf"))
                row_back.append(-1)
                continue
            score, at = top, top_at
            if j and prev[j - 1] == p - 1 and prev_best[j - 1] + 3.0 > score:  # right after the one before
                score, at = prev_best[j - 1] + 3.0, j - 1
            row.append(score + bonus(p))
            row_back.append(at)
        best.append(row)
        back.append(row_back)
    last_row = best[-1]
    k = max(range(len(last_row)), key=last_row.__getitem__)
    if last_row[k] == float("-inf"):
        return None
    score = last_row[k]
    offsets = []
    for i in range(len(query) - 1, -1, -1):
        offsets.append(positions[i][k])
        k = back[i][k]
    offsets.reverse()
    return score - len(text) / 1000, offsets  # the shorter of two equal ones first


# --------------------------------------------------------------------- items
@dataclass
class Item:
    """A row: ``text`` (lit where it matched), ``key`` at the right, ``value`` what it opens or runs."""

    text: str
    value: Any
    key: str = ""
    name_from: int = 0  # where the file name starts: the folders before it are dimmed
    offsets: tuple[int, ...] = ()


def menu_items(menu: Menu, path: tuple[str, ...] = ()) -> list[Item]:
    """Every enabled entry of the menu bar: ``File > Open...``, its key, (command, param)."""
    found: list[Item] = []
    for entry in menu.items:
        if entry.is_separator or entry.disabled:
            continue
        here = (*path, entry.plain_name)
        if entry.sub_menu is not None:
            found.extend(menu_items(entry.sub_menu, here))
        else:
            found.append(Item(" > ".join(here), (entry.command, entry.param), key=entry.key_code))
    return found


def _menu_commands(menu: Menu) -> set[int]:
    """Every command of ``menu`` and its submenus, enabled or not."""
    found: set[int] = set()
    for entry in menu.items:
        if entry.is_separator:
            continue
        if entry.sub_menu is not None:
            found |= _menu_commands(entry.sub_menu)
        else:
            found.add(int(entry.command))
    return found


def file_item(rel: str) -> Item:
    """A file's row: its path relative to the folder, with ``/``, its name lit over its folders."""
    return Item(rel, rel, name_from=rel.rfind("/") + 1)


def rank(query: str, items: list[Item], limit: int = MAX_SHOWN) -> list[Item]:
    """The items that match ``query``, best first, each with the offsets to light."""
    scored = []
    for n, item in enumerate(items):
        found = match(query, item.text, item.name_from)
        if found is not None:
            scored.append((-found[0], n, found[1], item))
    scored.sort(key=lambda s: (s[0], s[1]))
    return [Item(i.text, i.value, i.key, i.name_from, tuple(o)) for _s, _n, o, i in scored[:limit]]


# ------------------------------------------------------------------- dialog
class PaletteList(WheelList, ListBox):
    """The matches on the dialog lists' colours: the letters typed lit, folders and keys dimmed."""

    COMPONENT_CLASSES = ListBox.COMPONENT_CLASSES | {
        "palette--match", "palette--match-focused", "palette--dim",
    }
    DEFAULT_CSS = """
    PaletteList { background: $tf-list-bg; }
    PaletteList > .list-viewer--normal { color: $tf-list-text; background: $tf-list-bg; }
    PaletteList > .list-viewer--focused { color: $tf-list-focused; background: $tf-list-focused-bg; }
    PaletteList > .palette--match { color: $tf-list-match; }
    PaletteList > .palette--match-focused { color: $tf-list-match-focused; }
    PaletteList > .palette--dim { color: $tf-list-dim; }
    """

    def __init__(self, dialog: "PaletteDialog", **kwargs) -> None:
        super().__init__(**kwargs)
        self._dialog = dialog
        self.rows: list[Item] = []

    def show(self, rows: list[Item]) -> None:
        self.rows = rows
        self.set_list([r.text for r in rows])
        self.focus_item(0)

    def select_item(self, item: int) -> None:
        self._dialog.accept(item)

    def on_click(self, event: events.Click) -> None:
        if event.chain >= 2:
            self.select_item(self.focused)

    def render_line(self, y: int) -> Strip:
        width = self.size.width
        index = self.top_item + y
        normal = self.get_component_rich_style("list-viewer--normal")
        if not 0 <= index < len(self.rows) or index >= self.range:
            return Strip([Segment(" " * width, normal)], width)
        row = self.rows[index]
        focused = index == self.focused
        base = self.get_component_rich_style("list-viewer--focused") if focused else normal
        lit = base + Style(color=self.get_component_rich_style(
            "palette--match-focused" if focused else "palette--match").color, bold=True)
        dim = base if focused else base + Style(color=self.get_component_rich_style("palette--dim").color)
        key = f" {row.key} " if row.key else ""
        room = max(0, width - 1 - len(key))
        text = row.text if len(row.text) <= room else "..." + row.text[-(room - 3):] if room > 3 else row.text[:room]
        shift = len(row.text) - len(text)  # cut at the left: the offsets move with it
        lit_at = {o - shift for o in row.offsets}
        segments = [Segment(" ", base)]
        for i, ch in enumerate(text):
            if i in lit_at and not (shift and i < 3):
                style = lit
            elif i + shift < row.name_from:
                style = dim
            else:
                style = base
            segments.append(Segment(ch, style))
        segments.append(Segment(" " * (room - len(text)), base))
        segments.append(Segment(key, dim))
        return Strip(Segment.simplify(segments), width)


class PaletteDialog(TVDialog):
    """Go to file, or (``>``) the commands. ``chosen`` holds the item once it ends with OK: a file's value is its
    path relative to the folder, a command's (command, param).

    ``files`` are paths relative to the folder (or items: ``file_item``), or None while they are being read:
    ``set_files`` gives them later, and the commands work meanwhile. ``commands`` are items (``menu_items``);
    ``recent_files`` the files open in windows, the one on top first.

    The keys typed before the list is ready (the dialog's first refresh, the files read) are not lost: the
    letters go to the line, and an Enter acts on the list as soon as it is filled."""

    DEFAULT_CSS = """
    PaletteDialog { width: 76; height: 20; }
    PaletteDialog > .tv-window-content { margin: 1 1; }
    PaletteDialog InputLine { width: 1fr; margin: 0 1; }
    PaletteDialog .pl-body { height: 1fr; margin: 1 1 0 1; }
    PaletteDialog PaletteList { width: 1fr; height: 1fr; }
    PaletteDialog .pl-bar { width: 1; height: 1fr; background: $tf-list-bg; }
    PaletteDialog .pl-bar .scrollbar--arrow, PaletteDialog .pl-bar .scrollbar--track,
    PaletteDialog .pl-bar .scrollbar--thumb {
        color: $tf-list-scroll; background: $tf-list-bg;
    }
    PaletteDialog .pl-hint { height: 1; margin: 0 1; color: $text-muted; background: $surface; }
    """

    def __init__(self, files: list[str | Item] | None, commands: list[Item], *, recent_files: list[str] = (),
                 text: str = "") -> None:
        super().__init__(title=_(COMMANDS_TITLE) if text.startswith(COMMANDS_PREFIX) else _(FILES_TITLE))
        self.files: list[Item] = []
        self.files_ready = False  # set_files has given them
        self.commands = list(commands)
        self._open_files = list(recent_files)
        self.recent_files: list[str] = []
        self.chosen: Item | None = None
        self.started = False  # the first refilter ran: the list holds what the line asks
        self.enter_waiting = False  # an Enter came before the list was ready
        self.input = InputLine(max_len=256)
        self.input.data = text
        self.list = PaletteList(self)
        self.bar = PassiveScrollBar(classes="pl-bar")
        self.list.v_scroll_bar = self.bar
        self.hint = Static("", classes="pl-hint", markup=False)
        self.shown: list[Item] = []
        if files is not None:
            self.set_files(files)

    @property
    def commands_mode(self) -> bool:
        return self.input.data.startswith(COMMANDS_PREFIX)

    def compose_content(self) -> ComposeResult:
        yield self.input
        with Horizontal(classes="pl-body"):
            yield self.list
            yield self.bar
        yield self.hint

    def on_mount(self) -> None:
        self.call_after_refresh(self._start)

    def _start(self) -> None:
        line = self.input
        line._cursor_pos = len(line.data)
        line.refresh()
        self.started = True
        self.refilter()

    def set_files(self, files: list[str | Item]) -> None:
        """The folder's files, once read (``files`` None at the start): Go to file lists them."""
        self.files = [f if isinstance(f, Item) else file_item(f) for f in files]
        known = {f.value for f in self.files}
        self.recent_files = [f for f in self._open_files if f in known]
        self.files_ready = True
        if self.started and self.is_attached:
            self.refilter()

    @property
    def list_ready(self) -> bool:
        """The list holds what the line asks for: an Enter acts on it."""
        return self.started and (self.commands_mode or self.files_ready)

    # ------------------------------------------------------------ the list
    def candidates(self) -> list[Item]:
        """What the list holds before anything is typed: the recent ones first."""
        if self.commands_mode:
            recent = history.entries(RECENT_COMMANDS)
            order = {text: n for n, text in enumerate(recent)}
            return sorted(self.commands, key=lambda c: order.get(c.text, len(order)))
        recent = {f: n for n, f in enumerate(self.recent_files)}
        return sorted(self.files, key=lambda f: recent.get(f.value, len(recent)))

    def refilter(self) -> None:
        commands = self.commands_mode
        query = self.input.data[len(COMMANDS_PREFIX):] if commands else self.input.data
        self.title = _(COMMANDS_TITLE) if commands else _(FILES_TITLE)
        if not commands and not self.files_ready:
            self.shown = []
            self.list.show([])
            self.hint.update(_(READING_HINT))
            return
        items = self.candidates()
        self.shown = rank(query, items) if query.strip() else items[:MAX_SHOWN]
        self.list.show(self.shown)
        if self.shown:
            self.hint.update(_(COMMANDS_HINT) if commands else _(FILES_HINT))
        else:
            self.hint.update(_('No command matches') if commands else _('No file matches'))
        if self.enter_waiting and self.list_ready:
            self.enter_waiting = False
            self.accept(self.list.focused)

    def on_input_line_changed(self, message: InputLine.Changed) -> None:
        message.stop()
        self.refilter()

    # -------------------------------------------------------------- accept
    def accept(self, index: int) -> None:
        if 0 <= index < len(self.shown):
            self.chosen = self.shown[index]
            if self.commands_mode:
                history.add(RECENT_COMMANDS, self.chosen.text)
            self.end_modal(Command.OK)

    def on_key(self, event: events.Key) -> None:
        if event.key in ("up", "down", "pageup", "pagedown") and self.input.has_focus:
            event.stop()
            event.prevent_default()
            self.list.tv_handle_key(event)  # the bar moves, the keys stay in the line
        elif event.key == "enter":
            event.stop()
            event.prevent_default()
            if self.list_ready:
                self.accept(self.list.focused)
            else:
                self.enter_waiting = True  # acted on when the list is filled (refilter)
        elif self.list.has_focus and event.character and event.character.isprintable() and len(event.character) == 1:
            event.stop()
            event.prevent_default()
            self.input.tv_select_self()
            self.input.focus()
            self.input.tv_handle_key(event)  # typing in the list goes on in the line


class PaletteMixin:
    """Go to file and the command palette, mixed into a ``DesktopApp``: ``await self.palette()`` (or
    ``palette(commands=True)``) from a worker, or ``palette_command(command)`` for ``PALETTE_COMMANDS``.

    The hooks below have defaults; an application overrides the ones that differ."""

    # ------------------------------------------------------------- hooks
    def palette_root(self) -> Path | None:
        """The folder whose files Go to file lists: the application's ``folder`` by default (None: no files)."""
        return getattr(self, "folder", None)

    def palette_items(self, *, commands: bool) -> list[Item]:
        """The items of a mode: the menu bar's entries for the commands; the folder's files (``file_item``) for
        Go to file, none without a folder. The files are read in a thread (``palette``): an override reads
        what it needs there, and touches no widget."""
        if commands:
            bar = getattr(self, "menu_bar", None)
            menu = bar.menu if bar is not None else self.init_menu_bar()  # type: ignore[attr-defined]
            if menu is not None and hasattr(self, "apply_command_state"):
                self.apply_command_state(menu)  # what cannot run now is greyed, so left out
            found = menu_items(menu) if menu is not None else []
            return found + self._commands_off_the_menu({item.value[0] for item in found}, menu)
        root = self.palette_root()
        return [file_item(f) for f in project_files(workspace.path(root).resolve())] if root is not None else []

    def _commands_off_the_menu(self, listed: set, menu: Menu | None) -> list[Item]:
        """The application's ``COMMAND_DEFS`` that no menu holds (a key only) and that can run now."""
        defs = getattr(self, "command_defs", None)
        if defs is None:
            return []
        in_menu = _menu_commands(menu) if menu is not None else set()
        found = []
        for d in defs().values():
            if int(d.command) in in_menu or int(d.command) in listed or not self.command_enabled(d.command):
                continue
            found.append(Item(d.plain_title, (d.command, None), key=key_label(self.command_key(d.command))))
        return found

    def palette_recent_files(self) -> list[str]:
        """The files open in windows (those with a ``path``) inside the folder, relative to it, the one on top
        first: Go to file shows them first."""
        root = self.palette_root()
        if root is None:
            return []
        root = workspace.path(root).resolve()
        found = []
        for window in reversed(self.windows()):  # type: ignore[attr-defined]
            path = getattr(window, "path", None)
            path = workspace.path(path).resolve() if path is not None else None
            if path is not None and path.is_relative_to(root):
                found.append(path.relative_to(root).as_posix())
        return found

    async def palette_open(self, path: Path) -> None:
        """Open a file chosen in Go to file: the application's ``open_file(path)`` (awaited when it is a
        coroutine) by default."""
        opened = self.open_file(path)  # type: ignore[attr-defined]
        if inspect.isawaitable(opened):
            await opened

    async def palette_run(self, item: Item) -> None:
        """What a chosen item does: a command is posted as if chosen in the menu; a file goes to
        ``palette_open`` with its full path."""
        value = item.value
        if isinstance(value, tuple):
            command, param = value
            self.post_message(CommandMessage(command, info=param))  # type: ignore[attr-defined]
        else:
            await self.palette_open(workspace.path(self.palette_root()).resolve() / value)

    # ------------------------------------------------------------- the commands
    async def palette(self, *, commands: bool = False) -> None:
        """Go to file (``commands``: the command palette). Call from a worker.

        The dialog opens at once: the files (``palette_items(commands=False)``, a listing of the folder) are read
        in a thread meanwhile, and Go to file lists them when they are there."""
        dialog = PaletteDialog(None, self.palette_items(commands=True), recent_files=self.palette_recent_files(),
                               text=COMMANDS_PREFIX if commands else "")
        reading = asyncio.ensure_future(self._palette_read_files(dialog))
        try:
            answer = await self.run_dialog(dialog)  # type: ignore[attr-defined]
        finally:
            reading.cancel()  # a listing still running in its thread ends there, unused
        if answer != Command.OK or dialog.chosen is None:
            return
        await self.palette_run(dialog.chosen)

    async def _palette_read_files(self, dialog: PaletteDialog) -> None:
        try:
            files = await asyncio.to_thread(self.palette_items, commands=False)
        except OSError:  # the folder went away meanwhile
            files = []
        dialog.set_files(files)

    async def palette_command(self, command: int) -> bool:
        """Run one of ``PALETTE_COMMANDS`` (from a worker); False for another command."""
        if command not in PALETTE_COMMANDS:
            return False
        await self.palette(commands=command == CM_COMMANDS)
        return True
