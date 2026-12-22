# SPDX-License-Identifier: GPL-3.0-or-later
"""examples/settings: what its docstring says to try."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest
from textual.widgets import Log

from turboframe.testing import dialog_ready, wait_for
from turboframe.ui import history, themes
from turboframe.ui.forms import FormDialog
from turboframe.ui.keymap import KeymapDialog
from turboframe.ui.themeeditor import ThemeEditorDialog

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "examples" / "settings"))

import settings_desk as desk  # noqa: E402

SIZE = (100, 32)


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    history.set_store(history.MemoryStore())
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    yield tmp_path
    for name in [n for n in themes.THEMES if n not in themes.BUILT_IN]:
        themes.unregister(name)


def said(app) -> str:
    return "\n".join(app.log_window.log_view.lines)


def user_file(home: Path) -> Path:
    return home / "config" / "settings-desk" / "config.json"


async def a_dialog(pilot, app, kind):
    await wait_for(pilot, lambda: dialog_ready(app) and isinstance(app.screen.dialog, kind), what=kind.__name__)
    return app.screen.dialog


async def test_layers_and_the_editor_form(home):
    project = home / "project.json"
    project.write_text(json.dumps({"editor": {"wrap": True}}))
    settings = desk.make_settings(project)
    settings.override(editor__tab_size=2)
    app = desk.SettingsDesk(settings)
    async with app.run_test(size=SIZE) as pilot:
        await wait_for(pilot, lambda: "theme =" in said(app), what="the settings shown")
        assert "editor.tab_size = 2   (runtime)" in said(app) and "editor.wrap = True   (project)" in said(app)
        await pilot.press("f2")
        form = await a_dialog(pilot, app, FormDialog)
        assert form.form.read() == desk.Editor(tab_size=2, wrap=True)  # what is in force
        form.form.write(desk.Editor(tab_size=8, wrap=False))
        await pilot.press("alt+k")
        await wait_for(pilot, lambda: "kept: editor.tab_size" in said(app), what="kept")
        data = json.loads(user_file(home).read_text())
        assert data["editor"] == {"tab_size": 8, "wrap": False} and data["settings_version"] == 2
        settings.clear_overrides()
        assert settings.get("editor.tab_size") == 8 and settings.get("editor.wrap") is True  # the project's on top


async def test_a_theme_and_keys_kept_for_the_next_start(home):
    app = desk.SettingsDesk(desk.make_settings())
    async with app.run_test(size=SIZE) as pilot:
        await wait_for(pilot, lambda: "theme =" in said(app), what="started")
        app.theme_editor()
        dialog = await a_dialog(pilot, app, ThemeEditorDialog)
        await wait_for(pilot, lambda: app.focused is dialog.list, what="the roles")
        dialog.pick(dialog.roles.index(("ui", "desktop")))
        dialog.colour_line.data = "#203040"
        await pilot.press("enter")
        dialog.name_line.data = "harbour"
        await pilot.press("alt+k")
        await wait_for(pilot, lambda: "kept: themes, theme" in said(app), what="the theme kept")
        app.keys_editor()
        keys = await a_dialog(pilot, app, KeymapDialog)
        editor = next(d for d in keys.defs if d.name == "options.editor")
        keys.set_key(editor, "ctrl+e")
        await pilot.press("alt+k")
        await wait_for(pilot, lambda: "kept: keys" in said(app), what="the keys kept")
    themes.unregister("harbour")

    again = desk.SettingsDesk(desk.make_settings())  # the next start
    async with again.run_test(size=SIZE) as pilot:
        await wait_for(pilot, lambda: "theme =" in said(again), what="started again")
        assert again.theme == "harbour" and themes.current().ui["desktop"] == "#203040"
        assert again.current_theme.variables["tf-desktop"] == themes.current().hex("#203040")
        assert again.command_key(desk.CM_EDITOR) == "ctrl+e"
        await pilot.press("ctrl+e")
        await a_dialog(pilot, again, FormDialog)


async def test_a_broken_file_and_an_old_one(home):
    path = user_file(home)
    path.parent.mkdir(parents=True)
    path.write_text('{"theme": "turbo-c", "edi')
    app = desk.SettingsDesk(desk.make_settings())
    async with app.run_test(size=SIZE) as pilot:
        await wait_for(pilot, lambda: "theme =" in said(app), what="started")
        assert "kept as config.json.corrupt" in said(app) and app.theme == themes.DEFAULT
    assert (path.parent / "config.json.corrupt").exists()

    path.write_text(json.dumps({"palette": "turbo-c", "tab": 2}))
    settings = desk.make_settings()
    assert settings.get("theme") == "turbo-c" and settings.get("editor.tab_size") == 2 and settings.problems == []
