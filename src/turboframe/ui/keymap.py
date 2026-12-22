# SPDX-License-Identifier: GPL-3.0-or-later
"""Options > Keys: the commands of ``COMMAND_DEFS`` and their keys, changed by the user (#17).

Each line is a command's title, its key in force and its name; typing filters. Enter (or Change) asks for the
new key, which is pressed, not typed: Esc gives up. A key the menu bar keeps, or another command has, is
refused and the dialog says whose it is. Remove takes a command's key away, Default gives it its own back. OK
puts the keys in force (``set_command_keys``), Cancel leaves them as they were.

From a worker::

    overrides = await edit_keys(app)      # None: cancelled
    if overrides is not None:
        settings.set("keys", overrides)   # what differs from COMMAND_DEFS, by name

At the next start the application gives them back: ``app.set_command_keys(settings.values.keys)``.
"""

from __future__ import annotations

from functools import partial

from textual import events
from textual.app import ComposeResult
from textual.containers import Horizontal
from textual.widget import Widget
from textual.widgets import Static
from textual_vision.button import Button
from textual_vision.constants import Command

from turboframe.i18n import _
from turboframe.ui.commands import RESERVED_KEYS, CommandDef, key_label
from turboframe.ui.desktop import FRAMEWORK_COMMANDS
from turboframe.ui.dialogs import TVDialog
from turboframe.ui.filter import Filtered
from turboframe.ui.windows import MessageList

__all__ = ["CM_KEY_CHANGE", "CM_KEY_DEFAULT", "CM_KEY_REMOVE", "KeyCaptureDialog", "KeymapDialog", "edit_keys",
           "key_overrides"]

CM_KEY_CHANGE, CM_KEY_REMOVE, CM_KEY_DEFAULT = FRAMEWORK_COMMANDS[63:66]


def _plain_title(title: str) -> str:
    return _(title).replace("~", "").rstrip(".").rstrip()


def key_overrides(app) -> dict[str, str]:
    """The keys in force that differ from ``COMMAND_DEFS``, by command name: what an application keeps."""
    return {d.name: app.command_key(d.command) for d in app.command_defs().values()
            if app.command_key(d.command) != d.key}


class _KeyCatcher(Widget, can_focus=True):
    DEFAULT_CSS = "_KeyCatcher { height: 1; width: 1fr; background: $tf-info-bg; color: $tf-info-text; }"

    def __init__(self, dialog: KeyCaptureDialog) -> None:
        super().__init__()
        self.dialog = dialog

    def render(self) -> str:
        return key_label(self.dialog.key) if self.dialog.key else _("(press a key)")

    def on_key(self, event: events.Key) -> None:
        if event.key in ("escape", "tab", "shift+tab"):
            return  # the dialog's: give up, or go to the buttons
        event.stop()
        event.prevent_default()
        self.dialog.key = event.key
        self.refresh()
        self.dialog.end_modal(Command.OK)


class KeyCaptureDialog(TVDialog):
    """Asks for one key, pressed: ``key`` after OK."""

    DEFAULT_CSS = """
    KeyCaptureDialog { width: 54; height: 9; }
    KeyCaptureDialog .dlg-hint { color: $text-muted; background: $surface; height: 1; }
    """

    def __init__(self, title: str, current: str) -> None:
        super().__init__(title=_("Key"))
        self.what = title
        self.current = current
        self.key = ""
        self.catcher = _KeyCatcher(self)

    def compose_content(self) -> ComposeResult:
        shown = key_label(self.current) if self.current else _("none")
        yield Static(_("Press the new key for {command} (now {key}):").format(command=self.what, key=shown),
                     markup=False)
        yield self.catcher
        yield Static(_("Esc gives up"), classes="dlg-hint", markup=False)
        with Horizontal(classes="dlg-buttons"):
            yield Button(_("Cancel"), Command.CANCEL, id="cancel")

    def on_mount(self) -> None:
        self.catcher.focus()


class _KeyLines(MessageList):
    def __init__(self, dialog: KeymapDialog) -> None:
        super().__init__([])
        self.dialog = dialog

    def select_item(self, item: int) -> None:  # Enter or a double click
        self.dialog.change()


