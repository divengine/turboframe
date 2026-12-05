# SPDX-License-Identifier: GPL-3.0-or-later
"""The channel's contract, and FakeChannel, which the console's tests drive (docs/console.md, 4.1)."""

from __future__ import annotations

import asyncio

from turboframe.console.channel import Channel, FakeChannel


def test_the_fake_follows_the_protocol():
    assert isinstance(FakeChannel(), Channel)


def test_a_class_that_misses_a_member_does_not():
    class Half:
        async def read(self) -> bytes:
            return b""

    assert not isinstance(Half(), Channel)


async def test_output_in_order_then_the_end_and_its_status():
    channel = FakeChannel()
    channel.give(b"one")
    channel.give(b"")  # an empty write is not the end
    channel.give(b"two")
    channel.end(3)
    channel.give(b"after")  # nothing after the end
    assert [await channel.read() for _ in range(4)] == [b"one", b"two", b"", b""]
    assert channel.exit_status == 3


async def test_a_read_waits_for_output():
    channel = FakeChannel()
    reading = asyncio.ensure_future(channel.read())
    await asyncio.sleep(0)
    assert not reading.done()
    channel.give(b"x")
    assert await asyncio.wait_for(reading, 1) == b"x"


async def test_writes_and_sizes_are_kept_until_closed():
    channel = FakeChannel()
    channel.write(b"ls\r")
    channel.write(b"")
    channel.resize(80, 24)
    await channel.close()
    await channel.close()  # again: nothing
    channel.write(b"late")
    channel.resize(1, 1)
    assert channel.written == [b"ls\r"] and channel.sent == b"ls\r" and channel.sizes == [(80, 24)]
    assert channel.closed and await channel.read() == b"" and channel.exit_status is None


async def test_closing_after_the_end_keeps_the_status():
    channel = FakeChannel()
    channel.end(0)
    await channel.close()
    assert channel.exit_status == 0
