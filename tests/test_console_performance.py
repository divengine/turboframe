# SPDX-License-Identifier: GPL-3.0-or-later
"""The console's performance measures (docs/console.md, 10.5), with real local programs, pyavt and the view.

They load the machine (eight programs printing without pause, 20 MB through one console), so they run only when
``TURBOFRAME_PERF=1``: CI's console-performance job sets it on Linux and Windows. Each measure is written, with
the machine's description, to ``TURBOFRAME_ACCEPTANCE_ARTIFACTS/console-performance.json`` (and printed). A
measure fails only above twice its target; between the target and that, the run passes and the number is there
to be seen.

| Measure | Target | CI fails above |
|---|---|---|
| Key to echo, eight consoles printing | 95% within 100 ms, none over 200 ms | p95 200 ms, max 400 ms |
| Longest stall of the event loop, 20 MB into one console | under 200 ms | 400 ms |
| A console with nothing to draw | no redraw | any redraw |
| Memory of one console, history full (1000 rows of 200 columns) | under 20 MB | 40 MB |
"""

from __future__ import annotations

import asyncio
import json
import os
import platform
import statistics
import subprocess
import sys
import time
from pathlib import Path

import pytest

if os.environ.get("TURBOFRAME_PERF") != "1":
    pytest.skip("the console's performance measures run with TURBOFRAME_PERF=1 (CI's console-performance job)",
                allow_module_level=True)

pytest.importorskip("avt", reason="the console extra (pyavt) is not installed")
psutil = pytest.importorskip("psutil", reason="psutil is not installed (the terminal extra)")

from textual_vision.menus import Menu  # noqa: E402

from turboframe.console.avt import AvtEmulator  # noqa: E402
from turboframe.testing import wait_for  # noqa: E402
from turboframe.ui.app import DesktopApp  # noqa: E402
from turboframe.ui.console import ConsoleView, ConsoleWindow, local_session  # noqa: E402

SIZE = (200, 60)
FLOOD = [sys.executable, "-u", "-c", "import sys\nline = 'x' * 70 + '\\n'\nwhile True: sys.stdout.write(line * 50)"]
ECHO = [sys.executable, "-u", "-c", """
import os, sys
if sys.platform == "win32":
    import msvcrt
    get = msvcrt.getwch
else:
    import tty
    tty.setraw(0)
    get = lambda: os.read(0, 1).decode()
sys.stdout.write("echo ready\\r\\n"); sys.stdout.flush()
while True:
    key = get()
    if key == "q":
        break
    sys.stdout.write(key); sys.stdout.flush()
"""]
TWENTY_MB = [sys.executable, "-u", "-c", """
import sys, time
line = ("\\x1b[32mcoloured\\x1b[0m text " * 4 + "\\n").encode()
out = sys.stdout.buffer
for _ in range(20_000_000 // (len(line) * 100)):
    out.write(line * 100)
out.flush()
print("done-20mb", flush=True)
time.sleep(60)
"""]
RESULTS: dict = {}


def machine() -> dict:
    return {"system": platform.platform(), "python": platform.python_version(), "cpu": platform.processor()
            or platform.machine(), "cores": os.cpu_count(), "memory_gb": round(psutil.virtual_memory().total / 2**30, 1),
            "load": [round(x, 2) for x in os.getloadavg()] if hasattr(os, "getloadavg") else None}


def record(name: str, **values) -> None:
    RESULTS[name] = values
    folder = os.environ.get("TURBOFRAME_ACCEPTANCE_ARTIFACTS")
    print(f"\n{name}: {values}")
    if folder:
        Path(folder).mkdir(parents=True, exist_ok=True)
        (Path(folder) / "console-performance.json").write_text(
            json.dumps({"machine": machine(), "measures": RESULTS}, indent=2), encoding="utf-8")


class Desk(DesktopApp):
    def init_menu_bar(self):
        return Menu([])

    def init_status_line(self):
        return []

    def program(self, argv, title: str, x: int, y: int, w: int, h: int) -> ConsoleWindow:
        window = ConsoleWindow(title, local_session(argv), number=0)
        self.insert_window(window)
        window.styles.offset, window.styles.width, window.styles.height = (x, y), w, h
        return window


class Lag:
    """The event loop's lateness, measured by a task that asks to wake every 10 ms."""

    def __init__(self) -> None:
        self.worst = 0.0
        self.task = asyncio.ensure_future(self._run())

    async def _run(self) -> None:
        loop = asyncio.get_running_loop()
        while True:
            start = loop.time()
            await asyncio.sleep(0.01)
            self.worst = max(self.worst, loop.time() - start - 0.01)

    def stop(self) -> None:
        self.task.cancel()


