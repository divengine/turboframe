# SPDX-License-Identifier: GPL-3.0-or-later
"""A local program on a pseudo-terminal, as a console's channel (docs/console.md, 4.1 and 4.1.1).

``open_local(argv)`` starts ``argv`` (never parsed by a shell) on a pseudo-terminal of the size given and returns a
``LocalChannel``, which follows the channel's rules of ``console.channel``.

- **Linux**: a PTY from the standard library. The program is started with ``os.posix_spawn(..., setsid=True)`` and
  file actions that open the PTY's slave by its path, so it leads a new session with the PTY as its controlling
  terminal (a shell has job control) and no Python code runs in the child between fork and exec. A Python built
  against a glibc older than 2.26 (the ones uv installs) has no ``setsid`` there: ``subprocess`` starts
  ``/bin/sh`` in a new session, which opens the slave by its path and is replaced by the program (``exec``: the
  same process), with the same result. The master is read only when ``read()`` is awaited, so the kernel's buffer
  is the backpressure. ``close()`` hangs up (SIGHUP to the foreground group, the master closed), waits
  ``CLOSE_GRACE`` for the program, then kills with SIGKILL every process still in its session.
- **Windows**: ConPTY through pywinpty (the ``console`` extra). The program is put in a job object that kills what
  is left in it when it closes; a reader thread fills a bounded queue. ``close()`` ends the program, then closes
  the job.

A process that deliberately leaves the session (``setsid``, daemons) or the job (a service, the Task Scheduler)
is not reached: docs/console.md, 4.1.1, says what is promised and what is not.

Each channel is registered with ``turboframe.process``, so ``kill_all()`` and the application's exit reach a
console whose window was never closed.
"""

from __future__ import annotations

import asyncio
import errno
import os
import signal
import struct
import subprocess
import sys
import threading
import time
from collections import deque
from collections.abc import Mapping, Sequence
from pathlib import Path

from turboframe import hosting, process
from turboframe.console.channel import CLOSE_GRACE, MAX_AHEAD, MAX_PENDING, MAX_READ, ChannelFull

__all__ = ["LocalChannel", "default_shell", "open_local"]


def default_shell() -> list[str]:
    """The user's shell: ``$SHELL`` or ``/bin/sh`` on Linux, ``%COMSPEC%`` or ``cmd.exe`` on Windows."""
    if sys.platform == "win32":
        return [os.environ.get("COMSPEC") or "cmd.exe"]
    return [os.environ.get("SHELL") or "/bin/sh"]


def _environment(env: Mapping[str, str] | None) -> dict[str, str]:
    """The program's environment: ``env``, or the application's own; ``TERM`` is the console's (an xterm), unless
    ``env`` sets it: the application's own ``TERM`` names the terminal it runs in, not the console."""
    if env is None:
        return {**os.environ, "TERM": "xterm-256color"}
    return {"TERM": "xterm-256color", **env}


async def open_local(argv: Sequence[str] | None = None, *, cwd: str | Path | None = None,
                     env: Mapping[str, str] | None = None, cols: int = 80, rows: int = 24) -> LocalChannel:
    """Start ``argv`` (``default_shell()`` by default) on a pseudo-terminal of ``cols`` by ``rows``.
    ``turboframe.hosting.ProgramsNotAllowed`` in a hosted session that may not run programs."""
    hosting.check_programs()
    argv = list(argv) if argv else default_shell()
    if cols < 1 or rows < 1:
        raise ValueError(f"not a size: {cols}x{rows}")
    if any(not isinstance(a, str) for a in argv):
        raise TypeError("argv must be strings")
    channel: LocalChannel = (_WindowsChannel if sys.platform == "win32" else _PosixChannel)()
    await channel._start(argv, None if cwd is None else str(cwd), _environment(env), cols, rows)
    process.track(channel)
    return channel


