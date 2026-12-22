# SPDX-License-Identifier: GPL-3.0-or-later
"""The starters (examples/starters): the minimal desktop, the CRUD and the inline picker do what they say, and
the code each takes is what examples/README.md says (tools/code_size.py)."""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

import pytest
from textual_vision.events import CommandMessage

from turboframe.testing import dialog_ready, wait_for
from turboframe.ui.forms import FormDialog
from turboframe.ui.windows import TVWindow

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "examples" / "starters"))

import crud  # noqa: E402
import inline  # noqa: E402
import minimal  # noqa: E402

SIZE = (100, 30)


async def test_the_minimal_desktop_opens_its_window():
    app = minimal.Minimal()
    async with app.run_test(size=SIZE) as pilot:
        await wait_for(pilot, lambda: [w.title for w in app.query(TVWindow)] == ["Main"], what="its window")


def lines_of(app: crud.Contacts) -> list[str]:
    return list(app.window.list.all_items)


async def type_contact(pilot, app, name: str, email: str) -> None:
    await wait_for(pilot, lambda: dialog_ready(app), what="the dialog")
    controls = app.screen.query_one(FormDialog).form.controls
    controls["name"].data = name
    controls["email"].data = email
    await pilot.press("enter")


async def test_the_crud_adds_edits_and_deletes_and_keeps_them(isolated_config):
    app = crud.Contacts()
    async with app.run_test(size=SIZE) as pilot:
        await wait_for(pilot, lambda: app.window.is_mounted, what="its window")
        assert lines_of(app) == []

        await pilot.press("insert")
        await type_contact(pilot, app, "Zoe", "zoe@example.org")
        await wait_for(pilot, lambda: lines_of(app) == ["Zoe  <zoe@example.org>"], what="the first")
        app.post_message(CommandMessage(crud.CM_NEW))
        await type_contact(pilot, app, "Adam", "")
        await wait_for(pilot, lambda: lines_of(app) == ["Adam", "Zoe  <zoe@example.org>"], what="sorted")

        await pilot.press("insert")  # a contact needs a name: the dialog stays
        await type_contact(pilot, app, "  ", "x@example.org")
        await pilot.pause()
        assert app.screen.query(FormDialog)
        await pilot.press("escape")
        await wait_for(pilot, lambda: not app.screen.query(FormDialog), what="cancelled")

        app.window.list.focus()
        await pilot.press("down", "enter")  # Enter edits the contact under the bar
        await type_contact(pilot, app, "Zoe", "zoe@example.com")
        await wait_for(pilot, lambda: lines_of(app)[1] == "Zoe  <zoe@example.com>", what="edited")

        app.window.list.focus_original(0)
        await pilot.press("delete")
        await wait_for(pilot, lambda: dialog_ready(app), what="the question")
        await pilot.press("y")
        await wait_for(pilot, lambda: lines_of(app) == ["Zoe  <zoe@example.com>"], what="deleted")

    saved = json.loads(crud.Contacts.store.path.read_text())
    assert saved == {"contacts": [{"name": "Zoe", "email": "zoe@example.com"}]}
    assert isolated_config in crud.Contacts.store.path.parents  # never the user's own folder


async def test_the_inline_picker_filters_and_returns_the_line():
    app = inline.Picker(["alpha", "beta", "gamma"])
    async with app.run_test(size=(60, 12)) as pilot:
        await pilot.press(*"gam")
        await wait_for(pilot, lambda: app.list.filter_counts() == (1, 3), what="the filter")
        await pilot.press("enter")
    assert app.return_value == "gamma"


async def test_escape_leaves_the_inline_picker_with_nothing():
    app = inline.Picker(["alpha"])
    async with app.run_test(size=(60, 12)) as pilot:
        await pilot.press("escape")
    assert app.return_value is None


def test_the_readme_says_what_each_starter_takes():
    out = subprocess.run([sys.executable, str(ROOT / "tools" / "code_size.py")], capture_output=True, text=True,
                         check=True).stdout
    measured = dict(re.findall(r"^\| \[(\S+)\]\(starters/\S+\) \| (\d+) \|", out, re.M))
    assert set(measured) == {"minimal.py", "crud.py", "inline.py"}
    readme = (ROOT / "examples" / "README.md").read_text()
    for row in out.splitlines():
        if row.startswith("| ["):
            assert row in readme, f"examples/README.md has an old count: python tools/code_size.py\n{row}"


@pytest.mark.parametrize("name", ["minimal", "crud", "inline"])
def test_each_starter_is_one_file_with_no_other_example(name):
    source = (ROOT / "examples" / "starters" / f"{name}.py").read_text()
    imported = re.findall(r"^(?:from|import) (\S+)", source, re.M)
    assert all(m.split(".")[0] in {"__future__", "dataclasses", "os", "sys", "pathlib", "textual", "textual_vision", "turboframe"}
               for m in imported), imported
