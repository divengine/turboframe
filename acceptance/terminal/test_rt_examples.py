# SPDX-License-Identifier: GPL-3.0-or-later
"""The example applications in a real terminal (tui-test): what a person sees and types, and the processes left
when they end.

RT-TF-3 The workbench (examples/workbench): it opens the project's explorer; Ctrl+P and a few letters open a
        file; F9 runs it and its output shows; Alt+X exits with code 0, nothing is left.
RT-TF-4 The language server example (examples/lsp): the toy server's warning reaches the Problems window (F8);
        Alt+X stops the server with the application, nothing is left.
RT-TF-5 Bars inline (examples/tasks/inline_tasks.py, #20): two files under their bars, the summary printed after
        them, exit code 0, back to the shell; Esc stops a file in progress, its child process is killed, the tool
        says so and exits with code 1, nothing is left.
RT-TF-6 The interaction contract (examples/quality, #22): every rule holds in the terminal it starts in; after
        a resize the size line follows and the rules still hold; the samples window by keyboard alone, a copy
        said in the status line; Alt+X exits with code 0. Under NO_COLOR it starts in the theme made for greys."""

import sys
from pathlib import Path

import pytest

from turboframe.testing import terminal as term

REPO = Path(__file__).resolve().parents[2]
WORKBENCH = [sys.executable, str(REPO / "examples" / "workbench" / "workbench.py")]
LSP_EDITOR = [sys.executable, str(REPO / "examples" / "lsp" / "lsp_editor.py")]
INLINE = [sys.executable, str(REPO / "examples" / "tasks" / "inline_tasks.py")]
QUALITY = [sys.executable, str(REPO / "examples" / "quality" / "quality_desk.py")]


async def test_rt_tf_3_the_workbench(box, evidence, checkpoint, no_process_left, terminal):
    (box.root / "hello.py").write_bytes(b'print("hello from the workbench")\n')
    (box.root / "notes.md").write_bytes(b"# Notes\n")
    await term.start(terminal, WORKBENCH, box, str(box.root), "--language", "en")
    await terminal.get_by_text("F5 Find in files").expect()
    await terminal.get_by_text("notes.md").expect()  # the explorer
    await checkpoint.terminal(terminal, "started", "The workbench with the project's explorer")

    await terminal.press("Control+p")
    await terminal.get_by_text("Go to File").expect()
    # typed at once, as a user does: the list may not be filled yet, and the Enter waits for it (#58)
    await terminal.type("hel")
    await terminal.press("Enter")
    await terminal.get_by_text('print("hello from the workbench")').expect()
    await checkpoint.terminal(terminal, "opened", "Ctrl+P opened hello.py in an editor")

    await terminal.press("F9")
    await terminal.get_by_text("[exit code 0]").expect()
    await checkpoint.terminal(terminal, "ran", "F9 ran the file; its output is in the Run window")

    await term.alt(terminal, "x")
    await terminal.wait_exit(timeout=15_000)
    assert await term.exit_code(terminal) == 0


async def test_rt_tf_4_the_language_server_example(box, evidence, checkpoint, no_process_left, terminal):
    pytest.importorskip("pygls", reason="pygls is not installed (the lsp extra)")
    sample = box.root / "shop.py"
    sample.write_bytes((REPO / "examples" / "lsp" / "sample" / "shop.py").read_bytes())
    await term.start(terminal, LSP_EDITOR, box, str(sample))
    await terminal.get_by_text("F8 Problems").expect()
    await terminal.get_by_text("class Item:").expect()

    await terminal.press("F8")
    await terminal.get_by_text("Something is still to do here").expect()
    await checkpoint.terminal(terminal, "problems", "The toy server's warning in the Problems window")
    assert len(term.marked(box.mark, box.run_id)) >= 2, "the application and its language server carry the mark"

    await term.alt(terminal, "x")
    await terminal.wait_exit(timeout=30_000)
    assert await term.exit_code(terminal) == 0
    left = term.left_behind(box.mark, box.run_id, evidence, timeout=10)
    assert left == [], "left behind:\n" + term.describe(left)


async def test_rt_tf_5_bars_inline(box, evidence, checkpoint, no_process_left, terminal):
    await term.start(terminal, INLINE, box, "--files", "2", "--seconds", "0.5")
    await terminal.get_by_text("All 2 files downloaded.").expect()
    await terminal.get_by_text("Downloaded file-1.dat").expect()  # still there: the output stays in the terminal
    await checkpoint.terminal(terminal, "done", "Two bars inline, then the summary")
    await terminal.wait_exit(timeout=15_000)
    assert await term.exit_code(terminal) == 0


async def test_rt_tf_5_esc_stops_a_bar_inline(box, evidence, checkpoint, no_process_left, terminal):
    await term.start(terminal, INLINE, box, "--files", "1", "--seconds", "60")
    await terminal.get_by_text("Esc cancels").expect()
    await terminal.get_by_text("file-1.dat").expect()  # the child process is running and says how far
    await terminal.press("Escape")
    await terminal.get_by_text("Stopped at file-1.dat").expect()
    await checkpoint.terminal(terminal, "stopped", "Esc stopped the file in progress")
    await terminal.wait_exit(timeout=15_000)
    assert await term.exit_code(terminal) == 1


async def test_rt_tf_6_the_contract_in_a_real_terminal(box, evidence, checkpoint, no_process_left, terminal):
    await term.start(terminal, QUALITY, box)
    await terminal.get_by_text(f"Terminal: {term.COLS}x{term.ROWS}").expect()
    await terminal.get_by_text("Keyboard: every command").expect()
    assert "problem(s)" not in await terminal.text()
    await checkpoint.terminal(terminal, "started", "Every rule holds in the terminal it started in")

    cols, rows = term.COLS - 40, term.ROWS - 10
    await terminal.resize(cols, rows)
    await terminal.get_by_text(f"Terminal: {cols}x{rows}").expect()
    assert "problem(s)" not in await terminal.text()
    await checkpoint.terminal(terminal, "resized", "After a resize: the size line followed, the rules still hold")

    await term.alt(terminal, "w")
    await terminal.get_by_text("Text in cells").expect()
    await terminal.press("t")
    await terminal.press("F7")
    await terminal.get_by_text("Copied by").expect()
    await checkpoint.terminal(terminal, "copied", "The samples by keyboard alone; F7 copied the first")

    await term.alt(terminal, "x")
    await terminal.wait_exit(timeout=15_000)
    assert await term.exit_code(terminal) == 0


async def test_rt_tf_6_no_color(box, evidence, checkpoint, no_process_left, terminal, monkeypatch):
    monkeypatch.setenv("NO_COLOR", "1")
    await term.start(terminal, QUALITY, box)
    await terminal.get_by_text("phosphor-white: readable").expect()
    assert "problem(s)" not in await terminal.text()
    await checkpoint.terminal(terminal, "greys", "Under NO_COLOR: the theme made for greys, readable")
    await term.alt(terminal, "x")
    await terminal.wait_exit(timeout=15_000)
    assert await term.exit_code(terminal) == 0
