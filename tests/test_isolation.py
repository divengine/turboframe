# SPDX-License-Identifier: GPL-3.0-or-later
"""turboframe.isolation: one interface, a backend per platform, and never a run without isolation
(docs/multiuser-web.md, 11)."""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import sys
from pathlib import Path

import pytest

from turboframe import isolation
from turboframe.isolation import (
    Bubblewrap, IsolationUnavailable, Limits, Sandbox, Unsupported, backend, disabled_message, parse_size,
)

LINUX = sys.platform.startswith("linux")


@pytest.fixture
def places(tmp_path):
    for name in ("workspace", "home", "install", "tools", "shared"):
        (tmp_path / name).mkdir()
    return tmp_path


def sandbox(places: Path, **changes) -> Sandbox:
    values = dict(account="ana", workspace=places / "workspace", home=places / "home",
                  install=(places / "install",), env={"LANG": "C.UTF-8"})
    values.update(changes)
    return Sandbox(**values)


def fake_root(tmp_path: Path) -> Path:
    """A merged-/usr layout (bin, lib and lib64 are links) with one real folder (sbin)."""
    root = tmp_path / "root"
    (root / "usr" / "bin").mkdir(parents=True)
    (root / "sbin").mkdir()
    for name in ("bin", "lib", "lib64"):
        (root / name).symlink_to(f"usr/{name}")
    return root


def test_sizes():
    assert parse_size("2g") == 2 << 30 and parse_size("512m") == 512 << 20 and parse_size("64K") == 64 << 10
    assert parse_size(4096) == 4096 and parse_size("100") == 100
    for bad in ("lots", "0", "-1m", "2x", 0, -5):
        with pytest.raises(ValueError):
            parse_size(bad)


@pytest.mark.skipif(not LINUX, reason="symbolic links of a Linux layout")
def test_the_bwrap_command_confines_the_session(places, tmp_path):
    command = Bubblewrap(program="/usr/bin/bwrap", root=fake_root(tmp_path)).command(
        ["python", "-m", "app"], sandbox(places, ro_paths=(places / "tools",), rw_paths=(places / "shared",)))
    text = " ".join(command)
    assert command[0] == "/usr/bin/bwrap"
    for flag in ("--unshare-all", "--die-with-parent", "--new-session", "--clearenv", "--cap-drop ALL"):
        assert flag in text
    assert "--share-net" not in command and "/etc/resolv.conf" not in text  # no network by default
    assert f"--bind {places / 'workspace'} /workspace" in text and f"--bind {places / 'home'} /home/ana" in text
    assert f"--ro-bind {places / 'install'} {places / 'install'}" in text
    assert f"--ro-bind {places / 'tools'} {places / 'tools'}" in text
    assert f"--bind {places / 'shared'} {places / 'shared'}" in text
    assert "--symlink usr/bin /bin" in text and "--symlink usr/lib64 /lib64" in text and "--ro-bind /sbin /sbin" in text
    assert "--tmpfs /tmp" in text and "--proc /proc" in text and "--dev /dev" in text
    assert text.index("--tmpfs /tmp") < text.index(f"--ro-bind {places / 'install'}")  # mounted over the tmpfs
    assert "--setenv HOME /home/ana" in text and "--setenv LANG C.UTF-8" in text and "--setenv TMPDIR /tmp" in text
    assert command[-5:] == ["/workspace", "--", "python", "-m", "app"] and command[-6] == "--chdir"


@pytest.mark.skipif(not LINUX, reason="symbolic links of a Linux layout")
def test_network_host_shares_it_and_its_files(places, tmp_path):
    command = Bubblewrap(program="bwrap", root=fake_root(tmp_path)).command(["true"], sandbox(places, network="host"))
    assert "--share-net" in command and "/etc/resolv.conf" in command


def test_a_sandbox_is_checked(places, monkeypatch):
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: places / "home"))
    assert sandbox(places).problems() == []
    assert any("not an account id" in p for p in sandbox(places, account="Ana Smith").problems())
    assert any("network" in p for p in sandbox(places, network="everything").problems())
    assert any("absolute" in p for p in sandbox(places, workspace=Path("relative")).problems())
    assert any("no such folder" in p for p in sandbox(places, workspace=places / "missing").problems())
    root = Path(Path.cwd().anchor)
    assert any("whole file system" in p for p in sandbox(places, ro_paths=(root,)).problems())
    exposed = sandbox(places, ro_paths=(places,)).problems()  # a folder above the server's home
    assert any("server's home" in p for p in exposed)