class LocalChannel:
    """A local program on a pseudo-terminal. Made by ``open_local``."""

    pid: int = 0

    def __init__(self) -> None:
        self._ended = False  # the output ended
        self._closed = False
        self._closing: asyncio.Future | None = None
        self._status: int | None = None
        self._failure: str | None = None
        self.pending = 0  # input the program has not taken yet

    async def _start(self, argv: list[str], cwd: str | None, env: dict[str, str], cols: int, rows: int) -> None:
        raise NotImplementedError

    @property
    def exit_status(self) -> int | None:
        """The program's status once ``close()`` returned (a negative number: the signal that ended it)."""
        return self._status if self._closed else None

    @property
    def failure(self) -> str | None:
        return self._failure

    @property
    def returncode(self) -> int | None:  # for turboframe.process: None while the program runs
        return self._status if self._reaped() else None

    def _reaped(self) -> bool:
        raise NotImplementedError

    def kill(self) -> None:
        """End the program and what it left at once, without waiting (``turboframe.process.kill_all``)."""
        raise NotImplementedError

    async def close(self) -> None:
        if self._closing is None:
            self._closing = asyncio.ensure_future(self._close())
        await asyncio.shield(self._closing)

    async def _close(self) -> None:
        raise NotImplementedError


# ---------------------------------------------------------------------------------------------------- Linux
class _PosixChannel(LocalChannel):
    def __init__(self) -> None:
        super().__init__()
        self._master = -1
        self._output: deque[bytes] = deque()  # what the program wrote before it ended, read after
        self._input: deque[bytes] = deque()
        self._loop: asyncio.AbstractEventLoop | None = None
        self._readable: asyncio.Future | None = None
        self._writing = False
        self._pidfd = -1
        self._exited = False
        self._last_look: float | None = None

    async def _start(self, argv, cwd, env, cols, rows) -> None:
        import fcntl
        import pty
        import termios

        self._loop = asyncio.get_running_loop()
        master, slave = pty.openpty()
        try:
            fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))
            path = os.ttyname(slave)
            actions = [(os.POSIX_SPAWN_CLOSE, master), (os.POSIX_SPAWN_OPEN, 0, path, os.O_RDWR, 0),
                       (os.POSIX_SPAWN_DUP2, 0, 1), (os.POSIX_SPAWN_DUP2, 0, 2)]
            if cwd is not None:
                if not os.path.isdir(cwd):
                    raise FileNotFoundError(f"no such folder: {cwd}")
                argv, env = self._in_folder(argv, cwd, env)
            program = argv[0] if os.sep in argv[0] else _which(argv[0], env)
            try:
                self.pid = os.posix_spawn(program, argv, env, setsid=True, file_actions=actions,
                                          setsigdef=(signal.SIGPIPE, signal.SIGXFSZ))  # Python ignores them
            except NotImplementedError:  # this Python was built without POSIX_SPAWN_SETSID; nothing was started
                self.pid = self._spawn_by_shell(program, argv, env, slave, path)
        except BaseException:
            os.close(master)
            raise
        finally:
            os.close(slave)
        os.set_blocking(master, False)
        self._master = master
        if hasattr(os, "pidfd_open"):
            try:
                self._pidfd = os.pidfd_open(self.pid)
                self._loop.add_reader(self._pidfd, self._on_exit)
            except OSError:
                self._pidfd = -1

    @staticmethod
    def _spawn_by_shell(program: str, argv: list[str], env: dict[str, str], slave: int, path: str) -> int:
        # subprocess makes the new session in C (no Python in the child, unlike preexec_fn), but the terminal becomes
        # the session's only when its leader opens it: the POSIX shell does, then argv replaces it. The shell gets
        # the slave already open: with no slave open, a read of the master would take it for the program's end.
        if not os.path.exists(program):  # told here, as posix_spawn does, not by the shell inside the console
            raise FileNotFoundError(errno.ENOENT, os.strerror(errno.ENOENT), program)
        if os.path.isdir(program) or not os.access(program, os.X_OK):
            raise PermissionError(errno.EACCES, os.strerror(errno.EACCES), program)
        child = subprocess.Popen(["/bin/sh", "-c", 'exec 0<>"$0" 1>&0 2>&0; exec "$@"', path, *argv], env=env,
                                 start_new_session=True, stdin=slave, stdout=slave, stderr=slave)
        child.returncode = 0  # the channel reaps the process (_reap): Popen must not, or its status would be lost
        return child.pid

    @staticmethod
    def _in_folder(argv: list[str], cwd: str, env: dict[str, str]) -> tuple[list[str], dict[str, str]]:
        # os.posix_spawn has no working folder, and changing the parent's would race with its threads: the POSIX
        # shell enters the folder, then argv replaces it (exec: the same process, the same session). Not
        # sys.executable: in a frozen application (PyInstaller) that is the application, not Python.
        if os.sep not in argv[0]:
            _which(argv[0], env)  # a missing program is told here, not by the shell
        return ["/bin/sh", "-c", 'cd -- "$1" || exit 127; shift; exec "$@"', "sh", cwd, *argv], env

    def _on_exit(self) -> None:
        self._loop.remove_reader(self._pidfd)
        self._reap(block=False)
        self._exited = True
        self._wake()

    def _reap(self, block: bool) -> bool:
        if self._exited and self._status is not None:
            return True
        try:
            pid, status = os.waitpid(self.pid, 0 if block else os.WNOHANG)
        except ChildProcessError:
            return True
        if pid == 0:
            return False
        self._status = os.waitstatus_to_exitcode(status)
        self._exited = True
        return True

    def _reaped(self) -> bool:
        return self._reap(block=False)

    def _wake(self) -> None:
        if self._readable is not None and not self._readable.done():
            self._readable.set_result(None)

    def _take(self) -> bytes | None:
        """Bytes from the master, b"" at its end, None when there are none yet."""
        if self._output:
            return self._output.popleft()
        if self._master < 0:
            return b""
        try:
            data = os.read(self._master, MAX_READ)
        except BlockingIOError:
            if not self._exited:
                return None
            # The program ended; a job it left may still hold the terminal, so the end does not come by itself.
            # Its last bytes may still be on their way through the line discipline: a moment for them, then the end.
            if self._last_look is None:
                self._last_look = self._loop.time() + 0.05
                self._loop.call_later(0.05, self._wake)
            return b"" if self._loop.time() >= self._last_look else None
        except OSError as error:
            if error.errno != errno.EIO:  # EIO: every slave closed, the program's output ended
                self._failure = f"reading the terminal: {error.strerror}"
            return b""
        return data

    async def read(self) -> bytes:
        while not self._ended:
            data = self._take()
            if data is None:
                self._readable = self._loop.create_future()
                self._loop.add_reader(self._master, self._wake)
                try:
                    await self._readable
                finally:
                    if self._master >= 0:
                        self._loop.remove_reader(self._master)
                    self._readable = None
                continue
            if not data:
                self._ended = True
                break
            return data
        return b""

    def write(self, data: bytes) -> None:
        if not isinstance(data, (bytes, bytearray)):
            raise TypeError("data must be bytes")
        if not data or self._ended or self._closed or self._master < 0:
            return
        if self.pending + len(data) > MAX_PENDING:
            raise ChannelFull(f"{self.pending + len(data)} bytes would be pending, more than {MAX_PENDING}")
        self._input.append(bytes(data))
        self.pending += len(data)
        self._flush()

    def _flush(self) -> None:
        while self._input and self._master >= 0:
            data = self._input[0]
            try:
                written = os.write(self._master, data)
            except BlockingIOError:
                written = 0
            except OSError:
                self._input.clear()
                self.pending = 0
                return
            self.pending -= written
            if written < len(data):
                self._input[0] = data[written:]
                if not self._writing:
                    self._writing = True
                    self._loop.add_writer(self._master, self._writable)
                return
            self._input.popleft()
        if self._writing and self._master >= 0:
            self._loop.remove_writer(self._master)
        self._writing = False

    def _writable(self) -> None:
        self._flush()

    def resize(self, cols: int, rows: int) -> None:
        import fcntl
        import termios

        if cols < 1 or rows < 1:
            raise ValueError(f"not a size: {cols}x{rows}")
        if self._ended or self._closed or self._master < 0:
            return
        try:  # the kernel tells the foreground group (SIGWINCH)
            fcntl.ioctl(self._master, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))
        except OSError:
            pass

    def _hang_up(self) -> None:
        if self._master < 0:
            return
        try:
            group = os.tcgetpgrp(self._master)
            if group > 0:
                os.killpg(group, signal.SIGHUP)
        except OSError:
            pass
        try:
            if self._writing:
                self._loop.remove_writer(self._master)
            self._loop.remove_reader(self._master)
        except Exception:  # the loop may be closed already (the application's exit)
            pass
        self._writing = False
        os.close(self._master)  # the kernel hangs the terminal up: SIGHUP to the session's leader too
        self._master = -1
        self._input.clear()
        self.pending = 0
        self._wake()

    def _sweep(self) -> None:
        for pid in _session_members(self.pid):
            try:
                os.kill(pid, signal.SIGKILL)
            except OSError:
                pass

    def kill(self) -> None:
        self._closed = self._ended = True
        if self._master >= 0:
            try:
                self._hang_up()
            except Exception:
                pass
        self._sweep()
        self._reap(block=False)

    async def _close(self) -> None:
        self._closed = True
        try:
            self._hang_up()
            deadline = time.monotonic() + CLOSE_GRACE
            while not self._reap(block=False) and time.monotonic() < deadline:
                await asyncio.sleep(0.02)
            self._sweep()
            if not self._reap(block=False):
                deadline = time.monotonic() + 1
                while not self._reap(block=False) and time.monotonic() < deadline:
                    await asyncio.sleep(0.01)
        except Exception as error:  # close() never raises
            self._failure = self._failure or f"closing: {error}"
        finally:
            self._ended = True
            if self._pidfd >= 0:
                try:
                    self._loop.remove_reader(self._pidfd)
                    os.close(self._pidfd)
                except OSError:
                    pass
                self._pidfd = -1


