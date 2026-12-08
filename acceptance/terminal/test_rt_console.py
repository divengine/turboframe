# SPDX-License-Identifier: GPL-3.0-or-later
"""The console example in a real terminal (tui-test), docs/console.md, 10.4: what a person sees and types, and
the processes left when it ends.

RT-TF-5 examples/console: the user's shell runs a command and its output appears; a full-screen program opens,
        takes keys, follows a resize and quits back to the shell; Ctrl+] gives the keyboard to the desktop, F10
        opens the menu and Exit ends the application with code 0; neither the shell nor anything it started is
        left."""

import re
import sys
from pathlib import Path

import pytest

from turboframe.testing import terminal as term

REPO = Path(__file__).resolve().parents[2]
CONSOLE_DESK = [sys.executable, str(REPO / "examples" / "console" / "console_desk.py")]
FULLSCREEN = REPO / "acceptance" / "apps" / "fullscreen.py"


def size_shown(text: str) -> str:
    found = re.search(r"FULL SCREEN (\d+x\d+)", text)
    return found[1] if found else ""


async def test_rt_tf_5_the_console_example(box, evidence, checkpoint, no_process_left, terminal):
    pytest.importorskip("avt", reason="pyavt is not installed (the console extra)")
    await term.start(terminal, CONSOLE_DESK, box, str(box.root))
    await terminal.get_by_text("Ctrl+] Desktop").expect()
    await terminal.get_by_text("Console").expect()  # the window's title
    await checkpoint.terminal(terminal, "started", "The example with a console running the user's shell")

    await terminal.type(f'"{sys.executable}" -c "print(\'tf\', 6*7)"')
    await terminal.press("Enter")
    await terminal.get_by_text("tf 42").expect()
    await checkpoint.terminal(terminal, "command", "A command typed in the console ran; its output is there")

    await terminal.type(f'"{sys.executable}" "{FULLSCREEN}"')
    await terminal.press("Enter")
    await terminal.get_by_text("press keys, q quits").expect()
    await terminal.type("abc")
    await terminal.get_by_text("typed: abc").expect()
    before = size_shown(await terminal.text())
    await terminal.resize(term.COLS + 20, term.ROWS + 6)
    typed, after = "abc", before
    for _ in range(10):  # the new size reaches the program a moment after the terminal's: a key redraws it
        typed += "d"
        await terminal.type("d")
        await terminal.get_by_text(f"typed: {typed}").expect()
        after = size_shown(await terminal.text())
        if after != before:
            break
    assert before and after and after != before, (before, after)
    await checkpoint.terminal(terminal, "fullscreen", "A full-screen program took keys and followed the resize")
    await terminal.type("q")
    await terminal.get_by_text("back from full screen").expect()

    await terminal.write("\x1d")  # Ctrl+]: the keyboard is the desktop's
    await terminal.press("F10")
    await terminal.get_by_text("Exit").expect()  # the File menu is open
    await checkpoint.terminal(terminal, "menu", "Ctrl+] then F10 opened the desktop's menu")
    assert len(term.marked(box.mark, box.run_id)) >= 2, "the application and the console's shell carry the mark"
    await terminal.press("x")
    await terminal.wait_exit(timeout=20_000)
    assert await term.exit_code(terminal) == 0
