# SPDX-License-Identifier: GPL-3.0-or-later
# Adapted from divengine/divide, src/divide/app.py (DropMenuBar, SPINNER, HintStatusLine), 1d59adf359eea5a8aab8542fba4eed00bb93542b;
# and divengine/turbodoo, src/turbodoo/tui/shell.py, a7c65ca882a3fd627f12d880a5ef6a85d03e054e;
# changes: adds FRAMEWORK_COMMANDS, the command range TurboFrame keeps for itself. v0.2.1: DeskTop, whose tile()
# leaves the docked windows alone (#59; divide tiled right of its project window itself).
"""The desktop and its bars: F10 opens the first menu; the status line shows a hint, or a spinner while
something runs in the background (Find in files over a large tree); Window > Tile arranges the windows beside
the ones docked at a side (the explorer), and so does Cascade; ``dock()`` keeps a window against the left, right or
bottom edge whatever the desktop's size; when the desktop gets smaller, every window is kept inside it. The window brought up (raised, clicked, the one left when another
closes) gets back the widget that had the focus in it. With the application's commands (``turboframe.ui.commands``)
a menu greys what cannot run when it opens, the status line shows the hint of the item under the bar, and the
status line's keys run only what can run."""

from __future__ import annotations

from textual import events
from textual._time import get_time
from textual.css.scalar import Unit
from textual.geometry import Region
from textual_vision.constants import Command, OptionFlag
from textual_vision.desktop import DeskTop as TVDeskTop
from textual_vision.group import TVViewMixin
from textual_vision.menus import MenuBar, MenuBox, MenuItem
from textual_vision.status_line import StatusLine
from textual_vision.window import Window

