# SPDX-License-Identifier: GPL-3.0-or-later
# Adapted from divengine/turbodoo, tests/test_ide.py (the files' tests), 55f26beb9ed62dc09ceb0715ad6faf8c921b6cbd;
# and divengine/divide, tests/test_palette.py (test_project_files), 303f798bc2e6ffb1e021edcbf8c885ab80777eb7;
# changes: turboframe.files; adds new files, overwrite, the messages in Spanish, git's list and read_text.
"""A project's files: opened and saved without changing a byte, listed, read to be searched."""

import os
import shutil
import stat
import subprocess
import sys

import pytest

from turboframe import i18n
from turboframe.files import (
    ChangedOnDisk, FileProblem, changed_on_disk, project_files, read_source, read_text, write_source,
)


@pytest.fixture
def english():
    i18n.use("en")
    yield
    i18n.use("en")


def test_files_round_trip_without_changing_a_byte(tmp_path, english):
    path = tmp_path / "crlf.py"
    path.write_bytes("x = 'é'\r\ny = 2\r\n".encode())
    os.chmod(path, 0o640)
    source = read_source(path)
    saved = write_source(path, source.text + "z = 3\r\n", expected=source.stamp)
    assert path.read_bytes() == "x = 'é'\r\ny = 2\r\nz = 3\r\n".encode()
    if sys.platform != "win32":
        assert stat.S_IMODE(path.stat().st_mode) == 0o640
    assert [p.name for p in tmp_path.iterdir()] == ["crlf.py"]  # no temporary file left
    path.write_text("changed elsewhere\n", encoding="utf-8")
    os.utime(path, ns=(saved.stamp.mtime_ns + 10**9, saved.stamp.mtime_ns + 10**9))
    assert changed_on_disk(path, saved.stamp)
    with pytest.raises(ChangedOnDisk):
        write_source(path, "mine\n", expected=saved.stamp)
    assert path.read_text(encoding="utf-8") == "changed elsewhere\n"
    write_source(path, "mine\n", expected=saved.stamp, overwrite=True)  # the user chose to replace it
    assert path.read_text(encoding="utf-8") == "mine\n"


def test_a_new_file_is_saved_once_and_then_refused_as_new(tmp_path, english):
    path = tmp_path / "new.txt"
    assert changed_on_disk(path, None) is False
    saved = write_source(path, "one\n", expected=None)
    assert saved.stamp is not None and not changed_on_disk(path, saved.stamp)
    with pytest.raises(ChangedOnDisk):  # another "new" file of the same name: it exists now
        write_source(path, "two\n", expected=None)


def test_non_utf8_binary_and_odd_files_are_refused(tmp_path, english):
    latin = tmp_path / "latin.py"
    latin.write_bytes(b'name = "Jos\xe9"\n')
    binary = tmp_path / "blob.py"
    binary.write_bytes(b"\x00\x01\x02")
    for path, words in ((latin, "not UTF-8"), (binary, "binary"), (tmp_path, "not a regular file"),
                        (tmp_path / "missing.py", "cannot be read")):
        with pytest.raises(FileProblem, match=words):
            read_source(path)


def test_a_refusal_speaks_the_framework_language(tmp_path):
    binary = tmp_path / "blob.bin"
    binary.write_bytes(b"\x00")
    i18n.use("es")
    try:
        with pytest.raises(FileProblem, match="parece binario"):
            read_source(binary)
    finally:
        i18n.use("en")


def test_project_files_walk_hides_caches_and_compiled_python(tmp_path):
    (tmp_path / "a.tpl").write_text("", encoding="utf-8")
    for hidden in ("node_modules", "venv", ".cache", "pkg.egg-info"):
        (tmp_path / hidden).mkdir()
        (tmp_path / hidden / "x.js").write_text("", encoding="utf-8")
    (tmp_path / "parts").mkdir()
    (tmp_path / "parts" / "b.tpl").write_text("", encoding="utf-8")
    (tmp_path / "parts" / "b.pyc").write_bytes(b"")
    assert project_files(tmp_path) == ["a.tpl", "parts/b.tpl"]  # not a repository: a walk
    assert project_files(tmp_path, limit=1) == ["a.tpl"]
    assert "venv/x.js" in project_files(tmp_path, hidden={"node_modules"})
    assert "parts/b.pyc" in project_files(tmp_path, hidden_suffixes=())


@pytest.mark.skipif(shutil.which("git") is None, reason="git is not installed")
def test_project_files_of_a_repository_are_gits_list(tmp_path):
    def git(*args):
        subprocess.run(["git", "-C", str(tmp_path), *args], check=True, capture_output=True)

    git("init", "-q")
    (tmp_path / ".gitignore").write_text("build/\n", encoding="utf-8")
    (tmp_path / "build").mkdir()
    (tmp_path / "build" / "out.txt").write_text("", encoding="utf-8")
    (tmp_path / "node_modules").mkdir()  # not ignored by git: listed, since git's list is the truth here
    (tmp_path / "node_modules" / "m.js").write_text("", encoding="utf-8")
    (tmp_path / "new.py").write_text("", encoding="utf-8")
    assert project_files(tmp_path) == [".gitignore", "new.py", "node_modules/m.js"]


def test_read_text_for_searching(tmp_path):
    text = tmp_path / "t.txt"
    text.write_bytes(b"one\r\ntwo\rthree\n\xff")
    assert read_text(text) == "one\ntwo\nthree\n�"
    blob = tmp_path / "b.bin"
    blob.write_bytes(b"\x00abc")
    assert read_text(blob) is None
    assert read_text(text, max_bytes=3) is None
    assert read_text(tmp_path / "missing") is None
