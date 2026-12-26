# SPDX-License-Identifier: GPL-3.0-or-later
"""The console's view and window, and the mixin that opens local consoles (docs/console.md, 4.5 and 5).

- ``ConsoleView`` draws an emulator's cells and turns Textual's keys, mouse and pastes into calls to a
  ``ConsoleSession``. It knows no engine and no channel: it gets its session from ``session_factory(cols, rows)``,
  called once it knows its size, so the program starts with the right one.
- ``ConsoleWindow`` is a desktop window holding one view; closing it always closes the session.
- ``ConsoleMixin`` gives a ``DesktopApp`` a New console command (``CM_NEW_CONSOLE``) that opens the user's shell
  in a local console, with hooks for what runs and where. In web mode it is offered only when the application
  sets ``CONSOLE_IN_WEB`` (docs/console.md, 6.1: whoever has the browser's session has a shell).

Keys: every key goes to the program but the desktop key (``ConsoleView.DESKTOP_KEY``, Ctrl+] by default), which
gives the keyboard back to the desktop (F10, the menus, Alt+number) until the console is clicked or focused again.
Shift+PageUp and Shift+PageDown scroll the history; the wheel scrolls it too, unless the program asked for the
mouse. With Shift, the mouse always selects; a selection is copied to the clipboard when the button is released.
"""

from __future__ import annotations

import asyncio
import os
import textwrap
from collections.abc import Awaitable, Callable, Mapping, Sequence
from pathlib import Path

from rich.color import Color
from rich.segment import Segment
from rich.style import Style as RichStyle
from textual import events
from textual.app import ComposeResult
from textual.geometry import Region
from textual.message import Message
from textual.strip import Strip
from textual.widget import Widget
from textual_vision.constants import Command
from textual_vision.menus import MenuItem

from turboframe.console.emulator import Cell, Style
from turboframe.console.session import ConsoleSession
from turboframe.console.vt import Answers
from turboframe.i18n import _
from turboframe.ui import themes
from turboframe.ui.desktop import FRAMEWORK_COMMANDS
from turboframe.ui.dialogs import confirm
from turboframe.ui.windows import TVWindow

__all__ = ["CM_NEW_CONSOLE", "ConsoleMixin", "ConsoleView", "ConsoleWindow", "SessionFactory", "local_session"]

CM_NEW_CONSOLE = FRAMEWORK_COMMANDS[51]

SessionFactory = Callable[[int, int], Awaitable[ConsoleSession]]
MAX_EARLY = 256  # keys kept while the program starts


def local_session(argv: Sequence[str] | None = None, *, cwd: str | Path | None = None,
                  env: Mapping[str, str] | None = None, scrollback: int = 1000) -> SessionFactory:
    """A session factory for a local program (``console.local``) on pyavt (``console.avt``): both come with the
    ``console`` extra, and are imported only when the console opens."""

    async def factory(cols: int, rows: int) -> ConsoleSession:
        from turboframe.console.avt import AvtEmulator
        from turboframe.console.local import open_local

        channel = await open_local(argv, cwd=cwd, env=env, cols=cols, rows=rows)
        return ConsoleSession(channel, AvtEmulator(cols, rows, scrollback))

    return factory


def _rgb(hex_colour: str) -> tuple[int, int, int]:
    return int(hex_colour[1:3], 16), int(hex_colour[3:5], 16), int(hex_colour[5:7], 16)


