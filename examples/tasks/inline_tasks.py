# SPDX-License-Identifier: GPL-3.0-or-later
"""A command-line tool with bars inline (#20): under the prompt, not over the whole screen, and back to the shell.

    python examples/tasks/inline_tasks.py [--files N] [--seconds S] [--fail] [--fullscreen]

It "downloads" N files (3 by default) one after another, each under its own bar, through a child process that
prints how far it is; what it printed stays in the terminal, followed by a summary, and the shell's prompt comes
back. Esc or Ctrl+C stops the file in progress (the child process is killed): the tool says so and exits with
code 1; ``--fail`` makes the second file fail (code 2). ``--fullscreen`` runs each bar over the whole screen
instead, as Textual does on Windows, where it has no inline mode.
"""

from __future__ import annotations

import argparse
import sys

from turboframe import process
from turboframe.ui.inline import run_task_inline
from turboframe.ui.tasks import Task

CHILD = """
import sys, time
for n in range(1, 21):
    print(f"{n * 5}%", flush=True)
    time.sleep(float(sys.argv[1]) / 20)
"""


def download(name: str, fail: bool, seconds: float = 1.0):
    async def job(task: Task) -> str:
        def line(text: str) -> None:
            task.progress(int(text.rstrip("%")) / 100, name)

        await process.run([sys.executable, "-c", CHILD, str(seconds)], on_line=line)
        if fail:
            raise ConnectionError(f"{name}: the server closed the connection")
        return name

    return job


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Bars inline")
    parser.add_argument("--files", type=int, default=3)
    parser.add_argument("--fail", action="store_true", help="the second file fails")
    parser.add_argument("--seconds", type=float, default=1.0, help="how long each file takes")
    parser.add_argument("--fullscreen", action="store_true", help="each bar over the whole screen")
    args = parser.parse_args(argv)
    done = []
    for n in range(1, args.files + 1):
        name = f"file-{n}.dat"
        task = run_task_inline(f"Downloading {n} of {args.files}", download(name, args.fail and n == 2, args.seconds),
                               inline=not args.fullscreen)
        if task.state == "cancelled":
            print(f"Stopped at {name}; {len(done)} downloaded.")
            return 1
        if task.state == "failed":
            print(f"Failed: {task.error}; {len(done)} downloaded.")
            return 2
        done.append(task.result)
        print(f"Downloaded {task.result} in {task.elapsed:.1f} s")
    print(f"All {len(done)} files downloaded.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
