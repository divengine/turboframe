# SPDX-License-Identifier: GPL-3.0-or-later
"""LocalChannel with real processes (docs/console.md, 4.1, 4.1.1 and 10.2): Python children on a PTY (Linux) or
ConPTY (Windows)."""

from __future__ import annotations

import asyncio
import gc
import os
import signal
import subprocess
import sys
import textwrap

import pytest

from turboframe import process
from turboframe.console.channel import MAX_READ, Channel, ChannelFull

if sys.platform == "win32":
    pytest.importorskip("winpty", reason="the console extra (pywinpty) is not installed")

from turboframe.console.local import LocalChannel, default_shell, open_local  # noqa: E402

psutil = pytest.importorskip("psutil", reason="the terminal extra (psutil) is not installed")
WINDOWS = sys.platform == "win32"


def spawns_with_setsid() -> bool:
    """Whether this Python's os.posix_spawn takes setsid (not if built against a glibc older than 2.26: uv's)."""
    try:
        os.waitpid(os.posix_spawn("/bin/sh", ["sh", "-c", ":"], {}, setsid=True), 0)
    except NotImplementedError:
        return False
    return True


@pytest.fixture(autouse=True, params=["conpty"] if WINDOWS else ["posix_spawn", "shell"])
def way(request, monkeypatch) -> str:
    """Every test runs with each way a program is started on Linux, whatever this Python offers."""
    if request.param == "posix_spawn" and not spawns_with_setsid():
        pytest.skip("this Python's os.posix_spawn has no setsid")
    if request.param == "shell":
        real = os.posix_spawn

        def posix_spawn(*args, setsid=False, **options):
            if setsid:
                raise NotImplementedError("posix_spawn: setsid unavailable on this platform")
            return real(*args, **options)

        monkeypatch.setattr(os, "posix_spawn", posix_spawn)
    return request.param


def python(code: str) -> list[str]:
    return [sys.executable, "-u", "-c", textwrap.dedent(code)]


async def read_until(channel: LocalChannel, text: str, timeout: float = 20) -> str:
    """What the program wrote, until ``text`` appears (escape sequences of ConPTY kept, line breaks removed)."""
    seen = b""

    async def collect() -> None:
        nonlocal seen
        while text.encode() not in seen.replace(b"\r", b"").replace(b"\n", b""):
            data = await channel.read()
            assert data, f"the output ended before {text!r}: {seen[-500:]!r}"
            assert len(data) <= MAX_READ
            seen += data

    await asyncio.wait_for(collect(), timeout)
    return seen.decode("utf-8", "replace")


async def read_to_end(channel: LocalChannel, timeout: float = 20) -> bytes:
    seen = b""

    async def collect() -> None:
        nonlocal seen
        while data := await channel.read():
            seen += data

    await asyncio.wait_for(collect(), timeout)
    return seen


async def test_it_follows_the_protocol_and_is_registered():
    channel = await open_local(python("print('ready')"))
    try:
        assert isinstance(channel, Channel) and channel.pid > 0
        assert channel in process.running() or channel.returncode is not None
        await read_until(channel, "ready")
    finally:
        await channel.close()


def test_the_default_shell():
    shell = default_shell()
    assert len(shell) == 1 and shell[0]


async def test_the_size_at_start_and_after_resize():
    channel = await open_local(python("""
        import os, sys
        print("size", *os.get_terminal_size(1), flush=True)  # stdout: Windows has no size for a console input
        sys.stdin.readline()
        print("size", *os.get_terminal_size(1), flush=True)  # stdout: Windows has no size for a console input
        """), cols=91, rows=27)
    try:
        await read_until(channel, "size 91 27")
        channel.resize(100, 30)
        await asyncio.sleep(0.2)  # the resize reaches the pseudo-terminal before the line that asks again
        channel.write(b"\r")
        await read_until(channel, "size 100 30")
    finally:
        await channel.close()


