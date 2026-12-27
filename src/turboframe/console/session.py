# SPDX-License-Identifier: GPL-3.0-or-later
"""A console's session: the pump between a channel, the VT adapter and an emulator (docs/console.md, 4.4).

``run()`` reads the channel, feeds what it read to the adapter in pieces of at most ``chunk`` bytes, sends the
adapter's answers back, and tells the view which rows changed, at most ``fps`` times a second. It reads the
channel again only once it has fed what it read, so the channel's backpressure reaches the program; between two
pieces it yields to the event loop, so keys are read while a program floods the screen.

The focused console goes first (``foreground``, set by the view): while it has output to feed, a console without
the focus waits ``BACKGROUND_PACE`` between two pieces, and the focused one feeds pieces for ``FOREGROUND_SLICE``
before it yields, so a key typed in a busy console shows behind its own output only, not behind every console's
and every window's drawing. A console without the focus still moves, a piece per pace, and at full
speed again once the focused one has nothing to feed.

The view's input goes through ``send_key``, ``send_paste`` and ``send_mouse``; ``resize`` tells the emulator and
the program. ``close()`` ends ``run()`` and the channel; a closed session never writes again.

Only asyncio: no Textual, no engine, no channel type.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Callable

from turboframe.console.channel import Channel, ChannelFull
from turboframe.console.emulator import Emulator
from turboframe.console.vt import Answers, VtAdapter

__all__ = ["BACKGROUND_PACE", "FOREGROUND_SLICE", "ConsoleSession"]

BACKGROUND_PACE = 0.05
"""Seconds a console without the focus waits between two pieces while the focused one has output to feed."""
FOREGROUND_SLICE = 0.01
"""Seconds the focused console feeds pieces before it yields: keys are still read within that time."""
_foreground_fed = float("-inf")  # when a focused console last fed a piece (time.monotonic())


class ConsoleSession:
    """One program in one console: ``run()`` until it ends; ``close()`` to end it."""

    def __init__(self, channel: Channel, emulator: Emulator, *, chunk: int = 16384, fps: float = 20,
                 answers: Answers = Answers()) -> None:
        if chunk < 1 or fps <= 0:
            raise ValueError("chunk and fps must be positive")
        self.channel = channel
        self.emulator = emulator
        self.adapter = VtAdapter(emulator, answers=answers)
        self.chunk = chunk
        self.interval = 1 / fps
        self.closed = False
        self.ended = False
        self.foreground = False  # the view's focus: this console's output goes first
        self.status: int | None = None
        self._changed: Callable[[set[int]], None] | None = None
        self._pending: set[int] = set()
        self._last = 0.0  # when the view was last told
        self._timer: asyncio.TimerHandle | None = None
        self._run: asyncio.Task | None = None
        self._closing: asyncio.Task | None = None

    # ---------------------------------------------------------------- output
    async def run(self, changed: Callable[[set[int]], None]) -> int | None:
        """Pump until the program's output ends (or ``close()``); call ``changed`` with the rows to draw again.
        Returns the program's status, if the channel knows it."""
        if self._run is not None:
            raise RuntimeError("a session runs once")
        self._changed = changed
        self._run = asyncio.current_task()
        sliced = time.monotonic()  # when this console last yielded
        try:
            while not self.closed:
                data = await self.channel.read()
                if not data:
                    break
                for start in range(0, len(data), self.chunk):
                    rows, answers = self.adapter.feed(data[start:start + self.chunk])
                    if answers:
                        self._write(answers)
                    if rows:
                        self._mark(rows)
                    pause = self._pause()
                    if pause or not self.foreground or time.monotonic() - sliced >= FOREGROUND_SLICE:
                        await asyncio.sleep(pause)  # keys and drawing between two pieces (a slice when focused)
                        sliced = time.monotonic()
                    if self.closed:
                        break
        except asyncio.CancelledError:
            if not self.closed:
                raise
        self.ended = True
        self._flush()
        await self._close_channel()
        return self.status

    def _pause(self) -> float:
        """How long to yield after a piece: nothing for the focused console, which marks that it is feeding;
        ``BACKGROUND_PACE`` for another while the focused one fed a piece within that time."""
        global _foreground_fed
        now = time.monotonic()
        if self.foreground:
            _foreground_fed = now
            return 0
        return BACKGROUND_PACE if now - _foreground_fed < BACKGROUND_PACE else 0

    @property
    def failure(self) -> str | None:
        """Why the channel ended, when its transport failed (if the channel says)."""
        return getattr(self.channel, "failure", None)

    def _mark(self, rows: set[int]) -> None:
        self._pending |= rows
        if self._timer is not None:
            return
        wait = self._last + self.interval - time.monotonic()
        if wait <= 0:
            self._flush()
        else:
            self._timer = asyncio.get_running_loop().call_later(wait, self._flush)

    def _flush(self) -> None:
        if self._timer is not None:
            self._timer.cancel()
            self._timer = None
        if self._pending and self._changed is not None:
            rows, self._pending = self._pending, set()
            self._last = time.monotonic()
            self._changed(rows)

    # ---------------------------------------------------------------- input
    def _write(self, data: bytes) -> bool:
        if self.closed or self.ended or not data:
            return False
        try:
            self.channel.write(data)
        except ChannelFull:
            return False
        return True

    def send_key(self, key: str, character: str | None) -> bool:
        """A key, as Textual names it; False when it is not a key a terminal sends, or could not be sent."""
        return self._write(self.adapter.key(key, character))

    def paste_runs(self, text: str) -> bool:
        """Would this paste press Enter by itself? Then the view asks the user first."""
        return self.adapter.paste_runs(text)

    def send_paste(self, text: str) -> bool:
        """The whole paste, or nothing: False when the channel refused it (``ChannelFull``), never a part of it."""
        return self._write(self.adapter.paste(text))

    @property
    def wants_mouse(self) -> bool:
        return self.adapter.wants_mouse

    def send_mouse(self, kind: str, button: int, x: int, y: int, *, shift: bool = False, alt: bool = False,
                   ctrl: bool = False) -> bool:
        """A mouse event, when the program asked for the mouse (``VtAdapter.mouse``)."""
        return self._write(self.adapter.mouse(kind, button, x, y, shift=shift, alt=alt, ctrl=ctrl))

    def resize(self, cols: int, rows: int) -> None:
        """The view's new size, for the emulator and the program."""
        if cols < 1 or rows < 1:
            raise ValueError(f"not a size: {cols}x{rows}")
        if (cols, rows) == (self.emulator.cols, self.emulator.rows):
            return
        self.emulator.resize(cols, rows)
        if not self.closed and not self.ended:
            self.channel.resize(cols, rows)

    # ---------------------------------------------------------------- the end
    async def close(self) -> None:
        """End the session: ``run()`` returns, the channel is closed. Idempotent."""
        self.closed = True
        if self._timer is not None:
            self._timer.cancel()
            self._timer = None
        if self._run is not None and not self.ended and not self._run.done() and self._run is not asyncio.current_task():
            self._run.cancel()
        await self._close_channel()

    async def _close_channel(self) -> None:
        if self._closing is None:
            self._closing = asyncio.ensure_future(self._closed_channel())
        await asyncio.shield(self._closing)

    async def _closed_channel(self) -> None:
        try:
            await self.channel.close()
        except Exception:  # a channel's close never raises; one that does still ends here
            pass
        self.status = getattr(self.channel, "exit_status", None)