async def test_key_to_echo_with_eight_consoles_printing():
    app = Desk()
    async with app.run_test(size=SIZE) as pilot:
        # The echo program first: started after the eight floods, it could miss its 60 s on a busy runner (CI, twice).
        echo = app.program(ECHO, "echo", 0, 40, 100, 18)
        await wait_for(pilot, lambda: echo.view.session is not None and "echo ready" in echo.view.session.emulator.text(),
                       timeout=60, what="the echo program")
        floods = [app.program(FLOOD, f"flood {n}", (n % 4) * 50, (n // 4) * 20, 50, 20) for n in range(8)]
        await wait_for(pilot, lambda: all(w.view.session for w in floods), timeout=60, what="the flooding programs")
        await pilot.pause(1.0)  # all printing
        session = echo.view.session
        times = []
        for n in range(60):
            key = "abcdefghij"[n % 10]
            seen = session.emulator.text().count(key)
            start = time.perf_counter()
            session.send_key(key, key)
            while session.emulator.text().count(key) == seen:
                await asyncio.sleep(0.001)
                assert time.perf_counter() - start < 5, "no echo in 5 s"
            times.append(time.perf_counter() - start)
            await asyncio.sleep(0.02)
        times.sort()
        p95, worst = times[int(len(times) * 0.95) - 1], times[-1]
        record("key_to_echo_8_consoles", p95_ms=round(p95 * 1000, 1), max_ms=round(worst * 1000, 1),
               median_ms=round(statistics.median(times) * 1000, 1), target="p95 <= 100 ms, max <= 200 ms")
        session.send_key("q", "q")
        for window in [*floods, echo]:
            await window.view.close_session()
    assert p95 <= 0.200 and worst <= 0.400, f"over twice the target: p95 {p95 * 1000:.0f} ms, max {worst * 1000:.0f} ms"


async def test_the_longest_stall_while_one_console_receives_20_mb():
    app = Desk()
    async with app.run_test(size=SIZE) as pilot:
        lag = Lag()
        window = app.program(TWENTY_MB, "20 MB", 0, 0, 200, 50)
        start = time.perf_counter()
        await wait_for(pilot, lambda: window.view.session is not None
                       and "done-20mb" in window.view.session.emulator.text(), timeout=300, what="20 MB through")
        elapsed = time.perf_counter() - start
        lag.stop()
        record("stall_20_mb", worst_ms=round(lag.worst * 1000, 1), seconds=round(elapsed, 1),
               mb_per_s=round(20 / elapsed, 1), target="< 200 ms")
        await window.view.close_session()
    assert lag.worst <= 0.400, f"over twice the target: {lag.worst * 1000:.0f} ms"


async def test_a_console_with_nothing_to_draw_does_not_redraw():
    app = Desk()
    async with app.run_test(size=SIZE) as pilot:
        window = app.program([sys.executable, "-c", "print('quiet'); input()"], "quiet", 0, 0, 80, 20)
        await wait_for(pilot, lambda: window.view.session is not None and "quiet" in window.view.session.emulator.text(),
                       timeout=60, what="the quiet program")
        await pilot.pause(0.5)
        drawn = []
        original = ConsoleView.render_line

        def counting(view, y):
            drawn.append(y)
            return original(view, y)

        ConsoleView.render_line = counting
        try:
            await pilot.pause(2.0)
        finally:
            ConsoleView.render_line = original
        process = psutil.Process()
        before = process.cpu_times()
        await pilot.pause(2.0)
        after = process.cpu_times()
        cpu = (after.user - before.user) + (after.system - before.system)
        record("idle_console", redrawn_rows=len(drawn), cpu_seconds_in_2s=round(cpu, 3), target="no redraw")
        await window.view.close_session()
    assert drawn == [], f"an idle console redrew {len(drawn)} rows"


MEMORY = """
import psutil, sys
from turboframe.console.avt import AvtEmulator
process = psutil.Process()
AvtEmulator(10, 2, 0).feed(b"x")  # the library loaded before the first look
before = process.memory_info().rss
emulator = AvtEmulator(200, 50, 1000)
for n in range(1200):
    emulator.feed(b"\\x1b[3%dm" % (n % 8) + b"y" * 190 + b"\\x1b[0m\\r\\n")
assert emulator.history_size() == 1000
emulator.row(0, back=1000)  # the history read once, as scrolling back does
print((process.memory_info().rss - before) / 2**20)
"""


def test_memory_of_one_console_with_its_history_full():
    # In a fresh interpreter: in this one, memory the earlier tests freed is reused and the growth is not seen.
    done = subprocess.run([sys.executable, "-c", MEMORY], capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, done.stderr
    used = float(done.stdout.strip().splitlines()[-1])
    record("memory_full_history", mb=round(used, 1), target="< 20 MB")
    assert used <= 40, f"over twice the target: {used:.1f} MB"
