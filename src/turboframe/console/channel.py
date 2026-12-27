# SPDX-License-Identifier: GPL-3.0-or-later
# Adapted from divengine/turbops, prototypes/embedded/channels.py (FakeChannel), 0e6e883aa0051a7fa9e671f55d2a99c0b7fca896;
# changes: the Channel protocol and its rules written down (read size, backpressure, input limit, end, failure,
# cancellation, close), exit_status, give(), end(), fail() and take(); no SSH.
"""A console's channel: what carries the bytes between a program and the console (docs/console.md, 4.1).

A channel can be a local program on a pseudo-terminal (``console.local``), an SSH session an application brings
(Turbops), or ``FakeChannel`` in tests. The console never knows which.

The rules a channel follows:

- ``read()`` returns at most ``MAX_READ`` bytes, and ``b""`` once the output ended (and on every read after).
- Backpressure: a channel reads ahead at most ``MAX_AHEAD`` bytes the console has not taken; past that it stops
  reading, so a program that floods the screen waits on its own writes.
- ``write()`` never waits; past ``MAX_PENDING`` bytes the program has not taken yet it raises ``ChannelFull`` and
  queues nothing of that call.
- A transport failure ends the output (``b""``) and is kept in ``failure``; ``read()`` does not raise for it.
  ``write()`` and ``resize()`` on an ended or closed channel do nothing.
- Cancelling a pending ``read()`` loses no output. ``close()`` makes a pending ``read()`` return ``b""``.
- ``close()`` ends the program, within ``CLOSE_GRACE`` seconds before forcing it, sets ``exit_status`` and never
  raises; calling it again waits for the same close.

``exit_status`` and ``failure`` are read with ``getattr(channel, name, None)`` by the console, so a channel without
them (Turbops's ``SshChannel`` today) still works, with an unknown status.
"""

from __future__ import annotations

import asyncio
from collections import deque
from typing import Protocol, runtime_checkable

__all__ = ["CLOSE_GRACE", "MAX_AHEAD", "MAX_PENDING", "MAX_READ", "Channel", "ChannelFull", "FakeChannel"]

MAX_READ = 65536
"""The most bytes one ``read()`` returns."""
MAX_AHEAD = 1 << 18
"""The most output a channel reads ahead of the console: 256 KiB, so a key's echo behind a program that floods the
screen waits for little (it was 1 MiB before 0.8.2)."""
MAX_PENDING = 1 << 20
"""The most input a channel holds that the program has not taken yet."""
CLOSE_GRACE = 2.0
"""Seconds ``close()`` lets the program end before forcing it."""


class ChannelFull(Exception):
    """``write()`` would hold more than the channel's input limit: nothing of that call was queued."""


@runtime_checkable
class Channel(Protocol):
    """Bytes both ways, and a size (the rules are in the module's docstring)."""

    async def read(self) -> bytes:
        """The next bytes the program wrote, at most ``MAX_READ``; ``b""`` once the output ended."""
        ...

    def write(self, data: bytes) -> None:
        """Send bytes to the program. Never waits; raises ``ChannelFull`` past the input limit."""
        ...

    def resize(self, cols: int, rows: int) -> None:
        """Tell the program its terminal's new size."""
        ...

    async def close(self) -> None:
        """End the channel and the program behind it, in bounded time. Never raises; idempotent."""
        ...

    @property
    def exit_status(self) -> int | None:
        """How the program ended, once ``close()`` returned, if the channel knows; else None."""
        ...


class FakeChannel:
    """A channel for tests, with the rules of a real one and limits small enough to reach.

    The test plays the program: ``give()`` what it writes, ``take()`` what it reads of its input, ``end()`` or
    ``fail()`` it. What the console sent is in ``written`` (each call) and ``sent`` (joined), the sizes in
    ``sizes``. ``ahead`` is how much given output the console has not read; ``give`` past ``max_ahead`` raises
    ``BufferError``, which is how a test sees backpressure (a real program would wait)."""

    def __init__(self, *, max_read: int = MAX_READ, max_ahead: int = MAX_AHEAD, max_pending: int = MAX_PENDING) -> None:
        if min(max_read, max_ahead, max_pending) <= 0:
            raise ValueError("the limits must be positive")
        self.max_read, self.max_ahead, self.max_pending = max_read, max_ahead, max_pending
        self._output: deque[bytes] = deque()
        self._readable = asyncio.Event()
        self.written: list[bytes] = []
        self.sizes: list[tuple[int, int]] = []
        self.pending = 0
        self.closed = False
        self._ended = False
        self._status: int | None = None
        self._failure: str | None = None

    # ------------------------------------------------------------------ the program's side, for the test
    @property
    def ahead(self) -> int:
        return sum(len(chunk) for chunk in self._output)

    def give(self, data: bytes) -> None:
        """The program writes ``data``; nothing once the output ended."""
        if not isinstance(data, (bytes, bytearray)):
            raise TypeError("data must be bytes")
        if not data or self._ended:
            return
        if self.ahead + len(data) > self.max_ahead:
            raise BufferError("the console is not reading: a real program would wait here")
        self._output.append(bytes(data))
        self._readable.set()

    def take(self, count: int | None = None) -> bytes:
        """The program reads ``count`` bytes of its input (all of it by default), freeing room for ``write()``."""
        start = len(self.sent) - self.pending
        taken = self.sent[start:] if count is None else self.sent[start:start + count]
        self.pending -= len(taken)
        return taken

    def end(self, status: int | None = 0) -> None:
        """The program ends with ``status``: once the console read what was given, ``read()`` returns ``b""``."""
        if not self._ended:
            self._ended = True
            if self._status is None:
                self._status = status
            self._readable.set()

    def fail(self, failure: str) -> None:
        """The transport fails: the output ends, with ``failure`` kept and no status."""
        if not self._ended:
            self._failure = failure
            self.end(None)

    # ------------------------------------------------------------------ the console's side
    async def read(self) -> bytes:
        while True:
            if self._output:
                chunk = self._output.popleft()
                if len(chunk) > self.max_read:
                    chunk, rest = chunk[:self.max_read], chunk[self.max_read:]
                    self._output.appendleft(rest)
                if not self._output and not self._ended:
                    self._readable.clear()
                return chunk
            if self._ended or self.closed:
                return b""
            self._readable.clear()
            await self._readable.wait()  # a cancelled wait takes nothing

    def write(self, data: bytes) -> None:
        if not isinstance(data, (bytes, bytearray)):
            raise TypeError("data must be bytes")
        if not data or self.closed or self._ended:
            return
        if self.pending + len(data) > self.max_pending:
            raise ChannelFull(f"{self.pending + len(data)} bytes would be pending, more than {self.max_pending}")
        self.written.append(bytes(data))
        self.pending += len(data)

    def resize(self, cols: int, rows: int) -> None:
        if cols < 1 or rows < 1:
            raise ValueError(f"not a size: {cols}x{rows}")
        if not self.closed and not self._ended:
            self.sizes.append((cols, rows))

    async def close(self) -> None:
        self.closed = True
        self.end(None)
        self._output.clear()

    @property
    def exit_status(self) -> int | None:
        return self._status if self.closed else None

    @property
    def failure(self) -> str | None:
        """Why the output ended, when the transport failed; else None."""
        return self._failure

    @property
    def sent(self) -> bytes:
        """Everything written, joined."""
        return b"".join(self.written)
