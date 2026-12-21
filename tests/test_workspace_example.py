# SPDX-License-Identifier: GPL-3.0-or-later
"""examples/workspace: what its docstring says to try."""

from __future__ import annotations

import sys
from pathlib import Path

from textual_vision.constants import Command
from textual_vision.events import CommandMessage

from turboframe.testing import dialog_ready, wait_for
from turboframe.ui.windowlist import WindowListDialog

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "examples" / "workspace"))

import workspace_desk as desk  # noqa: E402

SIZE = (110, 32)


def place(app, window):
    d = app.desktop.region
    return window.region.x - d.x, window.region.y - d.y, window.outer_size.width, window.outer_size.height


def by_title(app, title):
    return next(w for w in app.windows() if w.title == title)


def tiled(app) -> bool:
    return all(place(app, w)[0] >= desk.INDEX_WIDTH for w in app.windows() if w.title != "Index")


async def started(pilot, app):
    await wait_for(pilot, lambda: len(app.windows()) == 4 and app.focused is not None, what="the windows")
    if app.fresh:  # the first Tile comes a refresh later: once it is done, nothing moves the windows behind
        await wait_for(pilot, lambda: tiled(app), what="tiled beside the Index")


async def test_tile_cascade_and_the_list_leave_the_index_docked(isolated_config):
    app = desk.WorkspaceDesk(fresh=True)
    async with app.run_test(size=SIZE) as pilot:
        await started(pilot, app)
        index = by_title(app, "Index")
        assert place(app, index)[:3] == (0, 0, desk.INDEX_WIDTH)
        app.post_message(CommandMessage(desk.CM_CASCADE))
        await wait_for(pilot, lambda: place(app, by_title(app, "Note 3"))[0]
                       == place(app, by_title(app, "Note 2"))[0] + 1, what="cascaded")
        assert place(app, index)[:3] == (0, 0, desk.INDEX_WIDTH)
        await pilot.press("alt+0")
        await wait_for(pilot, lambda: dialog_ready(app), what="the window list")
        assert len(app.screen.query_one(WindowListDialog).windows) == 4
        await pilot.press(*"index", "enter")
        await wait_for(pilot, lambda: app.active_window() is index, what="the Index on top")


async def test_the_layout_is_kept_between_runs(isolated_config):
    first = desk.WorkspaceDesk(fresh=True)
    async with first.run_test(size=SIZE) as pilot:
        await started(pilot, first)
        note = by_title(first, "Note 2")
        note.styles.offset, note.styles.width, note.styles.height = (40, 5), 30, 10
        first.raise_window(note)
        # capture() saves where the window is drawn: once it is there (a slow runner lays it out later)
        await wait_for(pilot, lambda: place(first, note) == (40, 5, 30, 10) and first.windows()[-1] is note,
                       what="moved and on top")
        first.post_message(CommandMessage(Command.QUIT))
        await pilot.pause()
    assert desk.WorkspaceDesk.store.load()["layout"]["windows"][-1]["key"] == "Note 2"

    second = desk.WorkspaceDesk()
    async with second.run_test(size=SIZE) as pilot:
        await started(pilot, second)
        await wait_for(pilot, lambda: place(second, by_title(second, "Note 2")) == (40, 5, 30, 10), what="its place")
        assert second.active_window() is by_title(second, "Note 2")
