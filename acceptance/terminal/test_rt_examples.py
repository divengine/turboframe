# SPDX-License-Identifier: GPL-3.0-or-later
"""The example applications in a real terminal (tui-test): what a person sees and types, and the processes left
when they end.

RT-TF-3 The workbench (examples/workbench): it opens the project's explorer; Ctrl+P and a few letters open a
        file; F9 runs it and its output shows; Alt+X exits with code 0, nothing is left.
RT-TF-4 The language server example (examples/lsp): the toy server's warning reaches the Problems window (F8);
        Alt+X stops the server with the application, nothing is left."""

import sys
from pathlib import Path

import pytest

from turboframe.testing import terminal as term

REPO = Path(__file__).resolve().parents[2]
WORKBENCH = [sys.executable, str(REPO / "examples" / "workbench" / "workbench.py")]
LSP_EDITOR = [sys.executable, str(REPO / "examples" / "lsp" / "lsp_editor.py")]


async def test_rt_tf_3_the_workbench(box, evidence, checkpoint, no_process_left, terminal):
    (box.root / "hello.py").write_bytes(b'print("hello from the workbench")\n')
    (box.root / "notes.md").write_bytes(b"# Notes\n")
    await term.start(terminal, WORKBENCH, box, str(box.root), "--language", "en")
    await terminal.get_by_text("F5 Find in files").expect()
    await terminal.get_by_text("notes.md").expect()  # the explorer
    await checkpoint.terminal(terminal, "started", "The workbench with the project's explorer")

    await terminal.press("Control+p")
    await terminal.get_by_text("Go to File").expect()
    # the list filled (notes.md shows in it: the explorer's is under the dialog), then the keys: an Enter typed
    # before that is dropped (#58)
    await terminal.get_by_text("notes.md").expect()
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