class KeymapDialog(TVDialog):
    """Every command of ``app``'s ``COMMAND_DEFS`` and its key. ``keys`` (name to key) holds the keys chosen;
    after OK the application puts them in force (``edit_keys`` does)."""

    DEFAULT_CSS = """
    KeymapDialog { width: 76; height: 22; max-height: 100%; }
    KeymapDialog Filtered { height: 1fr; margin: 0 1; }
    KeymapDialog .keymap-say { height: 1; margin: 0 1; color: $text-muted; background: $surface; }
    """

    def __init__(self, app) -> None:
        super().__init__(title=_("Keys"))
        self.defs: list[CommandDef] = sorted(app.command_defs().values(), key=lambda d: _plain_title(d.title))
        self.keys = {d.name: app.command_key(d.command) for d in self.defs}
        self.hotkeys = set(app._menu_hotkeys())
        self.list = _KeyLines(self)
        self.said = Static("", classes="keymap-say", markup=False)

    def compose_content(self) -> ComposeResult:
        yield Filtered(self.list)
        yield self.said
        with Horizontal(classes="dlg-buttons"):
            yield Button(_("~C~hange..."), CM_KEY_CHANGE, id="change")
            yield Button(_("~R~emove"), CM_KEY_REMOVE, id="remove")
            yield Button(_("~D~efault"), CM_KEY_DEFAULT, id="default")
            yield Button(_("O~K~"), Command.OK, is_default=True, id="ok")
            yield Button(_("Cancel"), Command.CANCEL, id="cancel")

    def on_mount(self) -> None:
        self.list.set_list(self.lines())
        self.list.focus()

    def lines(self) -> list[str]:
        out = []
        for d in self.defs:
            key = self.keys[d.name]
            shown = key_label(key) if key else ""
            mark = "*" if key != d.key else " "
            out.append(f"{_plain_title(d.title)[:30]:<30} {mark}{shown:<14} {d.name}")
        return out

    def _refresh(self) -> None:
        keep = self.list.current
        self.list.set_list(self.lines())
        if keep >= 0:
            self.list.focus_original(keep)

    def selected(self) -> CommandDef | None:
        index = self.list.original(self.list.current) if self.list.current >= 0 else -1
        return self.defs[index] if 0 <= index < len(self.defs) else None

    def say(self, text: str) -> None:
        self.said.update(text)

    def problem(self, d: CommandDef, key: str) -> str | None:
        """Why ``d`` cannot take ``key`` (None: it can)."""
        if key and not d.key:
            return _("{command} has no key of its own: the application gives it one first").format(
                command=_plain_title(d.title))
        if key in RESERVED_KEYS or key in self.hotkeys:
            return _("{key} is the menu bar's or a window number's").format(key=key_label(key))
        other = next((o for o in self.defs if o.name != d.name and self.keys[o.name] == key), None) if key else None
        if other is not None:
            return _("{key} is {command}'s: remove it there first").format(key=key_label(key),
                                                                         command=_plain_title(other.title))
        return None

    def set_key(self, d: CommandDef, key: str) -> bool:
        why = self.problem(d, key)
        if why:
            self.say(why)
            return False
        self.keys[d.name] = key
        self.say(_("{command}: {key}").format(command=_plain_title(d.title),
                                              key=key_label(key) if key else _("no key")))
        self._refresh()
        return True

    def change(self) -> None:
        d = self.selected()
        if d is not None:
            self.run_worker(partial(self._change, d), group="keymap-change", exclusive=True)

    async def _change(self, d: CommandDef) -> None:
        from turboframe.ui.dialogs import DialogScreen
        capture = KeyCaptureDialog(_plain_title(d.title), self.keys[d.name])
        if await self.app.push_screen_wait(DialogScreen(capture)) == Command.OK and capture.key:
            self.set_key(d, capture.key)
        self.list.focus()

    def on_command_message(self, message) -> None:
        command = message.command
        if command not in (CM_KEY_CHANGE, CM_KEY_REMOVE, CM_KEY_DEFAULT):
            super().on_command_message(message)
            return
        message.stop()
        if command == CM_KEY_CHANGE:
            self.change()
            return
        d = self.selected()
        if d is not None:
            self.set_key(d, "" if command == CM_KEY_REMOVE else d.key)
        self.current = self.list
        self.list.focus()

async def edit_keys(app) -> dict[str, str] | None:
    """The keys dialog; OK puts the keys chosen in force and returns ``key_overrides(app)`` (to keep), Cancel
    None. Call from a worker."""
    dialog = KeymapDialog(app)
    if await app.run_dialog(dialog) != Command.OK:
        return None
    changed = {d.name: dialog.keys[d.name] for d in dialog.defs if dialog.keys[d.name] != app.command_key(d.command)}
    if changed:
        # in two steps, so that a key moved from one command to another is free when the second takes it
        app.set_command_keys({name: "" for name in changed})
        app.set_command_keys({name: key for name, key in changed.items() if key})
    return key_overrides(app)
