# SPDX-License-Identifier: GPL-3.0-or-later
"""The test helpers an application uses: wait_for, dialog_ready and the isolated_config fixture (conftest.py:
pytest_plugins = ["turboframe.testing"])."""

from __future__ import annotations

import os
import sys

import pytest
from textual_vision.app import Application

from turboframe.testing import dialog_ready, wait_for
from turboframe.ui import themes
from turboframe.ui.dialogs import DialogScreen, information


class Desk(Application):
    def __init__(self) -> None:
        super().__init__()
        for palette in themes.THEMES.values():
            self.register_theme(palette.textual_theme())
        self.theme = themes.DEFAULT


async def test_wait_for_waits_and_fails_with_what_it_waited_for():
    app = Desk()
    async with app.run_test() as pilot:
        ticks = []
        app.set_interval(0.01, lambda: ticks.append(1))
        await wait_for(pilot, lambda: len(ticks) >= 3, what="three ticks")
        with pytest.raises(AssertionError, match="0.1s waiting for never"):
            await wait_for(pilot, lambda: False, timeout=0.1, what="never")


async def test_dialog_ready():
    app = Desk()
    async with app.run_test() as pilot:
        assert not dialog_ready(app)
        app.push_screen(DialogScreen(information("Note", "Ready.")))
        await wait_for(pilot, lambda: dialog_ready(app), what="the dialog")
        await pilot.press("enter")
        await wait_for(pilot, lambda: not dialog_ready(app), what="it closed")


def test_isolated_config(isolated_config):
    assert os.environ["XDG_CONFIG_HOME"] == str(isolated_config) == os.environ["APPDATA"]
    assert os.environ["XDG_CACHE_HOME"] == os.environ["LOCALAPPDATA"] != str(isolated_config)
    assert isolated_config.is_dir() and not any(isolated_config.iterdir())
    if sys.platform != "win32":
        assert str(isolated_config) != os.path.expanduser("~/.config")
