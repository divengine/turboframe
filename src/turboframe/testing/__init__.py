# SPDX-License-Identifier: GPL-3.0-or-later
# Adapted from divengine/turbodoo, tests/helpers.py (wait_for, dialog_ready) and tests/conftest.py (own_settings),
# 1b0171c4e7b3bf3cba7124116f01ccca42d3d9b1; and divengine/divide, tests/conftest.py (own_config) and its
# until() helpers, 44f714b131395d3528155268cfb4ebc6fb877e01;
# changes: one module for an application's tests; isolated_config covers Windows' APPDATA too.
"""Helpers for an application's tests (pytest and Textual's Pilot).

- ``wait_for(pilot, predicate, timeout=, what=)``: let the app run until the
  predicate holds, failing after ``timeout`` seconds: a bound, not a pause.
- ``dialog_ready(app)``: a TurboFrame dialog is up and takes keys (keys pressed
  before its focused control is mounted are lost, on a slow runner).
- ``isolated_config``: a fixture that points the user's configuration and
  cache folders at temporary ones, so a test never reads or writes the user's.
  An application's ``conftest.py`` says ``pytest_plugins = ["turboframe.testing"]``
  and asks for it, or wraps it in an autouse fixture of its own.
"""

from __future__ import annotations

import time
from collections.abc import Callable

import pytest

__all__ = ["dialog_ready", "isolated_config", "wait_for"]


async def wait_for(pilot, predicate: Callable[[], bool], *, timeout: float = 10.0, what: str = "") -> None:
    """Let the app run until ``predicate()`` holds; fail after ``timeout`` seconds (a bound, not a pause)."""
    deadline = time.monotonic() + timeout
    while not predicate():
        if time.monotonic() > deadline:
            raise AssertionError(f"timed out after {timeout}s waiting for {what or predicate}")
        await pilot.pause(0.02)


def dialog_ready(app) -> bool:
    """A dialog is up and takes keys: its screen is pushed, the dialog is mounted and done starting (a dialog of
    ``turboframe.ui.dialogs``: its text selected), and the widget with the focus is mounted. The screen is pushed
    first; keys pressed before the rest are lost, or replaced when the text is selected after them."""
    from turboframe.ui.dialogs import DialogScreen

    screen = app.screen
    dialog = getattr(screen, "dialog", None)
    focused = screen.focused if isinstance(screen, DialogScreen) else None
    return (dialog is not None and dialog.is_mounted and getattr(dialog, "ready", True) and focused is not None
            and focused.is_mounted)


@pytest.fixture
def isolated_config(tmp_path_factory, monkeypatch):
    """The user's configuration and cache folders (XDG on Linux and macOS, APPDATA and LOCALAPPDATA on Windows)
    are temporary ones; the configuration folder is returned."""
    config = tmp_path_factory.mktemp("config")
    cache = tmp_path_factory.mktemp("cache")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(config))
    monkeypatch.setenv("XDG_CACHE_HOME", str(cache))
    monkeypatch.setenv("APPDATA", str(config))
    monkeypatch.setenv("LOCALAPPDATA", str(cache))
    return config
