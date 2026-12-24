# SPDX-License-Identifier: GPL-3.0-or-later
# Adapted from divengine/divide, src/divide/app.py (Divide: __init__'s theme start-up, CSS, watch_theme,
# get_default_screen, compose, on_mount, on_unmount, windows, active_window, _free_number, raise_window,
# action_window, _cycle, busy, run_dialog), 44f714b131395d3528155268cfb4ebc6fb877e01; and divengine/turbodoo,
# src/turbodoo/tui/app.py (TurbodooApp: the same, dialog_open), 1b0171c4e7b3bf3cba7124116f01ccca42d3d9b1;
# changes: one base class for both; the store gives the palette and the colour depth; $tf- roles.
"""The base of a TurboFrame application: what every desktop does before its own features.

``DesktopApp`` is a textual-vision ``Application`` that:

- fixes Alt+letter and Alt+digit in the terminal (``turboframe.ui.compat``);
- draws the thumbs of Textual's scroll bars in whole cells, CP437 as the rest of
  the screen (``compat.install_cell_scrollbars``; ``CELL_SCROLLBARS = False``
  leaves Textual's eighths);
- starts in the palette and colour depth its store keeps (``colors_store``:
  ``palette``, ``colors``; Options > Colors writes them, see
  ``turboframe.ui.colors.ColorsMixin``), or in those given to it;
- registers every TurboFrame theme, with the ``$tf-*`` roles, and paints the
  desktop, the menus' active item and the hotkeys from them; on a theme change
  what the code paints is painted again;
- draws Turbo Vision's shadows (``ShadowScreen``);
- puts ``DropMenuBar`` and ``HintStatusLine`` in place of textual-vision's bars;
- numbers its windows 1 to 9: Alt+1..9 brings one up, ``cycle_windows`` is F6
  and Shift+F6; the window brought up gets the focus back where it had it;
- defines each command once (``COMMAND_DEFS``, ``turboframe.ui.commands``): its menu
  item, key, status line item, hint, whether it can run now and whether it is
  checked;
- shows a spinner while a block runs (``with app.busy("Indexing"):``);
- runs a dialog modally (``await app.run_dialog(dialog)``, from a worker);
- lets processes start once mounted and, when it closes, starts no more,
  waits for those being started and kills what is left (``turboframe.process``).

An application subclasses it, mixes in its own features, and adds its menus,
status line, bindings and windows as with ``Application``.
"""

from __future__ import annotations

import os
from contextlib import contextmanager

from textual import constants as textual_constants
from textual import events
from textual.binding import Binding
from textual_vision.app import Application
from textual_vision.constants import Command
from textual_vision.menus import MenuBar
from textual_vision.status_line import StatusLine
from textual_vision.window import Window

from turboframe import hosting, process
from turboframe.ui import inspector, themes, user
from turboframe.ui.colors import ColorsMixin
from turboframe.ui.commands import CommandsMixin
from turboframe.ui.compat import fix_alt_keys, install_cell_scrollbars
from turboframe.ui.desktop import DeskTop, DropMenuBar, HintStatusLine, remember_focus
from turboframe.ui.dialogs import DialogScreen
from turboframe.ui.shadow import ShadowScreen
from turboframe.ui.themes import WINDOW_PALETTES
from turboframe.ui.windows import palette_css

__all__ = ["DesktopApp"]