async def test_no_backend_ever_runs_unconfined(places):
    """On a platform without isolation, or with the backend missing, start() refuses with the reason."""
    elsewhere = [backend("auto", platform="win32")] if sys.platform != "win32" else []  # AppContainer off Windows
    for made in (backend("auto", platform="darwin"), backend("auto", platform="freebsd14"), *elsewhere,
                 backend("bubblewrap", platform="win32"), backend("appcontainer", platform="linux"),
                 Bubblewrap(program=None)):
        if isinstance(made, Bubblewrap):
            made.program = None
            made.executable = lambda: None  # bwrap not installed
        availability = made.check()
        assert not availability.available and availability.reason and not availability.guarantees
        with pytest.raises(IsolationUnavailable) as caught:
            await made.start([sys.executable, "-c", "open('ran', 'w')"], sandbox(places))
        assert str(caught.value) == availability.reason
        assert not (places / "ran").exists() and not Path("ran").exists()


def test_the_reasons_say_what_and_where():
    assert "macOS" in backend("auto", platform="darwin").check().reason
    if sys.platform != "win32":
        assert "for Windows" in backend("auto", platform="win32").check().reason
    assert "for Linux" in backend("bubblewrap", platform="win32").check().reason
    assert "for Windows" in backend("appcontainer", platform="linux").check().reason
    assert disabled_message("no bwrap").endswith(": no bwrap")
    with pytest.raises(ValueError):
        backend("chroot")


def test_the_backends_are_a_fixed_table():
    assert set(isolation.BACKENDS) == {"bubblewrap", "appcontainer"}
    assert isinstance(backend("auto", platform="linux"), Bubblewrap)
    assert isinstance(backend("auto", platform="darwin"), Unsupported)
    assert backend("auto", platform="win32").name == "appcontainer"
    assert set(Bubblewrap.GUARANTEES) <= set(isolation.GUARANTEES)


async def test_start_keeps_the_environment_to_itself(places, monkeypatch):
    made = Bubblewrap(program="/bin/true")
    monkeypatch.setattr(made, "check", lambda again=False: isolation.Availability(True, "", Bubblewrap.GUARANTEES))
    for key in ("env", "preexec_fn", "cwd", "shell"):
        with pytest.raises(TypeError):
            await made.start(["true"], sandbox(places), **{key: None})
    with pytest.raises(ValueError):
        await made.start(["true"], sandbox(places, workspace=places / "missing"))


def test_the_default_installation_is_the_interpreter():
    paths = isolation.default_install()
    assert paths and all(p.is_absolute() for p in paths) and Path("/usr") not in paths
    assert Path(sys.prefix).resolve() in paths or str(Path(sys.prefix).resolve()) == "/usr"


# ------------------------------------------------------------- a real sandbox (Linux, with bubblewrap)

PROBE = r"""
import json, os, socket, resource
out = {"cwd": os.getcwd(), "home": os.environ.get("HOME"), "env": sorted(os.environ),
       "pid": os.getpid(), "procs": sorted(int(p) for p in os.listdir("/proc") if p.isdigit()),
       "nofile": resource.getrlimit(resource.RLIMIT_NOFILE)[0], "uid": os.getuid()}
out["workspace"] = open("note.txt").read()
open(os.path.join(os.environ["HOME"], "settings"), "w").write("kept")
def attempt(name, action):
    try:
        action()
        out[name] = "allowed"
    except OSError as error:
        out[name] = type(error).__name__
attempt("outside", lambda: open(OUTSIDE).read())
attempt("server_home", lambda: os.listdir(SERVER_HOME))
attempt("write_install", lambda: open(os.path.join(INSTALL, "planted"), "w"))
attempt("etc_shadow", lambda: open("/etc/shadow").read())
def connect():
    s = socket.socket(); s.settimeout(3)
    try:
        s.connect(("10.255.255.1", 9))
    finally:
        s.close()
attempt("network", connect)
print(json.dumps(out))
"""


