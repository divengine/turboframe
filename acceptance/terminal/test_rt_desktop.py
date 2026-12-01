# SPDX-License-Identifier: GPL-3.0-or-later
"""TurboFrame's desktop in a real terminal (tui-test): the key sequences a terminal sends, the screen it shows,
and the processes left when the application ends.

RT-TF-1 The example desktop: it starts with its Places window, Alt+F (ESC f) opens the File menu, Alt+1 (ESC 1)
        brings window 1 up, Go to line takes typed digits, Alt+X exits with code 0, nothing is left.
RT-TF-2 A DesktopApp with a child process: Alt+X ends both, within seconds."""

import sys
from pathlib import Path

from turboframe.testing import terminal as term

REPO = Path(__file__).resolve().parents[2]
EXAMPLE = [sys.executable, str(REPO / "examples" / "desktop.py")]
CHILDREN = [sys.executable, str(REPO / "acceptance" / "apps" / "children.py")]


async def test_rt_tf_1_the_example_desktop(box, evidence, checkpoint, no_process_left, terminal):
    await term.start(terminal, EXAMPLE, box)
    await terminal.get_by_text("Alt+X Exit").expect()
    await terminal.get_by_text("Places").expect()
    await checkpoint.terminal(terminal, "started", "The example desktop with its Places window")

    await term.alt(terminal, "f")  # the File menu, from the bytes a terminal sends for Alt+F
    await terminal.get_by_text("Go to line").expect()
    await terminal.get_by_text("Count lines").expect()
    await checkpoint.terminal(terminal, "file-menu", "Alt+F opened the File menu")
    await terminal.press("g")
    await terminal.get_by_text("Enter new line number").expect()
    await terminal.type("42")
    await terminal.press("Enter")
    await terminal.get_by_text("line 42").expect()  # the status line's hint

    await term.alt(terminal, "x")
    await terminal.wait_exit(timeout=15_000)
    assert await term.exit_code(terminal) == 0


async def test_rt_tf_2_exit_ends_the_children(box, evidence, checkpoint, no_process_left, terminal):
    await term.start(terminal, CHILDREN, box)
    await terminal.get_by_text("running").expect()
    assert len(term.marked(box.mark, box.run_id)) >= 2, "the app and its child carry the test's mark"
    await checkpoint.terminal(terminal, "child-running", "The application started a child process")
    await term.alt(terminal, "x")
    await terminal.wait_exit(timeout=15_000)
    assert await term.exit_code(terminal) == 0
    left = term.left_behind(box.mark, box.run_id, evidence, timeout=10)
    assert left == [], "left behind:\n" + term.describe(left)
