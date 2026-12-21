# SPDX-License-Identifier: GPL-3.0-or-later
# Adapted from divengine/divide, src/divide/app.py (DropMenuBar, SPINNER, HintStatusLine), 1d59adf359eea5a8aab8542fba4eed00bb93542b;
# and divengine/turbodoo, src/turbodoo/tui/shell.py, a7c65ca882a3fd627f12d880a5ef6a85d03e054e;
# changes: adds FRAMEWORK_COMMANDS, the command range TurboFrame keeps for itself. v0.2.1: DeskTop, whose tile()
# leaves the docked windows alone (#59; divide tiled right of its project window itself).
"""The desktop and its bars: F10 opens the first menu; the status line shows a hint, or a spinner while
something runs in the background (Find in files over a large tree); Window > Tile arranges the windows beside
the ones docked at a side (the explorer), and so does Cascade; when the desktop gets smaller, every window is
kept inside it. The window brought up (raised, clicked, the one left when another
closes) gets back the widget that had the focus in it. With the application's commands (``turboframe.ui.commands``)
a menu greys what cannot run when it opens, the status line shows the hint of the item under the bar, and the
status line's keys run only what can run."""

from __future__ import annotations

from textual import events
from textual._time import get_time
from textual.geometry import Region
from textual_vision.constants import Command, OptionFlag
from textual_vision.desktop import DeskTop as TVDeskTop
from textual_vision.group import TVViewMixin
from textual_vision.menus import MenuBar, MenuItem
from textual_vision.status_line import StatusLine
from textual_vision.window import Window

__all__ = ["FRAMEWORK_COMMANDS", "SPINNER", "DeskTop", "DropMenuBar", "HintStatusLine", "check_commands",
           "focus_target", "remember_focus", "restore_focus"]

# TurboFrame's own commands are numbered here, far above what applications number by hand from
# Command.USER: an application never needs to renumber its commands.
FRAMEWORK_COMMANDS = range(Command.USER + 10000, Command.USER + 11000)


def check_commands(values) -> None:
    """Raise ValueError when an application command falls in ``FRAMEWORK_COMMANDS`` or two are equal."""
    seen: set[int] = set()
    for value in values:
        if int(value) in FRAMEWORK_COMMANDS:
            raise ValueError(f"command {int(value)} is in the range TurboFrame keeps ({FRAMEWORK_COMMANDS})")
        if int(value) in seen:
            raise ValueError(f"command {int(value)} is numbered twice")
        seen.add(int(value))


