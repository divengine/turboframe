# SPDX-License-Identifier: GPL-3.0-or-later
"""turboframe.hosting: the hosted session's context and the execution policy (docs/multiuser-web.md, 8.1, 8.3, 9),
and the places that apply it: process, the console, its mixin, git, the language servers, the project's files."""

from __future__ import annotations

import os
import stat
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from turboframe import files, git, hosting, process
from turboframe.hosting import (
    ENV, Folders, HostedWorkspace, HostingContext, HostingError, Identity, ProgramsNotAllowed,
)

POSIX = os.name == "posix"


@pytest.fixture(autouse=True)
def fresh():
    hosting.use()
    yield
    hosting.use()


def context(tmp_path: Path, *, programs: str = "deny", isolation: str = "none", **more) -> HostingContext:
    (tmp_path / "ws").mkdir(exist_ok=True)
    return HostingContext(user=Identity("ana", "Ana Pérez", ("docs",)),
                          workspace=HostedWorkspace("docs", "Documentation", tmp_path / "ws"),
                          home=tmp_path / "home", programs=programs, isolation=isolation, **more)


def test_natively_there_is_no_context_and_programs_run(monkeypatch):
    monkeypatch.delenv(ENV, raising=False)
    assert hosting.current() is None
    assert hosting.programs_allowed()
    hosting.check_programs()


def test_the_context_travels_in_the_environment(tmp_path, monkeypatch):
    original = context(tmp_path, programs="allow", isolation="bubblewrap", guarantees=("files", "network"),
                       started=1000.0, ends=2000.0)
    monkeypatch.setenv(ENV, original.environ()[ENV])
    found = hosting.current()
    assert found == original
    assert found.user.name == "Ana Pérez" and found.workspace.root == tmp_path / "ws"
    assert found.programs_allowed and found.folders.config == tmp_path / "home" / ".config"
    monkeypatch.delenv(ENV)
    assert hosting.current() == original  # read once


@pytest.mark.parametrize("programs, isolation, allowed", [
    ("deny", "none", False), ("allow", "none", False), ("deny", "bubblewrap", False),
    ("allow", "bubblewrap", True), ("allow", "appcontainer", True),
])
def test_programs_need_allow_and_a_backend(tmp_path, programs, isolation, allowed):
    hosting.use(context(tmp_path, programs=programs, isolation=isolation))
    assert hosting.programs_allowed() is allowed
    if allowed:
        hosting.check_programs()
    else:
        with pytest.raises(ProgramsNotAllowed, match="Programs and consoles are disabled on this server"):
            hosting.check_programs()


def test_the_reason_says_why(tmp_path):
    assert "no isolation backend" in context(tmp_path).reason()
    assert "does not allow programs" in context(tmp_path, isolation="bubblewrap").reason()
    assert "macOS" in context(tmp_path, refusal="macOS has no supported isolation").reason()


@pytest.mark.parametrize("text", [
    "not json", "[]", '{"format": 2}', '{"format": 1}',
    '{"format":1,"user":{"id":"ana","name":"A","workspaces":["d"]},"workspace":{"id":"d","title":"","root":"rel"},'
    '"home":"/h","programs":"deny","isolation":"none"}',
    '{"format":1,"user":{"id":"Ana!","name":"A","workspaces":[]},"workspace":{"id":"d","title":"","root":"/w"},'
    '"home":"/h","programs":"deny","isolation":"none"}',
    '{"format":1,"user":{"id":"ana","name":"A","workspaces":[]},"workspace":{"id":"d","title":"","root":"/w"},'
    '"home":"/h","programs":"yes","isolation":"none"}',
])
def test_a_context_that_cannot_be_read_refuses_programs(monkeypatch, text):
    monkeypatch.setenv(ENV, text)
    with pytest.raises(HostingError):
        hosting.current()
    assert not hosting.programs_allowed()
    with pytest.raises(ProgramsNotAllowed, match="cannot be read"):
        hosting.check_programs()


async def test_process_refuses_in_a_session_without_programs(tmp_path):
    hosting.use(context(tmp_path))
    with pytest.raises(ProgramsNotAllowed) as caught:
        await process.run([sys.executable, "-c", "pass"])
    assert isinstance(caught.value, OSError)
    with pytest.raises(ProgramsNotAllowed):
        await process.communicate(sys.executable, "-c", "pass")
    assert process.ProgramsNotAllowed is ProgramsNotAllowed


