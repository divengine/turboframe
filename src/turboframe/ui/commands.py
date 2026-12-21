# SPDX-License-Identifier: GPL-3.0-or-later
"""An application's commands, each defined once: its menu entry, its key, its status line item, its line in the
command palette and in a local menu all come from one ``CommandDef``, and so do whether it can run now and
whether it is checked.

``DesktopApp`` has this mixin. An application (or a mixin of it) lists its commands in ``COMMAND_DEFS``::

    CM_WRAP = Command.USER + 1
    COMMAND_DEFS = [CommandDef(CM_WRAP, "view.wrap", _("~W~ord wrap"), "alt+w", _("Wrap long lines"),
                           scope=EditorWindow, checkable=True)]

and builds its menus and status line from them: ``self.menu_item(CM_WRAP)``, ``self.status_item(CM_WRAP)``,
``self.command_menu(CM_A, Separator(), CM_B)`` for a local menu. Each command with a key gets a Textual binding
(``command(n)``, priority, its id ``command.<name>``); its action posts ``CommandMessage(n)`` to the
application, as the menus do, so the application handles it where it handles the menu's.

A command runs only when ``command_enabled(n)``:

- it was not disabled (``disable_commands``; ``enable_commands`` again);
- its ``scope`` (window or widget classes) holds the focus: the focus is inside one of them (the focus the
  menu bar found when it opened, while it is open);
- no dialog, local menu or palette is open, unless the command is ``modal``;
- the application's ``command_available(n)`` says yes (a hook, for what only it knows: a file is open).

The menu bar asks just before a menu opens, and shows what cannot run greyed; a checked command
(``set_checked``, or the application's ``command_checked(n)`` hook) gets Turbo Vision's check mark. Textual asks (``check_action``) before it runs a key's binding: a key whose
command cannot run goes on to the focused widget, or to another command with that key in another scope. The
status line's keys ask too, the command palette lists only what can run, and a local menu greys the rest.

``set_command_keys({"view.wrap": "ctrl+w"})`` changes keys by name (a user's settings): an override is refused,
and said why, when the name is unknown or the key is taken; the menus show the keys in force. Two commands may
share a key only in scopes that never hold the focus together (neither class is the other or derives from it).

While a menu item is under the menu bar's bar, the status line shows the command's ``hint``.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, ClassVar

from textual.binding import Binding
from textual.widget import Widget
from textual_vision.events import CommandMessage, CommandSet
from textual_vision.menus import Menu, MenuItem, Separator

__all__ = ["CHECK", "CommandDef", "CommandsMixin", "key_label", "scopes_overlap"]

CHECK = "√"  # Turbo Vision's check mark (CP437 0xFB)
RESERVED_KEYS = frozenset({"f10", *(f"alt+{n}" for n in range(1, 10))})  # the menu bar's, the windows' numbers

_KEY_NAMES = {"delete": "Del", "insert": "Ins", "escape": "Esc", "pageup": "PgUp", "pagedown": "PgDn",
              "enter": "Enter", "space": "Space", "tab": "Tab", "backspace": "Backspace", "home": "Home",
              "end": "End", "up": "Up", "down": "Down", "left": "Left", "right": "Right"}


def key_label(key: str) -> str:
    """A Textual key as menus write it: ``ctrl+shift+f`` is ``Ctrl+Shift+F``, ``delete`` is ``Del``."""
    if not key:
        return ""

    def part(name: str) -> str:
        if name in _KEY_NAMES:
            return _KEY_NAMES[name]
        if len(name) == 1 or (name[0] == "f" and name[1:].isdigit()):
            return name.upper()
        return name.capitalize()

    return "+".join(part(p) for p in key.split("+"))


Scope = type[Widget] | tuple[type[Widget], ...] | None


def _classes(scope: Scope) -> tuple[type, ...] | None:
    if scope is None:
        return None
    return scope if isinstance(scope, tuple) else (scope,)


def scopes_overlap(a: Scope, b: Scope) -> bool:
    """Whether two scopes can hold the focus together: one is everywhere, or a class of one is (or derives from)
    a class of the other."""
    first, second = _classes(a), _classes(b)
    if first is None or second is None:
        return True
    return any(issubclass(x, y) or issubclass(y, x) for x in first for y in second)


@dataclass(frozen=True)
class CommandDef:
    """One command: ``command`` (its number), ``name`` (stable: key overrides use it), ``title`` (the menu's
    text, with its ``~hotkey~``), ``key`` (a Textual key, ``""`` for none), ``hint`` (the status line's text while
    its menu item is under the bar), ``scope`` (it runs only while the focus is inside one of these classes;
    None: anywhere), ``checkable`` (the menu shows whether it is on), ``modal`` (it runs over a dialog too)."""

    command: int
    name: str
    title: str
    key: str = ""
    hint: str = ""
    scope: Scope = None
    checkable: bool = False
    modal: bool = False

    @property
    def plain_title(self) -> str:
        return self.title.replace("~", "")


def conflicts(defs: Iterable[CommandDef], keys: Mapping[str, str] | None = None) -> list[str]:
    """What is wrong with ``defs`` and the keys in force (``keys``: name to key; their own keys by default): a
    number or a name used twice, a key Turbo Vision keeps, two commands with a key in scopes that overlap."""
    defs = list(defs)
    problems: list[str] = []
    numbers: dict[int, str] = {}
    names: set[str] = set()
    for d in defs:
        if int(d.command) in numbers:
            problems.append(f"{d.name}: command {int(d.command)} is {numbers[int(d.command)]}'s too")
        numbers[int(d.command)] = d.name
        if d.name in names:
            problems.append(f"{d.name}: the name is used twice")
        names.add(d.name)
    keyed = [(d, (keys or {}).get(d.name, d.key)) for d in defs]
    for i, (d, key) in enumerate(keyed):
        if not key:
            continue
        if key in RESERVED_KEYS:
            problems.append(f"{d.name}: {key_label(key)} is the menu bar's or a window number's")
        for other, other_key in keyed[i + 1:]:
            if other_key == key and scopes_overlap(d.scope, other.scope):
                problems.append(f"{other.name}: {key_label(key)} is {d.name}'s too")
    return problems


class CommandsMixin:
    """Commands defined once (``COMMAND_DEFS``), their state, and what shows them. Mixed into ``DesktopApp``."""

    COMMAND_DEFS: ClassVar[Sequence[CommandDef]] = ()

    def __init_subclass__(cls, **kwargs: Any) -> None:
        own = cls.__dict__.get("COMMAND_DEFS")
        if own:
            inherited = {int(d.command): d for base in cls.__mro__[1:]
                         for d in base.__dict__.get("COMMAND_DEFS", ())}
            for d in own:
                old = inherited.get(int(d.command))
                if old is not None and old.key != d.key:
                    raise ValueError(f"{d.name}: a subclass changes a key with set_command_keys(), not in "
                                     "COMMAND_DEFS")
            # its own, as written (a number twice shows), and the bases' it does not redefine
            mine = {int(d.command) for d in own}
            problems = conflicts([*(d for d in cls.command_defs().values() if int(d.command) not in mine), *own])
            if problems:
                raise ValueError(f"{cls.__name__}.COMMAND_DEFS: " + "; ".join(problems))
            bindings = [Binding(d.key, f"command({int(d.command)})", id=f"command.{d.name}", show=False,
                                priority=True) for d in own if d.key and int(d.command) not in inherited]
            # before Textual's __init_subclass__, which merges the bindings of the class
            cls.BINDINGS = [*cls.__dict__.get("BINDINGS", []), *bindings]  # type: ignore[attr-defined]
        super().__init_subclass__(**kwargs)

    @classmethod
    def command_defs(cls) -> dict[int, CommandDef]:
        """Every command of the class and its bases, by number (a subclass's definition wins)."""
        found: dict[int, CommandDef] = {}
        for klass in reversed(cls.__mro__):
            for d in klass.__dict__.get("COMMAND_DEFS", ()):
                found[int(d.command)] = d
        return found

    # ------------------------------------------------------------- state
    def _command_state(self) -> dict[str, Any]:
        state = self.__dict__.get("_tf_commands")
        if state is None:
            state = {"disabled": CommandSet(), "touched": set(), "checked": {}, "keys": {}, "names": {}}
            self.__dict__["_tf_commands"] = state
        return state

    def disable_commands(self, *commands: int) -> None:
        """These commands cannot run (``enable_commands`` again); their menu items grey."""
        state = self._command_state()
        state["disabled"].enable(*commands)  # the set of disabled commands
        state["touched"].update(int(c) for c in commands)
        self._commands_changed()

    def enable_commands(self, *commands: int) -> None:
        state = self._command_state()
        state["disabled"].disable(*commands)
        state["touched"].update(int(c) for c in commands)
        self._commands_changed()

    def set_checked(self, command: int, checked: bool = True) -> None:
        """Whether a checkable command is on: the menu shows the check mark."""
        self._command_state()["checked"][int(command)] = checked
        self._commands_changed()

    def is_checked(self, command: int) -> bool:
        """Whether ``command`` is on: the application's ``command_checked`` when it says, else ``set_checked``."""
        said = self.command_checked(command)
        return said if said is not None else self._command_state()["checked"].get(int(command), False)

    def command_checked(self, command: int) -> bool | None:
        """The application's say on whether a checkable command is on now, from its own state (the active window's
        word wrap); None (the default): what ``set_checked`` said."""
        return None

    def command_available(self, command: int) -> bool:
        """The application's say on whether ``command`` can run now (a file is open, there is a selection...):
        True by default. Asked often (before a menu opens, on each key): keep it quick."""
        return True

    def command_enabled(self, command: int) -> bool:
        """Whether ``command`` can run now: not disabled, its scope holds the focus, no dialog over it (unless
        modal), and ``command_available``."""
        if command in self._command_state()["disabled"]:
            return False
        d = self.command_defs().get(int(command))
        if d is not None:
            if not d.modal and len(self.screen_stack) > 1:  # type: ignore[attr-defined]
                return False
            if d.scope is not None and not self._focus_in(d.scope):
                return False
        return self.command_available(command)

    def _focus_in(self, scope: Scope) -> bool:
        classes = _classes(scope) or ()
        bar = getattr(self, "menu_bar", None)
        node = getattr(bar, "focus_before", None) if getattr(bar, "active", False) else None
        if node is None or not node.is_attached:
            node = self.focused or self.active_window()  # type: ignore[attr-defined]
        while node is not None:
            if isinstance(node, classes):
                return True
            node = node.parent
        return False

    def _commands_changed(self) -> None:
        """A menu that is open shows the change."""
        bar = getattr(self, "menu_bar", None)
        if bar is not None and getattr(bar, "active", False):
            self.apply_command_state(bar.menu)
            box = getattr(bar, "_menu_box", None)
            if box is not None:
                box.refresh()

    # ------------------------------------------------------------- keys
    def command_key(self, command: int) -> str:
        """The key in force for ``command`` (``""``: none)."""
        d = self.command_defs().get(int(command))
        return self._command_state()["keys"].get(d.name, d.key) if d is not None else ""

    def set_command_keys(self, overrides: Mapping[str, str]) -> list[str]:
        """Change commands' keys by name (``{"view.wrap": "ctrl+w"}``; ``""`` takes a key away). Returns why the
        overrides refused were refused (an unknown name, a command defined without a key, a key the menu bar
        keeps or another command has); the others are in force and the menus show them."""
        defs = self.command_defs()
        by_name = {d.name: d for d in defs.values()}
        accepted: dict[str, str] = dict(self._command_state()["keys"])
        hotkeys = self._menu_hotkeys()
        problems: list[str] = []
        for name, key in overrides.items():
            key = key.strip().lower()
            d = by_name.get(name)
            if d is None:
                problems.append(f"{name}: no such command")
            elif key and not d.key:
                problems.append(f"{name}: defined without a key, it has no binding to move (give it one in COMMAND_DEFS)")
            elif "," in key or " " in key:
                problems.append(f"{name}: one key only")
            elif key in RESERVED_KEYS or key in hotkeys:
                problems.append(f"{name}: {key_label(key)} is the menu bar's or a window number's")
            elif key and (taken := next((o.name for o in defs.values()
                                          if o.name != name and accepted.get(o.name, o.key) == key), None)):
                problems.append(f"{name}: {key_label(key)} is {taken}'s")
            else:
                accepted[name] = key
        self._command_state()["keys"] = accepted
        # Every keyed command in Textual's keymap, each time: a binding moved away from a key no longer takes with it
        # another command's binding of that key (Textual rebinds by id, and drops the old key's bindings).
        self.set_keymap({f"command.{d.name}": accepted.get(d.name, d.key)  # type: ignore[attr-defined]
                         for d in defs.values() if d.key and accepted.get(d.name, d.key)})
        bar = getattr(self, "menu_bar", None)
        if bar is not None:
            self.apply_command_state(bar.menu)
        self._status_keys()
        return problems

    def _status_keys(self) -> None:
        """The status line's items of ``COMMAND_DEFS`` commands take the keys in force: ``~F2~ Save`` becomes
        ``~Ctrl+S~ Save``, and only the new key runs it."""
        status = getattr(self, "status_line", None)
        if status is None:
            return
        defs = self.command_defs()
        for status_def in status._defs:
            for item in status_def.items:
                d = defs.get(int(item.command))
                if d is None:
                    continue
                key = self.command_key(d.command)
                words = item.text.split("~", 2)[2].strip() if item.text.startswith("~") else item.text
                item.key_code = key
                item.text = f"~{key_label(key)}~ {words}" if key else words
        status.refresh()

    def _menu_hotkeys(self) -> set[str]:
        bar = getattr(self, "menu_bar", None)
        menu = bar.menu if bar is not None else None
        if menu is None:
            return set()
        return {f"alt+{item.hotkey}" for item in menu.items if isinstance(item, MenuItem) and item.hotkey}

    def command_problems(self) -> list[str]:
        """What is wrong with the commands and the keys in force, the menu bar's Alt+letters included (an
        application's test asserts there is nothing)."""
        defs = self.command_defs()
        problems = conflicts(defs.values(), self._command_state()["keys"])
        hotkeys = self._menu_hotkeys()
        for d in defs.values():
            key = self.command_key(d.command)
            if key in hotkeys:
                problems.append(f"{d.name}: {key_label(key)} opens a menu of the menu bar")
        return problems

    # ------------------------------------------------------------- what shows them
    def _def(self, command: int) -> CommandDef:
        d = self.command_defs().get(int(command))
        if d is None:
            raise KeyError(f"command {int(command)} is not in COMMAND_DEFS")
        return d

    def menu_item(self, command: int, param: Any = None) -> MenuItem:
        """A menu item for a command of ``COMMAND_DEFS``: its title and the key in force."""
        d = self._def(command)
        return MenuItem(d.title, d.command, key_label(self.command_key(command)), param=param)

    def status_item(self, command: int, text: str | None = None):
        """A status line item: ``~F2~ Save`` (``text``: the words after the key, the plain title by default)."""
        from textual_vision.status_line import StatusItem

        d = self._def(command)
        key = self.command_key(command)
        words = text if text is not None else d.plain_title.rstrip(".")
        return StatusItem(f"~{key_label(key)}~ {words}" if key else words, key, d.command)

    def command_menu(self, *entries: int | Separator | MenuItem) -> Menu:
        """A local menu (``pop_local_menu``) of commands, with what cannot run greyed and the checks shown."""
        items = [e if isinstance(e, (Separator, MenuItem)) else self.menu_item(e) for e in entries]
        menu = Menu(items)
        self.apply_command_state(menu)
        return menu

    def apply_command_state(self, menu: Menu) -> None:
        """Grey what cannot run and mark what is checked, in ``menu`` and its submenus. Items of commands that are
        not in ``COMMAND_DEFS`` and that the application never enabled, disabled or checked keep what they had."""
        state = self._command_state()
        defs = self.command_defs()
        names: dict[int, str] = state["names"]
        for item in menu.items:
            if not isinstance(item, MenuItem):
                continue
            if item.sub_menu is not None:
                self.apply_command_state(item.sub_menu)
                continue
            command = int(item.command)
            d = defs.get(command)
            if d is not None or command in state["touched"]:
                item.disabled = not self.command_enabled(command)
            if d is not None:
                item.key_code = key_label(self.command_key(command))
            if (d is not None and d.checkable) or command in state["checked"]:  # set_checked, or command_checked
                original = names.setdefault(id(item), item.name)
                item.name = f"{CHECK} {original}" if self.is_checked(command) else f"  {original}"

    def command_hint(self, command: int) -> str:
        d = self.command_defs().get(int(command))
        return d.hint if d is not None else ""

    # ------------------------------------------------------------- Textual's side
    def check_action(self, action: str, parameters: tuple[object, ...]) -> bool | None:
        """For the bindings of ``COMMAND_DEFS`` (``command(<number>)``): can the command run now. An application's
        own ``command('NAME')`` bindings (and its own ``action_command``) are left to it, as before."""
        if action == "command" and parameters and type(parameters[0]) is int:
            bar = getattr(self, "menu_bar", None)
            if bar is not None and getattr(bar, "active", False):
                return False  # the keys belong to the open menu
            command = parameters[0]
            d = self.command_defs().get(command)
            if d is not None and d.key and not self.command_key(command):
                return False  # its key was taken away (set_command_keys): the binding left behind does nothing
            return self.command_enabled(command)
        return super().check_action(action, parameters)  # type: ignore[misc]

    def action_command(self, command: int) -> None:
        """A command's key: the command, as the menu posts it."""
        self.post_message(CommandMessage(command))  # type: ignore[attr-defined]

