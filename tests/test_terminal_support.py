# SPDX-License-Identifier: GPL-3.0-or-later
"""The real-terminal plugin's own parts, without a terminal: the sandbox, the marked processes, the checkpoints."""

from __future__ import annotations

import json
import subprocess
import sys

import pytest

from turboframe.testing import terminal as term

psutil = pytest.importorskip("psutil")


def test_the_sandbox_keeps_settings_and_marks(tmp_path):
    box = term.sandbox(tmp_path, "APP_ACCEPTANCE_RUN")
    env = box.env({"PATH": "/bin"})
    assert env["APP_ACCEPTANCE_RUN"] == box.run_id and env["PATH"] == "/bin"
    assert env["XDG_CONFIG_HOME"] == env["APPDATA"] == str(box.home / "config")
    assert (box.home / "config").is_dir() and box.root.is_dir() and box.root.name == "project"


def test_marked_processes_and_what_is_left(tmp_path):
    box = term.sandbox(tmp_path, "APP_ACCEPTANCE_RUN")
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"], env=box.env())
    try:
        found = term.marked(box.mark, box.run_id)
        assert [p.pid for p in found] == [child.pid]
        assert term.left_behind(box.mark, box.run_id, tmp_path, timeout=0.2) and (tmp_path / "processes.txt").is_file()
        assert str(child.pid) in term.describe(found)
        term.kill(found)
        child.wait(10)
        assert term.wait_none_left(box.mark, box.run_id, timeout=5) == []
    finally:
        child.kill()


def test_checkpoints_are_named_and_listed(tmp_path, monkeypatch):
    taken = term.Checkpoints(tmp_path, "tests/x.py::test")

    class App:
        screen = None

        def export_screenshot(self, title):
            return f"<svg>{title}</svg>"

    with pytest.raises(ValueError):
        taken._entry("Not A Name", "")
    monkeypatch.setattr(term, "screen", lambda app: "the screen")  # no compositor here
    taken.pilot(App(), "dialog-open", "A dialog is open")
    listed = json.loads((tmp_path / "checkpoints.json").read_text(encoding="utf-8"))
    assert listed["checkpoints"][0] | {} == {"order": 1, "name": "dialog-open", "caption": "A dialog is open",
                                             "screen": "01-dialog-open.svg", "text": "01-dialog-open.txt"}
    assert (tmp_path / "01-dialog-open.svg").read_text(encoding="utf-8") == "<svg>A dialog is open</svg>"
