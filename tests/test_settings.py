# SPDX-License-Identifier: GPL-3.0-or-later
"""turboframe.settings (#17): typed settings in layers, versions, atomic writes, corrupt files."""

from __future__ import annotations

import enum
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

import pytest

from turboframe.config import JsonStore
from turboframe.settings import VERSION_KEY, Layer, Settings, check


class Wrap(enum.Enum):
    NONE = "none"
    WORD = "word"


@dataclass
class Editor:
    tab_size: int = 4
    wrap: Wrap = Wrap.NONE
    rulers: list[int] = field(default_factory=list)


@dataclass
class Schema:
    theme: str = "turbo-pascal"
    depth: Literal["auto", "16", "256", "truecolor"] = "auto"
    scale: float = 1.0
    last_folder: Path | None = None
    editor: Editor = field(default_factory=Editor)
    keys: dict[str, str] = field(default_factory=dict)


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    return tmp_path


def stores(home: Path):
    user = JsonStore("app")
    project = JsonStore("project", "settings.json")
    project_file = project.path
    project_file.parent.mkdir(parents=True, exist_ok=True)
    return user, project, project_file


def test_defaults_user_project_runtime(home):
    user, project, project_file = stores(home)
    user.save({"theme": "cga", "editor": {"tab_size": 8, "wrap": "word"}, "keys": {"view.wrap": "ctrl+w"}})
    project_file.write_text(json.dumps({"editor": {"tab_size": 2}}))
    settings = Settings(Schema, [Layer("user", user), Layer("project", project, writable=False)])
    v = settings.values
    assert (v.theme, v.editor.tab_size, v.editor.wrap, v.depth) == ("cga", 2, Wrap.WORD, "auto")
    assert [settings.source(n) for n in ("depth", "theme", "editor.tab_size")] == ["default", "user", "project"]
    settings.override(editor__tab_size=3, theme="modern-dark")
    assert settings.get("editor.tab_size") == 3 and settings.source("theme") == "runtime"
    settings.clear_overrides()
    assert settings.get("editor.tab_size") == 2 and settings.problems == []


def test_set_writes_its_field_and_keeps_the_others(home):
    user, _, _ = stores(home)
    user.save({"history": {"find": ["a", "b"]}, "palette": "cga"})  # other components' keys
    settings = Settings(Schema, [Layer("user", user)], version=3)
    settings.set("editor.tab_size", 8)
    settings.set("last_folder", Path("x"))
    settings.update({"editor.rulers": [80, 120], "editor.wrap": Wrap.WORD})
    data = json.loads(user.path.read_text())
    assert data == {"history": {"find": ["a", "b"]}, "palette": "cga", VERSION_KEY: 3, "last_folder": "x",
                    "editor": {"tab_size": 8, "rulers": [80, 120], "wrap": "word"}}
    assert Settings(Schema, [Layer("user", user)], version=3).values.editor.rulers == [80, 120]
    settings.reset("editor.tab_size")
    assert settings.get("editor.tab_size") == 4 and "tab_size" not in json.loads(user.path.read_text())["editor"]
    assert list(user.path.parent.iterdir()) == [user.path]  # no temporary file left


def test_a_wrong_value_is_refused_and_the_layer_below_gives_it(home):
    user, project, project_file = stores(home)
    user.save({"editor": {"tab_size": 8}, "depth": "512", "scale": True})
    project_file.write_text(json.dumps({"editor": {"tab_size": "four"}}))
    settings = Settings(Schema, [Layer("user", user), Layer("project", project, writable=False)])
    assert settings.get("editor.tab_size") == 8 and settings.get("depth") == "auto" and settings.get("scale") == 1.0
    assert len(settings.problems) == 3 and any("project: editor.tab_size is 'four'" in p for p in settings.problems)
    with pytest.raises(ValueError):
        settings.set("editor.tab_size", "eight")
    with pytest.raises(ValueError):
        settings.set("theme", 3, layer="project")  # read-only
    with pytest.raises(KeyError):
        settings.set("nothing", 1)


def test_a_corrupt_file_is_kept_aside_and_read_as_empty(home):
    user, project, project_file = stores(home)
    user.path.parent.mkdir(parents=True)
    user.path.write_text('{"theme": "cga", ')  # cut in the middle
    project_file.write_text("[1, 2]")  # not an object, and read-only: left as it is
    settings = Settings(Schema, [Layer("user", user), Layer("project", project, writable=False)])
    assert settings.values == Schema()
    assert (user.path.parent / "config.json.corrupt").read_text() == '{"theme": "cga", '
    assert not user.path.exists() and project_file.read_text() == "[1, 2]"
    assert any("kept as config.json.corrupt" in p for p in settings.problems)
    settings.set("theme", "cga")  # the user goes on: a new file
    assert json.loads(user.path.read_text())["theme"] == "cga"
    user.path.write_text("not json")
    Settings(Schema, [Layer("user", user)])
    assert len(list(user.path.parent.glob("config.json*.corrupt"))) == 2  # the first one is not overwritten


def test_older_files_are_migrated_and_newer_ones_never_written(home):
    user, _, _ = stores(home)
    user.save({"palette": "cga", "tab": 8, "history": ["x"]})  # version 1: no settings_version

    def v1_to_v2(data):
        data["theme"] = data.pop("palette")
        return data

    def v2_to_v3(data):
        data["editor"] = {"tab_size": data.pop("tab")}
        return data

    settings = Settings(Schema, [Layer("user", user)], version=3, migrations={1: v1_to_v2, 2: v2_to_v3})
    assert settings.get("theme") == "cga" and settings.get("editor.tab_size") == 8
    assert json.loads(user.path.read_text())["palette"] == "cga"  # migrated in memory only, until a write
    settings.set("scale", 2.0)
    assert json.loads(user.path.read_text()) == {"history": ["x"], VERSION_KEY: 3, "theme": "cga", "scale": 2.0,
                                                 "editor": {"tab_size": 8}}

    user.save({VERSION_KEY: 9, "theme": "amber", "future": 1})
    newer = Settings(Schema, [Layer("user", user)], version=3)
    assert newer.get("theme") == "amber" and any("newer version" in p for p in newer.problems)
    with pytest.raises(OSError):
        newer.set("theme", "cga")
    assert newer.get("theme") == "cga"  # in force for this run
    assert json.loads(user.path.read_text())[VERSION_KEY] == 9  # the newer file untouched


def test_the_values_are_copies():
    settings = Settings(Schema)
    settings.values.keys["x"] = "y"
    settings._values = None
    assert settings.values.keys == {}


def test_check():
    assert check([1, 2], tuple[int, ...]) == (1, 2) and check("a", Path) == Path("a")
    assert check(None, int | None) is None and check(3, float) == 3.0
    for value, kind in ((True, int), (1, bool), ("x", Literal["a"]), ({"a": 1}, dict[str, str]), ([1], tuple[int, int])):
        with pytest.raises(ValueError):
            check(value, kind)


def test_a_schema_is_a_dataclass_and_layers_have_names():
    with pytest.raises(TypeError):
        Settings(dict)
    with pytest.raises(ValueError):
        Settings(Schema, [Layer("default", None)])
