# SPDX-License-Identifier: GPL-3.0-or-later
"""The recent folders and files, over a store: newest first, once each, only what is still on disk."""

from __future__ import annotations

import pytest

from turboframe.config import JsonStore
from turboframe.recent import KINDS, LIMIT, Recent
from turboframe.ui.history import MemoryStore


class Broken(MemoryStore):
    def save(self, data: dict) -> None:
        raise PermissionError(13, "Permission denied")


def test_newest_first_once_each(tmp_path):
    store = MemoryStore()
    store.save({"other": 1})
    recent = Recent(store)
    a, b = tmp_path / "a", tmp_path / "b"
    a.mkdir()
    b.mkdir()
    recent.add("folders", a)
    recent.add("folders", b)
    recent.add("folders", a)
    assert recent.entries("folders") == [a.resolve(), b.resolve()]
    assert recent.entries("files") == []
    # divide's format, beside what else the store keeps
    assert store.load() == {"other": 1, "recent": {"folders": [str(a.resolve()), str(b.resolve())], "files": []}}


def test_only_what_is_still_on_disk_and_of_its_kind(tmp_path):
    recent = Recent(MemoryStore())
    folder, file = tmp_path / "folder", tmp_path / "file.txt"
    folder.mkdir()
    file.write_bytes(b"x")
    recent.add("folders", file)  # a file is not a folder
    recent.add("folders", folder)
    recent.add("files", file)
    recent.add("files", tmp_path / "gone.txt")
    assert recent.entries("folders") == [folder.resolve()]
    assert recent.entries("files") == [file.resolve()]
    assert len(recent.stored()["files"]) == 2  # kept, but not listed while it is missing


def test_forget_and_the_limit(tmp_path):
    recent = Recent(MemoryStore(), limit=3)
    files = []
    for n in range(5):
        files.append(tmp_path / f"{n}.txt")
        files[-1].write_bytes(b"")
        recent.add("files", files[-1])
    assert [p.name for p in recent.entries("files")] == ["4.txt", "3.txt", "2.txt"]
    recent.forget("files", recent.entries("files")[1])
    assert [p.name for p in recent.entries("files")] == ["4.txt", "2.txt"]
    assert LIMIT == 12 and KINDS == ("folders", "files")


def test_a_key_kinds_and_a_bad_store(tmp_path):
    store = MemoryStore()
    store.save({"recent": "not a dict", "projects": {"addons": ["x", 3], "folders": "nope"}})
    recent = Recent(store, "projects", kinds=("addons",))
    assert recent.stored() == {"addons": ["x"]}  # what is not a path's text is dropped
    assert Recent(store).stored() == {"folders": [], "files": []}
    recent.add("addons", tmp_path)
    assert recent.entries("addons") == [tmp_path.resolve()]  # another kind: it exists
    with pytest.raises(ValueError):
        recent.add("files", tmp_path)
    Recent(Broken()).add("folders", tmp_path)  # a store that cannot save keeps nothing and says nothing


def test_a_json_store(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    recent = Recent(JsonStore("myapp"))
    recent.add("folders", tmp_path)
    assert Recent(JsonStore("myapp")).entries("folders") == [tmp_path.resolve()]
    assert (tmp_path / "config" / "myapp" / "config.json").is_file()
