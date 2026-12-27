# SPDX-License-Identifier: GPL-3.0-or-later
"""The console's view, window and mixin (docs/console.md, 4.5, 5 and 10.3), with Textual's Pilot, FakeChannel
and the adapter's small emulator (no process, no engine)."""

from __future__ import annotations

import pytest
from test_console_vt import TinyEmulator
from textual import events, work
from textual_vision.constants import Command
from textual_vision.menus import Menu, SubMenu
from textual_vision.status_line import StatusDef, StatusItem

from turboframe import i18n
from turboframe.console.channel import FakeChannel
from turboframe.console.emulator import Style
from turboframe.console.session import ConsoleSession
from turboframe.testing import dialog_ready, wait_for
from turboframe.ui import themes
from turboframe.ui.app import DesktopApp
from turboframe.ui.console import CM_NEW_CONSOLE, ConsoleMixin, ConsoleView, ConsoleWindow
from turboframe.web import WEB_CHILD_ENV

SIZE = (80, 24)


class Desk(ConsoleMixin, DesktopApp):
    def __init__(self) -> None:
        super().__init__()
        self.channels: list[FakeChannel] = []
        self.ended: list[ConsoleView.Ended] = []
        self.released = 0
        self.copied: list[str] = []

    def init_menu_bar(self):
        return Menu([SubMenu("~F~ile", *self.console_menu_items())])

    def init_status_line(self):
        return [StatusDef(0, 0xFFFF, [StatusItem("~Alt+X~ Exit", "alt+x", Command.QUIT)])]

    async def fake(self, cols: int, rows: int) -> ConsoleSession:
        channel = FakeChannel(max_pending=64)
        self.channels.append(channel)
        return ConsoleSession(channel, TinyEmulator(cols, rows), fps=50)

    def open_fake(self, **options) -> ConsoleWindow:
        window = ConsoleWindow("Fake", self.fake, number=1, **options)
        self.insert_window(window)
        window.styles.width, window.styles.height = 42, 12
        self.call_after_refresh(window.view.focus)
        return window

    def on_console_view_ended(self, message: ConsoleView.Ended) -> None:
        self.ended.append(message)

    def on_console_view_release(self, message: ConsoleView.Release) -> None:
        self.released += 1

    def copy_to_clipboard(self, text: str) -> None:
        self.copied.append(text)

    @work
    async def new_console(self) -> None:
        await self.console_command(CM_NEW_CONSOLE)


async def opened(pilot, app: Desk, **options) -> tuple[ConsoleWindow, FakeChannel]:
    window = app.open_fake(**options)
    await wait_for(pilot, lambda: app.channels and window.view.session is not None and window.view.has_focus,
                   what="the console to start, focused")
    return window, app.channels[-1]


def screen_text(view: ConsoleView) -> str:
    return "\n".join(view.render_line(y).text.rstrip() for y in range(view.size.height))


async def test_the_program_starts_with_the_view_size_and_its_output_is_drawn():
    app = Desk()
    async with app.run_test(size=SIZE) as pilot:
        window, channel = await opened(pilot, app)
        view = window.view
        emulator = view.session.emulator
        assert (emulator.cols, emulator.rows) == (view.size.width, view.size.height) > (10, 5)
        channel.give(b"hello \x1b[31mred\x1b[0m")
        await wait_for(pilot, lambda: "hello red" in screen_text(view), what="the output")
        palette = themes.current()  # colours 0 to 15 are the theme's; the default ones too
        assert view._rich(Style(fg=1), False).color.triplet.hex.upper() == palette.colour("console-red").upper()
        assert view._rich(Style(fg=9, bg=None), False).bgcolor.triplet.hex.upper() == palette.colour("console-bg").upper()
        assert view._rich(Style(fg=(1, 2, 3)), False).color.triplet.hex == "#010203"


async def test_the_focused_console_is_the_one_whose_output_goes_first():
    app = Desk()
    async with app.run_test(size=SIZE) as pilot:
        first, _ = await opened(pilot, app)
        assert first.view.session.foreground
        second, _ = await opened(pilot, app)
        await wait_for(pilot, lambda: second.view.session.foreground and not first.view.session.foreground,
                       what="the focus to move to the second console")


async def test_keys_go_to_the_program_and_the_desktop_key_gives_the_keyboard_back():
    app = Desk()
    async with app.run_test(size=SIZE) as pilot:
        window, channel = await opened(pilot, app)
        await pilot.press("l", "s", "enter", "up", "ctrl+c", "f10", "tab")
        await wait_for(pilot, lambda: channel.sent == b"ls\r\x1b[A\x03\x1b[21~\t", what="the keys")
        await pilot.press("ctrl+right_square_bracket")
        await wait_for(pilot, lambda: app.released == 1, what="the release")
        await pilot.press("x")
        assert channel.sent.endswith(b"\t") and window.view.released
        await pilot.click(window.view)
        await pilot.press("y")
        await wait_for(pilot, lambda: channel.sent.endswith(b"y"), what="the console to take keys again")


