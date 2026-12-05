# SPDX-License-Identifier: GPL-3.0-or-later
# Adapted from divengine/turbops, prototypes/embedded/channels.py (FakeChannel), 0e6e883aa0051a7fa9e671f55d2a99c0b7fca896;
# changes: the Channel protocol written down, exit_status, end() and its status, writes kept as a list, no SSH.
"""A console's channel: what carries the bytes between a program and the console (docs/console.md, 4.1).

A channel can be a local program on a pseudo-terminal (``console.local``), an SSH session an application brings
(Turbops), or ``FakeChannel`` in tests. The console never knows which.
"""

from __future__ import annotations

import asyncio
from typing import Protocol, runtime_checkable

__all__ = ["Channel", "FakeChannel"]


@runtime_checkable
class Channel(Protocol):
    """Bytes both ways, and a size."""

    async def read(self) -> bytes:
        """The next bytes the program wrote; ``b""`` once the channel ended (and on every read after)."""
        ...

    def write(self, data: bytes) -> None:
        """Send bytes to the program. Never blocks: the channel queues. Ignored once the channel is closed."""
        ...

    def resize(self, cols: int, rows: int) -> None:
        """Tell the program its terminal's new size."""
        ...

    async def close(self) -> None:
        """End the channel and the program behind it. Calling it again does nothing."""
        ...

    @property
    def exit_status(self) -> int | None:
        """How the program ended, once it did, if the channel knows; else None."""
        ...


class FakeChannel:
    """A channel for tests: the test gives the program's output (``give``) and ends it (``end``); what the console
    sends is kept in ``written``, the sizes in ``sizes``."""

    def __init__(self) -> None:
        self._output: asyncio.Queue[bytes] = asyncio.Queue()
        self.written: list[bytes] = []
        self.sizes: list[tuple[int, int]] = []
        self.closed = False
        self._ended = False
        self._status: int | None = None

    def give(self, data: bytes) -> None:
        """The program writes ``data`` (ignored once ended: an empty write would end the channel)."""
        if data and not self._ended:
            self._output.put_nowait(data)

    def end(self, status: int | None = 0) -> None:
        """The program ends with ``status``."""
        if not self._ended:
            self._ended, self._status = True, status
            self._output.put_nowait(b"")

    async def read(self) -> bytes:
        if self._ended and self._output.empty():
            return b""
        return await self._output.get()

    def write(self, data: bytes) -> None:
        if data and not self.closed:
            self.written.append(bytes(data))

    def resize(self, cols: int, rows: int) -> None:
        if not self.closed:
            self.sizes.append((cols, rows))

    async def close(self) -> None:
        self.closed = True
        self.end(None if not self._ended else self._status)

    @property
    def exit_status(self) -> int | None:
        return self._status

    @property
    def sent(self) -> bytes:
        """Everything written, joined."""
        return b"".join(self.written)
