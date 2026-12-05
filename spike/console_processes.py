# SPDX-License-Identifier: GPL-3.0-or-later
"""Throwaway spike for the console design (#21, docs/console.md): what a pseudo-terminal's child gets (a
controlling terminal, job control) and which of its descendants each cleanup step ends, on Linux and Windows.
Not part of TurboFrame; run by .github/workflows/spike-console.yml on a pull request that is closed after."""

import os
import subprocess
import sys
import time

import psutil


def tagged(tag):
    found = []
    for p in psutil.process_iter(["cmdline"]):
        try:
            if tag in " ".join(p.info["cmdline"] or []) and "console_processes" not in " ".join(p.info["cmdline"] or []):
                found.append(p.pid)
        except psutil.Error:
            pass
    return found


def report(stage, tags):
    print(f"{stage}: " + ", ".join(f"{name}={'alive' if tagged(tag) else 'gone'}" for name, tag in tags.items()),
          flush=True)


def linux():
    import fcntl
    import pty
    import select
    import signal
    import termios

    def read_for(fd, seconds):
        out, end = b"", time.time() + seconds
        while time.time() < end:
            if select.select([fd], [], [], 0.1)[0]:
                try:
                    chunk = os.read(fd, 65536)
                except OSError:
                    break
                if not chunk:
                    break
                out += chunk
        return out.decode(errors="replace")

    probe = ("import os\ntry:\n os.close(os.open('/dev/tty', os.O_RDWR)); print('C' + 'TTY=yes', flush=True)\n"
             "except OSError:\n print('C' + 'TTY=no', flush=True)")
    for how in ("start_new_session", "setsid+TIOCSCTTY"):
        master, slave = pty.openpty()
        kwargs = {"start_new_session": True} if how == "start_new_session" else {
            "preexec_fn": lambda: (os.setsid(), fcntl.ioctl(0, termios.TIOCSCTTY, 0))}
        child = subprocess.Popen([sys.executable, "-c", probe], stdin=slave, stdout=slave, stderr=slave,
                                 close_fds=True, **kwargs)
        os.close(slave)
        out = read_for(master, 3)
        child.wait()
        os.close(master)
        print(f"controlling terminal with {how}: {'yes' if 'CTTY=yes' in out.split() else 'no'}", flush=True)

    master, slave = pty.openpty()
    shell = subprocess.Popen(["bash", "--norc", "--noprofile", "-i"], stdin=slave, stdout=slave, stderr=slave,
                             close_fds=True, preexec_fn=lambda: (os.setsid(), fcntl.ioctl(0, termios.TIOCSCTTY, 0)))
    os.close(slave)
    os.write(master, b"set -o | grep monitor; sleep 3001 & sleep 3002 | cat & (trap '' HUP; exec sleep 3003) & "
                     b"setsid -f sleep 3004; nohup sleep 3005 >/dev/null 2>&1 & echo READY\n")
    out = read_for(master, 3)
    import re
    print("job control (set -o monitor):", "on" if re.search(r"monitor\s+on", out) else "off", flush=True)
    tags = {"job": "sleep 3001", "pipeline": "sleep 3002", "ignores-HUP": "sleep 3003", "setsid": "sleep 3004",
            "nohup": "sleep 3005"}
    report("started", tags)
    session = os.getsid(shell.pid)
    os.killpg(shell.pid, signal.SIGHUP)
    os.close(master)
    time.sleep(1.5)
    report("after SIGHUP to the shell's group and the master closed", tags)
    for p in psutil.process_iter():
        try:
            if os.getsid(p.pid) == session:
                p.kill()
        except (psutil.Error, ProcessLookupError, PermissionError):
            pass
    time.sleep(0.5)
    shell.wait()
    report("after SIGKILL to every process of the session", tags)
    for pid in tagged("sleep 3004"):
        psutil.Process(pid).kill()


def windows():
    import ctypes
    from ctypes import wintypes

    from winpty import PtyProcess

    k32 = ctypes.WinDLL("kernel32", use_last_error=True)

    class BASIC(ctypes.Structure):
        _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64),
                    ("LimitFlags", wintypes.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
                    ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wintypes.DWORD),
                    ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD),
                    ("SchedulingClass", wintypes.DWORD)]

    class IO(ctypes.Structure):
        _fields_ = [(n, ctypes.c_uint64) for n in ("r", "w", "o", "rt", "wt", "ot")]

    class EXTENDED(ctypes.Structure):
        _fields_ = [("BasicLimitInformation", BASIC), ("IoInfo", IO), ("ProcessMemoryLimit", ctypes.c_size_t),
                    ("JobMemoryLimit", ctypes.c_size_t), ("PeakProcessMemoryUsed", ctypes.c_size_t),
                    ("PeakJobMemoryUsed", ctypes.c_size_t)]

    def job_for(pid):
        job = k32.CreateJobObjectW(None, None)
        info = EXTENDED()
        info.BasicLimitInformation.LimitFlags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        assert k32.SetInformationJobObject(job, 9, ctypes.byref(info), ctypes.sizeof(info)), ctypes.get_last_error()
        handle = k32.OpenProcess(0x0100 | 0x0001, False, pid)  # PROCESS_SET_QUOTA | PROCESS_TERMINATE
        assert k32.AssignProcessToJobObject(job, handle), ctypes.get_last_error()
        k32.CloseHandle(handle)
        return job

    tags = {"start /b": "-n 3001", "start (own console)": "-n 3002", "nested cmd": "-n 3003",
            "powershell Start-Process": "-n 3004"}
    commands = ("start /b ping -n 3001 127.0.0.1 >nul\r\n", "start \"\" ping -n 3002 127.0.0.1\r\n",
                "start /b cmd /c ping -n 3003 127.0.0.1 >nul\r\n",
                "powershell -NoProfile -Command \"Start-Process ping -ArgumentList '-n','3004','127.0.0.1' "
                "-WindowStyle Hidden\"\r\n")
    for strategy in ("terminate only", "job object"):
        proc = PtyProcess.spawn("cmd.exe", dimensions=(24, 80))
        job = job_for(proc.pid) if strategy == "job object" else None
        time.sleep(1)
        for command in commands:
            proc.write(command)
        time.sleep(6)
        report(f"[{strategy}] started", tags)
        proc.terminate(force=True)
        time.sleep(2)
        report(f"[{strategy}] after the ConPTY process ended", tags)
        if job is not None:
            k32.CloseHandle(job)
            time.sleep(2)
            report(f"[{strategy}] after the job object closed", tags)
        for tag in tags.values():
            for pid in tagged(tag):
                psutil.Process(pid).kill()
    print("job control: not applicable on Windows (no POSIX sessions or process groups in a console)", flush=True)


if __name__ == "__main__":
    print(sys.platform, sys.version.split()[0], flush=True)
    windows() if sys.platform == "win32" else linux()
