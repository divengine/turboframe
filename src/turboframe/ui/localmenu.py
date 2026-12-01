# SPDX-License-Identifier: GPL-3.0-or-later
# Adapted from divengine/divide, src/divide/ui/explorer.py (LocalMenu), 2ead023d1c25a2e59441f83aa1a0688380fcc153;
# and divengine/turbodoo, src/turbodoo/tui/explorer_ops.py (the same class),
# d3e92f8d8683ce493726d0947dcc60ef7f07119b; changes: the commands it answers with are those of its menu's
# enabled items, not the explorer's list, so any view can have one; pop_local_menu() runs it.
"""Borland's local menu: Alt+F10 (or a right click) on a view opens a menu of what can be done with what is
under its bar, at that place on the screen.

``LocalMenu(menu, at)`` is a modal screen with a ``MenuBox`` at the screen position ``at`` (moved to stay on the
screen: above the place when there is no room below). It dismisses with the command of the item chosen, or None
when the menu is closed (Esc, a click outside it). From a worker::

    command = await pop_local_menu(app, Menu([MenuItem("~O~pen", CM_OPEN, "Enter")]), (x, y))
"""

from __future__ import annotations

from textual import events, on
from textual.screen import ModalScreen
from textual_vision.menus import Menu, MenuBox, MenuItem

from turboframe.ui.shadow import install_shadows

__all__ = ["LocalMenu", "menu_commands", "pop_local_menu"]


def menu_commands(menu: Menu) -> set[int]:
    """The commands of ``menu``'s enabled items (not of its separators, disabled items or submenus)."""
    return {int(item.command) for item in menu.items
            if isinstance(item, MenuItem) and not item.disabled and item.sub_menu is None}


class LocalMenu(ModalScreen[int | None]):
    """A MenuBox at a screen position; dismisses with the chosen command (or None)."""

    DEFAULT_CSS = """
    LocalMenu { background: transparent; layers: menus; }
    """

    def __init__(self, menu: Menu, at: tuple[int, int]) -> None:
        super().__init__()
        install_shadows(self)
        self.menu = menu
        self.commands = menu_commands(menu)
        self.box = MenuBox(menu=menu)
        self.at = at
        self._done = False

    def compose(self):
        yield self.box

    def on_mount(self) -> None:
        width, height = self.box._box_width, self.box._item_count + 2
        sw, sh = self.app.size
        x, y = self.at
        x = max(0, min(x, sw - width - 2))
        y = y + 1 if y + 1 + height <= sh - 1 else max(1, y - height)
        self.box.styles.offset = (x, y)
        self.box.focus()

    def _finish(self, result: int | None) -> None:
        if not self._done:
            self._done = True
            self.dismiss(result)

    def on_command_message(self, message) -> None:
        message.stop()
        message.prevent_default()
        if int(message.command) in self.commands:
            self._finish(int(message.command))

    @on(MenuBox.ItemSelected)
    def _selected(self, message: MenuBox.ItemSelected) -> None:
        message.stop()
        message.prevent_default()
        self._finish(int(message.command))

    @on(MenuBox.Closed)
    def _closed(self, message: MenuBox.Closed) -> None:
        message.stop()
        message.prevent_default()
        self._finish(None)

    def on_mouse_down(self, event: events.MouseDown) -> None:
        if self.box.region.contains(event.screen_x, event.screen_y):
            return
        event.stop()
        self._finish(None)


async def pop_local_menu(app, menu: Menu, at: tuple[int, int]) -> int | None:
    """Show ``menu`` at ``at`` and return the command chosen (None: closed). Call from a worker."""
    return await app.push_screen_wait(LocalMenu(menu, at))
