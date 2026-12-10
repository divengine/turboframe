# SPDX-License-Identifier: GPL-3.0-or-later
"""``launch(hosted=True)`` and ``--web-config`` (docs/multiuser-web.md, 4.3 and 9): which arguments, which
refusals, what reaches the hosted server. The server's ``serve`` is replaced: nothing is bound."""

from __future__ import annotations

import os

import pytest

pytest.importorskip("aiohttp")
pytest.importorskip("ruamel.yaml")
pytest.importorskip("argon2")

from test_web_hosted import configuration  # noqa: E402

from turboframe import web  # noqa: E402
from turboframe.web import WebUsageError, launch, split_web_args  # noqa: E402
from turboframe.web.config import load  # noqa: E402
from turboframe.web.hosted import HostedServer  # noqa: E402


@pytest.fixture
def served(monkeypatch):
    """What ``HostedServer.serve`` was asked to serve."""
    seen: list[HostedServer] = []
    monkeypatch.setattr(HostedServer, "serve", lambda self: seen.append(self))
    monkeypatch.delenv(web.WEB_CHILD_ENV, raising=False)
    return seen


def test_the_arguments():
    options, rest = split_web_args(["--web-config", "web.yaml", "notes", "--res", "100x40"])
    assert options.config == "web.yaml" and options.listen is None and options.res == (100, 40)
    assert options.res_given and rest == ["notes"]
    options, _rest = split_web_args(["--web-config=web.yaml", "--web", "0.0.0.0:8443"])
    assert (options.host, options.port, options.listen) == ("0.0.0.0", 8443, "0.0.0.0:8443")  # the file's rules
    for wrong in (["--web-config"], ["--web-config", "a", "--web-config", "b"], ["--web-config="]):
        with pytest.raises(WebUsageError):
            split_web_args(wrong)
    with pytest.raises(WebUsageError):  # the local mode still serves this machine only
        split_web_args(["--web", "0.0.0.0:8443"])


def test_an_application_must_declare_it(tmp_path, served, capsys):
    path = configuration(tmp_path)
    with pytest.raises(SystemExit) as stop:
        launch(["app", "--web-config", str(path)])
    assert stop.value.code == 2 and "does not support the hosted web mode" in capsys.readouterr().err
    assert served == []


def test_the_configuration_is_served_as_checked(tmp_path, served, capsys):
    path = configuration(tmp_path)
    assert launch(["app", "--web-config", str(path), "--res", "100x40", "notes.md"], title="App", hosted=True,
                  hosted_env=("APP_LICENSE",)) is True
    server = served[0]
    assert server.config.server.res == (100, 40) and server.title == "App" and server.hosted_env == ("APP_LICENSE",)
    assert server.argv[-1] == "notes.md" and "--web-config" not in server.argv
    lines = server.describe()
    assert lines[0].startswith("Serving App at http://127.0.0.1:8000") and "2 accounts" in lines[1]
    assert lines[2] == "Programs and consoles: disabled"


def test_wrong_files_and_addresses_are_refused(tmp_path, served, capsys):
    path = configuration(tmp_path)
    with pytest.raises(SystemExit) as stop:  # no TLS in the file: a network address is refused
        launch(["app", "--web-config", str(path), "--web", "0.0.0.0:8443"], hosted=True)
    assert stop.value.code == 2 and "needs tls" in capsys.readouterr().err
    launch(["app", "--web-config", str(path), "--web", "127.0.0.1:9001"], hosted=True)
    assert (served[-1].config.server.host, served[-1].config.server.port) == ("127.0.0.1", 9001)
    path.write_text(path.read_text(encoding="utf-8") + "unknown: 1\n", encoding="utf-8")
    with pytest.raises(SystemExit) as stop:
        launch(["app", "--web-config", str(path)], hosted=True)
    assert stop.value.code == 2 and "unknown" in capsys.readouterr().err
    with pytest.raises(SystemExit) as stop:
        launch(["app", "--web-config", str(tmp_path / "missing.yaml")], hosted=True)
    assert stop.value.code == 2
    assert len(served) == 1


def test_a_session_never_serves_again(tmp_path, served, monkeypatch, capsys):
    monkeypatch.setenv(web.WEB_CHILD_ENV, "1")
    with pytest.raises(SystemExit):
        launch(["app", "--web-config", str(configuration(tmp_path))], hosted=True)
    assert served == []


def test_the_sample_configuration_is_valid(tmp_path):
    sample = (os.path.dirname(__file__) + "/../examples/workbench/hosted.yaml")
    text = open(sample, encoding="utf-8").read()
    (tmp_path / "notes").mkdir()
    text = text.replace("/srv/workbench/notes", str(tmp_path / "notes").replace("\\", "/")).replace(
        "/var/tmp/workbench-web", str(tmp_path / "state").replace("\\", "/"))
    path = tmp_path / "hosted.yaml"
    path.write_text(text, encoding="utf-8")
    if os.name == "posix":
        path.chmod(0o600)
    config = load(path)
    assert config.server.title == "Workbench" and list(config.workspaces) == ["notes"] and not config.accounts
