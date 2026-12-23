# SPDX-License-Identifier: GPL-3.0-or-later
"""Small applications inline: under the shell's prompt, not over the whole screen, and back to it (#20).

The desktop takes the whole screen. A command-line tool often needs less: a bar while it works, a question,
then its output where the user typed the command. Textual runs an app inline (``App.run(inline=True)``); this
gives the patterns:

- ``run_inline(app)``: runs ``app`` inline and returns its return value. What it drew stays in the terminal
  (``keep=False``: it is cleared). Textual has no inline mode on Windows: there the app takes the screen while
  it runs, and the terminal is as it was afterwards.
- ``run_task_inline(title, job)``: ``job(task)`` (as for ``ui.tasks``: ``task.progress(0.5, "detail")``) under a
  line with the title, the bar, the time and what the job says; Esc or Ctrl+C cancels (its processes are
  killed). It returns the ``Task``: ``state`` (``done``, ``failed``, ``cancelled``), ``result``, ``error``.
  ``inline=False`` runs it over the whole screen instead.

::

    task = run_task_inline("Download", download)
    if task.state != "done":
        sys.exit(1)
    print(f"{task.result} files")      # under the bar, in the terminal
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any

from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.widgets import Static

from turboframe import process
from turboframe.i18n import _
from turboframe.ui.progress import bar_text
from turboframe.ui.tasks import STATES, Task, TaskManager, start_task, tasks_of

__all__ = ["TaskApp", "run_inline", "run_task_inline"]


def run_inline(app: App, *, keep: bool = True) -> Any:
    """Run ``app`` inline (over the whole screen on Windows) and return its return value."""
    return app.run(inline=True, inline_no_clear=keep)


class TaskApp(App):
    """One task in three lines: the title and what it says, the bar, the keys. It exits when the task ends,
    with the task as its return value."""

    DEFAULT_CSS = """
    TaskApp { background: transparent; }
    TaskApp Screen, TaskApp Screen:inline { height: auto; background: transparent; border: none; }  /* Textual's inline border is not CP437 */
    TaskApp .task-title { height: 1; text-style: bold; }
    TaskApp .task-bar { height: 1; }
    TaskApp .task-keys { height: 1; color: $text-muted; }
    """

    BINDINGS = [Binding("escape", "cancel", show=False), Binding("ctrl+c", "cancel", show=False, priority=True)]

    def __init__(self, title: str, job: Callable[[Task], Awaitable[Any]], *, width: int = 50) -> None:
        super().__init__()
        self.work_title = title
        self.job = job
        self.bar_width = width
        self.work: Task | None = None
        self.heading = Static("", classes="task-title", markup=False)
        self.bar = Static("", classes="task-bar", markup=False)
        self.keys = Static(_("Esc cancels"), classes="task-keys", markup=False)

    def compose(self) -> ComposeResult:
        yield self.heading
        yield self.bar
        yield self.keys

    def on_mount(self) -> None:
        process.opening()
        self.work = start_task(self, self.work_title, self.job, notify=False)
        self.set_interval(0.1, self.show)
        self.show()

    def on_task_manager_changed(self, message: TaskManager.Changed) -> None:
        if message.task is self.work and not self.work.running:
            self.show()
            self.exit(self.work)

    def show(self) -> None:
        task = self.work
        if task is None:
            return
        detail = f": {task.detail}" if task.detail else ""
        self.heading.update(f"{task.title}{detail}")
        if task.running or task.fraction is not None:
            bar = bar_text(self.bar_width, task.fraction, int(task.elapsed * 10))
        else:
            bar = bar_text(self.bar_width, 1.0 if task.state == "done" else 0.0)
        if task.fraction is not None:
            bar.append(f"{round(task.fraction * 100):4d}%")
        bar.append(f"  {task.elapsed:.1f} s")
        self.bar.update(bar)
        if not task.running:
            self.keys.update(_(STATES[task.state]))

    def action_cancel(self) -> None:
        if self.work is not None and self.work.running:
            self.keys.update(_("Stopping..."))
            self.work.cancel()

    async def on_unmount(self) -> None:
        await tasks_of(self).shutdown()
        process.closing()
        await process.settle()
        process.kill_all()


def run_task_inline(title: str, job: Callable[[Task], Awaitable[Any]], *, inline: bool = True,
                    keep: bool = True) -> Task:
    """``job(task)`` under a bar, inline (``inline=False``: over the whole screen); the task once it ended."""
    app = TaskApp(title, job)
    if inline:
        result = run_inline(app, keep=keep)
    else:
        result = app.run()
    return result if isinstance(result, Task) else app.task  # type: ignore[return-value]
