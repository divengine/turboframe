# SPDX-License-Identifier: GPL-3.0-or-later
# Adapted from divengine/turbodoo, src/turbodoo/services/preferences.py,
# a3c8e898735f86bb2ef6b1945b8613883e0ae5b2; and divengine/divide, src/divide/config.py (the same store, without
# the atomic write or %APPDATA%), 14ad604f5b20efc080ee7f340e56b255bb19f686;
# changes: one class for any application and file; %APPDATA% on Windows a choice (appdata=), so an
# application keeps where its users' settings already are.
"""An application's settings in a JSON file of the user's: the store TurboFrame's components take.

``JsonStore("myapp")`` is ``$XDG_CONFIG_HOME/myapp/config.json`` (``~/.config``
by default; ``%APPDATA%`` on Windows unless ``appdata=False``). It is what
``turboframe.ui.history.set_store``, ``DesktopApp.colors_store`` and
``DiffView.store`` take: an object with ``load() -> dict`` and ``save(dict)``.

- A missing, unreadable or malformed file loads as ``{}``; a value that is not
  a JSON object too.
- A save writes a temporary file next to the target, then replaces it: an
  interrupted save leaves the old settings whole.
- ``set_value`` on a read-only home keeps the value for nothing but says
  nothing: a setting is not worth an error dialog.
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path
from typing import Any

__all__ = ["JsonStore", "config_home"]


def config_home(*, appdata: bool = True) -> Path:
    """Where users' settings live: ``$XDG_CONFIG_HOME``, else ``%APPDATA%`` on Windows (when ``appdata``),
    else ``~/.config``."""
    base = os.environ.get("XDG_CONFIG_HOME")
    if not base and appdata and sys.platform == "win32" and os.environ.get("APPDATA"):
        base = os.environ["APPDATA"]
    return Path(base) if base else Path.home() / ".config"


class JsonStore:
    """``<config home>/<app>/<file>``, read and written whole."""

    def __init__(self, app: str, file: str = "config.json", *, appdata: bool = True) -> None:
        self.app = app
        self.file = file
        self.appdata = appdata

    @property
    def path(self) -> Path:
        """Computed each time: a test (or the user) may change ``XDG_CONFIG_HOME``."""
        return config_home(appdata=self.appdata) / self.app / self.file

    def load(self) -> dict[str, Any]:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return data if isinstance(data, dict) else {}

    def save(self, settings: dict[str, Any]) -> None:
        path = self.path
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, temporary = tempfile.mkstemp(prefix=f".{path.stem}.", suffix=".tmp", dir=path.parent)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                handle.write(json.dumps(settings, indent=2, ensure_ascii=False) + "\n")
            os.replace(temporary, path)
        except OSError:
            try:
                os.unlink(temporary)
            except OSError:
                pass
            raise

    def get(self, key: str, default: Any = None) -> Any:
        return self.load().get(key, default)

    def set_value(self, key: str, value: Any) -> None:
        data = self.load()
        data[key] = value
        try:
            self.save(data)
        except OSError:
            pass  # a read-only home: the setting is not kept