class DeskTop(TVDeskTop):
    """textual-vision's desktop, whose ``tile()`` without a region leaves the docked windows uncovered.

    A window is docked when it is shown, not tileable (the application keeps it out of tiling: the explorer,
    ``ExplorerWindow``), not zoomed, and against the desktop's left or right edge. ``DesktopApp`` uses this
    desktop (``init_desktop``)."""

    def tile_region(self) -> Region:
        """The part of the desktop that Window > Tile arranges: all of it, less the docked windows' columns."""
        width, height = self.size
        left, right = 0, width
        for window in self.query(Window):
            if not window.display or window.zoomed:
                continue
            if isinstance(window, TVViewMixin) and OptionFlag.TILEABLE in window.tv_options:
                continue
            x = window.region.x - self.region.x
            if x <= 0:
                left = max(left, x + window.region.width)
            elif x + window.region.width >= width:
                right = min(right, x)
        if right - left <= 0:
            return Region(0, 0, width, height)
        return Region(left, 0, right - left, height)

    def tile(self, region: Region | None = None) -> None:
        """Arrange the tileable windows in a grid over ``region``, by default ``tile_region()``."""
        super().tile(self.tile_region() if region is None else region)

    def cascade(self, region: Region | None = None) -> None:
        """Stagger the tileable windows over ``region`` (by default ``tile_region()``, beside the docked ones),
        bottom to top: the one on top stays on top, the furthest down and right. textual-vision's own takes
        every window, the docked ones too, in the order they were mounted."""
        region = self.tile_region() if region is None else region
        windows = [w for w in self._z_order
                   if w.display and isinstance(w, TVViewMixin) and OptionFlag.TILEABLE in w.tv_options]
        if not windows:
            return
        width, height = max(10, region.width * 2 // 3), max(5, region.height * 2 // 3)
        room_x, room_y = max(0, region.width - width), max(0, region.height - height)
        for i, window in enumerate(windows):
            if window.zoomed:
                window.unzoom()
            window.styles.offset = (region.x + (i % (room_x + 1)), region.y + (i % (room_y + 1)))
            window.styles.width = width
            window.styles.height = height

    def on_resize(self, event: events.Resize) -> None:
        """A smaller terminal (or browser tab) keeps every window inside the desktop."""
        self.call_after_refresh(self.fit_windows)

    def fit_windows(self) -> None:
        """Move each window that sticks out back inside the desktop, and shrink one larger than it: its title bar,
        close and zoom icons stay where a click reaches them. A zoomed window follows the desktop by itself."""
        width, height = self.size
        if width <= 0 or height <= 0:
            return
        for window in self._z_order:
            if window.zoomed or not window.display or not window.is_mounted:
                continue
            x, y = window.region.x - self.region.x, window.region.y - self.region.y
            w, h = window.outer_size
            new_w, new_h = min(w, width), min(h, height)
            new_x, new_y = max(0, min(x, width - new_w)), max(0, min(y, height - new_h))
            if (new_w, new_h) != (w, h):
                window.styles.width, window.styles.height = new_w, new_h
            if (new_x, new_y) != (x, y):
                window.styles.offset = (new_x, new_y)

    @TVDeskTop.current.setter  # type: ignore[attr-defined]
    def current(self, child) -> None:
        """The window brought up (inserted, raised, clicked, or left on top when another closed) gets the focus
        back where it was in it (``remember_focus``), or on its first widget that takes it; once textual-vision has
        given the focus to the window, and only when the focus is not in one of its widgets by then (the
        application may have put it somewhere in it)."""
        TVDeskTop.current.fset(self, child)  # type: ignore[attr-defined]
        if isinstance(child, Window):
            if child.is_mounted:  # after textual-vision's own focus, queued the same way (Widget.focus)
                self.app.call_later(restore_focus, child)
            else:  # a window being inserted: once its widgets are there
                self.call_after_refresh(restore_focus, child)

    def remove_window(self, window: Window) -> None:
        """Before a window with the focus goes, the focus moves to where it was in the window left on top: once
        the window is gone, Textual would give it to the first widget it finds."""
        focused = self.app.focused
        if focused is not None and (focused is window or window in focused.ancestors):
            rest = [w for w in self._z_order if w is not window]
            target = focus_target(rest[-1]) if rest else None
            if target is not None:
                self.screen.set_focus(target)
        super().remove_window(window)


def remember_focus(widget) -> None:
    """Note ``widget`` as the one with the focus in its window (``DesktopApp`` calls it on each focus)."""
    window = next((a for a in widget.ancestors_with_self if isinstance(a, Window)), None)
    if window is not None and window is not widget:
        window._tf_focus = widget  # type: ignore[attr-defined]


def restore_focus(window: Window) -> None:
    """Give ``window`` the focus back: on the widget that last had it in it, else its first that takes it. Not
    when the focus is in it already, when it is not the top window, or when a dialog is over it."""
    if not window.is_attached or window.screen is not window.app.screen:
        return
    desktop = window.parent
    if isinstance(desktop, TVDeskTop) and desktop.current is not window:
        return
    focused = window.app.focused
    if focused is not None and focused is not window and window in focused.ancestors:
        return
    target = focus_target(window)
    if target is not None:
        target.focus()


def focus_target(window: Window):
    """Where the focus goes in ``window``: the widget that last had it there, else the first that takes it."""
    target = getattr(window, "_tf_focus", None)
    if target is None or not target.is_attached or window not in target.ancestors or not target.focusable:
        target = next((w for w in window.screen.focus_chain if window in w.ancestors), None)
    return target


class DropMenuBar(MenuBar):
    """F10 opens the first menu right away.

    textual-vision only highlights the bar, leaving keyboard focus in the editor,
    which then eats Enter and the arrows. With the drop-down open, focus is in
    the menu and Left/Right still walk the bar.
    """

    activated_at = 0.0  # when the bar was last activated, on Textual's event clock (DesktopApp.on_mouse_down: #73)
    focus_before = None  # the widget with the focus when the bar was activated: commands' scopes ask about it

    def activate(self) -> None:
        if not self.active:
            self.focus_before = self.app.focused
        super().activate()
        self.activated_at = get_time()

    def deactivate(self) -> None:
        super().deactivate()
        status = getattr(self.app, "status_line", None)
        if isinstance(status, HintStatusLine):
            status.set_menu_hint(None)

    def _open_menu_box(self) -> None:
        """The application's commands decide what is greyed and checked just before a menu opens; while it is
        open the status line shows the hint of the item under the bar."""
        apply = getattr(self.app, "apply_command_state", None)
        if apply is not None:
            apply(self.menu)
        super()._open_menu_box()
        box = self._menu_box
        if box is not None:
            self.watch(box, "selected_index", lambda index: self._show_hint(box, index))

    def _show_hint(self, box, index: int) -> None:
        status = getattr(self.app, "status_line", None)
        hint = getattr(self.app, "command_hint", None)
        if not isinstance(status, HintStatusLine) or hint is None or box is not self._menu_box:
            return
        items = box.menu.items
        item = items[index] if 0 <= index < len(items) else None
        status.set_menu_hint(hint(item.command) if isinstance(item, MenuItem) and item.sub_menu is None else "")

    # Only F10 (or the status line) opens the first menu: Alt+letter activates the
    # bar and opens its own menu right after, and a box opened by activate() would
    # not be mounted yet when that second open tries to close it, staying behind.
    def open_first(self) -> None:
        if not self.active:
            self.activate()
        if self._menu_box is None:
            self._open_menu_box()

    def tv_handle_key(self, event: events.Key) -> bool:
        opening = event.key == "f10" and not self.active
        handled = super().tv_handle_key(event)
        if opening and self.active and self._menu_box is None:
            self._open_menu_box()
        return handled


SPINNER = "|/-\\"  # ASCII: the same in every terminal and font


class HintStatusLine(StatusLine):
    """Status line with a free-form hint on the right (language / dialect).

    While something runs in the background (a render, a language server
    starting) a spinner and what is running take the hint's place."""

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self._plain = ""
        self._busy: dict[int, str] = {}  # token -> what runs
        self._next_token = 0
        self._frame = 0
        self._timer = None
        self._menu_hint: str | None = None  # the hint of the menu item under the bar, while a menu is open

    def hint(self, help_ctx: int) -> str:
        return self._shown()

    def _shown(self) -> str:
        if self._busy:
            label = list(self._busy.values())[-1]
            return f"{SPINNER[self._frame % len(SPINNER)]} {label}"
        if self._menu_hint:
            return self._menu_hint
        return self._plain

    def set_menu_hint(self, text: str | None) -> None:
        """The hint of the menu item under the bar (None: the menu closed, the application's hint again)."""
        self._menu_hint = text
        self._show()

    def tv_handle_key(self, event: events.Key) -> bool:
        """An item's key runs its command only when the application's commands say it can run now."""
        item = self.find_by_key(event.key)
        enabled = getattr(self.app, "command_enabled", None)
        if item is not None and enabled is not None and not enabled(item.command):
            return False
        return super().tv_handle_key(event)

    def _show(self) -> None:
        text = self._shown()
        if text != self._hint_text:
            self._hint_text = text
            self.refresh()

    def set_hint(self, text: str) -> None:
        self._plain = text
        self._show()

    def start_busy(self, label: str) -> int:
        self._next_token += 1
        self._busy[self._next_token] = label
        if self._timer is None:
            self._timer = self.set_interval(0.08, self._spin)
        self._show()
        return self._next_token

    def relabel_busy(self, token: int, label: str) -> None:
        if token in self._busy:
            self._busy[token] = label
            self._show()

    def stop_busy(self, token: int) -> None:
        self._busy.pop(token, None)
        if not self._busy and self._timer is not None:
            self._timer.stop()
            self._timer = None
        self._show()

    @property
    def busy_label(self) -> str | None:
        return list(self._busy.values())[-1] if self._busy else None

    def _spin(self) -> None:
        self._frame += 1
        self._show()
