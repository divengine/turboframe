# SPDX-License-Identifier: GPL-3.0-or-later
"""Background tasks: started, followed, sent to the background, stopped, and their errors reported (#20).

Textual's workers run the work; the progress box (``ui.progress``) shows one job that the user waits for. This
adds what an application with long jobs keeps writing again:

- ``start_task(app, title, job)``: ``job(task)`` runs in a worker; it says how far it is with
  ``task.progress(0.4, "file 4 of 10")`` and may run processes (``turboframe.process``: a cancel kills them).
  The ``Task`` says its ``state`` (``running``, ``done``, ``failed``, ``cancelled``), ``result``, ``error`` and
  ``details`` (the traceback). When it ends, a notification says so (``notify=False``: nothing).
- ``run_task(app, title, job)``: the same under a ``TaskDialog``, with the bar, the time and two buttons:
  Background (the dialog closes, the task goes on, in the task list) and Cancel. It returns the task, once it
  ended or went to the background; a failure is reported with ``report_error``.
- ``TaskListWindow``: every task of the app, with its state, bar, time and what it says; Enter on one that failed
  reports its error, Del cancels the one under the bar, ``clear()`` forgets those that ended.
- ``report_error(app, error, title=...)``: an ``ErrorDialog`` with the message, the details (a traceback) in a
  box that scrolls, and Copy.

When the app closes, Textual cancels the workers still running: each task ends ``cancelled``, its ``finally``
blocks run, and the processes it started are killed with the app's (``process.kill_all``).

From a worker::

    async def index(task):
        for n, path in enumerate(paths):
            task.progress(n / len(paths), path.name)
            await process.run(["indexer", str(path)])
        return len(paths)

    task = await run_task(app, "Index the project", index)
    if task.state == "done":
        app.notify(f"{task.result} files")
"""

from __future__ import annotations

import asyncio
import itertools
import time
import traceback
from collections.abc import Awaitable, Callable
from typing import Any

from rich.text import Text
from textual import events
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal
from textual.message import Message
from textual.widgets import Static, TextArea
from textual_vision.button import Button
from textual_vision.constants import Command

from turboframe.i18n import N_, _
from turboframe.ui.desktop import FRAMEWORK_COMMANDS
from turboframe.ui.dialogs import TVDialog
from turboframe.ui.progress import bar_text
from turboframe.ui.windows import MessageList, TVWindow

__all__ = ["CM_ERROR_COPY", "CM_TASK_BACKGROUND", "STATES", "ErrorDialog", "Task", "TaskDialog", "TaskListWindow", "TaskManager",
           "report_error", "run_task", "start_task", "tasks_of"]

CM_TASK_BACKGROUND = FRAMEWORK_COMMANDS[68]  # the task dialog's Background button
CM_ERROR_COPY = FRAMEWORK_COMMANDS[69]  # the error dialog's Copy button

STATES = {"running": N_("running"), "done": N_("done"), "failed": N_("failed"), "cancelled": N_("cancelled")}
MARKS = {"running": ">", "done": "+", "failed": "!", "cancelled": "x"}  # ASCII: the list's first column

_ids = itertools.count(1)