__all__ = ["DOCK_SIDES", "FRAMEWORK_COMMANDS", "SPINNER", "DeskTop", "DropMenuBar", "HintStatusLine", "check_commands",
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


DOCK_SIDES = ("left", "right", "bottom")


class DeskTop(TVDeskTop):
    """textual-vision's desktop, whose ``tile()`` without a region leaves the docked windows uncovered.

    A window is docked when it is shown, not tileable (the application keeps it out of tiling: the explorer,
    ``ExplorerWindow``), not zoomed, and against the desktop's left or right edge. ``DesktopApp`` uses this
    desktop (``init_desktop``). ``dock()`` does it for the application, and keeps the window there."""

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self._docks: dict[Window, list] = {}  # window -> [side, wanted size, size last given]

    # ---------------------------------------------------------------- docking
    def dock(self, window: Window, side: str = "left", size: int = 24) -> None:
        """Keep ``window`` against the desktop's ``side`` (``DOCK_SIDES``: left or right, as tall as the desktop
        less the bottom docks; bottom, as wide as the desktop), ``size`` columns wide (rows tall at the bottom),
        whatever the desktop's size. Tile and Cascade arrange the other windows in the room left; the user may
        still resize it, and the new size is kept. Docked windows on the same side go side by side, in the order
        they were docked."""
        if side not in DOCK_SIDES:
            raise ValueError(f"not a side: {side!r} (one of {', '.join(DOCK_SIDES)})")
        if size < 1:
            raise ValueError(f"a docked window needs a size: {size}")
        if isinstance(window, TVViewMixin):
            window.tv_options &= ~OptionFlag.TILEABLE
        if window.zoomed:
            window.unzoom()
        self._docks.pop(window, None)  # docked again: last on its side
        self._docks[window] = [side, size, None]
        self.arrange_docked()

    def undock(self, window: Window) -> None:
        """Let ``window`` go: it stays where it is, and Tile and Cascade arrange it again."""
        if self._docks.pop(window, None) is not None and isinstance(window, TVViewMixin):
            window.tv_options |= OptionFlag.TILEABLE
        self.arrange_docked()

    def docked_side(self, window: Window) -> str | None:
        """The side ``window`` is docked at, or None."""
        dock = self._docks.get(window)
        return dock[0] if dock else None

    def _dock_plan(self) -> tuple[dict[Window, Region], Region]:
        """Where each shown docked window goes, and the room left for the others."""
        width, height = self.size
        plan: dict[Window, Region] = {}
        shown = [(w, d) for w, d in self._docks.items() if w.display and not w.zoomed and w.is_attached]
        bottom = height
        for window, (side, size, _given) in shown:
            if side == "bottom":
                rows = max(1, min(size, bottom - 1))
                bottom -= rows
                plan[window] = Region(0, bottom, width, rows)
        left, right = 0, width
        for window, (side, size, _given) in shown:
            if side in ("left", "right"):
                columns = max(1, min(size, right - left - 1))
                if side == "left":
                    plan[window] = Region(left, 0, columns, bottom)
                    left += columns
                else:
                    right -= columns
                    plan[window] = Region(right, 0, columns, bottom)
        return plan, Region(left, 0, max(0, right - left), max(0, bottom))

    def arrange_docked(self) -> None:
        """Put each docked window back at its side (the desktop's size changed, one was docked, shown or hidden).
        A docked window the user resized keeps the size given."""
        width, height = self.size
        if width <= 0 or height <= 0:
            return
        for window, dock in self._docks.items():  # the user (or a restored layout) resized it: that is its size now
            size = _cells(window.styles.width), _cells(window.styles.height)
            if dock[2] is not None and None not in size and size != dock[2]:
                dock[1] = size[1] if dock[0] == "bottom" else size[0]
        plan, _room = self._dock_plan()
        for window, region in plan.items():
            self._docks[window][2] = (region.width, region.height)
            if (window.region.x - self.region.x, window.region.y - self.region.y) != (region.x, region.y):
                window.styles.offset = (region.x, region.y)
            if (_cells(window.styles.width), _cells(window.styles.height)) != (region.width, region.height):
                window.styles.width, window.styles.height = region.width, region.height

    def tile_region(self) -> Region:
        """The part of the desktop that Window > Tile arranges: all of it, less the docked windows' room
        (``dock()``, and a window kept out of tiling against the left or right edge, as the explorer was)."""
        width, height = self.size
        _plan, room = self._dock_plan()
        left, right, bottom = room.x, room.right, room.bottom
        for window in self.query(Window):
            if not window.display or window.zoomed or window in self._docks:
                continue
            if isinstance(window, TVViewMixin) and OptionFlag.TILEABLE in window.tv_options:
                continue
            x = window.region.x - self.region.x
            if x <= 0:
                left = max(left, x + window.region.width)
            elif x + window.region.width >= width:
                right = min(right, x)
        if right - left <= 0 or bottom <= 0:
            return Region(0, 0, width, height)
        return Region(left, 0, right - left, bottom)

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
        """The docked windows go back to their sides; a smaller terminal (or browser tab) keeps every window
        inside the desktop."""
        self.call_after_refresh(self.fit_windows)

    def fit_windows(self) -> None:
        """Move each window that sticks out back inside the desktop, and shrink one larger than it: its title bar,
        close and zoom icons stay where a click reaches them. A zoomed window follows the desktop by itself; the
        docked ones go back to their sides (``arrange_docked``)."""
        width, height = self.size
        if width <= 0 or height <= 0:
            return
        self.arrange_docked()
        for window in self._z_order:
            if window.zoomed or not window.display or not window.is_mounted or window in self._docks:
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
        application may have put it somewhere in it). Not while a menu is open: the keys belong to it, and the
        window on top gets the focus when the menu closes (``DropMenuBar.deactivate``)."""
        menu = self.app.focused if _menu_open(self.app) else None
        TVDeskTop.current.fset(self, child)  # type: ignore[attr-defined]
        if menu is not None:  # textual-vision focused the window's widget (queued): the keys stay in the menu
            self.app.call_later(_keep_menu_focus, menu)
        if isinstance(child, Window):
            if child.is_mounted:  # after textual-vision's own focus, queued the same way (Widget.focus)
                self.app.call_later(restore_focus, child)
            else:  # a window being inserted: once its widgets are there
                self.call_after_refresh(restore_focus, child)

    def remove_window(self, window: Window) -> None:
        """Before a window with the focus goes, the focus moves to where it was in the window left on top: once
        the window is gone, Textual would give it to the first widget it finds."""
        focused = self.app.focused
        if _menu_open(self.app):
            pass  # the focus is in the menu; the window on top gets it when the menu closes
        elif focused is not None and (focused is window or window in focused.ancestors):
            rest = [w for w in self._z_order if w is not window]
            target = focus_target(rest[-1]) if rest else None
            if target is not None:
                self.screen.set_focus(target)
        docked = self._docks.pop(window, None) is not None
        super().remove_window(window)
        if docked:  # its room goes back to the others
            self.call_after_refresh(self.arrange_docked)


def _cells(scalar) -> int | None:
    """A size given in cells (``styles.width = 30``), or None (a percentage, ``auto``, nothing)."""
    return int(scalar.value) if scalar is not None and scalar.unit == Unit.CELLS else None


def remember_focus(widget) -> None:
    """Note ``widget`` as the one with the focus in its window (``DesktopApp`` calls it on each focus)."""
    window = next((a for a in widget.ancestors_with_self if isinstance(a, Window)), None)
    if window is not None and window is not widget:
        window._tf_focus = widget  # type: ignore[attr-defined]


def restore_focus(window: Window) -> None:
    """Give ``window`` the focus back: on the widget that last had it in it, else its first that takes it. Not
    when the focus is in it already, when it is not the top window, when a dialog is over it, or while a menu is
    open (the keys belong to the menu; ``DropMenuBar.deactivate`` gives the focus back when it closes)."""
    _restore_focus(window, now=False)


def _restore_focus(window: Window, *, now: bool) -> None:
    """``restore_focus``; ``now``: at once (``Screen.set_focus``) instead of queued (``Widget.focus``)."""
    if not window.is_attached or window.screen is not window.app.screen or _menu_open(window.app):
        return
    desktop = window.parent
    if isinstance(desktop, TVDeskTop) and desktop.current is not window:
        return
    focused = window.app.focused
    if focused is not None and focused is not window and window in focused.ancestors:
        return
    target = focus_target(window)
    if target is None:
        return
    if now:
        window.screen.set_focus(target)
    else:
        target.focus()


def _menu_open(app) -> bool:
    """The application's menu bar is active (a menu open, or the bar highlighted): the keys belong to it."""
    return bool(getattr(getattr(app, "menu_bar", None), "active", False))