async def test_a_paste_with_a_line_break_asks_first_and_a_bracketed_one_does_not():
    app = Desk()
    async with app.run_test(size=SIZE) as pilot:
        window, channel = await opened(pilot, app)
        window.view.post_message(events.Paste("echo 1\necho 2"))
        await wait_for(pilot, lambda: dialog_ready(app), what="the question")
        assert channel.sent == b""  # nothing before the answer
        await pilot.press("n")
        await wait_for(pilot, lambda: not app.dialog_open(), what="the answer")
        assert channel.sent == b""
        channel.give(b"\x1b[?2004h")
        await wait_for(pilot, lambda: 2004 in window.view.session.adapter.modes, what="bracketed paste")
        window.view.post_message(events.Paste("a\nb"))
        await wait_for(pilot, lambda: channel.sent == b"\x1b[200~a\rb\x1b[201~", what="the paste")


async def test_a_paste_too_large_is_refused_whole_and_said():
    app = Desk()
    async with app.run_test(size=SIZE) as pilot:
        window, channel = await opened(pilot, app)
        window.view.post_message(events.Paste("x" * 100))  # the fake holds 64
        await wait_for(pilot, lambda: any("too large" in n.message for n in app._notifications), what="the notice")
        assert channel.sent == b""


async def test_the_mouse_goes_to_the_program_when_it_asks_and_otherwise_selects_and_copies():
    app = Desk()
    async with app.run_test(size=SIZE) as pilot:
        window, channel = await opened(pilot, app)
        view = window.view
        channel.give(b"first line\r\nsecond")
        await wait_for(pilot, lambda: "second" in screen_text(view), what="the output")
        await pilot.mouse_down(view, offset=(0, 0))
        await pilot.hover(view, offset=(5, 0))
        await pilot.mouse_up(view, offset=(5, 0))
        await wait_for(pilot, lambda: app.copied == ["first"], what="the copy")
        assert view.selected_text() == "first" and channel.sent == b""
        channel.give(b"\x1b[?1000;1006h")
        await wait_for(pilot, lambda: view.session.wants_mouse, what="the mouse mode")
        await pilot.click(view, offset=(2, 1))
        await wait_for(pilot, lambda: b"\x1b[<0;3;2M" in channel.sent and b"\x1b[<0;3;2m" in channel.sent,
                       what="the click")
        sent = channel.sent
        await pilot.click(view, offset=(2, 1), shift=True)  # with Shift, the mouse selects
        await pilot.pause(0.1)
        assert channel.sent == sent


async def test_the_history_scrolls_and_new_output_returns_to_the_bottom():
    class Tall(TinyEmulator):
        """With a history, as an engine has."""

        def __init__(self, cols, rows) -> None:
            super().__init__(cols, rows)
            self.old = [[*f"old {i}".ljust(cols)] for i in range(30)]

        def history_size(self) -> int:
            return len(self.old)

        def row(self, index: int, back: int = 0):
            from turboframe.console.emulator import Cell

            if back and index < back:
                return [Cell(c) for c in self.old[len(self.old) - back + index]]
            return super().row(index - back if back else index)

    app = Desk()

    async def tall(cols, rows):
        channel = FakeChannel()
        app.channels.append(channel)
        return ConsoleSession(channel, Tall(cols, rows), fps=50)

    async with app.run_test(size=SIZE) as pilot:
        window = ConsoleWindow("Tall", tall, number=1)
        app.insert_window(window)
        await wait_for(pilot, lambda: window.view.session is not None, what="the console")
        window.view.focus()
        await pilot.press("shift+pageup")
        await wait_for(pilot, lambda: window.view.back > 0, what="the history")
        assert "old" in screen_text(window.view) and app.channels[-1].sent == b""
        app.channels[-1].give(b"new")
        await wait_for(pilot, lambda: window.view.back == 0, what="back to the bottom")


async def test_a_program_that_ends_is_said_and_the_window_stays_or_closes():
    app = Desk()
    async with app.run_test(size=SIZE) as pilot:
        window, channel = await opened(pilot, app)
        channel.end(5)
        await wait_for(pilot, lambda: app.ended, what="the end")
        assert app.ended[0].status == 5 and "status 5" in screen_text(window.view)
        assert window in app.windows()
        closing, channel = await opened(pilot, app, close_when_ended=True)
        channel.fail("connection lost")
        await wait_for(pilot, lambda: closing not in app.windows(), what="the window to close")
        assert closing.view.session.failure == "connection lost"  # the window may go before Ended reaches the app


async def test_closing_the_window_closes_the_session():
    app = Desk()
    async with app.run_test(size=SIZE) as pilot:
        window, channel = await opened(pilot, app)
        window.close()
        await wait_for(pilot, lambda: channel.closed, what="the channel to close")


