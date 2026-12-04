# SPDX-License-Identifier: GPL-3.0-or-later
"""The web mode (#67): the launcher's arguments, and the server with a real application behind it."""

from __future__ import annotations

import socket
import sys
from pathlib import Path

import pytest

from turboframe import web
from turboframe.web import WebOptions, WebUsageError, child_argv, parse_address, parse_res, split_web_args

APP = Path(__file__).with_name("web_app.py")


# ------------------------------------------------------------------ the arguments
@pytest.mark.parametrize("text, expected", [
    (None, ("127.0.0.1", 8000)), ("", ("127.0.0.1", 8000)), ("127.0.0.1:9090", ("127.0.0.1", 9090)),
    (":9090", ("127.0.0.1", 9090)), ("localhost", ("localhost", 8000)), ("localhost:9091", ("localhost", 9091)),
    ("[::1]:9090", ("::1", 9090)), ("[::1]", ("::1", 8000)), ("127.0.0.2:80", ("127.0.0.2", 80)),
])
def test_addresses(text, expected):
    assert parse_address(text) == expected


@pytest.mark.parametrize("text", ["0.0.0.0:9090", "192.168.1.10", "example.com:9090", "[::]:9090", "[2001:db8::1]"])
def test_only_this_machine_is_served(text):
    with pytest.raises(WebUsageError, match="only this machine"):
        parse_address(text)


@pytest.mark.parametrize("text", ["127.0.0.1:0", "127.0.0.1:65536", "127.0.0.1:port", "[::1", "[zz::1]:80", "a b"])
def test_bad_addresses(text):
    with pytest.raises(WebUsageError):
        parse_address(text)


def test_sizes():
    assert parse_res(None) is None and parse_res("auto") is None and parse_res("AUTO") is None
    assert parse_res("120x60") == (120, 60) and parse_res(" 80X24 ") == (80, 24)
    for bad in ("120", "120x", "x60", "120*60", "19x60", "120x9", "501x60", "120x301", "-1x5"):
        with pytest.raises(WebUsageError):
            parse_res(bad)


def test_web_arguments_split_from_the_applications():
    assert split_web_args(["folder", "--language", "es"]) == (None, ["folder", "--language", "es"])
    assert split_web_args(["--web"]) == (WebOptions(), [])
    assert split_web_args(["--web", "127.0.0.1:9090", "--res", "120x60", "folder"]) == (
        WebOptions("127.0.0.1", 9090, (120, 60)), ["folder"])
    assert split_web_args(["--web=:9091", "--res=auto", "-v"]) == (WebOptions("127.0.0.1", 9091, None), ["-v"])
    # after a bare --web, the next argument is the address only when it looks like one
    assert split_web_args(["--web", "folder"]) == (WebOptions(), ["folder"])
    assert split_web_args(["--web", "localhost", "folder"]) == (WebOptions("localhost", 8000), ["folder"])
    assert split_web_args(["--web", "[::1]:9090"]) == (WebOptions("::1", 9090), [])
    assert split_web_args(["a", "--", "--web"]) == (None, ["a", "--", "--web"])  # after --, the application's
    for bad in (["--res", "120x60"], ["--web", "--web"], ["--web", "--res"], ["--web", "--res", "1x1"],
                ["--web", "--res", "80x24", "--res", "80x24"], ["--web=0.0.0.0"]):
        with pytest.raises(WebUsageError):
            split_web_args(bad)


def test_the_child_is_the_same_command_without_a_shell(monkeypatch):
    monkeypatch.setattr(sys, "orig_argv", ["python3", "-X", "utf8", "app.py", "--web", "x"])
    assert child_argv(["folder"]) == [sys.executable, "-X", "utf8", "app.py", "folder"]
    monkeypatch.setattr(sys, "orig_argv", ["python3", "-m", "divide", "--web"])
    assert child_argv([]) == [sys.executable, "-m", "divide"]
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    assert child_argv(["--res-like-file"]) == [sys.executable, "--res-like-file"]  # a frozen executable


def test_launch_without_web_runs_the_application_as_always():
    assert web.launch(["app", "folder"]) is False


def test_launch_refuses_bad_arguments_and_a_nested_web(monkeypatch, capsys):
    with pytest.raises(SystemExit) as stopped:
        web.launch(["app", "--web", "0.0.0.0:80"])
    assert stopped.value.code == 2 and "only this machine" in capsys.readouterr().err
    monkeypatch.setenv(web.WEB_CHILD_ENV, "1")
    with pytest.raises(SystemExit) as stopped:
        web.launch(["app", "--web"])
    assert stopped.value.code == 2 and "not served from a web session" in capsys.readouterr().err


def test_a_port_in_use_is_said(capsys):
    pytest.importorskip("aiohttp")
    taken = socket.socket()
    taken.bind(("127.0.0.1", 0))
    taken.listen()
    try:
        port = taken.getsockname()[1]
        with pytest.raises(SystemExit) as stopped:
            web.launch(["app", f"--web=127.0.0.1:{port}"])
        assert stopped.value.code == 2 and f"cannot serve on 127.0.0.1:{port}" in capsys.readouterr().err
    finally:
        taken.close()


def test_the_launcher_needs_no_web_extra():
    """turboframe.web imports nothing of the web extra: an application imports it always."""
    import ast

    tree = ast.parse((Path(web.__file__)).read_text(encoding="utf-8"))
    top = {n.module.split(".")[0] for n in tree.body if isinstance(n, ast.ImportFrom) and n.module}
    top |= {a.name.split(".")[0] for n in tree.body if isinstance(n, ast.Import) for a in n.names}
    assert "aiohttp" not in top
