# SPDX-License-Identifier: GPL-3.0-or-later
"""The interaction contract, as checks an application runs on itself (#22).

Each check returns a list of problems, one line each; an empty list means the contract holds. An
application's test asserts it is empty (with Pilot, in a small terminal and a large one, in each language it
ships), and a running application may show the list (``examples/quality`` does). docs/interaction-contract.md
says what each rule is for.

- ``keyboard_problems(app)``: every command can be reached from the keyboard (its key, a menu item or a
  status line item), the menu bar's entries have hotkeys, no menu has a hotkey twice, and the commands' own
  checks (``CommandsMixin.command_problems``: keys used twice, keys Turbo Vision keeps) pass.
- ``menu_problems(menu)``: a menu's entries without a hotkey (the bar's) and hotkeys used twice, submenus too.
- ``hotkey_problems(root)``: in a dialog or a window, two controls with the same Alt+letter, or a cluster
  with an item's letter twice.
- ``mouse_problems(root)``: a control that takes clicks but neither Tab nor a hotkey reaches.
- ``focus_problems(screen)``: nothing has the focus where something can take it, or the focus is on a widget
  that cannot be seen.
- ``resize_problems(pilot, sizes)``: at each size, a window outside the desktop, the bars gone, or the focus
  lost; the terminal's size is put back afterwards. Async: it lets the app lay itself out.
- ``contract_problems(app)``: the checks that need no Pilot, on the screen in front: keyboard, hotkeys,
  mouse, focus, and the theme in force (``themes.legibility_problems``; its greys only under ``NO_COLOR``).
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence

from textual.widget import Widget
from textual_vision.cluster import Cluster
from textual_vision.constants import OptionFlag, StateFlag
from textual_vision.group import TVViewMixin
from textual_vision.menus import Menu, MenuItem
from textual_vision.scroll_bar import ScrollBar

from turboframe.ui import themes

__all__ = ["SIZES", "contract_problems", "focus_problems", "hotkey_problems", "keyboard_problems", "menu_problems",
           "mouse_problems", "resize_problems"]

SIZES = ((40, 12), (80, 24), (160, 50))  # small, the classic screen, large


# ---------------------------------------------------------------- the keyboard
def menu_problems(menu: Menu | None, *, path: str = "", bar: bool = True) -> list[str]:
    """Hotkeys used twice among the entries of ``menu`` and of each submenu; on the bar (``bar``), an entry
    without one (Alt+letter is the only key that opens it directly)."""
    if menu is None:
        return []
    problems: list[str] = []
    seen: dict[str, str] = {}
    for item in menu.items:
        if not isinstance(item, MenuItem):
            continue
        name = f"{path}{item.plain_name}"
        letter = (item.hotkey or "").lower()
        if not letter:
            if bar:
                problems.append(f"{name}: no hotkey on the menu bar")
        elif letter in seen:
            problems.append(f"{name}: hotkey {letter.upper()} is {seen[letter]}'s too")
        else:
            seen[letter] = name
        if item.sub_menu is not None:
            problems += menu_problems(item.sub_menu, path=f"{name} > ", bar=False)
    return problems


def _menu_commands(menu: Menu | None) -> set[int]:
    found: set[int] = set()
    for item in menu.items if menu is not None else ():
        if isinstance(item, MenuItem):
            found.add(int(item.command))
            found |= _menu_commands(item.sub_menu)
    return found


def _status_commands(app) -> set[int]:
    status = getattr(app, "status_line", None)
    return {int(item.command) for status_def in getattr(status, "_defs", None) or ()
            for item in status_def.items}


def keyboard_problems(app, *, elsewhere: Iterable[int] = ()) -> list[str]:
    """What the keyboard cannot do in ``app``: a command of its ``COMMAND_DEFS`` that no key, menu item or status
    line item reaches (``elsewhere``: commands reached another way, such as a local menu), the menu bar's
    problems (``menu_problems``) and the commands' own (``command_problems``)."""
    bar = getattr(app, "menu_bar", None)
    menu = getattr(bar, "menu", None)
    problems = menu_problems(menu)
    if hasattr(app, "command_problems"):
        problems += app.command_problems()
    reached = _menu_commands(menu) | _status_commands(app) | {int(c) for c in elsewhere}
    for command, d in (app.command_defs().items() if hasattr(app, "command_defs") else ()):
        if command not in reached and not app.command_key(command):
            problems.append(f"{d.name}: no key, menu item or status line item reaches it")
    return problems


# ---------------------------------------------------------------- a dialog's or a window's controls
def _shown(widget: Widget) -> bool:
    node: Widget | None = widget
    while node is not None and isinstance(node, Widget):
        if not node.display or not node.visible:
            return False
        node = node.parent  # type: ignore[assignment]
    return True


def _views(root: Widget) -> list[Widget]:
    return [w for w in root.walk_children(Widget) if isinstance(w, TVViewMixin) and _shown(w)]


