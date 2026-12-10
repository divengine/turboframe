# SPDX-License-Identifier: GPL-3.0-or-later
"""TurboFrame's PyInstaller runtime hook for the hosted web mode (docs/multiuser-web.md, 7.1).

A frozen executable is the application: running it for a login context would run the application's code. Built
with ``--runtime-hook "$(python -m turboframe.web.pyinstaller)"``, it runs ``login_hook.py`` before the
application's script: the hook marks the executable as having it, and with ``TURBOFRAME_WEB_ROLE=login`` it runs
the login desktop and exits, so the script never starts. An executable without the mark refuses the hosted mode.
"""

from __future__ import annotations

from pathlib import Path

__all__ = ["HOOK", "hook_path"]

HOOK = Path(__file__).with_name("login_hook.py")


def hook_path() -> str:
    """The runtime hook's path, for PyInstaller's ``--runtime-hook``."""
    return str(HOOK)
