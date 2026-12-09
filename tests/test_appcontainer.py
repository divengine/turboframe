# SPDX-License-Identifier: GPL-3.0-or-later
"""turboframe.appcontainer: Windows' isolation, and the gate of docs/multiuser-web.md, 11.5. On Windows these
run a real AppContainer: a session reads only its grants, never another account's workspace, has no network,
dies with its job, and (if ConPTY works inside a container) can run a console."""

from __future__ import annotations

import asyncio
import json
import socket
import sys
from pathlib import Path

import pytest

from turboframe import isolation
from turboframe.appcontainer import AppContainer, profile_name
from turboframe.isolation import Sandbox

WINDOWS = sys.platform == "win32"
windows_only = pytest.mark.skipif(not WINDOWS, reason="an AppContainer needs Windows")


def test_profile_names_are_short_safe_and_apart():
    a, b = profile_name("app", "ana"), profile_name("app", "bob")
    assert a != b and a != profile_name("other", "ana")
    assert len(a) <= 64 and a.startswith("TurboFrame.") and a.replace(".", "").isalnum()


def test_off_windows_it_says_so():
    if WINDOWS:
        pytest.skip("on Windows the trial runs")
    availability = AppContainer().check()
    assert not availability.available and "Windows" in availability.reason


# ------------------------------------------------------------------------------------------ the gate

@pytest.fixture
def backend():
    made = AppContainer(application="turboframe-tests")
    availability = made.check()
    assert availability.available, availability.reason  # on Windows a refusal is a failure, not a skip
    assert availability.guarantees == AppContainer.GUARANTEES
    return made


def box(tmp_path: Path, account: str, **changes) -> Sandbox:
    workspace, home = tmp_path / f"{account}-workspace", tmp_path / f"{account}-home"
    workspace.mkdir(exist_ok=True)
    home.mkdir(exist_ok=True)
    values = dict(account=account, workspace=workspace, home=home, install=isolation.default_install())
    values.update(changes)
    return Sandbox(**values)


PROBE = r"""
import json, os, socket, sys
out = {"cwd": os.getcwd(), "env": sorted(os.environ)}
out["workspace"] = open("note.txt").read()
open(os.path.join(os.environ["USERPROFILE"], "settings"), "w").write("kept")
def attempt(name, action):
    try:
        action()
        out[name] = "allowed"
    except OSError as error:
        out[name] = type(error).__name__
attempt("outside", lambda: open(OUTSIDE).read())
attempt("other_account", lambda: open(OTHER).read())
attempt("write_install", lambda: open(os.path.join(INSTALL, "planted.txt"), "w").close())
def connect(address):
    s = socket.socket(); s.settimeout(5)
    try:
        s.connect(address)
    finally:
        s.close()
attempt("loopback", lambda: connect(("127.0.0.1", PORT)))
attempt("internet", lambda: connect(("1.1.1.1", 443)))
print(json.dumps(out))
"""


@windows_only
async def test_a_session_reads_only_its_grants(backend, tmp_path, monkeypatch):
    mine, theirs = box(tmp_path, "ana"), box(tmp_path, "bob")
    try:
        (mine.workspace / "note.txt").write_text("mine", encoding="utf-8")
        (theirs.workspace / "theirs.txt").write_text("theirs", encoding="utf-8")
        backend.prepare(theirs)  # bob's grants exist: ana must still not reach them
        secret = tmp_path / "secret.txt"
        secret.write_text("not yours", encoding="utf-8")
        monkeypatch.setenv("TF_SERVER_SECRET", "token")
        listener = socket.socket()
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        port = listener.getsockname()[1]
        other = theirs.workspace / "theirs.txt"
        script = (PROBE.replace("OUTSIDE", repr(str(secret))).replace("OTHER", repr(str(other)))
                  .replace("INSTALL", repr(str(mine.install[0]))).replace("PORT", str(port)))
        process = await backend.start([sys.executable, "-I", "-c", script], mine, stdout=asyncio.subprocess.PIPE,
                                      stderr=asyncio.subprocess.PIPE)
        out, err = await asyncio.wait_for(process.communicate(), 120)
        listener.close()
        assert process.returncode == 0, err.decode(errors="replace")
        seen = json.loads(out)
        assert Path(seen["cwd"]) == mine.workspace and seen["workspace"] == "mine"
        assert (mine.home / "settings").read_text() == "kept"
        assert "TF_SERVER_SECRET" not in seen["env"]
        assert seen["outside"] == "PermissionError"
        assert seen["other_account"] == "PermissionError"
        assert seen["write_install"] == "PermissionError"
        assert seen["loopback"] != "allowed" and seen["internet"] != "allowed"
        assert not (Path(mine.install[0]) / "planted.txt").exists()
    finally:
        backend.forget(mine)
        backend.forget(theirs)


@windows_only
async def test_the_tree_dies_with_the_session(backend, tmp_path):
    import _winapi

    mine = box(tmp_path, "carl")
    script = ("import subprocess, sys, time\n"
              "child = subprocess.Popen([sys.executable, '-I', '-c', 'import time; time.sleep(120)'])\n"
              "print(child.pid, flush=True)\n"
              "time.sleep(120)\n")
    try:
        process = await backend.start([sys.executable, "-I", "-c", script], mine, stdout=asyncio.subprocess.PIPE,
                                      stderr=asyncio.subprocess.PIPE)
        line = await asyncio.wait_for(process.stdout.readline(), 120)
        assert line.strip().isdigit(), (line, await process.stderr.read())
        child = int(line)
        process.kill()
        await asyncio.wait_for(process.wait(), 60)
        try:
            handle = _winapi.OpenProcess(0x00100000, False, child)  # SYNCHRONIZE
        except OSError:
            return  # already gone
        try:
            assert _winapi.WaitForSingleObject(handle, 20_000) == _winapi.WAIT_OBJECT_0
        finally:
            _winapi.CloseHandle(handle)
    finally:
        backend.forget(mine)


CONSOLE = r"""
from winpty import PtyProcess
pty = PtyProcess.spawn("cmd.exe /d /c echo tf-console-inside")
text = ""
while True:
    try:
        text += pty.read(4096)
    except EOFError:
        break
print("tf-console-inside" in text)
"""


@windows_only
async def test_a_console_works_inside_the_container(backend, tmp_path):
    pytest.importorskip("winpty")
    mine = box(tmp_path, "dana")
    try:
        process = await backend.start([sys.executable, "-I", "-c", CONSOLE], mine, stdout=asyncio.subprocess.PIPE,
                                      stderr=asyncio.subprocess.PIPE)
        out, err = await asyncio.wait_for(process.communicate(), 120)
        assert process.returncode == 0 and out.strip() == b"True", (out, err.decode(errors="replace"))
    finally:
        backend.forget(mine)
