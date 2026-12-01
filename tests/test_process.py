# SPDX-License-Identifier: GPL-3.0-or-later
# Adapted from divengine/divide, tests/test_children.py and tests/test_exit_settles_workers.py,
# 1d59adf359eea5a8aab8542fba4eed00bb93542b;
# changes: turboframe.process instead of divide.run.children; the app that closes is a bare Textual App;
# adds the group kill and run()'s lines, progress, stdin, timeout and cancel.
"""The processes an application starts die with it, and run() streams, times out and cancels."""

import asyncio
import os
import subprocess
import sys
import textwrap
import time
from pathlib import Path

import pytest

import turboframe
from turboframe import process

SLEEPER = [sys.executable, "-c", "import time; time.sleep(30)"]
PIPES = dict(stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
POSIX = pytest.mark.skipif(sys.platform == "win32", reason="process groups are POSIX's")
LINUX = pytest.mark.skipif(not sys.platform.startswith("linux"), reason="PR_SET_PDEATHSIG and /proc are Linux's")


def _alive_on_windows(pid: int) -> bool:
    """os.kill(pid, 0) terminates the process on Windows: ask for its exit code instead."""
    import ctypes
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.OpenProcess.restype = wintypes.HANDLE
    handle = kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not handle:
        return False
    try:
        code = wintypes.DWORD()
        kernel32.GetExitCodeProcess(handle, ctypes.byref(code))
        return code.value == 259  # STILL_ACTIVE
    finally:
        kernel32.CloseHandle(handle)


def alive(pid: int) -> bool:
    if sys.platform == "win32":
        return _alive_on_windows(pid)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    if not sys.platform.startswith("linux"):
        return True
    # a zombie is dead too: it only waits for its parent to read it
    try:
        with open(f"/proc/{pid}/stat", encoding="utf-8") as stat:
            return stat.read().split(")")[-1].split()[0] != "Z"
    except (ProcessLookupError, FileNotFoundError):  # it ended between the two looks
        return False


def gone(pid: int, seconds: float = 10.0) -> bool:
    deadline = time.monotonic() + seconds
    while alive(pid) and time.monotonic() < deadline:
        time.sleep(0.05)
    return not alive(pid)


def read_pid(path: Path, seconds: float = 10.0) -> int:
    deadline = time.monotonic() + seconds
    while not (path.exists() and path.read_text(encoding="utf-8")) and time.monotonic() < deadline:
        time.sleep(0.05)
    return int(path.read_text(encoding="utf-8"))


def run_python(tmp_path, script: str):
    """A script in a Python of its own (a hang is a failed test, not a stalled run), with this checkout."""
    src = str(Path(turboframe.__file__).resolve().parents[1])
    env = dict(os.environ, PYTHONPATH=os.pathsep.join([src, os.environ.get("PYTHONPATH", "")]))
    return subprocess.run([sys.executable, "-c", textwrap.dedent(script)], capture_output=True, text=True,
                          timeout=90, cwd=tmp_path, env=env)


# ------------------------------------------------------------------ lifecycle (divide's test_children.py)
async def test_kill_all_kills_what_still_runs():
    proc = process.track(await asyncio.create_subprocess_exec(*SLEEPER, **process.options()))
    assert proc in process.running()
    process.kill_all()
    await asyncio.wait_for(proc.wait(), 5)
    assert process.running() == []


async def test_killing_a_process_that_just_ended_is_no_error():
    proc = await asyncio.create_subprocess_exec(sys.executable, "-c", "pass", stdout=asyncio.subprocess.PIPE)
    await proc.communicate()
    process.kill(proc)
    process.kill_group(proc)


@LINUX
def test_a_child_dies_when_its_application_is_killed(tmp_path):
    """The application killed outright (no atexit, no unmount): the kernel ends its children."""
    pidfile = tmp_path / "pid"
    parent = subprocess.Popen([sys.executable, "-c", f"""
import asyncio, os
from turboframe import process
async def main():
    proc = await asyncio.create_subprocess_exec("sleep", "30", **process.options())
    open({str(pidfile)!r} + ".part", "w").write(str(proc.pid))
    os.replace({str(pidfile)!r} + ".part", {str(pidfile)!r})  # whole, never half written
    await asyncio.sleep(30)
asyncio.run(main())
"""], env=dict(os.environ, PYTHONPATH=str(Path(turboframe.__file__).resolve().parents[1])))
    try:
        pid = read_pid(pidfile)
        assert alive(pid)
        parent.kill()
        parent.wait(5)
        assert gone(pid, 5)
    finally:
        parent.kill()


def test_kill_all_runs_at_exit(tmp_path):
    """An application that ends normally without killing its children: atexit does."""
    pidfile = tmp_path / "pid"
    r = run_python(tmp_path, f"""
        import asyncio, os, sys
        from turboframe import process
        async def main():
            proc = await process.start(sys.executable, "-c", "import time; time.sleep(30)")
            open({str(pidfile)!r}, "w").write(str(proc.pid))
        asyncio.run(main())
        """)
    assert r.returncode == 0, r.stderr[-3000:]
    assert gone(int(pidfile.read_text(encoding="utf-8")))


# ------------------------------------------------------------------ groups (turbodoo's options(group=True))
@POSIX
async def test_kill_group_ends_what_the_leader_started(tmp_path):
    """A wrapper that starts another program: killing the wrapper alone would leave that one running."""
    pidfile = tmp_path / "grandchild"
    wrapper = textwrap.dedent(f"""
        import subprocess, sys, time, os
        child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
        open({str(pidfile)!r} + ".part", "w").write(str(child.pid))
        os.replace({str(pidfile)!r} + ".part", {str(pidfile)!r})
        time.sleep(30)
        """)
    proc = await process.start(sys.executable, "-c", wrapper, group=True)
    grandchild = await asyncio.to_thread(read_pid, pidfile)
    assert os.getpgid(grandchild) == proc.pid
    process.kill_group(proc)
    await asyncio.wait_for(proc.wait(), 5)
    assert await asyncio.to_thread(gone, grandchild)


@POSIX
def test_group_leads_a_session_of_its_own():
    assert process.options(group=True)["start_new_session"] is True
    assert "start_new_session" not in process.options()


# ------------------------------------------------------------------ closing (divide's test_exit_settles_workers.py)
async def test_nothing_starts_once_the_app_is_closing():
    process.closing()
    try:
        with pytest.raises(asyncio.CancelledError):
            await process.start(*SLEEPER)
        assert process.running() == []
    finally:
        process.opening()
    proc = await process.start(sys.executable, "-c", "pass")
    assert await asyncio.wait_for(proc.wait(), 10) == 0


async def test_settle_waits_for_a_process_being_started():
    task = asyncio.ensure_future(process.start(*SLEEPER, **PIPES))
    await asyncio.sleep(0)  # inside create_subprocess_exec
    assert await process.settle(10)
    proc = task.result()
    assert proc in process.running()
    process.kill_all()
    await asyncio.wait_for(proc.wait(), 10)


CLOSING_APP = """
    import asyncio, sys
    from textual.app import App
    from textual.worker_manager import WorkerManager
    from turboframe import process

    SLEEPER = [sys.executable, "-c", "import time; time.sleep(30)"]
    PIPES = dict(stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)

    async def spawn():
        proc = await process.start(*SLEEPER, **PIPES)
        await proc.wait()

    cancel_all = WorkerManager.cancel_all

    def cancel_all_then_start(self):
        # a worker starts a process after Textual cancelled the workers (a timer that fired as the app closed)
        cancel_all(self)
        self._app.run_worker(spawn(), group="late")

    WorkerManager.cancel_all = cancel_all_then_start

    class Closing(App):
        async def on_unmount(self):
            process.closing()
            await process.settle()
            process.kill_all()

    async def main():
        async with Closing().run_test(size=(80, 24)) as pilot:
            await pilot.pause()

    for _ in range(5):
        with asyncio.Runner() as runner:
            runner.run(main())
    print("closed")
"""


def test_the_loop_closes_when_a_process_starts_as_the_app_closes(tmp_path):
    """Without the closing gate this hangs on Python 3.11; on 3.13 and later it closes either way."""
    r = run_python(tmp_path, CLOSING_APP)
    assert r.returncode == 0, r.stderr[-3000:]
    assert r.stdout.strip().endswith("closed")


# ------------------------------------------------------------------ run (divide's and turbodoo's git runner)
def py(code: str) -> list[str]:
    return [sys.executable, "-c", textwrap.dedent(code)]


async def test_run_streams_lines_and_progress_apart():
    lines, progress = [], []
    result = await process.run(py(r"""
        import sys
        out = sys.stdout.buffer
        out.write(b"one\n"); out.flush()
        out.write(b"10%\r20%\r"); out.flush()
        out.write(b"two\r\n"); out.flush()
        out.write(b"\xc3\xa9t\xc3\xa9\n"); out.flush()
        sys.stderr.write("err\n"); sys.stderr.flush()
        out.write(b"last")
        sys.exit(3)
        """), on_line=lines.append, on_progress=progress.append)
    assert lines == ["one", "two", "été", "err", "last"]
    assert progress == ["10%", "20%"]
    assert result == process.Result(3, "one\ntwo\nété\nerr\nlast")
    assert not result.ok


async def test_run_keeps_a_crlf_split_between_reads_as_one_line():
    lines, progress = [], []
    result = await process.run(py(r"""
        import sys, time
        out = sys.stdout.buffer
        out.write(b"a" * 4095 + b"\r"); out.flush()
        time.sleep(0.2)
        out.write(b"\nnext\n"); out.flush()
        """), on_line=lines.append, on_progress=progress.append)
    assert result.ok
    assert lines == ["a" * 4095, "next"]
    assert progress == []


async def test_run_writes_stdin_and_honours_cwd_and_env(tmp_path):
    result = await process.run(
        py("import os, sys; print(sys.stdin.read().upper()); print(os.getcwd()); print(os.environ['TF_X'])"),
        stdin="hello", cwd=tmp_path, env={**os.environ, "TF_X": "x"})
    first, cwd, x = result.output.split("\n")
    assert (first, Path(cwd).resolve(), x) == ("HELLO", tmp_path.resolve(), "x")


async def test_run_reads_nothing_without_stdin():
    result = await process.run(py("import sys; print(repr(sys.stdin.read()))"), timeout=20)
    assert result.output == "''"


async def test_run_times_out_and_kills():
    seen = []
    with pytest.raises(TimeoutError):
        await process.run(py("import os, time; print(os.getpid(), flush=True); time.sleep(30)"),
                          on_line=seen.append, timeout=3)
    assert seen and await asyncio.to_thread(gone, int(seen[0]))
    assert process.running() == []


async def test_cancelling_run_kills_it():
    seen = []
    task = asyncio.ensure_future(process.run(py("import os, time; print(os.getpid(), flush=True); time.sleep(30)"),
                                             on_line=seen.append))
    deadline = time.monotonic() + 20
    while not seen and time.monotonic() < deadline:
        await asyncio.sleep(0.02)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert await asyncio.to_thread(gone, int(seen[0]))


@POSIX
async def test_cancelling_a_group_run_kills_the_whole_group(tmp_path):
    pidfile = tmp_path / "grandchild"
    seen = []
    task = asyncio.ensure_future(process.run(py(f"""
        import subprocess, sys, time, os
        child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
        open({str(pidfile)!r} + ".part", "w").write(str(child.pid))
        os.replace({str(pidfile)!r} + ".part", {str(pidfile)!r})
        print("ready", flush=True)
        time.sleep(30)
        """), on_line=seen.append, group=True))
    grandchild = await asyncio.to_thread(read_pid, pidfile)
    deadline = time.monotonic() + 20
    while not seen and time.monotonic() < deadline:
        await asyncio.sleep(0.02)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert await asyncio.to_thread(gone, grandchild)


async def test_a_timeout_is_a_timeout_even_under_an_oserror_handler():
    """TimeoutError is an OSError: the docstring's pattern keeps it a timeout (found adopting it in turbodoo)."""
    async def mapped():
        try:
            await process.run(py("import time; time.sleep(30)"), timeout=1)
        except TimeoutError:
            raise
        except OSError:
            return "could not start"

    with pytest.raises(TimeoutError):
        await mapped()


async def test_run_raises_oserror_when_it_cannot_start(tmp_path):
    with pytest.raises(OSError):
        await process.run([str(tmp_path / "no-such-program")])


def test_quiet_env_turns_prompts_and_pagers_off():
    env = process.quiet_env({"PATH": "/bin", "PAGER": "less"})
    assert env == {"PATH": "/bin", "PAGER": "cat", "GIT_PAGER": "cat", "GIT_TERMINAL_PROMPT": "0",
                   "GCM_INTERACTIVE": "never"}
    assert process.quiet_env()["PATH"] == os.environ["PATH"]  # the process's own environment by default