def _label(widget: Widget) -> str:
    text = getattr(widget, "_plain", None) or getattr(widget, "id", None) or type(widget).__name__
    return str(text)


def hotkey_problems(root: Widget) -> list[str]:
    """In ``root`` (a dialog or a window): two shown controls with the same Alt+letter, and a cluster (check
    boxes, radio buttons) with an item's letter twice."""
    problems: list[str] = []
    seen: dict[str, str] = {}
    for view in _views(root):
        letter = (view.tv_get_hotkey() or "").lower()  # type: ignore[attr-defined]
        if letter:
            if letter in seen:
                problems.append(f"{_label(view)}: Alt+{letter.upper()} is {seen[letter]}'s too")
            else:
                seen[letter] = _label(view)
        if isinstance(view, Cluster):
            letters = [hotkey for _, hotkey in view._parsed if hotkey]
            for letter in sorted({x for x in letters if letters.count(x) > 1}):
                problems.append(f"{_label(view)}: the letter {letter.upper()} is on two of its items")
    return problems


def mouse_problems(root: Widget) -> list[str]:
    """In ``root``: a shown, enabled control that takes clicks (a Turbo Vision view) but is not in the Tab order
    and has no hotkey, so only the mouse reaches it. Scroll bars are not counted: the keys of the view they
    belong to scroll it."""
    problems = []
    for view in _views(root):
        if isinstance(view, ScrollBar) or StateFlag.DISABLED in view.tv_state:  # type: ignore[attr-defined]
            continue
        takes_clicks = any(name in vars(cls) for cls in type(view).__mro__ if cls is not Widget
                           for name in ("on_click", "on_mouse_down", "_on_click", "_on_mouse_down"))
        if not takes_clicks:
            continue
        # Tab in a dialog or a window follows the Turbo Vision order (SELECTABLE), not Textual's focus chain
        if OptionFlag.SELECTABLE in view.tv_options or view.tv_get_hotkey():  # type: ignore[attr-defined]
            continue
        problems.append(f"{_label(view)}: only the mouse reaches it")
    return problems


def focus_problems(screen) -> list[str]:
    """Nothing has the focus although a widget on ``screen`` can take it, or the focused widget is hidden or
    outside the screen."""
    focused = screen.focused
    if focused is None:
        return ["nothing has the focus"] if screen.focus_chain else []
    if not focused.is_mounted or not _shown(focused):
        return [f"{_label(focused)}: has the focus but is hidden"]
    region = focused.region
    if not region or not screen.region.overlaps(region):
        return [f"{_label(focused)}: has the focus but is outside the screen"]
    return []


# ---------------------------------------------------------------- the terminal's size
def _layout_problems(app, size: tuple[int, int]) -> list[str]:
    where = f"{size[0]}x{size[1]}"
    problems = []
    desktop = getattr(app, "desktop", None)
    if desktop is not None and desktop.is_mounted and app.screen is desktop.screen:
        area = desktop.region
        for window in getattr(desktop, "_z_order", ()):
            if window.is_mounted and window.display and not area.contains_region(window.region):
                problems.append(f"{where}: window {getattr(window, 'title', '') or _label(window)} sticks out of the "
                                f"desktop")
    for bar in (getattr(app, "menu_bar", None), getattr(app, "status_line", None)):
        if bar is not None and bar.is_mounted and bar.region.height < 1:
            problems.append(f"{where}: {type(bar).__name__} is not shown")
    problems += [f"{where}: {problem}" for problem in focus_problems(app.screen)]
    return problems


async def resize_problems(pilot, sizes: Sequence[tuple[int, int]] = SIZES) -> list[str]:
    """The terminal at each of ``sizes`` in turn (Pilot's ``resize_terminal``): what ``_layout_problems`` finds
    there, once the app has laid itself out; the size there was is put back at the end."""
    app = pilot.app
    start = tuple(app.size)
    problems: list[str] = []
    try:
        for size in sizes:
            await pilot.resize_terminal(*size)
            await pilot.pause()
            await app.animator.wait_until_complete()
            await pilot.pause()
            problems += _layout_problems(app, size)
    finally:
        await pilot.resize_terminal(*start)
        await pilot.pause()
    return problems


# ---------------------------------------------------------------- all of them
def contract_problems(app, *, elsewhere: Iterable[int] = ()) -> list[str]:
    """The checks without Pilot on the screen in front: the keyboard (``keyboard_problems``), the hotkeys and
    the mouse in the dialog or the window in front, the focus, and the theme in force (in greys too when the app
    runs under ``NO_COLOR``)."""
    screen = app.screen
    front = getattr(screen, "dialog", None) or getattr(getattr(app, "desktop", None), "current", None) or screen
    problems = keyboard_problems(app, elsewhere=elsewhere)
    problems += hotkey_problems(front) + mouse_problems(front) + focus_problems(screen)
    problems += themes.legibility_problems(themes.get(app.theme), no_colour=bool(getattr(app, "no_color", False)))
    return problems
