# SPDX-License-Identifier: GPL-3.0-or-later
"""ConsoleSession, the pump (docs/console.md, 4.4 and 10.1), with FakeChannel and the adapter's small emulator."""

from __future__ import annotations

import asyncio

import pytest
from test_console_vt import TinyEmulator

from turboframe.console.channel import FakeChannel
from turboframe.console.session import ConsoleSession


class Counting(TinyEmulator):
    def __init__(self, *args) -> None:
        super().__init__(*args)
        self.pieces: list[int] = []

    def feed(self, data: bytes) -> set[int]:
        self.pieces.append(len(data))
        return super().feed(data)


def new(**options) -> tuple[FakeChannel, Counting, ConsoleSession]:
    channel, emulator = FakeChannel(), Counting(20, 5)
    return channel, emulator, ConsoleSession(channel, emulator, **options)


async def until(condition, timeout: float = 5) -> None:
    async def wait() -> None:
        while not condition():
            await asyncio.sleep(0.005)

    await asyncio.wait_for(wait(), timeout)


async def test_output_reaches_the_screen_and_the_status_comes_back():
    channel, emulator, session = new()
    seen: list[set[int]] = []
    channel.give(b"hello\r\nworld")
    channel.end(7)
    assert await asyncio.wait_for(session.run(seen.append), 5) == 7
    assert emulator.text().split("\n")[:2] == ["hello", "world"]
    assert set().union(*seen) == {0, 1} and session.ended and channel.closed


async def test_output_is_fed_in_bounded_pieces():
    channel, emulator, session = new(chunk=100)
    channel.give(b"x" * 1050)
    channel.end()
    await session.run(lambda rows: None)
    assert max(emulator.pieces) <= 100 and sum(emulator.pieces) == 1050


async def test_the_view_is_told_at_a_bounded_rate():
    channel, _, session = new(chunk=1, fps=10)
    calls: list[float] = []
    loop = asyncio.get_running_loop()

    async def program() -> None:  # a line every 20 ms or so (Windows' clock ticks every 16 ms) for 0.6 s at least
        for _ in range(30):
            channel.give(b"a\r\n")
            await asyncio.sleep(0.02)
        channel.end()

    writing = asyncio.ensure_future(program())
    await session.run(lambda rows: calls.append(loop.time()))
    await writing
    gaps = [b - a for a, b in zip(calls, calls[1:-1])]  # the last one comes at the end, without waiting
    assert len(calls) > 2 and all(gap >= 0.08 for gap in gaps)  # 0.1 s, measured by a clock that ticks coarsely


async def test_the_last_change_is_told_after_a_pause():
    channel, _, session = new(fps=5)
    seen: list[set[int]] = []
    running = asyncio.ensure_future(session.run(seen.append))
    channel.give(b"one")
    await until(lambda: seen)
    channel.give(b"\r\ntwo")  # within the interval: told later, not lost
    await until(lambda: len(seen) == 2)
    assert seen[1] == {1}
    await session.close()
    await running


async def test_answers_go_back_to_the_program():
    channel, _, session = new()
    running = asyncio.ensure_future(session.run(lambda rows: None))
    channel.give(b"ab\x1b[6n")
    await until(lambda: channel.sent)
    assert channel.sent == b"\x1b[1;3R"
    await session.close()
    await running


async def test_input_in_order_keys_paste_and_mouse():
    channel, _, session = new()
    running = asyncio.ensure_future(session.run(lambda rows: None))
    channel.give(b"\x1b[?1000;1006h\x1b[?2004h")
    await until(lambda: session.wants_mouse)
    assert session.send_key("a", "a") and session.send_key("up", None)
    assert not session.send_key("f99", None)  # not a key a terminal sends
    assert session.send_paste("x\ny")
    assert session.send_mouse("down", 1, 0, 0)
    assert channel.sent == b"a\x1b[A\x1b[200~x\ry\x1b[201~\x1b[<0;1;1M"
    await session.close()
    await running


async def test_a_paste_too_large_is_refused_whole():
    channel = FakeChannel(max_pending=8)
    session = ConsoleSession(channel, TinyEmulator())
    assert not session.send_paste("0123456789")
    assert channel.sent == b""
    assert session.paste_runs("a\nb")