class Task:
    """One job and what it says. ``job(task)`` is called once, in a worker."""

    def __init__(self, manager: TaskManager, title: str, job: Callable[[Task], Awaitable[Any]], *,
                 notify: bool = True) -> None:
        self.id = next(_ids)
        self.manager = manager
        self.title = title
        self.job = job
        self.notify = notify
        self.state = "running"
        self.fraction: float | None = None  # None: it cannot say how far it is
        self.detail = ""
        self.result: Any = None
        self.error: BaseException | None = None
        self.details = ""  # the traceback of a failure
        self.started = time.monotonic()
        self.ended: float | None = None
        self.worker = None
        self._done = asyncio.Event()

    # ---------------------------------------------------------------- what the job says
    def progress(self, fraction: float | None, detail: str | None = None) -> None:
        """How far the job is, 0 to 1 (None: it cannot say), and what it does now."""
        self.fraction = None if fraction is None else max(0.0, min(1.0, fraction))
        if detail is not None:
            self.detail = detail
        self.manager.changed(self)

    def say(self, detail: str) -> None:
        """What the job does now."""
        self.detail = detail
        self.manager.changed(self)

    # ---------------------------------------------------------------- following it
    @property
    def running(self) -> bool:
        return self.state == "running"

    @property
    def elapsed(self) -> float:
        return (self.ended or time.monotonic()) - self.started

    def cancel(self) -> None:
        """Stop it (its processes are killed): it ends ``cancelled``."""
        if self.running and self.worker is not None:
            self.worker.cancel()

    async def wait(self) -> Task:
        """Until it ended, whichever way."""
        await self._done.wait()
        return self

    async def _run(self) -> None:
        try:
            self.result = await self.job(self)
        except asyncio.CancelledError:
            self._end("cancelled")
            raise
        except Exception as exc:  # reported, not raised: a task's failure must not close the app
            self.error = exc
            self.details = "".join(traceback.format_exception(exc))
            self._end("failed")
        else:
            if self.fraction is not None:
                self.fraction = 1.0
            self._end("done")

    def _end(self, state: str) -> None:
        self.state = state
        self.ended = time.monotonic()
        self._done.set()
        self.manager.ended(self)

    def line(self) -> str:
        """The task in one line of the task list."""
        if self.running:
            bar = bar_text(10, self.fraction, int(self.elapsed * 10)).plain
        else:
            bar = bar_text(10, self.fraction if self.fraction is not None else
                           (1.0 if self.state == "done" else 0.0)).plain
        percent = f"{round(self.fraction * 100):3d}%" if self.fraction is not None else "    "
        state = _(STATES[self.state])
        detail = str(self.error) if self.state == "failed" and self.error is not None else self.detail
        text = (f"{MARKS[self.state]} {self.title[:26]:<26} {state:<10} {bar} {percent} {self.elapsed:6.1f} s  "
                f"{detail}")
        return text  # the list clips what does not fit


class TaskManager:
    """The tasks of one app (``tasks_of(app)``)."""

    class Changed(Message):
        """A task started, said something or ended (posted to the app)."""

        def __init__(self, task: Task) -> None:
            super().__init__()
            self.task = task

    def __init__(self, app) -> None:
        self.app = app
        self.tasks: list[Task] = []

    def start(self, title: str, job: Callable[[Task], Awaitable[Any]], *, notify: bool = True) -> Task:
        task = Task(self, title, job, notify=notify)
        self.tasks.append(task)
        task.worker = self.app.run_worker(task._run(), name=f"task-{task.id}", group="turboframe-tasks",
                                          exit_on_error=False)
        self.changed(task)
        return task

    def running(self) -> list[Task]:
        return [task for task in self.tasks if task.running]

    def clear(self) -> None:
        """Forget the tasks that ended."""
        self.tasks = [task for task in self.tasks if task.running]
        self._show()

    def cancel_all(self) -> None:
        for task in self.running():
            task.cancel()

    async def shutdown(self, timeout: float = 3.0) -> bool:
        """Cancel the tasks still running and wait (at most ``timeout`` seconds) until they ended: their
        ``finally`` blocks have run. DesktopApp does it when it closes. False: some did not end in time."""
        running = self.running()
        self.closing = True
        for task in running:
            task.cancel()
        if not running:
            return True
        done, pending = await asyncio.wait([asyncio.ensure_future(task.wait()) for task in running],
                                           timeout=timeout)
        for waiter in pending:
            waiter.cancel()
        return not pending

    closing = False  # the app closes: no notifications

    def changed(self, task: Task) -> None:
        if self.app.is_running and not self.closing:
            self.app.post_message(self.Changed(task))
            self._show()

    def _show(self) -> None:
        if self.app.is_running and not self.closing:
            for window in self.app.query(TaskListWindow):
                window.refresh_list()

    def ended(self, task: Task) -> None:
        self.changed(task)
        if not task.notify or not self.app.is_running or self.closing:
            return
        if task.state == "done":
            self.app.notify(_("{title}: done").format(title=task.title), title=_("Task"), markup=False)
        elif task.state == "failed":
            self.app.notify(_("{title}: {error}").format(title=task.title, error=task.error), title=_("Task failed"),
                            severity="error", markup=False)
        elif task.state == "cancelled":
            self.app.notify(_("{title}: cancelled").format(title=task.title), title=_("Task"), severity="warning",
                            markup=False)