async def test_a_program_that_cannot_start_is_said():
    app = Desk()

    async def broken(cols, rows):
        raise FileNotFoundError("no such program: nope")

    async with app.run_test(size=SIZE) as pilot:
        window = ConsoleWindow("Broken", broken, number=1)
        app.insert_window(window)
        await wait_for(pilot, lambda: app.ended, what="the failure")
        assert "nope" in app.ended[0].failure and window.view.session is None
        said = " ".join(line.strip() for line in screen_text(window.view).split("\n") if line.strip())
        assert "The program could not start: no such program: nope" in said


async def test_the_mixin_offers_a_console_natively_and_in_web_mode_only_when_asked(monkeypatch):
    app = Desk()
    assert [item.command for item in app.console_menu_items()] == [CM_NEW_CONSOLE]
    assert await app.console_command(Command.OK) is False
    monkeypatch.setenv(WEB_CHILD_ENV, "1")
    assert app.console_menu_items() == [] and not app.console_offered()
    assert await app.open_console() is None
    monkeypatch.setattr(Desk, "CONSOLE_IN_WEB", True)
    assert app.console_offered()
    monkeypatch.delenv(WEB_CHILD_ENV)
    assert app.console_cwd() is None and app.console_argv() is None and app.console_env() is None


async def test_the_mixin_opens_the_programs_it_is_told(monkeypatch, tmp_path):
    pytest.importorskip("avt", reason="the console extra (pyavt) is not installed")
    import sys

    class Python(Desk):
        folder = tmp_path

        def console_argv(self):
            return [sys.executable, "-c", "import os; print('in', os.path.basename(os.getcwd())); input()"]

    app = Python()
    async with app.run_test(size=SIZE) as pilot:
        app.new_console()
        await wait_for(pilot, lambda: [w for w in app.windows() if isinstance(w, ConsoleWindow)], what="the window")
        window = [w for w in app.windows() if isinstance(w, ConsoleWindow)][0]
        await wait_for(pilot, lambda: f"in {tmp_path.name}" in screen_text(window.view), timeout=20,
                       what="the program's output")
        assert window.title == "Console"
        window.close()
        await wait_for(pilot, lambda: window.view.session.closed, what="the session to close")


def test_the_texts_are_in_spanish():
    i18n.use("es")
    try:
        from turboframe.i18n import _

        for text in ("Console", "New ~c~onsole", "The program ended.", "The program ended with status {status}.",
                     "The connection ended: {failure}", "The program could not start: {failure}", "Paste",
                     "Paste {n} lines into the console? They run as if typed.",
                     "The paste is too large for the console: nothing was sent.",
                     "The keyboard is the desktop's: click the console to type in it again."):
            assert _(text) != text, text
    finally:
        i18n.use("en")


async def test_keys_typed_before_the_program_starts_are_sent_once_it_has(monkeypatch):
    import asyncio

    app = Desk()
    started = asyncio.Event()

    async def slow(cols, rows):
        await started.wait()
        return await app.fake(cols, rows)

    async with app.run_test(size=SIZE) as pilot:
        window = ConsoleWindow("Slow", slow, number=1)
        app.insert_window(window)
        await wait_for(pilot, lambda: window.view.size.width > 0, what="the view")
        window.view.focus()
        await pilot.press("e", "c", "h", "o", "enter")
        started.set()
        await wait_for(pilot, lambda: app.channels and app.channels[-1].sent == b"echo\r", what="the early keys")


async def test_the_windows_drivers_nul_for_shift_and_ctrl_is_not_a_key(monkeypatch):
    app = Desk()
    async with app.run_test(size=SIZE) as pilot:
        window, channel = await opened(pilot, app)
        monkeypatch.setattr(ConsoleView, "_windows_console", lambda self: True)
        await pilot.press("ctrl+@", "A", "ctrl+@", "ctrl+c")
        await wait_for(pilot, lambda: channel.sent == b"A\x03", what="the keys without the NULs")
        monkeypatch.setattr(ConsoleView, "_windows_console", lambda self: False)
        await pilot.press("ctrl+@")  # elsewhere Ctrl+@ (Ctrl+Space) is NUL, which emacs uses
        await wait_for(pilot, lambda: channel.sent == b"A\x03\x00", what="the NUL")


async def test_the_row_the_cursor_left_is_drawn_again_even_when_its_text_did_not_change(monkeypatch):
    app = Desk()
    async with app.run_test(size=SIZE) as pilot:
        window, channel = await opened(pilot, app)
        view = window.view
        channel.give(b"abc")
        await wait_for(pilot, lambda: "abc" in screen_text(view), what="the output")
        view.render_line(0)  # the cursor drawn on row 0
        refreshed: list[int] = []
        original = view.refresh
        monkeypatch.setattr(view, "refresh", lambda *regions, **kw: (refreshed.extend(r.y for r in regions),
                                                                     original(*regions, **kw)))
        view.session.emulator.feed(b"\r\n")  # the cursor goes to row 1; row 0's text is the same
        view._changed(set())  # as when the emulator reports no changed row
        assert {0, 1} <= set(refreshed)
