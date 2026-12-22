# SPDX-License-Identifier: GPL-3.0-or-later
"""Settings (#17): typed settings in layers, a theme of the user's and keys of the user's, all kept.

    python examples/settings/settings_desk.py [--config DIR] [--project FILE] [--tab-size N]   (or ... --web)

The settings are a dataclass (``DeskSettings``) read from three places, lowest first: its defaults, the user's
file (``DIR/settings-desk/config.json``; by default in the user's config folder) and a project's file
(``--project``, only read), and above them what the command line says for this run (``--tab-size``).

What to try:

- Options > Settings (F9): each setting, its value and where it comes from (default, user, project, runtime).
- Options > Editor... (F2): the tab size and the wrap in a form; OK keeps them in the user's file.
- Options > Edit theme: change a colour (Enter on it, a slot name or #RRGGBB, Enter): the desktop is painted at
  once; OK keeps the theme under its name, and the next start begins in it.
- Options > Keys: Enter on a command, then press its new key; Remove, Default; OK keeps them.
- Break the user's file by hand (cut it in the middle): the next start says so, keeps the broken file as
  ``config.json.corrupt`` and starts from the defaults.
- A file of version 1 (``{"palette": "turbo-c", "tab": 2}``) is read as version 2: the migration renames
  them.
"""

from __future__ import annotations

import argparse
import os
import sys
from dataclasses import dataclass, field
from pathlib import Path

from textual import work
from textual.widgets import Log
from textual_vision.constants import Command
from textual_vision.menus import Menu, Separator, SubMenu
from textual_vision.status_line import StatusDef

from turboframe import web
from turboframe.config import JsonStore
from turboframe.settings import Layer, Settings
from turboframe.ui import themes
from turboframe.ui.app import DesktopApp
from turboframe.ui.commands import CommandDef
from turboframe.ui.forms import form_field, prompt
from turboframe.ui.keymap import edit_keys
from turboframe.ui.themeeditor import edit_theme
from turboframe.ui.windows import TVWindow

CM_SHOW, CM_EDITOR, CM_THEME, CM_KEYS = (Command.USER + n for n in range(1, 5))


@dataclass
class Editor:
    tab_size: int = form_field("~T~ab size", default=4, minimum=1, maximum=16)
    wrap: bool = form_field("~W~ord wrap", default=False)


@dataclass
class DeskSettings:
    theme: str = themes.DEFAULT
    editor: Editor = field(default_factory=Editor)
    keys: dict[str, str] = field(default_factory=dict)
    themes: list[dict] = field(default_factory=list)


def v1_to_v2(data: dict) -> dict:
    """Version 1 kept ``palette`` and ``tab``; version 2 has ``theme`` and ``editor.tab_size``."""
    if "palette" in data:
        data["theme"] = data.pop("palette")
    if "tab" in data:
        data.setdefault("editor", {})["tab_size"] = data.pop("tab")
    return data


def make_settings(project: Path | None = None) -> Settings[DeskSettings]:
    layers = [Layer("user", JsonStore("settings-desk"))]
    if project is not None:
        layers.append(Layer("project", ProjectFile(project), writable=False))
    return Settings(DeskSettings, layers, version=2, migrations={1: v1_to_v2})


class ProjectFile(JsonStore):
    """A project's settings: a file of its own, wherever it is."""

    def __init__(self, path: Path) -> None:
        super().__init__("project")
        self._path = path

    @property
    def path(self) -> Path:
        return self._path


class LogWindow(TVWindow):
    def __init__(self) -> None:
        super().__init__("Settings", number=1)
        self.log_view = Log()

    def compose_content(self):
        yield self.log_view


