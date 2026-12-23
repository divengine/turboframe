# SPDX-License-Identifier: GPL-3.0-or-later
"""examples/tasks: what its docstrings say to try (the desktop; the inline tool's jobs)."""

from __future__ import annotations

import sys
from pathlib import Path

from textual_vision.constants import Command
from textual_vision.events import CommandMessage

from turboframe import process
from turboframe.testing import dialog_ready, wait_for
from turboframe.ui.inline import TaskApp
from turboframe.ui.notices import NoticesWindow
from turboframe.ui.tasks import ErrorDialog, TaskDialog, TaskListWindow, tasks_of

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "examples" / "tasks"))

import inline_tasks  # noqa: E402
import tasks_desk as desk  # noqa: E402

SIZE = (120, 34)


async def test_the_desk_counts_runs_a_process_fails_and_lists():
    app = desk.TasksDesk()
    async with app.run_test(size=SIZE) as pilot:
        await wait_for(pilot, lambda: app.query(TaskListWindow), what="the task list")
        await pilot.press("f5")
        await wait_for(pilot, lambda: dialog_ready(app) and isinstance(app.screen.dialog, TaskDialog), what="dialog")
        await pilot.press("enter")  # Background
        await wait_for(pilot, lambda: not isinstance(getattr(app.screen, "dialog", None), TaskDialog), what="closed")
        assert tasks_of(app).running()[0].title == "Count to 100"

        app.post_message(CommandMessage(desk.CM_PROCESS))
        await wait_for(pilot, lambda: process.running(), what="the child process")
        child = next(t for t in tasks_of(app).tasks if t.title == "A child process")
        await wait_for(pilot, lambda: child.detail.startswith("line "), what="its lines")
        window = app.query_one(TaskListWindow)
        app.desktop.current = window
        window.list.focus()
        window.list.focus_original(tasks_of(app).tasks.index(child))
        await pilot.press("delete")
        await wait_for(pilot, lambda: child.state == "cancelled" and not process.running(), what="killed")

        await pilot.press("f7")
        await wait_for(pilot, lambda: dialog_ready(app) and isinstance(app.screen.dialog, ErrorDialog), what="error",
                       timeout=15)
        assert "LookupError" in app.screen.dialog.message
        app.screen.dialog.end_modal(Command.OK)

        await pilot.press("f4")
        await wait_for(pilot, lambda: app.query(NoticesWindow), what="the notifications")
        assert any("cancelled" in n.message for n in app.notices)


async def test_alt_x_cancels_what_runs():
    app = desk.TasksDesk()
    async with app.run_test(size=SIZE) as pilot:
        app.post_message(CommandMessage(desk.CM_THREE))
        app.post_message(CommandMessage(desk.CM_PROCESS))
        await wait_for(pilot, lambda: process.running() and len(tasks_of(app).running()) == 4, what="four tasks")
        tasks = list(tasks_of(app).tasks)
        await pilot.press("alt+x")
    assert all(task.state == "cancelled" for task in tasks)
    assert not process.running()


async def test_the_inline_tool_downloads_and_fails():
    app = TaskApp("Download", inline_tasks.download("a.dat", False, 0.2))
    async with app.run_test(size=(60, 5)) as pilot:
        await wait_for(pilot, lambda: app.return_value is not None, what="done")
    assert app.return_value.state == "done" and app.return_value.result == "a.dat"
    assert app.return_value.fraction == 1.0
    app = TaskApp("Download", inline_tasks.download("b.dat", True, 0.2))
    async with app.run_test(size=(60, 5)) as pilot:
        await wait_for(pilot, lambda: app.return_value is not None, what="failed")
    assert app.return_value.state == "failed" and "closed the connection" in str(app.return_value.error)
