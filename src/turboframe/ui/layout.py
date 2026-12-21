# SPDX-License-Identifier: GPL-3.0-or-later
"""The desktop's layout between runs: where each window was, its size, whether it was zoomed, and the order
they were stacked in.

``capture(app)`` gives it as plain data (JSON) for the application's store; ``restore(app, layout)`` puts the
windows the application has opened again where the layout says. Windows are matched by a key: the window's
``layout_key`` when it has one (set it when titles change or repeat: a file's path), else its title. A window
the layout does not know keeps its place; a key the desktop has no window for is skipped. A layout saved on a
larger terminal is fitted into the desktop (``DeskTop.fit_windows``).

    def on_unmount(self):
        self.store.save({**self.store.load(), "layout": layout.capture(self)})

    def start(self):                       # once the windows are open
        layout.restore(self, self.store.load().get("layout"))
"""

from __future__ import annotations

from typing import Any

from textual_vision.window import Window

__all__ = ["LAYOUT_VERSION", "capture", "restore", "window_key"]

LAYOUT_VERSION = 1


def window_key(window: Window) -> str:
    return getattr(window, "layout_key", None) or window.title


def _place(window: Window, desktop) -> dict[str, Any]:
    if window.zoomed:  # the place it goes back to (textual-vision keeps it while zoomed)
        offset = getattr(window, "_pre_zoom_offset", None)
        x, y = (int(offset.x), int(offset.y)) if offset is not None else (0, 0)
        width = getattr(window, "_pre_zoom_width", None) or window.outer_size.width
        height = getattr(window, "_pre_zoom_height", None) or window.outer_size.height
    else:
        x, y = window.region.x - desktop.region.x, window.region.y - desktop.region.y
        width, height = window.outer_size
    return {"key": window_key(window), "x": x, "y": y, "width": width, "height": height, "zoomed": window.zoomed}


def capture(app) -> dict[str, Any]:
    """The layout of ``app``'s desktop: its windows bottom to top, each with its key, place, size and zoom."""
    desktop = app.desktop
    windows = [w for w in app.windows() if w.display] if desktop is not None else []
    return {"version": LAYOUT_VERSION, "size": list(desktop.size) if desktop is not None else [0, 0],
            "windows": [_place(w, desktop) for w in windows]}


def _size(value: Any) -> int | str | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int) and value > 0:
        return value
    if isinstance(value, str) and value.strip():
        return value  # as textual-vision kept it before a zoom ("50%", "1fr")
    return None


def restore(app, layout: dict[str, Any] | None) -> list[Window]:
    """Put ``app``'s windows where ``layout`` (from ``capture``) says, stacked in its order; returns the windows
    placed. Anything it does not understand (another version, a broken entry) is left alone."""
    desktop = app.desktop
    if desktop is None or not isinstance(layout, dict) or layout.get("version") != LAYOUT_VERSION:
        return []
    free: dict[str, list[Window]] = {}
    for window in app.windows():
        free.setdefault(window_key(window), []).append(window)
    placed: list[Window] = []
    for entry in layout.get("windows") or []:
        if not isinstance(entry, dict) or not free.get(str(entry.get("key"))):
            continue
        x, y = entry.get("x"), entry.get("y")
        width, height = _size(entry.get("width")), _size(entry.get("height"))
        place_ok = all(isinstance(v, int) and not isinstance(v, bool) and v >= 0 for v in (x, y))
        if not place_ok or width is None or height is None:
            continue
        window = free[str(entry["key"])].pop(0)
        if window.zoomed:
            window.unzoom()
        window.styles.offset = (x, y)
        window.styles.width, window.styles.height = width, height
        if entry.get("zoomed") is True:
            window.zoom()
        placed.append(window)
    for window in placed:  # bottom to top: the last one ends on top, with the focus
        app.raise_window(window)
    desktop.call_after_refresh(desktop.fit_windows)
    return placed
