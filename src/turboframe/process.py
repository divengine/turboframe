# SPDX-License-Identifier: GPL-3.0-or-later
# Adapted from divengine/divide, src/divide/run/children.py and src/divide/run/git.py (Result, run),
# 1d59adf359eea5a8aab8542fba4eed00bb93542b;
# and divengine/turbodoo, src/turbodoo/services/children.py (options(group=), kill_group) and
# src/turbodoo/services/git.py (the gather's error read on cancel), a7c65ca882a3fd627f12d880a5ef6a85d03e054e;
# changes: one module for both; the app's names left out; run() takes any argv instead of git's, kills the
# group of a group=True process, and keeps a \r\n split between two reads as one line; quiet_env() is the
# environment both git runners built (src/divide/run/git.py, src/turbodoo/services/git.py: _env), without git's
# repository variables. communicate(), Output: the start/communicate/timeout/kill both applications repeat
# (turbodoo src/turbodoo/services/shells.py, a8fc86ffca3ad67eac3e3afeee0e7173142a61cd; divide
# src/divide/run/render.py, a48de210ec8505fb1185822d18baa000b3cb9e33, src/divide/run/forge.py,
# 705453d2bf4dceed35bb7ccd3987052057042675, src/divide/lang/php.py, which killed without reaping); command_line,
# split_arguments: turbodoo src/turbodoo/core/dap.py, 32ce9b7b15197e5fd1ce4d6aa35aea6cb2d842f5, with divide's
# fallback for bad quoting (src/divide/run/script.py split_args, a48de210ec8505fb1185822d18baa000b3cb9e33).
# v0.2.1: split_arguments splits by the C runtime's rules on Windows (#56); communicate keeps the output written
# before a timeout (#51).
"""The processes an application starts die with it, and never ask on its screen.

Language servers, debuggers, scripts, git: none of them may outlive the
application, whichever way it ends (its quit command, an error, Ctrl+C, a test
that leaves, a kill). Two guards:

- every process is started with ``options()``: on Linux the kernel sends it
  SIGTERM when the application dies (``PR_SET_PDEATHSIG``), even if the
  application is killed;
- every process is ``track()``-ed, and ``kill_all()`` (when the app closes,
  and at exit) kills the ones still running.

``start()`` does both for ``asyncio.create_subprocess_exec``. Once the app
closes (``closing()``), ``start()`` starts nothing more, and ``settle()`` waits
until no process is still being started: the app's loop must not close while
asyncio starts one (CPython gh-103847, Python 3.11 and 3.12). An app does, when
it mounts (another app may have closed on the same loop before, as in tests)::

    process.opening()

and when it unmounts::

    process.closing()
    await process.settle()
    process.kill_all()

``options(group=True)`` makes the process lead a session (and process group)
of its own on POSIX: it has no terminal to ask on (ssh, git), and
``kill_group()`` also ends what it started (a wrapper that starts node).

``quiet_env()`` is an environment in which nothing asks or pages: no
terminal prompt for credentials (git, its credential manager), no pager.

``run()`` runs a command to its end with its output line by line, the lines it
rewrites in place (``Receiving objects: 45%``) apart, an optional timeout, and
cancellation that kills it. ``communicate()`` runs one to its end with an input
and its whole output, killed (and reaped) when its time runs out.
``command_line()`` and ``split_arguments()`` show and read a command line as
this system's shell does.
"""

from __future__ import annotations

import asyncio
import atexit
import os
import re
import shlex
import signal
import subprocess
import sys
import weakref
from dataclasses import dataclass
from os import PathLike
from typing import Callable, Mapping, Sequence

from turboframe import hosting
from turboframe.hosting import ProgramsNotAllowed

__all__ = [
    "Output",
    "ProgramsNotAllowed",
    "Result",
    "command_line",
    "communicate",
    "split_arguments",
    "closing",
    "kill",
    "kill_all",
    "kill_group",
    "opening",
    "options",
    "quiet_env",
    "run",
    "running",
    "settle",
    "start",
    "track",
]

_PR_SET_PDEATHSIG = 1
_running: list = []  # asyncio.subprocess.Process (or anything with .returncode and .kill())
_starting: set = set()  # one future per process asyncio is still starting, done once it has
_closing: "weakref.WeakSet[asyncio.AbstractEventLoop]" = weakref.WeakSet()  # loops whose app is closing