class SettingsDesk(DesktopApp):
    TITLE = "Settings"
    COMMAND_DEFS = [
        CommandDef(CM_SHOW, "options.show", "~S~ettings", "f9", "Each setting, its value and where it comes from"),
        CommandDef(CM_EDITOR, "options.editor", "~E~ditor...", "f2", "The tab size and the wrap"),
        CommandDef(CM_THEME, "options.theme", "Edit ~t~heme...", "", "A theme of yours, made from the one in force"),
        CommandDef(CM_KEYS, "options.keys", "~K~eys...", "", "Change the commands' keys"),
        CommandDef(Command.QUIT, "app.quit", "E~x~it", "alt+x", "Leave"),
    ]

    def __init__(self, settings: Settings[DeskSettings]) -> None:
        self.settings = settings
        self.started: list[str] = themes.load_user_themes(settings.values.themes)  # before the theme is set
        super().__init__()
        for name in themes.THEMES:
            if name not in self.available_themes:
                self.register_theme(themes.THEMES[name].textual_theme())
        if settings.values.theme in themes.THEMES:
            self.theme = settings.values.theme
        self.log_window = LogWindow()

    def init_menu_bar(self) -> Menu:
        item = self.menu_item
        return Menu([SubMenu("~O~ptions", item(CM_SHOW), item(CM_EDITOR), item(CM_THEME), item(CM_KEYS),
                             Separator(), item(Command.QUIT))])

    def init_status_line(self) -> list[StatusDef]:
        return [StatusDef(0, 0xFFFF, [self.status_item(c) for c in (CM_SHOW, CM_EDITOR, Command.QUIT)])]

    def on_mount(self) -> None:
        self.insert_window(self.log_window)
        self.call_after_refresh(self.start)

    def start(self) -> None:
        self.desktop.tile()
        for problem in self.settings.problems + self.started + self.set_command_keys(self.settings.values.keys):
            self.say(f"! {problem}")
        self.show()

    def say(self, text: str) -> None:
        self.log_window.log_view.write_line(text)
        self.hint(text)

    def show(self) -> None:
        for name in self.settings.fields:
            if name in ("keys", "themes"):
                value = self.settings.get(name)
                shown = ", ".join(value) if name == "keys" else ", ".join(t.get("name", "?") for t in value)
            else:
                shown = repr(self.settings.get(name))
            self.say(f"{name} = {shown or '-'}   ({self.settings.source(name)})")

    def keep(self, values: dict) -> None:
        try:
            self.settings.update(values)
        except OSError as exc:
            self.say(f"! not kept: {exc}")
        else:
            self.say(f"kept: {', '.join(values)}")

    def on_command_message(self, message) -> None:
        handlers = {CM_SHOW: self.show, CM_EDITOR: self.edit_editor, CM_THEME: self.theme_editor,
                    CM_KEYS: self.keys_editor}
        if message.command in handlers:
            handlers[message.command]()
            message.prevent_default()

    @work(group="settings", exclusive=True)
    async def edit_editor(self) -> None:
        editor = await prompt(self, Editor, "Editor", self.settings.values.editor)
        if editor is not None:
            self.keep({"editor.tab_size": editor.tab_size, "editor.wrap": editor.wrap})

    @work(group="settings", exclusive=True)
    async def theme_editor(self) -> None:
        palette = await edit_theme(self)
        if palette is not None:
            kept = [t for t in self.settings.values.themes if t.get("name") != palette.name]
            self.keep({"themes": kept + [themes.theme_data(palette)], "theme": palette.name})

    @work(group="settings", exclusive=True)
    async def keys_editor(self) -> None:
        keys = await edit_keys(self)
        if keys is not None:
            self.keep({"keys": keys})


def main() -> None:
    parser = argparse.ArgumentParser(description="Settings")
    parser.add_argument("--config", type=Path, help="the folder of the user's settings (XDG_CONFIG_HOME)")
    parser.add_argument("--project", type=Path, help="a project's settings file, only read")
    parser.add_argument("--tab-size", type=int, help="for this run only")
    args, _ = parser.parse_known_args()
    if args.config:
        os.environ["XDG_CONFIG_HOME"] = str(args.config)
    settings = make_settings(args.project)
    if args.tab_size:
        settings.override(editor__tab_size=args.tab_size)
    if not web.launch(title="Settings"):
        SettingsDesk(settings).run()


if __name__ == "__main__":
    sys.exit(main())