def _keep_menu_focus(widget) -> None:
    """Give the focus back to ``widget`` (in the open menu) if a window took it while the menu was open."""
    if _menu_open(widget.app) and widget.is_attached and widget.app.focused is not widget:
        widget.screen.set_focus(widget)


def focus_target(window: Window):
    """Where the focus goes in ``window``: the widget that last had it there, else the first that takes it."""
    # The focus chain, not ``focusable``: a widget hidden with ``display: none`` (a document in a tab not shown)
    # is still focusable, but out of the chain.
    chain = window.screen.focus_chain
    target = getattr(window, "_tf_focus", None)
    if target is None or not target.is_attached or window not in target.ancestors or target not in chain:
        target = next((w for w in chain if window in w.ancestors), None)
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
        """The menu closes. The window on top gets the focus where it had it, unless the focus is in it already or
        a dialog is over it: a restore skipped while the menu was open is not lost (#135). A command the menu ran
        decides after that (its focus moves and dialogs come later)."""
        was_active = self.active
        super().deactivate()
        if was_active and self.is_attached:
            self._focus_window_on_top(now=False)
        status = getattr(self.app, "status_line", None)
        if isinstance(status, HintStatusLine):
            status.set_menu_hint(None)

    def _close_menu_box(self) -> None:
        """When the menu closes with the focus in its box, the focus goes to the window on top before the box goes:
        Textual, removing the focused box, would give it to the last widget it finds."""
        if self._menu_box is not None and not self.active and self.is_attached:
            focused = self.app.focused
            if isinstance(focused, MenuBox) and focused.is_attached:
                self._focus_window_on_top(now=True)
        super()._close_menu_box()

    def _focus_window_on_top(self, *, now: bool) -> None:
        window = getattr(getattr(self.app, "desktop", None), "current", None)
        if isinstance(window, Window):
            _restore_focus(window, now=now)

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