def _die_with_parent() -> None:  # runs in the child, before exec
    import ctypes

    ctypes.CDLL(None, use_errno=True).prctl(_PR_SET_PDEATHSIG, signal.SIGTERM)


def options(*, group: bool = False) -> dict:
    """Keyword arguments for ``asyncio.create_subprocess_exec``. ``group``: on POSIX the process leads a
    session (and process group) of its own, so it has no terminal to ask on and ``kill_group`` also ends
    what it started."""
    found: dict = {"preexec_fn": _die_with_parent} if sys.platform.startswith("linux") else {}
    if group and sys.platform != "win32":
        found["start_new_session"] = True
    return found


def quiet_env(base: Mapping[str, str] | None = None) -> dict[str, str]:
    """``base`` (``os.environ`` by default) with prompts and pagers off: what a command started for the
    application, not for the user at a terminal, runs with (``run(..., env=quiet_env())``)."""
    return {**(os.environ if base is None else base), "GIT_TERMINAL_PROMPT": "0", "GCM_INTERACTIVE": "never",
            "GIT_PAGER": "cat", "PAGER": "cat"}


def track(process):
    """Remember ``process`` to kill it when the application ends; returns it."""
    _running[:] = [p for p in _running if p.returncode is None]
    if process is not None:
        _running.append(process)
    return process


async def start(*argv, group: bool = False, **kwargs):
    """``asyncio.create_subprocess_exec(*argv, **kwargs)`` with ``options(group=group)`` (which ``kwargs``
    may extend), ``track()``-ed. Raises ``asyncio.CancelledError`` once the app on this loop is closing, and
    ``ProgramsNotAllowed`` (an ``OSError``) in a hosted session that may not run programs (docs/multiuser-web.md,
    9); ``run()`` and ``communicate()`` start through it."""
    hosting.check_programs()
    loop = asyncio.get_running_loop()
    if loop in _closing:
        # e.g. a timer that fired as the app closed: nothing may start now (see settle())
        raise asyncio.CancelledError("the application is closing")
    started = loop.create_future()
    _starting.add(started)
    try:
        return track(await asyncio.create_subprocess_exec(*argv, **{**options(group=group), **kwargs}))
    finally:
        _starting.discard(started)
        started.set_result(None)


def closing() -> None:
    """The app on this loop is closing: ``start()`` starts nothing more on it."""
    _closing.add(asyncio.get_running_loop())


def opening() -> None:
    """An app runs on this loop (again): ``start()`` starts processes."""
    _closing.discard(asyncio.get_running_loop())


async def settle(timeout: float = 5.0) -> bool:
    """Wait (at most ``timeout`` seconds) until no process is still being started; True when none is.

    On Python 3.11 and 3.12 (CPython gh-103847, fixed in 3.13), a task cancelled while asyncio
    starts its process ends only once asyncio has connected that process's pipes. Closing the
    loop cancels every task at once, asyncio's own pipe connection among them: the task then
    waits for pipes that never connect, and the loop never closes. So whatever the app is
    starting must have started, or failed to, before its loop closes: when the app unmounts, it
    calls ``closing()`` (nothing new starts) and then settles."""
    loop = asyncio.get_running_loop()
    pending = [f for f in _starting if f.get_loop() is loop and not f.done()]
    if pending:
        await asyncio.wait(pending, timeout=timeout)
    return not any(f.get_loop() is loop and not f.done() for f in _starting)


def kill(process) -> None:
    """Kill ``process`` if it still runs (one that just ended is not an error)."""
    try:
        process.kill()
    except (ProcessLookupError, OSError):
        pass


def kill_group(process) -> None:
    """Kill what is left of the process group ``process`` leads (started with ``options(group=True)``), the
    leader too if it still runs. Call it as the leader ends: its id is not reused while the group has members.
    On Windows, and for a process that leads no group, it kills ``process`` alone."""
    if sys.platform == "win32":
        kill(process)
        return
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError, OSError):
        kill(process)


def running() -> list:
    return [p for p in _running if p.returncode is None]


def kill_all() -> None:
    """Kill every process the application started that still runs."""
    for process in running():
        kill(process)
    _running.clear()


atexit.register(kill_all)


@dataclass(frozen=True)
class Result:
    code: int
    output: str  # both streams, the lines joined with "\n"; the progress lines are not in it

    @property
    def ok(self) -> bool:
        return self.code == 0


