# SPDX-License-Identifier: GPL-3.0-or-later
"""turboframe.web.admin: the ``turboframe web`` tool (docs/multiuser-web.md, 4.3-4.4), with a scripted terminal
and a cheap Argon2id hasher (the real one costs 64 MiB a hash)."""

from __future__ import annotations

import os
import stat
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

pytest.importorskip("ruamel.yaml")
pytest.importorskip("argon2")

from argon2 import PasswordHasher  # noqa: E402

from turboframe import cli  # noqa: E402
from turboframe.web import admin  # noqa: E402
from turboframe.web.config import load  # noqa: E402

POSIX = os.name == "posix"
PASSWORD = "correct horse"


def cheap() -> PasswordHasher:
    return PasswordHasher(time_cost=1, memory_cost=8, parallelism=1)


class Script(admin.Terminal):
    """Answers questions and passwords from lists; keeps what the tool says."""

    def __init__(self, answers=(), secrets=()) -> None:
        self.answers = list(answers)
        self.secrets = list(secrets)
        self.said: list[str] = []

    def say(self, text: str = "") -> None:
        self.said.append(text)

    def ask(self, prompt: str, default: str = "") -> str:
        answer = self.answers.pop(0)
        return default if answer is None else answer

    def secret(self, prompt: str) -> str:
        return self.secrets.pop(0)

    @property
    def text(self) -> str:
        return "\n".join(self.said)


LONG = "documents-" + "x" * 90  # a root longer than a YAML line: it must not be folded, nor its file rewritten


@pytest.fixture
def place(tmp_path):
    (tmp_path / LONG).mkdir()
    (tmp_path / "notes").mkdir()
    path = tmp_path / "web.yaml"
    path.write_text(textwrap.dedent(f"""\
        version: 1
        # the server: loopback only
        server:
          listen: "127.0.0.1:8000"
          public_url: "http://127.0.0.1:8000"
          state: {tmp_path / 'state'}
        workspaces:
          - id: docs
            root: {tmp_path / LONG}
        accounts: []
        """), encoding="utf-8")
    if POSIX:
        path.chmod(0o600)
    return path


def run(path: Path, *argv: str, answers=(), secrets=()) -> tuple[int, Script]:
    term = Script(answers, secrets)
    return admin.run(["--config", str(path), *argv], terminal=term, hasher=cheap), term


def test_user_add_writes_a_hash_and_never_the_password(place):
    status, term = run(place, "user", "add", "ana", "--name", "Ana Pérez", "--workspace", "docs",
                       secrets=[PASSWORD, PASSWORD])
    assert status == 0, term.text
    text = place.read_text(encoding="utf-8")
    assert PASSWORD not in text and "$argon2id$" in text
    assert "# the server: loopback only" in text  # comments kept
    account = load(place).accounts["ana"]
    assert account.name == "Ana Pérez" and account.workspaces == ("docs",) and account.can_sign_in
    assert cheap().verify(account.password, PASSWORD)
    assert "$argon2id$" not in term.text and PASSWORD not in term.text
    if POSIX:
        assert stat.S_IMODE(place.stat().st_mode) == 0o600


def test_passwords_are_asked_again_until_two_match(place):
    status, term = run(place, "user", "add", "ana", "--workspace", "docs",
                       secrets=["short", PASSWORD, "different!", PASSWORD, PASSWORD])
    assert status == 0, term.text
    assert "At least 8 characters." in term.said and "The two entries differ." in term.said


def test_three_failed_tries_write_nothing(place):
    before = place.read_text(encoding="utf-8")
    status, term = run(place, "user", "add", "ana", "--workspace", "docs", secrets=["a", "b", "c"])
    assert status == 1 and place.read_text(encoding="utf-8") == before


def test_the_file_may_raise_the_minimum(place):
    place.write_text(place.read_text(encoding="utf-8") + "login:\n  min_password: 20\n", encoding="utf-8")
    status, term = run(place, "user", "add", "ana", "--workspace", "docs",
                       secrets=[PASSWORD, "a long enough password", "a long enough password"])
    assert status == 0 and "At least 20 characters." in term.said


def test_an_unknown_workspace_is_refused_before_the_password(place, capsys):
    status, _term = run(place, "user", "add", "ana", "--workspace", "nope")  # no password given: none asked
    assert status == 1 and "no workspace nope" in capsys.readouterr().err
    assert "$argon2id$" not in place.read_text(encoding="utf-8")


def test_a_terminal_that_cannot_hide_input_stops(monkeypatch):
    import getpass
    import warnings

    def visible(prompt: str = "") -> str:
        warnings.warn("echo", getpass.GetPassWarning, stacklevel=1)
        return PASSWORD

    monkeypatch.setattr(getpass, "getpass", visible)
    with pytest.raises(admin.Stop, match="cannot hide"):
        admin.Terminal().secret("Password: ")


def test_passwd_disable_enable_workspaces_and_list(place):
    assert run(place, "user", "add", "ana", "--workspace", "docs", secrets=[PASSWORD] * 2)[0] == 0
    first = load(place).accounts["ana"].password
    assert run(place, "user", "passwd", "ana", secrets=["another one", "another one"])[0] == 0
    assert load(place).accounts["ana"].password != first
    assert run(place, "workspace", "add", "notes", str(place.parent / "notes"), "--title", "Notes")[0] == 0
    assert run(place, "user", "workspaces", "ana", "docs", "notes")[0] == 0
    assert load(place).accounts["ana"].workspaces == ("docs", "notes")
    status, term = run(place, "user", "disable", "ana")
    assert status == 0 and any("disabled" in line for line in term.said)  # the check's warning
    assert not load(place).accounts["ana"].enabled
    assert run(place, "user", "enable", "ana")[0] == 0
    status, term = run(place, "user", "list")
    assert status == 0 and term.said == ["ana  ana  enabled  docs, notes"]
    assert "$argon2id$" not in term.text