def _which(name: str, env: Mapping[str, str]) -> str:
    import shutil

    found = shutil.which(name, path=env.get("PATH", os.defpath))
    if found is None:
        raise FileNotFoundError(f"no such program: {name}")
    return found


def _session_members(sid: int) -> list[int]:
    """The processes in session ``sid`` (Linux, from /proc)."""
    members = []
    try:
        names = os.listdir("/proc")
    except OSError:
        return members
    for name in names:
        if not name.isdigit():
            continue
        try:
            with open(f"/proc/{name}/stat", "rb") as stat:
                fields = stat.read().rsplit(b")", 1)[1].split()
        except OSError:
            continue
        if int(fields[3]) == sid and fields[0] != b"Z":
            members.append(int(name))
    return members


# ---------------------------------------------------------------------------------------------------- Windows
class _WindowsChannel(LocalChannel):
    def __init__(self) -> None:
        super().__init__()
        self._pty = None
        self._job = None
        self._queue: deque[bytes] = deque()
        self._ahead = 0
        self._room = threading.Condition()
        self._input: deque[bytes] = deque()
        self._has_input = threading.Condition()
        self._loop: asyncio.AbstractEventLoop | None = None
        self._readable: asyncio.Future | None = None
        self._reader_done = False

    async def _start(self, argv, cwd, env, cols, rows) -> None:
        from winpty import PtyProcess

        self._loop = asyncio.get_running_loop()
        if cwd is not None and not os.path.isdir(cwd):
            raise FileNotFoundError(f"no such folder: {cwd}")
        self._pty = await asyncio.to_thread(PtyProcess.spawn, argv, cwd=cwd, env=env, dimensions=(rows, cols))
        self.pid = self._pty.pid
        try:
            self._job = _job_for(self.pid)
        except OSError as error:
            self._failure = f"the job object: {error}"
        threading.Thread(target=self._reader, name=f"console-read-{self.pid}", daemon=True).start()
        threading.Thread(target=self._writer, name=f"console-write-{self.pid}", daemon=True).start()

    def _reader(self) -> None:
        try:
            while True:
                text = self._pty.read(MAX_READ // 4)
                if not text:
                    continue
                data = text.encode("utf-8", "surrogateescape")
                with self._room:
                    while self._ahead >= MAX_AHEAD and not self._closed:
                        self._room.wait()  # the console is not reading: the program waits on its writes
                    if self._closed:
                        return
                    self._queue.append(data)
                    self._ahead += len(data)
                self._loop.call_soon_threadsafe(self._wake)
        except EOFError:
            pass
        except Exception as error:
            if not self._closed:
                self._failure = f"reading the terminal: {error}"
        finally:
            self._reader_done = True
            try:
                self._loop.call_soon_threadsafe(self._wake)
            except RuntimeError:  # the loop is closed
                pass

    def _writer(self) -> None:
        while True:
            with self._has_input:
                while not self._input and not self._closed:
                    self._has_input.wait()
                if self._closed:
                    return
                data = self._input.popleft()
            try:
                self._pty.write(data.decode("utf-8", "replace"))
            except Exception:
                pass
            with self._has_input:
                self.pending -= len(data)

    def _wake(self) -> None:
        if self._readable is not None and not self._readable.done():
            self._readable.set_result(None)

    async def read(self) -> bytes:
        while not self._ended:
            with self._room:
                if self._queue:
                    data = self._queue.popleft()
                    if len(data) > MAX_READ:
                        data, rest = data[:MAX_READ], data[MAX_READ:]
                        self._queue.appendleft(rest)
                    self._ahead -= len(data)
                    self._room.notify_all()
                    return data
            if self._reader_done or self._closed:
                self._ended = True
                break
            self._readable = self._loop.create_future()
            try:
                await self._readable
            finally:
                self._readable = None
        return b""

    def write(self, data: bytes) -> None:
        if not isinstance(data, (bytes, bytearray)):
            raise TypeError("data must be bytes")
        if not data or self._ended or self._closed:
            return
        with self._has_input:
            if self.pending + len(data) > MAX_PENDING:
                raise ChannelFull(f"{self.pending + len(data)} bytes would be pending, more than {MAX_PENDING}")
            self._input.append(bytes(data))
            self.pending += len(data)
            self._has_input.notify()

    def resize(self, cols: int, rows: int) -> None:
        if cols < 1 or rows < 1:
            raise ValueError(f"not a size: {cols}x{rows}")
        if self._ended or self._closed:
            return
        try:
            self._pty.setwinsize(rows, cols)
        except Exception:
            pass

    def _reaped(self) -> bool:
        if self._pty is None:
            return True
        if self._status is None and not self._pty.isalive():
            self._status = self._pty.exitstatus
        return self._status is not None

    def _stop(self) -> None:
        with self._room:
            self._room.notify_all()
        with self._has_input:
            self._input.clear()
            self.pending = 0
            self._has_input.notify_all()

    def kill(self) -> None:
        self._closed = self._ended = True
        self._stop()
        try:
            self._pty.terminate(force=True)
        except Exception:
            pass
        self._close_job()

    def _close_job(self) -> None:
        if self._job is not None:
            import ctypes

            ctypes.WinDLL("kernel32").CloseHandle(self._job)  # what is left in the job ends
            self._job = None

    async def _close(self) -> None:
        self._closed = True
        try:
            self._stop()
            await asyncio.to_thread(self._end_program)
            self._reaped()
        except Exception as error:
            self._failure = self._failure or f"closing: {error}"
        finally:
            self._close_job()
            self._ended = True
            self._wake()

    def _end_program(self) -> None:
        deadline = time.monotonic() + CLOSE_GRACE
        if self._pty.isalive():
            try:
                self._pty.terminate(force=False)
            except Exception:
                pass
        while self._pty.isalive() and time.monotonic() < deadline:
            time.sleep(0.02)
        if self._pty.isalive():
            try:
                self._pty.terminate(force=True)
            except Exception:
                pass
        self._reaped()
        try:
            self._pty.close(force=True)
        except Exception:
            pass


def _job_for(pid: int):
    """A job object that kills what is in it when it closes, with ``pid`` in it."""
    import ctypes
    from ctypes import wintypes

    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateJobObjectW.restype = wintypes.HANDLE
    k32.OpenProcess.restype = wintypes.HANDLE

    class Basic(ctypes.Structure):
        _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64),
                    ("LimitFlags", wintypes.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
                    ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wintypes.DWORD),
                    ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD),
                    ("SchedulingClass", wintypes.DWORD)]

    class Counters(ctypes.Structure):
        _fields_ = [(name, ctypes.c_uint64) for name in ("r", "w", "o", "rt", "wt", "ot")]

    class Extended(ctypes.Structure):
        _fields_ = [("BasicLimitInformation", Basic), ("IoInfo", Counters), ("ProcessMemoryLimit", ctypes.c_size_t),
                    ("JobMemoryLimit", ctypes.c_size_t), ("PeakProcessMemoryUsed", ctypes.c_size_t),
                    ("PeakJobMemoryUsed", ctypes.c_size_t)]

    job = k32.CreateJobObjectW(None, None)
    if not job:
        raise ctypes.WinError(ctypes.get_last_error())
    info = Extended()
    info.BasicLimitInformation.LimitFlags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE, without BREAKAWAY_OK
    handle = None
    try:
        if not k32.SetInformationJobObject(job, 9, ctypes.byref(info), ctypes.sizeof(info)):
            raise ctypes.WinError(ctypes.get_last_error())
        handle = k32.OpenProcess(0x0100 | 0x0001, False, pid)  # PROCESS_SET_QUOTA | PROCESS_TERMINATE
        if not handle or not k32.AssignProcessToJobObject(job, handle):
            raise ctypes.WinError(ctypes.get_last_error())
    except OSError:
        k32.CloseHandle(job)
        raise
    finally:
        if handle:
            k32.CloseHandle(handle)
    return job