async def run(argv: Sequence[str], *, cwd: str | PathLike | None = None, env: Mapping[str, str] | None = None,
              on_line: Callable[[str], None] | None = None, on_progress: Callable[[str], None] | None = None,
              stdin: str | None = None, timeout: float | None = None, group: bool = False) -> Result:
    """Run ``argv`` to its end. Its output (both streams) goes line by line to ``on_line``; the lines it
    rewrites in place (ending in a lone ``\\r``) go to ``on_progress``. ``stdin``: text written to it, else
    it reads nothing. ``group``: see ``options``; on a timeout or a cancel the whole group is killed.

    Raises ``OSError`` when it cannot start, ``TimeoutError`` after ``timeout`` seconds and
    ``asyncio.CancelledError`` when cancelled; the process has ended in both cases. ``TimeoutError`` is an
    ``OSError`` too: a caller that maps a failed start catches ``TimeoutError`` first::

        try:
            result = await process.run(argv, timeout=60)
        except TimeoutError:
            raise                       # still a timeout
        except OSError as exc:
            raise MyError(f"could not start: {exc}") from None"""
    proc = await start(
        *argv, group=group, cwd=None if cwd is None else str(cwd), env=None if env is None else dict(env),
        stdin=asyncio.subprocess.PIPE if stdin is not None else asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT,
    )
    output: list[str] = []

    async def feed() -> None:
        if stdin is not None and proc.stdin is not None:
            proc.stdin.write(stdin.encode("utf-8"))
            await proc.stdin.drain()
            proc.stdin.close()

    async def pump() -> None:
        assert proc.stdout is not None
        pending = b""
        while True:
            chunk = await proc.stdout.read(4096)
            if not chunk:
                break
            pending += chunk
            while True:
                match = re.search(rb"[\r\n]", pending)
                if match is None:
                    break
                end = match.start()
                if pending[end:] == b"\r":  # its \n (a whole line) may come with the next chunk: wait for it
                    break
                text = pending[:end].decode("utf-8", "replace")
                ending = pending[end:end + 1]
                pending = pending[end + 1:]
                if ending == b"\r":
                    if pending.startswith(b"\n"):  # \r\n: a whole line
                        pending = pending[1:]
                    else:
                        if text and on_progress is not None:
                            on_progress(text)
                        continue
                output.append(text)
                if on_line is not None:
                    on_line(text)
        if pending.endswith(b"\r"):  # the output ended on a line rewritten in place
            text = pending[:-1].decode("utf-8", "replace")
            if text and on_progress is not None:
                on_progress(text)
        elif pending:
            text = pending.decode("utf-8", "replace")
            output.append(text)
            if on_line is not None:
                on_line(text)

    gathered = asyncio.gather(feed(), pump(), proc.wait())
    # a cancelled run (the app closing meanwhile) leaves the gather's error unread: read it, quietly
    gathered.add_done_callback(lambda done: done.cancelled() or done.exception())
    try:
        await asyncio.wait_for(gathered, timeout)
    except (asyncio.CancelledError, TimeoutError):
        if group:
            kill_group(proc)
        else:
            kill(proc)
        await asyncio.shield(proc.wait())
        raise
    return Result(proc.returncode or 0, "\n".join(output))


@dataclass
class Output:
    """What ``communicate`` got: the exit code, standard output and error as bytes, and whether the time ran
    out (the process was killed then)."""

    code: int | None
    out: bytes
    err: bytes
    timed_out: bool = False

    def text(self, which: str = "out") -> str:
        """``out`` or ``err`` decoded as UTF-8, bad bytes replaced."""
        return getattr(self, which).decode("utf-8", "replace")


