# SPDX-License-Identifier: GPL-3.0-or-later
"""Tasks (#20): jobs in the background, a dialog to wait for one, the task list, errors and notifications.

    python examples/tasks/tasks_desk.py   (or ... --web)

What to try:

- Task > Count (F5): a job that counts to 100 under the task dialog. Background (Enter) closes the dialog and the
  job goes on: Window > Tasks (F3) shows it with its bar; a notification says when it ends. Cancel stops it.
- Task > Run a process (F6): a child process (Python) prints a line every half second; the task shows the last
  one. Del in the task list cancels it, and the process is killed with it.
- Task > Fail (F7): a job that fails. Its error opens with the message, the traceback and Copy; in the task list
  it stays marked ``!``, and Enter on it shows the error again.
- Task > Three at once: three jobs in the background, side by side in the task list.
- Window > Notifications (F4): every notification shown so far, the newest first.
- Alt+X while jobs run: they are cancelled, their processes killed, and the terminal is back as it was.
"""

from __future__ import annotations

import asyncio
import random
import sys

from textual import work
from textual_vision.constants import Command
from textual_vision.menus import Menu, Separator, SubMenu
from textual_vision.status_line import StatusDef

from turboframe import process, web
from turboframe.ui.app import DesktopApp
from turboframe.ui.commands import CommandDef
from turboframe.ui.notices import NoticesMixin, NoticesWindow
from turboframe.ui.tasks import Task, TaskListWindow, run_task, start_task

CM_COUNT, CM_PROCESS, CM_FAIL, CM_THREE, CM_TASKS, CM_NOTICES, CM_CLEAR = (Command.USER + n for n in range(1, 8))

CHILD = """
import sys, time
for n in range(1, 41):
    print(f"line {n} of 40", flush=True)
    time.sleep(0.5)
"""


async def count(task: Task, to: int = 100, pause: float = 0.05) -> int:
    for n in range(to):
        task.progress(n / to, f"{n} of {to}")
        await asyncio.sleep(pause)
    task.progress(1.0, f"{to} of {to}")
    return to


async def child_process(task: Task) -> int:
    lines = 0

    def line(text: str) -> None:
        nonlocal lines
        lines += 1
        task.progress(lines / 40, text)

    result = await process.run([sys.executable, "-c", CHILD], on_line=line)
    return result.returncode


async def fail(task: Task) -> None:
    task.say("Reading the configuration")
    await asyncio.sleep(0.5)
    settings = {"name": "demo"}
    raise LookupError(f"no 'port' in {settings}")


class TasksDesk(NoticesMixin, DesktopApp):
    TITLE = "Tasks"
    COMMAND_DEFS = [
        CommandDef(CM_COUNT, "task.count", "~C~ount", "f5", "Count to 100 under the task dialog"),
        CommandDef(CM_PROCESS, "task.process", "Run a ~p~rocess", "f6", "A child process in the background"),
        CommandDef(CM_FAIL, "task.fail", "~F~ail", "f7", "A job that fails"),
        CommandDef(CM_THREE, "task.three", "~T~hree at once", "", "Three jobs in the background"),
        CommandDef(CM_CLEAR, "task.clear", "C~l~ear finished", "", "Forget the tasks that ended"),
        CommandDef(Command.QUIT, "app.quit", "E~x~it", "alt+x", "Leave (running tasks are cancelled)"),
        CommandDef(CM_TASKS, "window.tasks", "~T~asks", "f3", "The task list"),
        CommandDef(CM_NOTICES, "window.notices", "~N~otifications", "f4", "The notifications shown so far"),
    ]

    def init_menu_bar(self) -> Menu:
        item = self.menu_item
        return Menu([
            SubMenu("~T~ask", item(CM_COUNT), item(CM_PROCESS), item(CM_FAIL), item(CM_THREE), Separator(),
                    item(CM_CLEAR), Separator(), item(Command.QUIT)),
            SubMenu("~W~indow", item(CM_TASKS), item(CM_NOTICES)),
        ])

    def init_status_line(self) -> list[StatusDef]:
        return [StatusDef(0, 0xFFFF, [self.status_item(c) for c in (CM_TASKS, CM_COUNT, CM_PROCESS, Command.QUIT)])]

    def on_mount(self) -> None:
        self.show_tasks()

    def show_tasks(self) -> TaskListWindow:
        window = next(iter(self.query(TaskListWindow)), None)
        if window is None:
            window = TaskListWindow()
            self.insert_window(window)
        else:
            self.desktop.current = window
        return window

    def show_notices(self) -> None:
        window = next(iter(self.query(NoticesWindow)), None)
        if window is None:
            self.insert_window(NoticesWindow())
        else:
            self.desktop.current = window

    @work(group="dialog", exclusive=True)
    async def wait_for(self, title: str, job) -> None:
        task = await run_task(self, title, job)
        if task.state == "done":
            self.hint(f"{task.title}: {task.result}")

    def on_command_message(self, message) -> None:
        command = message.command
        if command == CM_COUNT:
            self.wait_for("Count to 100", count)
        elif command == CM_PROCESS:
            start_task(self, "A child process", child_process)
            self.show_tasks()
        elif command == CM_FAIL:
            self.wait_for("Read the configuration", fail)
        elif command == CM_THREE:
            for name in ("Alpha", "Beta", "Gamma"):
                start_task(self, name, lambda task: count(task, random.randint(40, 120), 0.05))
            self.show_tasks()
        elif command == CM_CLEAR:
            self.show_tasks().clear()
        elif command == CM_TASKS:
            self.show_tasks()
        elif command == CM_NOTICES:
            self.show_notices()
        else:
            return
        message.prevent_default()


def main() -> None:
    if not web.launch(title="Tasks"):
        TasksDesk().run()


if __name__ == "__main__":
    sys.exit(main())
