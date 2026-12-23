# SPDX-License-Identifier: GPL-3.0-or-later
"""Background tasks, their dialog, list and errors; the notifications' history; tasks inline (#20): progress,
cancellation (with the processes a task started), failures, the app closing while tasks run."""

from __future__ import annotations

import asyncio
import sys

from textual_vision.constants import Command
from textual_vision.events import CommandMessage

from turboframe import process
from turboframe.testing import dialog_ready, wait_for
from turboframe.ui.app import DesktopApp
from turboframe.ui.inline import TaskApp
from turboframe.ui.notices import NoticesMixin, NoticesWindow
from turboframe.ui.tasks import (CM_ERROR_COPY, CM_TASK_BACKGROUND, ErrorDialog, TaskDialog, TaskListWindow,
                                 run_task, start_task, tasks_of)

SIZE = (110, 32)
SLEEPER = [sys.executable, "-c", "import time; time.sleep(60)"]


class Desk(NoticesMixin, DesktopApp):
    pass


async def counting(task, steps=5, pause=0.02):
    for n in range(steps):
        task.progress(n / steps, f"step {n + 1} of {steps}")
        await asyncio.sleep(pause)
    return steps


async def failing(task):
    task.say("about to fail")
    await asyncio.sleep(0)
    raise ValueError("the disk is full")


async def test_a_task_says_how_far_it_is_and_ends_with_a_notice():
    app = Desk()
    async with app.run_test(size=SIZE) as pilot:
        app.insert_window(TaskListWindow())
        steps: list = []

        async def job(task):
            result = await counting(task)
            steps.append(task.detail)
            return result

        task = start_task(app, "Count", job)
        assert task.running and task in tasks_of(app).running()
        await wait_for(pilot, lambda: task.state == "done", what="done")
        assert task.result == 5 and task.fraction == 1.0 and steps == ["step 5 of 5"]
        await wait_for(pilot, lambda: any("Count: done" in n.message for n in app.notices), what="the notice")
        window = app.query_one(TaskListWindow)
        await wait_for(pilot, lambda: "done" in window.list.items[0], what="the list")
        assert window.list.items[0].startswith("+ Count")


async def test_a_failure_is_kept_and_reported():
    app = Desk()
    async with app.run_test(size=SIZE) as pilot:
        window = TaskListWindow()
        app.insert_window(window)
        window.zoom()
        task = start_task(app, "Write", failing)
        await wait_for(pilot, lambda: task.state == "failed", what="failed")
        assert isinstance(task.error, ValueError) and "the disk is full" in task.details
        assert "Traceback" in task.details and not app.return_code  # the app goes on
        await wait_for(pilot, lambda: any(n.severity == "error" for n in app.notices), what="the error notice")
        await wait_for(pilot, lambda: window.list.items[0].startswith("! Write"), what="the list")
        assert "the disk is full" in window.list.items[0]
        window.details()  # Enter on it
        await wait_for(pilot, lambda: dialog_ready(app) and isinstance(app.screen.dialog, ErrorDialog), what="report")
        dialog = app.screen.dialog
        assert dialog.message == "ValueError: the disk is full" and "Traceback" in dialog.details
        copied: list = []
        app.copy_to_clipboard = copied.append
        dialog.post_message(CommandMessage(CM_ERROR_COPY))
        await wait_for(pilot, lambda: copied, what="copied")
        assert copied[0].startswith("ValueError: the disk is full\n\nTraceback")
        dialog.end_modal(Command.OK)
        await wait_for(pilot, lambda: not isinstance(getattr(app.screen, "dialog", None), ErrorDialog), what="closed")
        window.clear()
        assert tasks_of(app).tasks == []


async def test_a_cancel_kills_the_processes_of_the_task():
    app = Desk()
    async with app.run_test(size=SIZE) as pilot:
        window = TaskListWindow()
        app.insert_window(window)
        cleaned: list = []

        async def job(task):
            try:
                task.say("sleeping")
                await process.run(SLEEPER)
            finally:
                cleaned.append(True)

        task = start_task(app, "Sleep", job)
        await wait_for(pilot, lambda: process.running(), what="the process")
        window.list.focus()
        await pilot.press("delete")
        await wait_for(pilot, lambda: task.state == "cancelled", what="cancelled")
        assert cleaned == [True]
        await wait_for(pilot, lambda: not process.running(), what="the process killed")
        await wait_for(pilot, lambda: any("Sleep: cancelled" in n.message for n in app.notices), what="notice")