async def test_resize_tells_the_emulator_and_the_program():
    channel, emulator, session = new()
    session.resize(30, 8)
    session.resize(30, 8)
    assert (emulator.cols, emulator.rows) == (30, 8) and channel.sizes == [(30, 8)]
    with pytest.raises(ValueError):
        session.resize(0, 1)


async def test_close_ends_run_and_closes_the_channel_and_nothing_is_written_after():
    channel, _, session = new()
    running = asyncio.ensure_future(session.run(lambda rows: None))
    await asyncio.sleep(0)
    await asyncio.gather(session.close(), session.close())
    assert await asyncio.wait_for(running, 5) is None
    assert channel.closed
    assert not session.send_key("a", "a") and channel.sent == b""
    session.resize(40, 10)
    assert channel.sizes == []


async def test_close_before_run_and_a_failure_is_kept():
    channel, _, session = new()
    channel.fail("connection lost")
    assert await session.run(lambda rows: None) is None
    assert session.failure == "connection lost"
    await session.close()
    with pytest.raises(RuntimeError):
        await session.run(lambda rows: None)


async def test_keys_are_read_while_a_program_floods_the_screen():
    channel = FakeChannel(max_ahead=1 << 22)
    session = ConsoleSession(channel, TinyEmulator(), chunk=1024)
    channel.give(b"y" * (1 << 21))
    running = asyncio.ensure_future(session.run(lambda rows: None))
    await asyncio.sleep(0.01)
    assert not running.done()
    assert session.send_key("ctrl+c", None) and channel.sent == b"\x03"  # while output is still being fed
    await session.close()
    await running


async def test_a_channel_without_status_or_failure_still_works():
    class Plain:
        def __init__(self) -> None:
            self.done = False

        async def read(self) -> bytes:
            await asyncio.sleep(0)
            if self.done:
                return b""
            self.done = True
            return b"hi"

        def write(self, data: bytes) -> None:
            pass

        def resize(self, cols: int, rows: int) -> None:
            pass

        async def close(self) -> None:
            pass

    session = ConsoleSession(Plain(), TinyEmulator())
    assert await session.run(lambda rows: None) is None and session.failure is None


async def test_the_focused_console_goes_first_and_the_others_still_move():
    from turboframe.console import session as session_module

    busy, focused = FakeChannel(max_ahead=1 << 22), FakeChannel(max_ahead=1 << 22)
    back = ConsoleSession(busy, Counting(20, 5), chunk=1024)
    front = ConsoleSession(focused, Counting(20, 5), chunk=1024)
    front.foreground = True
    busy.give(b"y" * (1 << 20))
    focused.give(b"y" * (1 << 18))
    tasks = [asyncio.ensure_future(s.run(lambda rows: None)) for s in (back, front)]
    await until(lambda: sum(front.emulator.pieces) >= 1 << 18)
    behind = sum(back.emulator.pieces)
    assert 0 < behind < 1 << 16  # a piece per pace while the focused one fed: moving, not starved
    await until(lambda: sum(back.emulator.pieces) >= 1 << 20)  # full speed once the focused one is done
    for s in (back, front):
        await s.close()
    await asyncio.gather(*tasks)
    session_module._foreground_fed = float("-inf")


async def test_without_a_focused_console_every_console_goes_at_full_speed():
    from turboframe.console import session as session_module

    session_module._foreground_fed = float("-inf")
    channel, emulator, session = new(chunk=1024)
    channel.give(b"y" * (1 << 16))
    running = asyncio.ensure_future(session.run(lambda rows: None))
    await until(lambda: sum(emulator.pieces) >= 1 << 16, timeout=1)  # 64 pieces paced would take 3 s
    await session.close()
    await running


async def test_the_focused_console_feeds_a_slice_of_pieces_before_it_yields():
    from turboframe.console import session as session_module

    channel, emulator, session = new(chunk=256)
    session.foreground = True
    turns = []

    async def ticker():
        while True:
            turns.append(len(emulator.pieces))
            await asyncio.sleep(0)
    ticking = asyncio.ensure_future(ticker())
    channel.give(b"y" * (1 << 16))
    running = asyncio.ensure_future(session.run(lambda rows: None))
    await until(lambda: sum(emulator.pieces) >= 1 << 16)
    ticking.cancel()
    assert len(emulator.pieces) == 256 and len(set(turns)) < 256  # several pieces between two turns of the loop
    await session.close()
    await running
    session_module._foreground_fed = float("-inf")
