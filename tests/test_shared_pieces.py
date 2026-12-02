# SPDX-License-Identifier: GPL-3.0-or-later
"""The small pieces both applications repeated: a command run to its end, a command line shown and read, the
settings' JSON store, and the debugger's list windows."""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

import pytest
from textual_vision.constants import Command
from textual_vision.menus import Menu, MenuItem, SubMenu
from textual_vision.status_line import StatusDef, StatusItem

from turboframe import i18n, process
from turboframe.config import JsonStore, config_home
from turboframe.testing import wait_for
from turboframe.ui.app import DesktopApp
from turboframe.ui.debugwindows import CallStackWindow, ListWindow

PY = sys.executable


# ------------------------------------------------------------------ communicate
async def test_communicate_gives_the_whole_output_and_the_code():
    process.opening()
    done = await process.communicate(PY, "-c", "import sys; print(sys.stdin.read().upper()); "
                                     "print('oops', file=sys.stderr); sys.exit(3)", input=b"hello")
    assert done.code == 3 and done.text().strip() == "HELLO" and done.text("err").strip() == "oops"
    assert not done.timed_out


async def test_communicate_never_waits_on_a_prompt():
    process.opening()
    done = await process.communicate(PY, "-c", "import sys; print(repr(sys.stdin.read()))", timeout=20)
    assert done.code == 0 and done.text().strip() == "''"  # its standard input is empty, not the terminal


async def test_communicate_kills_and_reaps_when_the_time_runs_out():
    process.opening()
    done = await process.communicate(PY, "-c", "import time; time.sleep(60)", timeout=0.5, group=True)
    assert done.timed_out and done.code is not None  # reaped: it has an exit code
    assert all(p.returncode is not None for p in process.running())


async def test_communicate_cancelled_kills_it():
    process.opening()
    task = asyncio.create_task(process.communicate(PY, "-c", "import time; time.sleep(60)"))
    await asyncio.sleep(0.5)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert all(p.returncode is not None for p in process.running())


async def test_a_program_not_found_is_the_callers_to_word(tmp_path):
    process.opening()
    with pytest.raises(OSError):
        await process.communicate(str(tmp_path / "nowhere"))


def test_command_lines():
    if sys.platform == "win32":
        assert process.command_line(["a b", "c"]) == '"a b" c'
    else:
        assert process.command_line(["a b", "c"]) == "'a b' c"
        assert process.split_arguments('--name "two words" x') == ["--name", "two words", "x"]
    assert process.split_arguments('x "unclosed') == ["x", '"unclosed']  # bad quoting: split on spaces
    assert process.split_arguments("") == []


# ------------------------------------------------------------------ the JSON store
def test_json_store(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    store = JsonStore("myapp")
    assert store.path == tmp_path / "cfg" / "myapp" / "config.json" and store.load() == {}
    store.set_value("theme", "turbo-c")
    assert json.loads(store.path.read_text(encoding="utf-8")) == {"theme": "turbo-c"}
    assert store.get("theme") == "turbo-c" and store.get("nothing", 5) == 5
    assert [p.name for p in store.path.parent.iterdir()] == ["config.json"]  # no temporary file left
    store.path.write_text("[1, 2]", encoding="utf-8")
    assert store.load() == {}  # not an object
    store.path.write_text("{broken", encoding="utf-8")
    assert store.load() == {}
    assert JsonStore("myapp", "prefs.json").path.name == "prefs.json"


def test_config_home(tmp_path, monkeypatch):
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    monkeypatch.setenv("APPDATA", str(tmp_path / "appdata"))
    expected = tmp_path / "appdata" if sys.platform == "win32" else Path.home() / ".config"
    assert config_home() == expected
    assert config_home(appdata=False) == Path.home() / ".config"  # where an application's users already are


def test_a_read_only_home_keeps_quiet(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    store = JsonStore("myapp")

    def refuse(settings):
        raise OSError(30, "Read-only file system")

    monkeypatch.setattr(store, "save", refuse)
    store.set_value("theme", "x")  # no error: the setting is just not kept
    with pytest.raises(OSError):
        store.save({})


# ------------------------------------------------------------------ the debugger's windows
class Desk(DesktopApp):
    def __init__(self) -> None:
        super().__init__()
        self.frames: list[int] = []

    def init_menu_bar(self):
        return Menu([SubMenu("~F~ile", MenuItem("E~x~it", Command.QUIT, "alt+x"))])

    def init_status_line(self):
        return [StatusDef(0, 0xFFFF, [StatusItem("~Alt+X~ Exit", "alt+x", Command.QUIT)])]

    async def select_frame(self, index: int) -> None:
        self.frames.append(index)


async def test_list_and_call_stack_windows():
    app = Desk()
    async with app.run_test(size=(80, 24)) as pilot:
        stack = CallStackWindow(number=1)
        app.insert_window(stack)
        await pilot.pause()
        stack.show([])
        assert stack.lines == ["(not running)"]
        stack.show(["main() a.py:3", "run() b.py:9", "go() c.py:1"])
        stack.list.focus()
        await pilot.press("down", "enter")
        await wait_for(pilot, lambda: app.frames == [1], what="the frame chosen")
        stack.show(["main() a.py:4", "run() b.py:9", "go() c.py:1"])  # the same count: the chosen line kept
        assert stack.list.current == 1
        stack.show(["main() a.py:4"], keep=0)
        assert stack.list.current == 0


async def test_list_window_says_its_empty_text_in_the_framework_language():
    app = Desk()
    i18n.use("es")
    try:
        async with app.run_test(size=(80, 24)) as pilot:
            window = ListWindow("Watches", number=1)
            app.insert_window(window)
            await pilot.pause()
            window.show([])
            assert window.lines == ["(no se ejecuta)"]
    finally:
        i18n.use("en")
