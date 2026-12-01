# SPDX-License-Identifier: GPL-3.0-or-later
# Adapted from divengine/divide, tests/test_progress.py, 44f714b131395d3528155268cfb4ebc6fb877e01;
# changes: the box over a bare desktop; Esc stops a job, an error closes the box, the texts in Spanish.
"""The progress box: its bar in Norton Commander's style, the clock, the verdict, Esc to stop."""

from __future__ import annotations

import asyncio

import pytest
from textual_vision.app import Application

from turboframe import i18n
from turboframe.ui import progress, themes
from turboframe.testing import wait_for
from turboframe.ui.progress import BLOCK, ProgressDialog, ProgressScreen, bar_text, run_with_progress


@pytest.fixture(autouse=True)
def quick_close(monkeypatch):
    monkeypatch.setattr(progress, "AUTO_CLOSE", 0.01)  # a success closes at once; problems stay up to be read


class Desk(Application):
    def __init__(self) -> None:
        super().__init__()
        for palette in themes.THEMES.values():
            self.register_theme(palette.textual_theme())
        self.theme = themes.DEFAULT


async def settle(pilot, times: int = 4) -> None:
    for _ in range(times):
        await pilot.pause()


def start(app, dialog, job, verdict=lambda r: ("Success", True, [])):
    """run_with_progress in a worker; its result, or its error, lands in the list returned."""
    out: list = []

    async def go():
        try:
            out.append(await run_with_progress(app, dialog, job, verdict))
        except Exception as exc:  # noqa: BLE001
            out.append(exc)

    app.run_worker(go())
    return out


def test_bar_text():
    assert bar_text(10, 0).plain == "░" * 10
    assert bar_text(10, 0.05).plain == "▓" + "░" * 9  # half a cell
    assert bar_text(10, 0.5).plain == "█" * 5 + "░" * 5
    assert bar_text(10, 1).plain == "█" * 10
    trip = [bar_text(10, None, phase).plain for phase in range(13)]
    assert trip[0] == BLOCK + "░" * 6 and trip[6] == "░" * 6 + BLOCK and trip[12] == trip[0]  # there and back
    assert all(len(t) == 10 and BLOCK in t for t in trip)
    assert set("".join(trip) + bar_text(7, 0.3).plain) <= set("█▓░")  # CP437 blocks


async def test_the_box_shows_how_far_the_job_is():
    app = Desk()
    async with app.run_test(size=(100, 30)) as pilot:
        await settle(pilot)
        dialog = ProgressDialog("Working", [("Files", "3")], width=52)
        step = asyncio.Event()

        async def job() -> int:
            await step.wait()
            return 3

        result = start(app, dialog, job(), lambda r: ("Success", False, [("Files", str(r))]))
        await pilot.pause(0.3)
        assert isinstance(app.screen, ProgressScreen) and "Time" in dialog.rows
        bar = dialog._bar().plain
        assert len(bar) == dialog.query_one(".progress-bar").size.width and BLOCK in bar  # it cannot say how far
        dialog.progress(0.5)
        half = dialog._bar().plain
        assert half.endswith("  50%") and len(half) == len(bar) and half.count("█") * 2 + half.count("▓") == len(bar) - 5
        dialog.set("Now", "b.txt")
        assert dialog.rows["Now"] == "b.txt"
        step.set()
        await pilot.pause(0.2)
        done = dialog._bar().plain
        assert result == [3] and done.endswith(" 100%") and "░" not in done  # ended: full, whatever the verdict
        assert dialog.verdict == "Success: press any key" and dialog.ok is False
        assert isinstance(app.screen, ProgressScreen)  # problems: it stays up to be read
        await pilot.press("x")
        await settle(pilot)
        assert not isinstance(app.screen, ProgressScreen)


async def test_a_success_closes_by_itself():
    app = Desk()
    async with app.run_test(size=(100, 30)) as pilot:
        await settle(pilot)

        async def job():
            return "done"

        dialog = ProgressDialog("Working", [])
        result = start(app, dialog, job())
        await wait_for(pilot, lambda: result == ["done"] and not isinstance(app.screen, ProgressScreen),
                       what="the box closed by itself")  # not a fixed pause: a loaded CI machine is slower
        assert dialog.ok
        assert dialog._bar().plain  # the box closed: its bar is still asked for safely


async def test_esc_stops_the_job():
    app = Desk()
    async with app.run_test(size=(100, 30)) as pilot:
        await settle(pilot)
        dialog = ProgressDialog("Working", [])
        cancelled = asyncio.Event()

        async def job():
            try:
                await asyncio.sleep(60)
            except asyncio.CancelledError:
                cancelled.set()
                raise

        result = start(app, dialog, job())
        await pilot.pause(0.2)
        await pilot.press("escape")
        await pilot.pause(0.2)
        assert result == [None] and cancelled.is_set() and dialog.stopped and dialog.verdict.startswith("Stopped")
        assert isinstance(app.screen, ProgressScreen)  # it waits for a key
        await pilot.press("x")
        await settle(pilot)
        assert not isinstance(app.screen, ProgressScreen)


async def test_an_error_closes_the_box_and_goes_on():
    app = Desk()
    async with app.run_test(size=(100, 30)) as pilot:
        await settle(pilot)

        async def job():
            raise ValueError("broken")

        result = start(app, ProgressDialog("Working", [], stoppable=False), job())
        await pilot.pause(0.3)
        assert isinstance(result[0], ValueError) and not isinstance(app.screen, ProgressScreen)


async def test_the_box_in_spanish():
    i18n.use("es")
    try:
        dialog = ProgressDialog("Trabajando", [], stoppable=False)
        assert "Time" not in dialog.rows and dialog.verdict != "Working..."
    finally:
        i18n.use("en")