class DesktopApp(CommandsMixin, ColorsMixin, Application):
    """A Turbo Vision desktop: themes, shadows, the bars, numbered windows, commands, busy, dialogs, processes."""

    ENABLE_COMMAND_PALETTE = False  # Textual's own palette (Ctrl+P) is not Turbo Vision's
    CELL_SCROLLBARS = True  # Textual's scroll bars' thumbs in whole cells (the process's, once installed)
    CSS = """
    MenuBox .menubox--hotkey { color: $menu-hotkey; }
    /* the item under the bar: the menus' own text, but on a monochrome theme dark on the bright bar */
    MenuBar .menubar--item-active, MenuBox .menubox--item-active { color: $tf-menu-active; }
    MenuBar .menubar--hotkey, MenuBox .menubox--hotkey, Button .button--hotkey, Button .button--hotkey-focused {
        text-style: $tf-hotkey-style;  /* none, but underlined on a monochrome theme */
    }
    /* Turbo Vision's desktop: the pattern on its colour */
    Background { background: $tf-desktop; color: $tf-desktop-pattern; }
    """ + "".join(palette_css(name) for name in WINDOW_PALETTES if name != "blue")  # TVWindow(palette=...)
    BINDINGS = [Binding(f"alt+{n}", f"window({n})", show=False) for n in range(1, 10)]

    def __init__(self, *, palette: str | None = None, colors: str | None = None, **kwargs) -> None:
        """``palette`` and ``colors`` (a colour depth: auto, truecolor, 256, 16) override what the store keeps."""
        fix_alt_keys()
        if self.CELL_SCROLLBARS:
            install_cell_scrollbars()
        saved = self.colors_store.load() if self.colors_store is not None else {}
        # NO_COLOR (no-color.org) asks for no colour: the theme made for greys, unless one was chosen (#22)
        palette = palette or saved.get("palette") or (themes.NO_COLOR_THEME if "NO_COLOR" in os.environ else None)
        palette = palette if palette in themes.THEMES else themes.DEFAULT
        depth = colors or saved.get("colors", "auto")
        # Rich (and so Textual) sends the colours as deep as the terminal says it can, or as asked
        textual_constants.COLOR_SYSTEM = themes.DEPTHS.get(depth, "auto")
        themes.use(palette)
        super().__init__(theme=themes.DEFAULT, **kwargs)  # textual-vision knows only its own themes
        themes.set_ansi16(self.console.color_system in ("standard", "windows"))
        for p in themes.THEMES.values():
            self.register_theme(p.textual_theme())  # textual-vision's, with the $tf-* roles
        self.theme = palette
        if inspector.inspector_enabled():  # TURBOFRAME_INSPECTOR=1: Ctrl+F12, any application (#21)
            self.bind("ctrl+f12", "inspector", show=False)

    # ------------------------------------------------------------ the shell
    def watch_theme(self, name: str) -> None:
        """The CSS follows by itself; what the code paints (shadows, lists, diffs) is painted again."""
        themes.use(name)
        for screen in self.screen_stack:
            for widget in screen.walk_children():
                widget.refresh()

    def get_default_screen(self) -> ShadowScreen:
        return ShadowScreen(id="_default")

    def on_mouse_down(self, event: events.MouseDown) -> None:
        """textual-vision's ``Application.on_mouse_down`` closes an open menu on a click outside it. It gets the
        click as it bubbles back up from the widget it went to, a moment later; a click on the desktop just before
        another on the menu bar came back after the second had opened the menu, and closed it at once (#73). A
        click older than the menu's opening is not a click on the open menu: it does not close it."""
        bar = self.menu_bar
        if isinstance(bar, DropMenuBar) and bar.active and event.time < bar.activated_at:
            event.prevent_default()  # not textual-vision's handler, for this stale click only

    def on_descendant_focus(self, event: events.DescendantFocus) -> None:
        """Each window remembers the widget with the focus in it, to give it back when the window comes up."""
        remember_focus(event.widget)

    def init_desktop(self) -> DeskTop:
        """TurboFrame's desktop: Window > Tile (``desktop.tile()``) leaves the explorer uncovered."""
        return DeskTop()

    def compose(self):
        for widget in super().compose():
            if isinstance(widget, StatusLine) and not isinstance(widget, HintStatusLine):
                widget = HintStatusLine(defs=widget._defs)  # textual-vision's, not a second init_status_line()
                self._status_line = widget
            elif isinstance(widget, MenuBar) and not isinstance(widget, DropMenuBar):
                menu = user.add_user_menu(widget.menu) if self.hosted() else widget.menu
                widget = DropMenuBar(menu=menu)
                self._menu_bar = widget
            yield widget

    # ------------------------------------------------------------ the hosted mode
    @staticmethod
    def hosted() -> bool:
        """A hosted session (docs/multiuser-web.md, 8): the User menu is there."""
        try:
            return hosting.current() is not None
        except hosting.HostingError:
            return False

    def on_command_message(self, message) -> None:
        """The User menu's commands (an application's own handler runs first, and does not know them)."""
        if message.command == user.CM_PROFILE:
            self.run_worker(user.show_profile(self), group="user")
        elif message.command == user.CM_LOGOUT:
            self.run_worker(user.logout(self), group="user", exclusive=True)

    def on_hosted_meta(self, message) -> None:
        """The server's packets (``turboframe.web.driver.HostedMeta``): a notice, the question about unsaved
        documents, the answer to this tab's logout check."""
        user.on_hosted_meta(self, message.kind, message.data)

    def on_mount(self) -> None:
        process.opening()  # processes may start (again: another app may have closed on this loop)

    async def on_unmount(self) -> None:
        """Nothing new starts while the app closes, what is being started finishes starting (the loop cannot
        close while asyncio starts a process: CPython gh-103847), and nothing it started outlives it. Its
        background tasks (``ui.tasks``) are cancelled first, and waited for."""
        tasks = getattr(self, "_turboframe_tasks", None)
        if tasks is not None:
            await tasks.shutdown()
        process.closing()
        await process.settle()
        process.kill_all()

    def hint(self, text: str) -> None:
        """``text`` in the status line (once it is there)."""
        status = getattr(self, "_status_line", None)
        if isinstance(status, HintStatusLine):
            status.set_hint(text)

    @contextmanager
    def busy(self, label: str):
        """A spinner and ``label`` in the status line while the block runs."""
        status = getattr(self, "_status_line", None)
        token = status.start_busy(label) if isinstance(status, HintStatusLine) else None
        try:
            yield
        finally:
            if token is not None and isinstance(status, HintStatusLine):
                status.stop_busy(token)

    # ------------------------------------------------------------ dialogs
    async def run_dialog(self, dialog) -> Command:
        """Run ``dialog`` modally and return the command it ended with. Call from a worker."""
        return await self.push_screen_wait(DialogScreen(dialog))

    def dialog_open(self) -> bool:
        return isinstance(self.screen, DialogScreen)

    # ------------------------------------------------------------ windows
    def windows(self) -> list[Window]:
        """The desktop's windows, bottom to top."""
        desktop = self.desktop
        return list(desktop._z_order) if desktop is not None else []

    def active_window(self) -> Window | None:
        current = self.desktop.current if self.desktop is not None else None
        return current if isinstance(current, Window) else None

    def free_number(self) -> int:
        """The lowest window number (1 to 9) no window has; 0 when all are taken."""
        used = {w.number for w in self.windows()}
        return next((n for n in range(1, 10) if n not in used), 0)

    def _focus_when_active(self, window: Window, widget) -> None:
        """Focus ``widget`` (of ``window``) after the next refresh, if ``window`` is still the active one then: a
        window the application opened over it meanwhile keeps the focus (#60)."""

        def focus() -> None:
            if self.active_window() is window and widget.is_attached:
                widget.focus()

        self.call_after_refresh(focus)

    def raise_window(self, window: Window) -> None:
        """Bring ``window`` to the top; an application extends it (its status line, its frames)."""
        if self.desktop is not None:
            self.desktop.raise_window(window)

    def action_inspector(self) -> None:
        """The UI inspector (``ui.inspector``): the widgets of the screen in front."""
        inspector.open_inspector(self)

    def action_window(self, number: int) -> None:
        """Alt+number: the window with that number comes up."""
        for window in self.windows():
            if window.number == number:
                self.raise_window(window)
                return

    def cycle_windows(self, *, forward: bool) -> None:
        """F6 brings the bottom window up; Shift+F6 sends the top one down."""
        desktop = self.desktop
        if desktop is None or len(desktop._z_order) < 2:
            return
        if forward:
            self.raise_window(desktop._z_order[0])
        else:
            top = desktop._z_order.pop()
            desktop._z_order.insert(0, top)
            desktop._rebuild_layers()
            self.raise_window(desktop._z_order[-1])