async def test_the_dialog_waits_sends_to_the_background_and_cancels():
    app = Desk()
    async with app.run_test(size=SIZE) as pilot:
        answers: list = []

        async def ask(job, **options):
            answers.append(await run_task(app, "Job", job, **options))

        # a task that ends closes its dialog by itself
        app.run_worker(ask(counting))
        await wait_for(pilot, lambda: answers, what="the task done")
        assert answers[0].state == "done" and answers[0].result == 5

        # Background: the dialog closes, the task goes on, a notice says when it ends
        release = asyncio.Event()

        async def waiting(task):
            await release.wait()
            return "late"

        app.run_worker(ask(waiting))
        await wait_for(pilot, lambda: dialog_ready(app) and isinstance(app.screen.dialog, TaskDialog), what="dialog")
        await pilot.press("enter")  # Background is the default
        await wait_for(pilot, lambda: len(answers) == 2, what="sent to the background")
        assert answers[1].running and answers[1].notify
        release.set()
        await wait_for(pilot, lambda: any("Job: done" in n.message for n in app.notices), what="its notice")

        # Cancel
        app.run_worker(ask(lambda task: asyncio.sleep(60)))
        await wait_for(pilot, lambda: dialog_ready(app) and isinstance(app.screen.dialog, TaskDialog), what="dialog")
        app.screen.dialog.end_modal(Command.CANCEL)
        await wait_for(pilot, lambda: len(answers) == 3, what="cancelled")
        assert answers[2].state == "cancelled"

        # a failure is reported before run_task returns
        app.run_worker(ask(failing, background=False))
        await wait_for(pilot, lambda: dialog_ready(app) and isinstance(app.screen.dialog, ErrorDialog), what="report")
        assert not app.screen.dialog.query("#background")
        app.screen.dialog.end_modal(Command.OK)
        await wait_for(pilot, lambda: len(answers) == 4, what="returned")
        assert answers[3].state == "failed"


async def test_the_background_button_is_a_command():
    app = Desk()
    async with app.run_test(size=SIZE) as pilot:
        answers: list = []
        app.run_worker(_ask(app, answers))
        await wait_for(pilot, lambda: dialog_ready(app) and isinstance(app.screen.dialog, TaskDialog), what="dialog")
        app.screen.dialog.post_message(CommandMessage(CM_TASK_BACKGROUND))
        await wait_for(pilot, lambda: answers, what="sent back")
        assert answers[0].running
        answers[0].cancel()
        await wait_for(pilot, lambda: answers[0].state == "cancelled", what="cancelled")


async def _ask(app, answers):
    answers.append(await run_task(app, "Long", lambda task: asyncio.sleep(60)))


async def test_closing_the_app_cancels_its_tasks_and_waits_for_them():
    app = Desk()
    cleaned: list = []

    async def job(task):
        try:
            await process.run(SLEEPER)
        finally:
            await asyncio.sleep(0.05)  # a cleanup that takes a moment still runs to its end
            cleaned.append(True)

    async with app.run_test(size=SIZE) as pilot:
        task = start_task(app, "Sleep", job)
        await wait_for(pilot, lambda: process.running(), what="the process")
        app.exit()
    assert task.state == "cancelled" and cleaned == [True]
    assert not process.running()
    assert not any("cancelled" in n.message for n in app.notices)  # nobody is left to read it


async def test_the_notices_are_kept_and_listed():
    app = Desk()
    async with app.run_test(size=SIZE) as pilot:
        window = NoticesWindow()
        app.insert_window(window)
        await pilot.pause()
        assert window.list.items == ["(no notifications)"]
        app.notify("Saved [b]three[/b] files", title="Files")
        app.notify("No network", severity="error")
        assert [n.message for n in app.notices] == ["Saved three files", "No network"]
        await wait_for(pilot, lambda: len(window.list.items) == 2, what="listed")
        assert window.list.items[0].startswith("! ") and window.list.items[0].endswith("No network")
        assert window.list.items[1].endswith("Files: Saved three files")


# ---------------------------------------------------------------- inline

async def test_a_task_inline_ends_its_app_with_the_task():
    app = TaskApp("Count", counting)
    async with app.run_test(size=(60, 5)) as pilot:
        await wait_for(pilot, lambda: app.return_value is not None, what="the app's end")
    assert app.return_value.state == "done" and app.return_value.result == 5


async def test_esc_cancels_a_task_inline_and_its_processes():
    app = TaskApp("Sleep", lambda task: process.run(SLEEPER))
    async with app.run_test(size=(60, 5)) as pilot:
        await wait_for(pilot, lambda: process.running(), what="the process")
        await pilot.press("escape")
        await wait_for(pilot, lambda: app.return_value is not None, what="the app's end")
    assert app.return_value.state == "cancelled"
    assert not process.running()