async def communicate(*argv: str, input: bytes | None = None, timeout: float | None = None, group: bool = False,
                      **kwargs) -> Output:
    """Run ``argv`` with ``input`` on its standard input, and wait for it (at most ``timeout`` seconds): its
    exit code and its whole output. Out of time, it is killed (its group, when ``group``), and the output is
    what it had written until then (``timed_out`` is True). Cancelled (a progress box stopped with Esc), it is
    killed and the cancel goes on.

    It never waits on a prompt: without ``input`` its standard input is empty. ``OSError`` (a program not
    found) is the caller's to word. ``kwargs`` go to the process (``cwd``, ``env``)."""
    process = await start(*argv, group=group, stdin=asyncio.subprocess.PIPE if input is not None
                          else asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE,
                          stderr=asyncio.subprocess.PIPE, **kwargs)
    out, err = bytearray(), bytearray()  # filled as it writes: what it wrote is there when the time runs out

    async def pump(stream: asyncio.StreamReader, sink: bytearray) -> None:
        while chunk := await stream.read(65536):
            sink += chunk

    async def feed() -> None:
        if process.stdin is None:
            return
        try:
            process.stdin.write(input or b"")
            await process.stdin.drain()
        except (BrokenPipeError, ConnectionResetError):  # it ended (or closed its input) before reading it all
            pass
        process.stdin.close()

    async def whole() -> None:
        await asyncio.gather(feed(), pump(process.stdout, out), pump(process.stderr, err))
        await process.wait()

    task = asyncio.ensure_future(whole())
    try:
        await asyncio.wait_for(asyncio.shield(task), timeout)
    except asyncio.TimeoutError:
        (kill_group if group else kill)(process)
        await asyncio.shield(process.wait())
        await _settle_pipes(task)
        return Output(process.returncode, bytes(out), bytes(err), timed_out=True)
    except asyncio.CancelledError:
        (kill_group if group else kill)(process)
        await asyncio.shield(process.wait())
        await _settle_pipes(task)
        raise
    return Output(process.returncode, bytes(out), bytes(err))


PIPE_GRACE = 1.0  # seconds a killed process's pipes get to give what is left in them


async def _settle_pipes(task: asyncio.Future) -> None:
    """After a kill: read what is left in the pipes (they end once the process is gone), but not for longer than
    ``PIPE_GRACE``: a child it started, outside its group, may hold them open."""
    if not task.done():
        await asyncio.wait({task}, timeout=PIPE_GRACE)
    if not task.done():
        task.cancel()
    try:
        await task
    except (asyncio.CancelledError, OSError):
        pass


def command_line(argv: list[str]) -> str:
    """``argv`` as this system's shell would take it: what a user is shown before a launch."""
    return subprocess.list2cmdline(argv) if sys.platform == "win32" else shlex.join(argv)


def split_arguments(text: str, *, strict: bool = False, windows: bool | None = None) -> list[str]:
    """Arguments typed on one line (Run > Parameters) as a program receives them: ``command_line``'s inverse.

    They are a program's arguments, not a shell's expression: nothing is expanded or interpreted (no variables,
    no ``*``, no ``|``, ``>``, ``;`` or ``&&``, no ``%VAR%`` or ``^``); those characters are plain text in the
    arguments. Quotes keep spaces and are not part of the argument; ``""`` (or ``''``) is an empty argument.

    - On POSIX (``windows`` False), the shell's quoting: ``'...'`` keeps everything, ``"..."`` and outside
      quotes a backslash escapes the next character.
    - On Windows (``windows`` True; by default, this system's), the Microsoft C runtime's, which a Python
      program started there applies to its command line and ``subprocess.list2cmdline`` writes for: backslashes
      are plain (``C:\\Users\\me``) except before a ``"``, where ``\\"`` is a quote in the argument and
      ``\\\\"`` a backslash before a quote that opens or closes; ``""`` inside quotes is a quote.

    Bad quoting (a quote left open): with ``strict``, ``ValueError``, for a dialog to say; otherwise the text is
    split on spaces, the quotes kept as typed."""
    if windows is None:
        windows = sys.platform == "win32"
    try:
        return _split_windows(text) if windows else shlex.split(text)
    except ValueError:
        if strict:
            raise
        return text.split()


def _split_windows(text: str) -> list[str]:
    """The C runtime's split of a command line's arguments (after the program's name)."""
    found: list[str] = []
    arg: list[str] = []
    started = quoted = False  # an argument is being read; inside quotes
    i, n = 0, len(text)
    while i < n:
        ch = text[i]
        if ch in " \t" and not quoted:
            if started:
                found.append("".join(arg))
                arg, started = [], False
            i += 1
            continue
        started = True
        if ch == "\\":
            run = i
            while i < n and text[i] == "\\":
                i += 1
            count = i - run
            if i < n and text[i] == '"':
                arg.append("\\" * (count // 2))
                if count % 2:  # \" : a quote in the argument
                    arg.append('"')
                    i += 1
                # an even count: the quote opens or closes, below
            else:
                arg.append("\\" * count)
            continue
        if ch == '"':
            if quoted and i + 1 < n and text[i + 1] == '"':  # "" inside quotes: a quote
                arg.append('"')
                i += 2
                continue
            quoted = not quoted
            i += 1
            continue
        arg.append(ch)
        i += 1
    if quoted:
        raise ValueError("No closing quotation")
    if started:
        found.append("".join(arg))
    return found
