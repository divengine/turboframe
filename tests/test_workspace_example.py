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


def room_bottom(app) -> int:
    return app.desktop.size.height - desk.MESSAGES_HEIGHT


def tiled(app) -> bool:
    return all(place(app, w)[0] >= desk.INDEX_WIDTH and place(app, w)[1] + place(app, w)[3] <= room_bottom(app)
               for w in (app.outline, app.documents))


async def started(pilot, app):
    await wait_for(pilot, lambda: len(app.windows()) == 4 and len(app.documents.tabs) == 2, what="the windows")
    if app.fresh:  # the first Tile comes a refresh later: once it is done, nothing moves the windows behind
        await wait_for(pilot, lambda: tiled(app), what="tiled beside the docked windows")


async def test_tile_cascade_and_the_list_leave_the_docked_windows(isolated_config):
    app = desk.WorkspaceDesk(fresh=True)
    async with app.run_test(size=SIZE) as pilot:
        await started(pilot, app)
        assert place(app, app.index) == (0, 0, desk.INDEX_WIDTH, room_bottom(app))
        assert place(app, app.messages) == (0, room_bottom(app), SIZE[0], desk.MESSAGES_HEIGHT)
        app.post_message(CommandMessage(desk.CM_CASCADE))
        await wait_for(pilot, lambda: place(app, app.documents)[0] == place(app, app.outline)[0] + 1, what="cascaded")
        assert place(app, app.index)[:3] == (0, 0, desk.INDEX_WIDTH)
        await pilot.press("alt+0")
        await wait_for(pilot, lambda: dialog_ready(app), what="the window list")
        assert len(app.screen.query_one(WindowListDialog).windows) == 4
        await pilot.press(*"index", "enter")
        await wait_for(pilot, lambda: app.active_window() is app.index, what="the Index on top")

        app.post_message(CommandMessage(desk.CM_DOCK))  # the Messages let go: Tile takes the whole height
        await wait_for(pilot, lambda: app.desktop.docked_side(app.messages) is None, what="undocked")
        assert app.command_checked(desk.CM_DOCK) is False
        assert app.desktop.tile_region().bottom == app.desktop.size.height


async def test_the_split_and_the_tabs(isolated_config):
    app = desk.WorkspaceDesk(fresh=True)
    async with app.run_test(size=SIZE) as pilot:
        await started(pilot, app)
        split = app.outline.split
        app.raise_window(app.outline)
        await wait_for(pilot, lambda: getattr(app.focused, "id", None) == "outline", what="the outline")
        width = split.first_size
        await pilot.press("alt+right")
        await wait_for(pilot, lambda: split.first_size == width + 2, what="wider")
        await wait_for(pilot, lambda: "columns wide" in app.messages.log_view.lines[-1], what="told")

        tabs = app.documents.tabs
        app.raise_window(app.documents)
        await wait_for(pilot, lambda: app.focused is tabs.widget("readme.txt"), what="the document shown")
        await pilot.press("ctrl+pagedown")
        await wait_for(pilot, lambda: tabs.active == "todo.txt", what="the next document")
        await pilot.press("ctrl+n")
        await wait_for(pilot, lambda: len(tabs) == 3 and tabs.active == "untitled-1.txt", what="a new one")
        await pilot.press("ctrl+f4")
        await wait_for(pilot, lambda: tabs.keys() == ["readme.txt", "todo.txt"], what="closed")


async def test_the_layout_is_kept_between_runs(isolated_config):
    first = desk.WorkspaceDesk(fresh=True)
    async with first.run_test(size=SIZE) as pilot:
        await started(pilot, first)
        outline = first.outline
        outline.styles.offset, outline.styles.width, outline.styles.height = (40, 5), 40, 12
        first.raise_window(outline)
        # capture() saves where the window is drawn: once it is there (a slow runner lays it out later)
        await wait_for(pilot, lambda: place(first, outline) == (40, 5, 40, 12) and first.windows()[-1] is outline,
                       what="moved and on top")
        first.post_message(CommandMessage(Command.QUIT))
        await pilot.pause()
    assert desk.WorkspaceDesk.store.load()["layout"]["windows"][-1]["key"] == "Outline"

    second = desk.WorkspaceDesk()
    async with second.run_test(size=SIZE) as pilot:
        await started(pilot, second)
        await wait_for(pilot, lambda: place(second, second.outline) == (40, 5, 40, 12), what="its place")
        assert second.active_window() is second.outline
        assert place(second, second.index)[:3] == (0, 0, desk.INDEX_WIDTH)  # still docked