def bwrap_or_skip() -> Bubblewrap:
    if not LINUX or shutil.which("bwrap") is None:
        pytest.skip("needs Linux with bubblewrap (bwrap)")
    made = Bubblewrap()
    availability = made.check()
    assert availability.available, availability.reason  # installed but refused: a real failure, not a skip
    return made


async def test_a_session_in_bubblewrap_sees_only_its_own(places, tmp_path, monkeypatch):
    made = bwrap_or_skip()
    (places / "workspace" / "note.txt").write_text("mine", encoding="utf-8")
    secret = tmp_path / "secret.txt"
    secret.write_text("not yours", encoding="utf-8")
    monkeypatch.setenv("TF_SERVER_SECRET", "token")  # the server's environment never reaches the session
    install = isolation.default_install()
    script = PROBE.replace("OUTSIDE", repr(str(secret))).replace("SERVER_HOME", repr(str(Path.home()))) \
        .replace("INSTALL", repr(str(install[0])))
    box = sandbox(places, install=install, limits=Limits(open_files=256, memory=4 << 30))
    process = await made.start([sys.executable, "-I", "-c", script], box, stdout=asyncio.subprocess.PIPE,
                               stderr=asyncio.subprocess.PIPE)
    out, err = await asyncio.wait_for(process.communicate(), 60)
    assert process.returncode == 0, err.decode()
    seen = json.loads(out)
    assert seen["cwd"] == "/workspace" and seen["workspace"] == "mine"
    assert seen["home"] == "/home/ana" and (places / "home" / "settings").read_text() == "kept"
    assert "TF_SERVER_SECRET" not in seen["env"] and set(seen["env"]) <= {"HOME", "TMPDIR", "USER", "LOGNAME",
                                                                          "PATH", "LANG", "LC_CTYPE", "PWD"}
    assert seen["outside"] == "FileNotFoundError"  # the host's /tmp is not there: a private one is
    assert seen["server_home"] == "FileNotFoundError" or str(Path.home()).startswith(str(places))
    assert seen["write_install"] in ("OSError", "PermissionError")  # read-only
    assert seen["etc_shadow"] == "FileNotFoundError"
    assert seen["network"] != "allowed"
    assert seen["nofile"] == 256
    assert seen["pid"] < 10 and len(seen["procs"]) < 10  # a PID namespace of its own: no other processes
    assert not (Path(install[0]) / "planted").exists()


async def test_a_session_cannot_reach_another_accounts_workspace(places, tmp_path):
    made = bwrap_or_skip()
    other = tmp_path / "other-workspace"
    other.mkdir()
    (other / "theirs.txt").write_text("theirs", encoding="utf-8")
    process = await made.start(
        [sys.executable, "-I", "-c", f"import os; print(os.path.exists({str(other / 'theirs.txt')!r}))"],
        sandbox(places, install=isolation.default_install()), stdout=asyncio.subprocess.PIPE)
    out, _ = await asyncio.wait_for(process.communicate(), 60)
    assert out.strip() == b"False"


def test_a_failed_trial_names_apparmors_restriction(tmp_path, monkeypatch):
    """Ubuntu 23.10 and later refuse bwrap's namespaces without an AppArmor profile: the reason says so."""
    import subprocess

    made = Bubblewrap()
    monkeypatch.setattr(isolation.sys, "platform", "linux")
    monkeypatch.setattr(made, "executable", lambda: "/usr/bin/bwrap")
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(
        a, 1, "", "bwrap: loopback: Failed RTM_NEWADDR: Operation not permitted\n"))
    flag = tmp_path / "apparmor_restrict_unprivileged_userns"
    monkeypatch.setattr(Bubblewrap, "APPARMOR_USERNS", flag)
    flag.write_text("1\n", encoding="ascii")
    reason = made.check(again=True).reason
    assert "RTM_NEWADDR" in reason and "AppArmor" in reason and not made.check().available
    flag.write_text("0\n", encoding="ascii")
    assert "AppArmor" not in made.check(again=True).reason