class ConsoleView(Widget, can_focus=True):
    """A terminal's screen in a widget: the cells of a session's emulator, and the user's input for its program."""

    DESKTOP_KEY = "ctrl+right_square_bracket"
    DEFAULT_CSS = """
    ConsoleView { width: 1fr; height: 1fr; background: $tf-console-bg; color: $tf-console-text; }
    """

    class Ended(Message):
        """The program ended: its ``status`` (None when unknown) and the channel's ``failure``, if any."""

        def __init__(self, view: ConsoleView, status: int | None, failure: str | None) -> None:
            super().__init__()
            self.view, self.status, self.failure = view, status, failure

    class Release(Message):
        """The user pressed the desktop key: the keyboard goes back to the desktop."""

        def __init__(self, view: ConsoleView) -> None:
            super().__init__()
            self.view = view

    def __init__(self, session_factory: SessionFactory, **kwargs) -> None:
        super().__init__(**kwargs)
        self.session_factory = session_factory
        self.session: ConsoleSession | None = None
        self.ended = False
        self.released = False
        self.back = 0  # rows scrolled into the history
        self._starting = False
        self._styles: dict[tuple[str, bool, Style], RichStyle] = {}
        self._anchor: tuple[int, int] | None = None  # the selection: (line, column) in the whole buffer
        self._point: tuple[int, int] | None = None
        self._selecting = False
        self._mouse_down = False
        self._cursor_drawn: int | None = None  # the row the cursor was last drawn on
        self._not_started: str | None = None  # why the program could not start, drawn in the view
        self._early: list[tuple[str, str | None]] = []  # keys typed before the program started: sent once it has

    # ---------------------------------------------------------------- the session
    def on_resize(self, event: events.Resize) -> None:
        cols, rows = self.size.width, self.size.height
        if cols < 1 or rows < 1:
            return
        if self.session is None:
            if not self._starting:
                self._starting = True
                self.run_worker(self._run(cols, rows), group="console", exit_on_error=False)
            return
        self.session.resize(cols, rows)
        self.back = min(self.back, self.session.emulator.history_size())
        self.refresh()

    async def _run(self, cols: int, rows: int) -> None:
        try:
            session = await self.session_factory(cols, rows)
        except Exception as error:  # the program could not start: said in the view, which stays
            self.ended = True
            failure = str(error) or type(error).__name__
            self._not_started = _("The program could not start: {failure}").format(failure=failure)
            self.post_message(self.Ended(self, None, failure))
            self.refresh()
            return
        palette = themes.current()
        session.adapter.answers = Answers(foreground=_rgb(palette.colour("console-text")),
                                          background=_rgb(palette.colour("console-bg")))
        if (session.emulator.cols, session.emulator.rows) != (self.size.width, self.size.height) and self.size.width:
            session.resize(self.size.width, self.size.height)
        self.session = session
        session.foreground = self.has_focus
        early, self._early = self._early, []
        for key, character in early:
            session.send_key(key, character)
        self.refresh()
        status = await session.run(self._changed)
        self.ended = True
        self._say_ended(status, session.failure)
        self.post_message(self.Ended(self, status, session.failure))

    def _say_ended(self, status: int | None, failure: str | None) -> None:
        if self.session is None:
            return
        if failure:
            text = _("The connection ended: {failure}").format(failure=failure)
        elif status is None:
            text = _("The program ended.")
        else:
            text = _("The program ended with status {status}.").format(status=status)
        self.session.emulator.feed(b"\r\n\x1b[0;7m " + text.encode() + b" \x1b[0m")
        self.back = 0
        self.refresh()

    def _changed(self, rows: set[int]) -> None:
        if not self.is_attached:
            return
        if self.back:
            self.back = 0  # new output: back to the bottom
            self.refresh()
            return
        width = self.size.width
        # the cursor may move without its row changing (an arrow key, a line ended): the row it left and the one
        # it is on are drawn again, or the old cursor stays on the screen
        rows = set(rows)
        if self._cursor_drawn is not None:
            rows.add(self._cursor_drawn)
        if self.session is not None:
            rows.add(self.session.emulator.cursor.row)
        for row in rows:
            self.refresh(Region(0, row, width, 1))

    async def close_session(self) -> None:
        """End the program (idempotent)."""
        if self.session is not None:
            await self.session.close()

    def on_unmount(self) -> None:
        if self.session is not None and not self.session.closed:
            asyncio.ensure_future(self.session.close())

    # ---------------------------------------------------------------- drawing
    def _rich(self, style: Style, selected: bool) -> RichStyle:
        palette = themes.current()
        key = (palette.name + ("16" if themes.ansi16() else ""), selected, style)
        found = self._styles.get(key)
        if found is not None:
            return found
        fg, bg = self._colour(palette, style.fg, "console-text"), self._colour(palette, style.bg, "console-bg")
        if style.inverse:
            fg, bg = bg, fg
        if selected:
            fg, bg = Color.parse(palette.colour("console-selection")), Color.parse(palette.colour("console-selection-bg"))
        found = RichStyle(color=fg, bgcolor=bg, bold=style.bold or None, dim=style.faint or None,
                          italic=style.italic or None, underline=style.underline or None, strike=style.strike or None)
        if len(self._styles) > 4096:
            self._styles.clear()
        self._styles[key] = found
        return found

    @staticmethod
    def _colour(palette: themes.Palette, colour, default: str) -> Color:
        if colour is None:
            return Color.parse(palette.colour(default))
        if isinstance(colour, int):
            if colour < 16:
                return Color.parse(palette.colour(themes.UI_ROLES[-16 + colour]))
            return Color.from_ansi(colour)
        return Color.from_rgb(*colour)

    def render_line(self, y: int) -> Strip:
        width = self.size.width
        session = self.session
        if session is None and self._not_started:
            lines = textwrap.wrap(self._not_started, max(width - 2, 10))
            if y < len(lines):
                said = self._rich(Style(), False) + RichStyle(reverse=True)
                return Strip([Segment(f" {lines[y]} ", said)]).adjust_cell_length(width, self._rich(Style(), False))
        if session is None or y >= session.emulator.rows:
            return Strip([Segment(" " * width, self._rich(Style(), False))], width)
        emulator = session.emulator
        row: Sequence[Cell] = emulator.row(y, self.back)
        cursor = emulator.cursor
        show_cursor = cursor.visible and self.back == 0 and cursor.row == y and self.has_focus and not self.ended
        if show_cursor:
            self._cursor_drawn = y
        line = emulator.history_size() - self.back + y
        selected = self._selected_columns(line, len(row))
        segments: list[Segment] = []
        run, run_style = [], None
        for x, cell in enumerate(row):
            if cell.width == 0:
                continue
            style = self._rich(cell.style, selected is not None and selected[0] <= x < selected[1])
            if show_cursor and x == cursor.col:
                style = style + RichStyle(reverse=True)
            if style is not run_style and run:
                segments.append(Segment("".join(run), run_style))
                run = []
            run_style = style
            run.append(cell.char or " ")
        if run:
            segments.append(Segment("".join(run), run_style))
        return Strip(segments).adjust_cell_length(width, self._rich(Style(), False))

    # ---------------------------------------------------------------- keys
    def on_focus(self) -> None:
        self.released = False
        if self.session is not None:
            self.session.foreground = True  # this console's output first (docs/console.md, 4.4)
        self.refresh()

    def on_blur(self) -> None:
        if self.session is not None:
            self.session.foreground = False
        self.refresh()

    def on_key(self, event: events.Key) -> None:
        if self.released:
            return  # the desktop has the keyboard
        if event.key == self.DESKTOP_KEY:
            event.stop()
            event.prevent_default()
            self.released = True
            hint = getattr(self.app, "hint", None)
            if callable(hint):
                hint(_("The keyboard is the desktop's: click the console to type in it again."))
            self.post_message(self.Release(self))
            return
        if event.key in ("shift+pageup", "shift+pagedown"):
            event.stop()
            event.prevent_default()
            self.scroll_history(self.size.height // 2 * (1 if event.key == "shift+pageup" else -1))
            return
        event.stop()
        event.prevent_default()
        if event.key == "ctrl+@" and self._windows_console():
            return  # Textual's Windows driver reports Shift and Ctrl pressed alone as NUL: not a key
        if self.session is None and not self.ended:
            if len(self._early) < MAX_EARLY:
                self._early.append((event.key, event.character))
            return
        if self.session is None or self.ended:
            return
        if self.back:
            self.back = 0
            self.refresh()
        self.session.send_key(event.key, event.character)

    def _windows_console(self) -> bool:
        """Whether the application reads a Windows console (Textual's Windows driver), not a terminal or a page."""
        return type(getattr(self.app, "_driver", None)).__name__ == "WindowsDriver"

    def scroll_history(self, rows: int) -> None:
        """Look ``rows`` further into the history (negative: towards the bottom)."""
        if self.session is None:
            return
        emulator = self.session.emulator
        limit = 0 if emulator.alternate_screen else emulator.history_size()
        back = max(0, min(self.back + rows, limit))
        if back != self.back:
            self.back = back
            self.refresh()

    # ---------------------------------------------------------------- paste
    async def confirm_paste(self, text: str) -> bool:
        """Ask before a paste that would press Enter by itself; awaited before anything is sent."""
        lines = text.replace("\r\n", "\n").count("\n") + 1
        question = confirm(_("Paste"), _("Paste {n} lines into the console? They run as if typed.").format(n=lines))
        run_dialog = getattr(self.app, "run_dialog", None)
        if run_dialog is None:
            return False
        return await run_dialog(question) == Command.YES

    def on_paste(self, event: events.Paste) -> None:
        event.stop()
        event.prevent_default()
        if self.session is None or self.ended or not event.text:
            return
        self.run_worker(self._paste(event.text), group="console-paste", exit_on_error=False)

    async def _paste(self, text: str) -> None:
        session = self.session
        if session is None:
            return
        if session.paste_runs(text) and not await self.confirm_paste(text):
            return
        if not session.send_paste(text):
            self.notify(_("The paste is too large for the console: nothing was sent."), severity="warning")

    # ---------------------------------------------------------------- mouse
    def _to_program(self, event: events.MouseEvent) -> bool:
        return self.session is not None and not self.ended and self.session.wants_mouse and not event.shift

    def _mods(self, event: events.MouseEvent) -> dict[str, bool]:
        return {"shift": event.shift, "alt": event.meta, "ctrl": event.ctrl}

    def on_mouse_down(self, event: events.MouseDown) -> None:
        if not self.has_focus:
            self.focus()
        self.released = False
        self._mouse_down = True
        self.capture_mouse()  # a release outside the window still comes here
        if self._to_program(event):
            event.stop()
            self.session.send_mouse("down", event.button, event.x, event.y, **self._mods(event))
            return
        event.stop()
        line = self._line_at(event.y)
        self._anchor = self._point = (line, event.x)
        self._selecting = True
        self.refresh()

    def on_mouse_move(self, event: events.MouseMove) -> None:
        if self._selecting and self._mouse_down:
            if event.y < 0:
                self.scroll_history(1)
            elif event.y >= self.size.height:
                self.scroll_history(-1)
            y = max(0, min(event.y, self.size.height - 1))
            self._point = (self._line_at(y), max(0, min(event.x, self.size.width)))
            self.refresh()
        elif self._to_program(event):
            button = event.button if self._mouse_down else 0
            self.session.send_mouse("move", button, max(0, event.x), max(0, event.y), **self._mods(event))

    def on_mouse_up(self, event: events.MouseUp) -> None:
        self._mouse_down = False
        self.release_mouse()
        if self._selecting:
            self._selecting = False
            text = self.selected_text()
            if text:
                self.app.copy_to_clipboard(text)
            else:
                self._anchor = self._point = None
            self.refresh()
            return
        if self._to_program(event):
            self.session.send_mouse("up", event.button, max(0, event.x), max(0, event.y), **self._mods(event))

    def on_mouse_scroll_up(self, event: events.MouseScrollUp) -> None:
        event.stop()
        if self._to_program(event):
            self.session.send_mouse("wheel_up", 0, event.x, event.y, **self._mods(event))
        else:
            self.scroll_history(3)

    def on_mouse_scroll_down(self, event: events.MouseScrollDown) -> None:
        event.stop()
        if self._to_program(event):
            self.session.send_mouse("wheel_down", 0, event.x, event.y, **self._mods(event))
        else:
            self.scroll_history(-3)

    # ---------------------------------------------------------------- selection
    def _line_at(self, y: int) -> int:
        if self.session is None:
            return y
        return self.session.emulator.history_size() - self.back + y

    def _span(self) -> tuple[tuple[int, int], tuple[int, int]] | None:
        if self._anchor is None or self._point is None or self._anchor == self._point:
            return None
        return min(self._anchor, self._point), max(self._anchor, self._point)

    def _selected_columns(self, line: int, width: int) -> tuple[int, int] | None:
        span = self._span()
        if span is None:
            return None
        (first, start), (last, end) = span
        if not first <= line <= last:
            return None
        return (start if line == first else 0, end if line == last else width)

    def selected_text(self) -> str:
        """The selected text, a line per row, trailing spaces removed."""
        span = self._span()
        if span is None or self.session is None:
            return ""
        emulator = self.session.emulator
        (first, start), (last, end) = span
        history = emulator.history_size()
        lines = []
        for line in range(first, last + 1):
            back = max(0, history - line)  # the row of that line, at the top of the view
            index = line - (history - back)
            if not 0 <= index < emulator.rows:
                continue
            row = emulator.row(index, back)
            text = "".join(c.char for c in row if c.width)
            lines.append(text[start if line == first else 0:end if line == last else len(text)].rstrip())
        return "\n".join(lines)


class ConsoleWindow(TVWindow):
    """A desktop window with one console. Closing it closes the session; ``close_when_ended`` closes it when the
    program ends (else it stays, to read, saying how the program ended)."""

    def __init__(self, title: str, session_factory: SessionFactory, *, close_when_ended: bool = False,
                 **kwargs) -> None:
        super().__init__(title, **kwargs)
        self.view = ConsoleView(session_factory)
        self.close_when_ended = close_when_ended

    def compose_content(self) -> ComposeResult:
        yield self.view

    def on_console_view_ended(self, message: ConsoleView.Ended) -> None:
        if self.close_when_ended:
            self.call_after_refresh(self.close)


class ConsoleMixin:
    """Local consoles, mixed into a ``DesktopApp``: the menu entry of ``console_menu_items()``, and
    ``console_command(command)`` from the application's command worker (or ``await self.open_console()``).

    The hooks have defaults: the user's shell, in the application's ``folder``, with the application's
    environment; the window placed where the desktop puts a new one."""

    CONSOLE_IN_WEB = False
    """Offer the New console command in web mode too: whoever has the browser's session has a shell on this
    machine, as this user (docs/console.md, 6.1)."""

    # ------------------------------------------------------------- hooks
    def console_argv(self) -> list[str] | None:
        """What a new console runs: None for the user's shell (``console.local.default_shell``)."""
        return None

    def console_cwd(self) -> Path | None:
        """Where it runs: the application's ``folder`` by default."""
        return getattr(self, "folder", None)

    def console_env(self) -> Mapping[str, str] | None:
        """Its environment: None for the application's own."""
        return None

    def console_title(self) -> str:
        return _("Console")

    def place_console(self, window: ConsoleWindow) -> None:
        """Put a new console window on the desktop (an application places it as it likes)."""
        self.insert_window(window)  # type: ignore[attr-defined]

    # ------------------------------------------------------------- the command
    def console_offered(self) -> bool:
        """Whether New console is offered: always natively; in web mode only with ``CONSOLE_IN_WEB``; in a hosted
        session also only when it may run programs (docs/multiuser-web.md, 9), whatever ``CONSOLE_IN_WEB`` says."""
        from turboframe import hosting
        from turboframe.web import WEB_CHILD_ENV

        if not hosting.programs_allowed():
            return False
        return self.CONSOLE_IN_WEB or not os.environ.get(WEB_CHILD_ENV)

    def console_menu_items(self) -> list[MenuItem]:
        """The menu entry, or nothing where the console is not offered."""
        return [MenuItem(_("New ~c~onsole"), CM_NEW_CONSOLE)] if self.console_offered() else []

    async def open_console(self, title: str | None = None) -> ConsoleWindow | None:
        """A new console running ``console_argv()``; None where the console is not offered."""
        if not self.console_offered():
            return None
        factory = local_session(self.console_argv(), cwd=self.console_cwd(), env=self.console_env())
        window = ConsoleWindow(title or self.console_title(), factory,
                               number=self.free_number())  # type: ignore[attr-defined]
        self.place_console(window)
        self.raise_window(window)  # type: ignore[attr-defined]
        self.call_after_refresh(window.view.focus)  # type: ignore[attr-defined]
        return window

    async def console_command(self, command: int) -> bool:
        """Run ``CM_NEW_CONSOLE`` (from a worker); False for another command."""
        if command != CM_NEW_CONSOLE:
            return False
        await self.open_console()
        return True