async def test_utf8_both_ways_and_a_line_read():
    channel = await open_local(python("""
        import sys
        print("name?", flush=True)
        line = sys.stdin.readline().strip()
        print("hola", line[::-1], flush=True)
        """), env={**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"})
    try:
        await read_until(channel, "name?")
        channel.write("ñandú中\r".encode())
        await read_until(channel, "hola " + "ñandú中"[::-1])
    finally:
        await channel.close()


async def test_the_status_of_a_program_that_ends_by_itself_and_the_end_on_every_read():
    channel = await open_local(python("print('bye'); raise SystemExit(3)"))
    assert b"bye" in await read_to_end(channel)
    assert await channel.read() == b"" and await channel.read() == b""
    assert channel.exit_status is None  # known once closed
    await channel.close()
    assert channel.exit_status == 3
    channel.write(b"late")  # nothing after the end
    channel.resize(10, 10)


async def test_the_environment_and_the_folder(tmp_path):
    folder = tmp_path / "here é"
    folder.mkdir()
    channel = await open_local(python("""
        import os
        print("at", os.path.basename(os.getcwd()), os.environ.get("TERM"), os.environ.get("TF_PROBE"), flush=True)
        """), cwd=folder, env={**{k: v for k, v in os.environ.items() if k != "TERM"}, "TF_PROBE": "seen", "PYTHONUTF8": "1"})
    try:
        out = await read_until(channel, "seen")
        assert "here é" in out
        if not WINDOWS:
            assert "xterm-256color" in out
    finally:
        await channel.close()
    with pytest.raises(FileNotFoundError):
        await open_local(python("pass"), cwd=tmp_path / "missing")


async def test_close_is_idempotent_bounded_and_ends_a_pending_read():
    channel = await open_local(python("import time; print('up', end='', flush=True); time.sleep(60)"))
    await read_until(channel, "up")
    reading = asyncio.ensure_future(channel.read())
    await asyncio.sleep(0.05)
    loop = asyncio.get_running_loop()
    start = loop.time()
    await asyncio.gather(channel.close(), channel.close())
    await channel.close()
    assert loop.time() - start < 6
    assert await asyncio.wait_for(reading, 5) in (b"", b"\x1b[?25h", b"\x1b[?25l")  # ConPTY may draw first
    assert await channel.read() == b""
    assert not psutil.pid_exists(channel.pid) or psutil.Process(channel.pid).status() == psutil.STATUS_ZOMBIE
    channel.write(b"nothing")


async def test_input_past_the_limit_is_refused_when_the_program_does_not_read():
    channel = await open_local(python("import time; print('deaf', flush=True); time.sleep(60)"))
    try:
        await read_until(channel, "deaf")
        with pytest.raises(ChannelFull):
            for _ in range(64):
                channel.write(b"x" * 65536)
        assert channel.pending <= 1 << 20
    finally:
        await channel.close()


CHILDREN = """
    import subprocess, sys, time, signal
    code = "import signal, time; signal.signal(getattr(signal, 'SIGHUP', signal.SIGINT), signal.SIG_IGN); time.sleep(120)"
    kids = [subprocess.Popen([sys.executable, "-c", code]) for _ in range(2)]
    plain = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"])
    print("kids", *[k.pid for k in kids], plain.pid, flush=True)
    time.sleep(120)
    """


async def test_close_leaves_no_process_behind_even_one_that_ignores_hangup():
    channel = await open_local(python(CHILDREN))
    out = await read_until(channel, "kids")
    pids = [int(p) for p in out.split("kids", 1)[1].split()[:3]]
    assert all(psutil.pid_exists(pid) for pid in pids)
    await channel.close()

    def alive() -> list[int]:
        found = []
        for pid in pids:
            try:
                if psutil.Process(pid).status() != psutil.STATUS_ZOMBIE:
                    found.append(pid)
            except psutil.NoSuchProcess:
                pass
        return found

    for _ in range(100):
        if not alive():
            break
        await asyncio.sleep(0.05)
    assert alive() == []


def running(pid: int) -> bool:
    """Running and not a zombie; a process that ends between the two questions is not alive (it was a race)."""
    try:
        return psutil.Process(pid).status() != psutil.STATUS_ZOMBIE
    except psutil.NoSuchProcess:
        return False


async def test_kill_all_reaches_a_console_never_closed():
    channel = await open_local(python(CHILDREN))
    out = await read_until(channel, "kids")
    pids = [int(p) for p in out.split("kids", 1)[1].split()[:3]] + [channel.pid]
    channel.kill()
    for _ in range(100):
        if not [p for p in pids if running(p)]:
            break
        await asyncio.sleep(0.05)
    assert [p for p in pids if running(p)] == []
    await channel.close()


@pytest.mark.skipif(WINDOWS, reason="POSIX sessions and job control: Linux only (docs/console.md, 4.1.1)")
async def test_the_program_has_a_controlling_terminal_and_leads_its_session():
    channel = await open_local(python("""
        import os
        os.close(os.open("/dev/tty", os.O_RDWR))
        print("tty", os.getsid(0) == os.getpid(), os.tcgetpgrp(0) == os.getpgrp(), flush=True)
        """))
    try:
        await read_until(channel, "tty True True")
    finally:
        await channel.close()


@pytest.mark.skipif(WINDOWS, reason="POSIX sessions and job control: Linux only")
async def test_a_shell_has_job_control():
    channel = await open_local(["/bin/sh", "-i"], env={**os.environ, "PS1": "$ ", "ENV": ""})
    try:
        channel.write(b"case $- in *m*) echo MON''ITOR;; esac; exit\n")
        await read_until(channel, "MONITOR")
    finally:
        await channel.close()


async def test_a_program_that_does_not_exist():
    with pytest.raises(OSError):
        await open_local(["no-such-program-tf-21"])


@pytest.mark.skipif(sys.platform == "win32", reason="the folder is entered through /bin/sh on Linux only")
async def test_the_folder_is_entered_without_python_as_in_a_frozen_application(tmp_path, monkeypatch):
    """In a PyInstaller binary sys.executable is the application: entering the folder must not run it."""
    folder = tmp_path / "work dir"
    folder.mkdir()
    monkeypatch.setattr(sys, "executable", "/bin/false")
    channel = await open_local(["/bin/sh", "-c", "pwd"], cwd=folder, cols=80, rows=24)
    out = b""
    while chunk := await channel.read():
        out += chunk
    await channel.close()
    assert str(folder) in out.decode(), out
    assert channel.exit_status == 0
    with pytest.raises(FileNotFoundError):
        await open_local(["no-such-program-tf"], cwd=folder)


@pytest.mark.skipif(WINDOWS, reason="the ways a program is started on Linux")
async def test_the_program_gets_its_own_name_and_only_the_terminal():
    """argv[0] as given, not the path found; no descriptor of the application; the shell's process is the program's."""
    kept = os.open(os.devnull, os.O_RDONLY)
    channel = await open_local(["sh", "-c", "echo name $0 pid $$ end"], cols=200)
    assert f"name sh pid {channel.pid} end" in await read_until(channel, "end")
    await channel.close()
    channel = await open_local(python("""
        import os
        def is_open(fd):
            try:
                return bool(os.fstat(fd))
            except OSError:
                return False
        print("open", [fd for fd in range(64) if is_open(fd)], [os.ttyname(fd) == os.ttyname(0) for fd in (1, 2)])
        """))
    await read_until(channel, "open [0, 1, 2] [True, True]")
    await channel.close()
    os.close(kept)


@pytest.mark.skipif(WINDOWS, reason="POSIX signals: Linux only")
async def test_the_signals_python_ignores_are_not_ignored_in_the_program():
    """Python ignores SIGPIPE and SIGXFSZ, and an ignored signal stays so across exec: `yes | head -1` would print
    "Broken pipe" instead of ending quietly (#115)."""
    channel = await open_local(["grep", "SigIgn", "/proc/self/status"])
    out = (await read_to_end(channel)).decode()
    await channel.close()
    ignored = int(out.split()[1], 16)
    assert [s.name for s in (signal.SIGPIPE, signal.SIGXFSZ) if ignored >> (s - 1) & 1] == []
    channel = await open_local(["/bin/sh", "-c", "yes | head -1"])
    assert await read_to_end(channel) == b"y\r\n"
    await channel.close()


@pytest.mark.skipif(WINDOWS, reason="the ways a program is started on Linux")
async def test_a_path_that_cannot_run_is_told_before_the_console_opens(tmp_path):
    (tmp_path / "data").write_text("not a program")
    before = len(os.listdir("/proc/self/fd"))
    with pytest.raises(FileNotFoundError, match="missing"):
        await open_local([str(tmp_path / "missing")])
    with pytest.raises(PermissionError):
        await open_local([str(tmp_path / "data")])
    with pytest.raises(PermissionError):
        await open_local([str(tmp_path)])
    assert len(os.listdir("/proc/self/fd")) == before


@pytest.mark.skipif(WINDOWS, reason="the ways a program is started on Linux")
async def test_only_the_channel_reaps_the_program():
    """subprocess also reaps its children, when it starts another or drops one: the status must not be lost there."""
    channels = [await open_local(["/bin/sh", "-c", f"exit {n}"]) for n in (5, 6, 7)]
    killed = await open_local(["/bin/sh", "-c", "kill -TERM $$"])
    for _ in range(5):
        gc.collect()
        subprocess.run(["/bin/sh", "-c", ":"], check=True)
        await asyncio.sleep(0.02)
    for channel in (*channels, killed):
        await read_to_end(channel)
        await channel.close()
    assert [c.exit_status for c in channels] == [5, 6, 7] and killed.exit_status == -signal.SIGTERM


@pytest.mark.skipif(WINDOWS, reason="the ways a program is started on Linux")
async def test_a_console_closed_at_once_leaves_nothing():
    """close() and kill() before the program had time to start, the shell that opens the terminal included."""
    channels = [await open_local(["/bin/sh", "-c", "sleep 60"]) for _ in range(10)]
    for channel in channels[:5]:
        channel.kill()
    await asyncio.wait_for(asyncio.gather(*(c.close() for c in channels)), 10)
    for _ in range(100):
        if not any(running(c.pid) for c in channels):
            break
        await asyncio.sleep(0.02)
    assert not [c.pid for c in channels if running(c.pid)]
    assert all(c.exit_status is not None for c in channels)
