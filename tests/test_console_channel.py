# SPDX-License-Identifier: GPL-3.0-or-later
"""The channel's contract (docs/console.md, 4.1), on FakeChannel, which the console's tests drive."""

from __future__ import annotations

import asyncio

import pytest

from turboframe.console.channel import MAX_READ, Channel, ChannelFull, FakeChannel


def test_the_fake_follows_the_protocol():
    assert isinstance(FakeChannel(), Channel)


def test_a_class_that_misses_a_member_does_not():
    class Half:
        async def read(self) -> bytes:
            return b""

    assert not isinstance(Half(), Channel)


async def test_output_in_order_then_the_end_on_every_read():
    channel = FakeChannel()
    channel.give(b"one")
    channel.give(b"")  # an empty write is not the end
    channel.give(b"two")
    channel.end(3)
    channel.give(b"after")  # nothing after the end
    assert [await channel.read() for _ in range(4)] == [b"one", b"two", b"", b""]


async def test_the_status_is_known_once_closed():
    channel = FakeChannel()
    channel.end(3)
    assert await channel.read() == b"" and channel.exit_status is None  # the end of the output is not the status
    await channel.close()
    assert channel.exit_status == 3


async def test_a_read_returns_at_most_max_read():
    channel = FakeChannel(max_read=4)
    channel.give(b"abcdefghij")
    assert [await channel.read() for _ in range(3)] == [b"abcd", b"efgh", b"ij"]
    assert FakeChannel().max_read == MAX_READ


async def test_output_not_read_is_bounded():
    """Backpressure: the console not reading stops the program (here, give() refuses)."""
    channel = FakeChannel(max_ahead=8)
    channel.give(b"12345678")
    with pytest.raises(BufferError):
        channel.give(b"9")
    assert await channel.read() == b"12345678"
    channel.give(b"9")
    assert channel.ahead == 1


async def test_a_read_waits_for_output():
    channel = FakeChannel()
    reading = asyncio.ensure_future(channel.read())
    await asyncio.sleep(0)
    assert not reading.done()
    channel.give(b"x")
    assert await asyncio.wait_for(reading, 1) == b"x"


async def test_a_cancelled_read_loses_nothing():
    channel = FakeChannel()
    reading = asyncio.ensure_future(channel.read())
    await asyncio.sleep(0)
    reading.cancel()
    with pytest.raises(asyncio.CancelledError):
        await reading
    channel.give(b"kept")
    assert await channel.read() == b"kept"


async def test_close_ends_a_pending_read():
    channel = FakeChannel()
    reading = asyncio.ensure_future(channel.read())
    await asyncio.sleep(0)
    await channel.close()
    assert await asyncio.wait_for(reading, 1) == b""


async def test_input_past_the_limit_is_refused_whole():
    channel = FakeChannel(max_pending=5)
    channel.write(b"abc")
    with pytest.raises(ChannelFull):
        channel.write(b"def")  # 6 pending: nothing of it is queued
    assert channel.sent == b"abc" and channel.pending == 3
    assert channel.take(2) == b"ab" and channel.pending == 1
    channel.write(b"defg")
    assert channel.take() == b"cdefg" and channel.pending == 0


async def test_a_failure_ends_the_output_and_says_why():
    channel = FakeChannel()
    channel.give(b"last")
    channel.fail("connection lost")
    assert [await channel.read() for _ in range(2)] == [b"last", b""]
    channel.write(b"ignored")
    channel.resize(10, 10)
    await channel.close()
    assert channel.failure == "connection lost" and channel.exit_status is None
    assert channel.sent == b"" and channel.sizes == []


async def test_close_is_idempotent_and_nothing_is_written_after():
    channel = FakeChannel()
    channel.write(b"ls\r")
    channel.resize(80, 24)
    await asyncio.gather(channel.close(), channel.close())
    await channel.close()
    channel.write(b"late")
    channel.resize(1, 1)
    assert channel.written == [b"ls\r"] and channel.sizes == [(80, 24)]
    assert channel.closed and await channel.read() == b""


async def test_misuse_raises():
    channel = FakeChannel()
    with pytest.raises(TypeError):
        channel.write("text")  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        channel.resize(0, 24)
    with pytest.raises(ValueError):
        FakeChannel(max_read=0)