def test_workspaces_that_are_assigned_are_not_removed(place):
    assert run(place, "user", "add", "ana", "--workspace", "docs", secrets=[PASSWORD] * 2)[0] == 0
    status, _term = run(place, "workspace", "remove", "docs")
    assert status == 1 and "docs" in load(place).workspaces
    assert run(place, "workspace", "add", "notes", str(place.parent / "notes"))[0] == 0
    assert run(place, "workspace", "remove", "notes")[0] == 0
    assert "notes" not in load(place).workspaces


def test_an_invalid_result_is_not_written(place, tmp_path):
    before = place.read_text(encoding="utf-8")
    status, _term = run(place, "workspace", "add", "gone", str(tmp_path / "missing"))
    assert status == 1 and place.read_text(encoding="utf-8") == before
    status, _term = run(place, "workspace", "add", "Bad Id", str(tmp_path / "notes"))
    assert status == 2 and place.read_text(encoding="utf-8") == before


def test_an_accounts_file_is_the_one_changed(place):
    accounts = place.parent / "accounts.yaml"
    place.write_text(place.read_text(encoding="utf-8").replace("accounts: []", "accounts_file: accounts.yaml"),
                     encoding="utf-8")
    main = place.read_text(encoding="utf-8")
    assert run(place, "user", "add", "ana", "--workspace", "docs", secrets=[PASSWORD] * 2)[0] == 0
    assert place.read_text(encoding="utf-8") == main
    assert "$argon2id$" in accounts.read_text(encoding="utf-8")
    assert load(place).accounts["ana"].workspaces == ("docs",)
    if POSIX:
        assert stat.S_IMODE(accounts.stat().st_mode) == 0o600


def test_config_check(place):
    good = place.read_text(encoding="utf-8")
    place.write_text(good + "mistyped: 1\n", encoding="utf-8")
    status, term = run(place, "config", "check")
    assert status == 1 and "mistyped" in term.text
    place.write_text(good, encoding="utf-8")
    assert run(place, "user", "add", "ana", "--workspace", "docs", secrets=[PASSWORD] * 2)[0] == 0
    status, term = run(place, "config", "check", str(place))
    assert status == 0, term.text
    assert "valid (1 accounts, 1 workspaces)" in term.said[-1]
    assert any("set its password again" in line for line in term.said)  # the cheap hash is an old one
    assert "$argon2id$" not in term.text


def test_configure_creates_a_file(tmp_path):
    (tmp_path / "docs").mkdir()
    path = tmp_path / "new.yaml"
    answers = [str(path), "127.0.0.1:8100", "local", None, str(tmp_path / "state"), "10", "2", "20m", None,
               "docs", str(tmp_path / "docs"), "ana", "Ana", "yes"]
    term = Script(answers, [PASSWORD, PASSWORD])
    status = admin.run(["configure", str(path)], terminal=term, hasher=cheap)
    assert status == 0, term.text
    config = load(path)
    assert config.server.public_url == "http://127.0.0.1:8100" and config.sessions.max_total == 10
    assert config.sessions.idle == 1200 and config.accounts["ana"].workspaces == ("docs",)
    assert any("accounts.ana.password: ******" in line for line in term.said)
    assert "$argon2id$" not in term.text and PASSWORD not in term.text
    if POSIX:
        assert stat.S_IMODE(path.stat().st_mode) == 0o600


def test_configure_changes_only_after_a_yes(place):
    assert run(place, "user", "add", "ana", "--workspace", "docs", secrets=[PASSWORD] * 2)[0] == 0
    before = place.read_text(encoding="utf-8")
    answers = [str(place), None, None, None, None, "8", None, None, None, "no"]
    term = Script(answers)
    assert admin.run(["configure", str(place)], terminal=term, hasher=cheap) == 1
    assert place.read_text(encoding="utf-8") == before
    assert "  + sessions.max_total: 8" in term.said
    answers[-1] = "yes"
    assert admin.run(["configure", str(place)], terminal=Script(answers), hasher=cheap) == 0
    assert load(place).sessions.max_total == 8 and "# the server: loopback only" in place.read_text("utf-8")


def test_the_file_comes_from_the_environment(place, monkeypatch, tmp_path):
    monkeypatch.setenv(admin.ENV, str(place))
    assert admin.config_path(None) == place
    assert admin.config_path(str(tmp_path / "other.yaml")) == tmp_path / "other.yaml"
    monkeypatch.delenv(admin.ENV)
    monkeypatch.chdir(tmp_path)
    assert admin.config_path(None) == tmp_path / admin.DEFAULT_FILE


def test_a_missing_file_says_how_to_make_one(tmp_path, capsys):
    status, _term = run(tmp_path / "none.yaml", "user", "list")
    assert status == 1 and "turboframe web configure" in capsys.readouterr().err


@pytest.mark.skipif(os.name != "nt", reason="Windows access lists")
def test_windows_files_are_private(tmp_path):
    path = tmp_path / "private.yaml"
    admin.write_private(path, "version: 1\n")
    shown = subprocess.run(["icacls", str(path)], capture_output=True, text=True, check=True).stdout
    assert "Everyone" not in shown and "BUILTIN\\Users" not in shown and "(I)" not in shown


def test_the_console_script(capsys):
    assert cli.main([]) == 2
    assert cli.main(["other"]) == 2
    assert cli.main(["--help"]) == 0
    assert "turboframe web" in capsys.readouterr().out
    done = subprocess.run([sys.executable, "-m", "turboframe.web.admin", "--help"], capture_output=True, text=True,
                          check=False)
    assert done.returncode == 0 and "configure" in done.stdout