async def test_process_runs_in_a_session_that_may(tmp_path):
    hosting.use(context(tmp_path, programs="allow", isolation="bubblewrap"))  # the server runs it in the sandbox
    result = await process.run([sys.executable, "-c", "print('inside')"], timeout=30)
    assert result.ok and "inside" in result.output


async def test_the_console_refuses(tmp_path):
    from turboframe.console.local import open_local

    hosting.use(context(tmp_path))
    with pytest.raises(ProgramsNotAllowed):
        await open_local([sys.executable, "-c", "pass"])


def test_new_console_is_not_offered_whatever_console_in_web_says(tmp_path):
    from turboframe.ui.console import ConsoleMixin

    app = SimpleNamespace(CONSOLE_IN_WEB=True)
    assert ConsoleMixin.console_offered(app)
    hosting.use(context(tmp_path))
    assert not ConsoleMixin.console_offered(app)


def test_git_and_language_servers_are_hidden(tmp_path):
    pytest.importorskip("pygls")
    from turboframe.lsp.session import ServerSpec, find_command

    spec = ServerSpec(name="py", command=(sys.executable,))
    assert find_command(spec, tmp_path) is not None
    hosting.use(context(tmp_path))
    assert git.program() is None
    assert find_command(spec, tmp_path) is None
    assert find_command(spec, tmp_path, override=[sys.executable]) is None


def test_the_project_files_are_walked_without_git(tmp_path, monkeypatch):
    (tmp_path / "a.txt").write_text("a", encoding="utf-8")
    hosting.use(context(tmp_path))

    def no(*args, **kwargs):
        raise AssertionError("git ran in a session that may not run programs")

    monkeypatch.setattr(files.subprocess, "run", no)
    assert "a.txt" in files.project_files(tmp_path)


def test_folders_are_inside_the_home_and_private(tmp_path):
    folders = Folders.of(tmp_path / "state", "ana")
    assert folders.home == tmp_path / "state" / "ana" / "home"
    assert all(folders.home in p.parents for p in (folders.config, folders.data, folders.cache, folders.tmp))
    folders.create()
    folders.create()  # again: nothing changes
    for path in (folders.home.parent, folders.home, folders.config, folders.data, folders.cache, folders.tmp):
        assert path.is_dir()
        if POSIX:
            assert stat.S_IMODE(path.stat().st_mode) == 0o700
    with pytest.raises(ValueError):
        Folders.of(tmp_path, "../ana")


def test_the_session_environment_is_an_allow_list(tmp_path):
    folders = Folders(tmp_path / "home")
    base = {"PATH": "/usr/bin", "LANG": "es_ES.UTF-8", "LC_ALL": "C", "TURBOFRAME_LANG": "es", "TEXTUAL_X": "1",
            "AWS_SECRET_ACCESS_KEY": "x", "SSH_AUTH_SOCK": "/s", "HOME": "/root", "MYAPP_MODE": "1", ENV: "{}"}
    env = hosting.session_env(folders, base=base, names=("MYAPP_MODE",), platform="linux")
    assert {"PATH", "LANG", "LC_ALL", "TURBOFRAME_LANG", "TEXTUAL_X", "MYAPP_MODE"} <= env.keys()
    assert "AWS_SECRET_ACCESS_KEY" not in env and "SSH_AUTH_SOCK" not in env and ENV not in env
    assert env["HOME"] == str(folders.home) and env["XDG_CONFIG_HOME"] == str(folders.config)
    assert env["TMPDIR"] == env["TEMP"] == env["TMP"] == str(folders.tmp)
    windows = hosting.session_env(folders, base={}, platform="win32")
    assert windows["USERPROFILE"] == str(folders.home) and windows["APPDATA"] == str(folders.config)


def test_the_workspace_gives_its_vfs(tmp_path):
    ctx = context(tmp_path)
    (ctx.workspace.root / "n.md").write_text("hi", encoding="utf-8")
    assert ctx.workspace.fs().root == ctx.workspace.root


def test_auth_identity_is_the_hosting_one():
    pytest.importorskip("argon2")
    from turboframe.web import auth

    assert auth.Identity is Identity