def tasks_of(app) -> TaskManager:
    """The app's tasks (made the first time they are asked for)."""
    manager = getattr(app, "_turboframe_tasks", None)
    if manager is None:
        manager = app._turboframe_tasks = TaskManager(app)
    return manager


def start_task(app, title: str, job: Callable[[Task], Awaitable[Any]], *, notify: bool = True) -> Task:
    """Run ``job(task)`` in the background; the task list shows it."""
    return tasks_of(app).start(title, job, notify=notify)


# -------------------------------------------------------------------- the task dialog

class TaskDialog(TVDialog):
    """One task while the user waits for it: what it says, the bar, the time; Background and Cancel."""

    DEFAULT_CSS = """
    TaskDialog { width: 60; height: 9; }
    TaskDialog > .tv-window-content { margin: 1 2 0 2; }
    TaskDialog .task-detail { width: 1fr; height: 1; }
    TaskDialog .task-bar { width: 1fr; height: 1; margin-top: 1; }
    TaskDialog .task-time { width: 1fr; height: 1; }
    """

    def __init__(self, task: Task, *, background: bool = True) -> None:
        super().__init__(title=task.title)
        self.work = task
        self.background = background
        self.sent_back = False
        self.detail = Static("", classes="task-detail", markup=False)
        self.bar = Static("", classes="task-bar", markup=False)
        self.clock = Static("", classes="task-time", markup=False)

    def compose_content(self) -> ComposeResult:
        yield self.detail
        yield self.bar
        yield self.clock
        with Horizontal(classes="dlg-buttons"):
            if self.background:
                yield Button(_("~B~ackground"), CM_TASK_BACKGROUND, is_default=True, id="background")
            yield Button(_("Cancel"), Command.CANCEL, id="cancel")

    def on_mount(self) -> None:
        self.set_interval(0.1, self.show)
        self.show()

    def show(self) -> None:
        task = self.work
        self.detail.update(task.detail or _("Working..."))
        width = max(10, self.bar.size.width - 5 if self.bar.size.width else 45)
        bar = bar_text(width, task.fraction, int(task.elapsed * 10))
        if task.fraction is not None:
            bar.append(f"{round(task.fraction * 100):4d}%")
        self.bar.update(bar)
        self.clock.update(_("{seconds:.1f} s").format(seconds=task.elapsed))
        if not task.running and self.is_attached:
            self.end_modal(Command.OK)

    def on_command_message(self, message) -> None:
        if message.command == CM_TASK_BACKGROUND:
            message.stop()
            self.sent_back = True
            self.end_modal(Command.OK)
            return
        super().on_command_message(message)

    def valid(self, command: Command) -> bool:
        if command == Command.CANCEL:
            self.work.cancel()
        return True


async def run_task(app, title: str, job: Callable[[Task], Awaitable[Any]], *, background: bool = True) -> Task:
    """``job(task)`` under a ``TaskDialog``; the task once it ended or went to the background (``running``
    still). A failure is reported (``report_error``) before it returns. Call from a worker."""
    task = start_task(app, title, job, notify=False)
    dialog = TaskDialog(task, background=background)
    await app.run_dialog(dialog)
    if dialog.sent_back and task.running:
        task.notify = True  # the user will not see it end: a notification will say
        return task
    if task.running:  # Cancel: wait for its cancel to land (its processes killed)
        await task.wait()
    if task.state == "failed":
        await report_error(app, task.error, title=task.title, details=task.details)
    return task


