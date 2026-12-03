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


async def test_communicate_keeps_what_was_written_before_the_time_ran_out():
    """#51: out of time, the output is what the process had written, not nothing."""
    process.opening()
    done = await process.communicate(PY, "-c", "import sys, time; print('started', flush=True); "
                                     "print('waiting', file=sys.stderr, flush=True); time.sleep(60)",
                                     timeout=3, group=True)
    assert done.timed_out and done.code is not None
    assert done.text().strip() == "started" and done.text("err").strip() == "waiting"


async def test_communicate_gives_a_large_input_and_a_large_output():
    """The pipes are read while the input is written: neither side fills and waits on the other."""
    process.opening()
    data = b"x" * 1_000_000
    done = await process.communicate(PY, "-c", "import sys; d = sys.stdin.buffer.read(); "
                                     "sys.stdout.buffer.write(d); sys.stderr.write(str(len(d)))", input=data,
                                     timeout=60)
    assert done.code == 0 and done.out == data and done.text("err") == "1000000"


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
    assert process.split_arguments('--name "two words" x') == ["--name", "two words", "x"]  # on either system
    assert process.split_arguments('x "unclosed') == ["x", '"unclosed']  # bad quoting: split on spaces
    assert process.split_arguments("") == []


# The contract of split_arguments (#56), on both systems' rules wherever the tests run.
SPLITS = [
    # text, POSIX, Windows
    ('one "two words" three', ["one", "two words", "three"], ["one", "two words", "three"]),
    ("a  \t b", ["a", "b"], ["a", "b"]),
    ('"" x ""', ["", "x", ""], ["", "x", ""]),  # empty arguments
    ("''", [""], ["''"]),  # single quotes are POSIX's only
    ("C:\\Users\\me", ["C:Usersme"], ["C:\\Users\\me"]),  # a backslash escapes on POSIX, not on Windows
    ('"C:\\Program Files\\app\\\\"', ["C:\\Program Files\\app\\"], ["C:\\Program Files\\app\\"]),
    ('say \\"hi\\"', ['say', '"hi"'], ['say', '"hi"']),
    ('"a ""b"" c"', ["a b c"], ['a "b" c']),  # "" inside quotes is a quote on Windows
    ("$HOME %PATH% *.py a|b >out ; && ^x", ["$HOME", "%PATH%", "*.py", "a|b", ">out", ";", "&&", "^x"],
     ["$HOME", "%PATH%", "*.py", "a|b", ">out", ";", "&&", "^x"]),  # no shell: nothing expanded
    ("--opt=a\\ b", ["--opt=a b"], ["--opt=a\\", "b"]),
]


@pytest.mark.parametrize("text, posix, windows", SPLITS)
def test_split_arguments_by_the_systems_rules(text, posix, windows):
    assert process.split_arguments(text, windows=False) == posix
    assert process.split_arguments(text, windows=True) == windows


def test_split_arguments_on_windows_drops_the_quotes_by_default(monkeypatch):
    """The report of #56: on Windows a quoted argument reached the program with its quotes."""
    monkeypatch.setattr(sys, "platform", "win32")
    assert process.split_arguments('one "two words" three') == ["one", "two words", "three"]


@pytest.mark.parametrize("windows", [False, True])
def test_split_arguments_bad_quoting(windows):
    for text in ('x "unclosed', 'x "a b'):
        assert process.split_arguments(text, windows=windows) == text.split()  # split on spaces, quotes kept
        with pytest.raises(ValueError):
            process.split_arguments(text, windows=windows, strict=True)  # for a dialog to say
    assert process.split_arguments('a "b"', windows=windows, strict=True) == ["a", "b"]


def test_split_arguments_reads_back_what_command_line_wrote():
    """``split_arguments`` is ``command_line``'s inverse, by each system's rules (fixed random cases)."""
    import random
    import shlex
    import subprocess

    pieces = ["a", "b", " ", "\t", '"', "\\", "\\\\", "'", "%", "^", "&", "|", "é", "C:\\Program Files\\"]
    rnd = random.Random(56)
    for _ in range(2000):
        argv = ["".join(rnd.choice(pieces) for _ in range(rnd.randint(0, 6))) for _ in range(rnd.randint(0, 5))]
        assert process.split_arguments(subprocess.list2cmdline(argv), windows=True) == argv
        assert process.split_arguments(shlex.join(argv), windows=False) == argv


@pytest.mark.skipif(sys.platform != "win32", reason="the C runtime's own split, on Windows")
def test_split_arguments_is_what_a_program_receives_on_windows():
    """A child Python started with the line (no shell) gets the same arguments as split_arguments gives."""
    import subprocess

    for text, _posix, windows in SPLITS:
        line = subprocess.list2cmdline([PY, "-c", "import json, sys; print(json.dumps(sys.argv[1:]))"]) + " " + text
        done = subprocess.run(line, capture_output=True, text=True, check=True)
        assert json.loads(done.stdout) == windows == process.split_arguments(text), text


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


async def test_an_applications_empty_text_is_translated_in_its_own_domain():
    """#55: an application's EMPTY was looked up in TurboFrame's catalogue only; ``empty_text()`` is its hook."""

    class Breakpoints(ListWindow):
        EMPTY = "(no breakpoints)"

        def empty_text(self) -> str:
            return {"(no breakpoints)": "(sin puntos de parada)"}[self.EMPTY]  # the application's own gettext

    app = Desk()
    async with app.run_test(size=(80, 24)) as pilot:
        window = Breakpoints("Breakpoints", number=1)
        plain = ListWindow("Watches", number=2)
        app.insert_window(window)
        app.insert_window(plain)
        await pilot.pause()
        window.show([])
        plain.show([])
        assert window.lines == ["(sin puntos de parada)"] and plain.lines == ["(not running)"]


async def test_the_status_line_is_asked_for_once():
    """#55: DesktopApp built its HintStatusLine with a second init_status_line() call."""

    class Counting(Desk):
        calls = 0

        def init_status_line(self):
            type(self).calls += 1
            return super().init_status_line()

    app = Counting()
    async with app.run_test(size=(80, 24)) as pilot:
        await pilot.pause()
        assert Counting.calls == 1
        assert [item.text for d in app.status_line._defs for item in d.items] == ["~Alt+X~ Exit"]