# -------------------------------------------------------------------- the task list

class TaskListWindow(TVWindow):
    """The app's tasks. Enter on one that failed: its error; Del: cancel the one under the bar."""

    BINDINGS = [Binding("delete", "cancel_task", show=False)]

    def __init__(self, title: str = "", *, number: int = 0) -> None:
        super().__init__(title or _("Tasks"), number=number)
        self.list = TaskList([])
        self.shown: list[Task] = []

    def compose_content(self) -> ComposeResult:
        yield self.list

    def on_mount(self) -> None:
        self.refresh_list()
        self.set_interval(0.5, self._tick)

    def _tick(self) -> None:
        if any(task.running for task in self.shown):
            self.refresh_list()

    def refresh_list(self) -> None:
        manager = tasks_of(self.app)
        keep = self.list.original(self.list.current) if self.shown else 0
        self.shown = list(manager.tasks)
        lines = [task.line() for task in self.shown] or [_("(no tasks)")]
        self.list.set_list(lines)
        if self.shown and 0 < keep < len(self.shown):
            self.list.focus_original(keep)

    def chosen(self) -> Task | None:
        if not self.shown:
            return None
        index = self.list.original(self.list.current)
        return self.shown[index] if 0 <= index < len(self.shown) else None

    def action_cancel_task(self) -> None:
        task = self.chosen()
        if task is not None:
            task.cancel()

    def clear(self) -> None:
        """Forget the tasks that ended."""
        tasks_of(self.app).clear()

    def details(self) -> None:
        task = self.chosen()
        if task is not None and task.state == "failed":
            self.app.run_worker(report_error(self.app, task.error, title=task.title, details=task.details),
                                group="dialog", exclusive=True)


class TaskList(MessageList):
    def select_item(self, item: int) -> None:
        window = next((a for a in self.ancestors if isinstance(a, TaskListWindow)), None)
        if window is not None:
            window.details()


# -------------------------------------------------------------------- errors

class ErrorDialog(TVDialog):
    """An error: its message, the details (a traceback) in a box that scrolls, Copy and OK."""

    DEFAULT_CSS = """
    ErrorDialog { width: 76; height: 20; max-height: 100%; }
    ErrorDialog > .tv-window-content { margin: 1 2 0 2; }
    ErrorDialog .error-message { width: 1fr; height: auto; max-height: 4; }
    ErrorDialog TextArea { height: 1fr; margin-top: 1; }
    """

    def __init__(self, title: str, message: str, details: str = "") -> None:
        super().__init__(title=title or _("Error"))
        self.message = message
        self.details = details

    def compose_content(self) -> ComposeResult:
        yield Static(Text(self.message), classes="error-message")
        if self.details:
            yield TextArea(self.details, read_only=True, show_line_numbers=False, soft_wrap=False)
        with Horizontal(classes="dlg-buttons"):
            yield Button(_("O~K~"), Command.OK, is_default=True, id="ok")
            if self.details:
                yield Button(_("~C~opy"), CM_ERROR_COPY, id="copy")

    def on_command_message(self, message) -> None:
        if message.command == CM_ERROR_COPY:
            message.stop()
            self.app.copy_to_clipboard(f"{self.message}\n\n{self.details}")
            self.app.notify(_("The error is in the clipboard"), markup=False)
            return
        super().on_command_message(message)

    def on_key(self, event: events.Key) -> None:
        if event.key == "enter" and isinstance(self.screen.focused, TextArea):
            event.stop()
            self.end_modal(Command.OK)
            return
        super().on_key(event)


async def report_error(app, error: BaseException | str | None, *, title: str = "", details: str = "") -> None:
    """Show ``error`` (an exception: its message, and its traceback as the details unless given)."""
    if isinstance(error, BaseException):
        message = f"{type(error).__name__}: {error}" if str(error) else type(error).__name__
        details = details or "".join(traceback.format_exception(error))
    else:
        message = error or _("Something went wrong")
    await app.run_dialog(ErrorDialog(title, message, details))
