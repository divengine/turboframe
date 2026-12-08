# SPDX-License-Identifier: GPL-3.0-or-later
"""turboframe.vfs: a workspace under one root (docs/multiuser-web.md, 10). Negative cases first: nothing outside
the root can be named, reached through a link, read through a hard link, or blocked on by a FIFO."""

from __future__ import annotations

import errno
import os
import sys

import pytest

from turboframe.files import Stamp
from turboframe.vfs import RootedFS, VfsChanged, VfsError, normalize

POSIX = os.name == "posix"
WINDOWS = sys.platform == "win32"


@pytest.fixture
def tree(tmp_path):
    """``ws`` (the root) with a file and a folder, and ``outside`` with a secret next to it."""
    root, outside = tmp_path / "ws", tmp_path / "outside"
    (root / "docs").mkdir(parents=True)
    outside.mkdir()
    (root / "readme.md").write_bytes(b"hello\n")
    (root / "docs" / "plan.md").write_bytes(b"plan\n")
    (outside / "secret.txt").write_bytes(b"secret\n")
    fs = RootedFS(root)
    yield fs, root, outside
    fs.close()


def symlink(target, link, *, folder: bool = False) -> None:
    try:
        os.symlink(target, link, target_is_directory=folder)
    except (OSError, NotImplementedError) as exc:  # Windows without the privilege to make symbolic links
        pytest.skip(f"symbolic links: {exc}")


# ------------------------------------------------------------------------------------------------ virtual paths
def test_dot_dot_never_climbs_above_the_root():
    assert normalize("/") == ()
    assert normalize("/a/./b/../c/") == ("a", "c")
    assert normalize("/../../etc/passwd") == ("etc", "passwd")


@pytest.mark.parametrize("path", ["", "a/b", "//server/share", "C:/x", "/C:/x", "/a\\b", "/a:stream",
                                  "/file.txt:secret", "/a\x00b", "/a\nb", "/CON", "/nul.txt", "/Com1", "/lpt9.log",
                                  "/COM\u00b9", "/aux .txt", "/name.", "/name ", "/" + "x" * 256,
                                  "/" + "a/" * 2100])
def test_refused_paths(path):
    with pytest.raises(VfsError):
        normalize(path)


def test_long_names_count_bytes():
    normalize("/" + "a" * 255)
    with pytest.raises(VfsError):
        normalize("/" + "\u00e9" * 128)  # 256 bytes in UTF-8


def test_errors_name_the_virtual_path_never_the_root(tree):
    fs, root, _outside = tree
    with pytest.raises(VfsError) as caught:
        fs.read_bytes("/missing/file.txt")
    assert caught.value.errno == errno.ENOENT
    assert str(root) not in str(caught.value) and "/missing" in str(caught.value)


def test_resolve_and_virtual(tree):
    fs, root, outside = tree
    assert fs.resolve("/docs/../docs/plan.md") == root / "docs" / "plan.md"
    assert fs.virtual(root / "docs" / "plan.md") == "/docs/plan.md"
    assert fs.virtual(root) == "/"
    with pytest.raises(VfsError):
        fs.virtual(outside / "secret.txt")


# --------------------------------------------------------------------------------------------------- operations
def test_list_stat_read_write_mkdir_move_delete(tree):
    fs, root, _outside = tree
    assert [(e.name, e.kind) for e in fs.list("/")] == [("docs", "folder"), ("readme.md", "file")]
    assert fs.stat("/readme.md").size == 6 and fs.stat("/").kind == "folder"
    assert fs.read_bytes("/docs/plan.md") == b"plan\n"
    stamp = fs.write_bytes("/notes.md", b"new")
    assert (root / "notes.md").read_bytes() == b"new" and stamp == fs.stat("/notes.md").stamp
    fs.mkdir("/archive")
    fs.move("/notes.md", "/archive/notes.md")
    with pytest.raises(VfsError) as caught:
        fs.move("/readme.md", "/archive/notes.md")
    assert caught.value.errno == errno.EEXIST
    assert (root / "readme.md").exists()
    with pytest.raises(VfsError):
        fs.move("/archive", "/archive/inner")
    with pytest.raises(VfsError):
        fs.delete("/archive")  # not empty
    fs.delete("/archive/notes.md")
    fs.delete("/archive")
    assert not (root / "archive").exists()
    for refused in (lambda: fs.delete("/"), lambda: fs.move("/", "/x"), lambda: fs.write_bytes("/", b""),
                    lambda: fs.mkdir("/docs")):
        with pytest.raises(VfsError):
            refused()
    assert [n for n in os.listdir(root) if n.endswith(".tfsave")] == []


def test_a_save_refuses_a_file_changed_on_disk(tree):
    fs, root, _outside = tree
    stamp = fs.stat("/readme.md").stamp
    fs.write_bytes("/readme.md", b"mine", expected=stamp)
    with pytest.raises(VfsChanged):
        fs.write_bytes("/readme.md", b"stale", expected=stamp)
    with pytest.raises(VfsChanged):
        fs.write_bytes("/new.md", b"x", expected=Stamp(1, 1))  # expected a file that is not there
    fs.write_bytes("/readme.md", b"forced", overwrite=True)
    assert (root / "readme.md").read_bytes() == b"forced"


@pytest.mark.skipif(not POSIX, reason="POSIX modes")
def test_a_save_keeps_the_mode(tree):
    fs, root, _outside = tree
    (root / "run.sh").write_bytes(b"#!/bin/sh\n")
    os.chmod(root / "run.sh", 0o750)
    fs.write_bytes("/run.sh", b"#!/bin/sh\ntrue\n", expected=fs.stat("/run.sh").stamp)
    assert (os.stat(root / "run.sh").st_mode & 0o777) == 0o750


def test_read_limit(tree):
    fs, _root, _outside = tree
    with pytest.raises(VfsError) as caught:
        fs.read_bytes("/readme.md", limit=3)
    assert caught.value.errno == errno.EFBIG


def test_walk_order_and_limit(tree):
    fs, root, _outside = tree
    (root / "docs" / "sub").mkdir()
    (root / "docs" / "sub" / "deep.md").write_bytes(b"")
    (root / "a.md").write_bytes(b"")
    assert list(fs.walk()) == ["/a.md", "/readme.md", "/docs/plan.md", "/docs/sub/deep.md"]
    assert list(fs.walk("/docs")) == ["/docs/plan.md", "/docs/sub/deep.md"]
    assert len(list(fs.walk(limit=2))) == 2


# ------------------------------------------------------------------------------------------------------- links
def test_links_are_listed_and_never_followed(tree):
    fs, root, outside = tree
    symlink(outside / "secret.txt", root / "secret.txt")
    symlink(outside, root / "out", folder=True)
    symlink(root / "readme.md", root / "inside.md")  # inside the root, still not followed
    kinds = {e.name: e.kind for e in fs.list("/")}
    assert kinds["secret.txt"] == kinds["out"] == kinds["inside.md"] == "link"
    for path in ("/secret.txt", "/inside.md", "/out/secret.txt"):
        with pytest.raises(VfsError) as caught:
            fs.read_bytes(path)
        assert caught.value.errno in (errno.ELOOP, errno.ENOTDIR), path
    for refused in (lambda: fs.list("/out"), lambda: fs.write_bytes("/secret.txt", b"x", overwrite=True),
                    lambda: fs.write_bytes("/out/new.txt", b"x"), lambda: fs.mkdir("/out/new"),
                    lambda: fs.move("/secret.txt", "/moved.txt"), lambda: fs.resolve("/out/secret.txt")):
        with pytest.raises(VfsError):
            refused()
    assert list(fs.walk()) == ["/readme.md", "/docs/plan.md"]
    fs.delete("/secret.txt")  # the link, not what it points to
    assert (outside / "secret.txt").read_bytes() == b"secret\n"


@pytest.mark.skipif(not POSIX, reason="a folder swapped for a link while a walk holds it (descriptors)")
def test_a_folder_swapped_for_a_link_during_a_walk_is_not_followed(tree):
    fs, root, outside = tree
    (root / "docs" / "more.md").write_bytes(b"")
    walk = fs.walk()
    assert next(walk) == "/readme.md"  # /docs is open and held now
    os.rename(root / "docs", root / "docs-old")
    os.symlink(outside, root / "docs")
    rest = list(walk)
    assert rest == ["/docs/more.md", "/docs/plan.md"]  # the held folder, under the name it had
    assert not any("secret" in p for p in rest)
    with pytest.raises(VfsError):
        fs.read_bytes("/docs/secret.txt")


def test_a_file_with_another_hard_link_is_refused(tree):
    fs, root, outside = tree
    try:
        os.link(outside / "secret.txt", root / "linked.txt")
    except OSError as exc:
        pytest.skip(f"hard links: {exc}")
    with pytest.raises(VfsError) as caught:
        fs.read_bytes("/linked.txt")
    assert caught.value.errno == errno.EPERM
    with pytest.raises(VfsError):
        fs.write_bytes("/linked.txt", b"x", overwrite=True)
    assert (outside / "secret.txt").read_bytes() == b"secret\n"
    with RootedFS(root, hard_links="allow") as allowing:
        assert allowing.read_bytes("/linked.txt") == b"secret\n"
        allowing.write_bytes("/linked.txt", b"replaced", overwrite=True)
    assert (outside / "secret.txt").read_bytes() == b"secret\n"  # a save replaces the name, never writes through


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="FIFOs")
def test_a_fifo_is_other_and_never_blocks(tree):
    fs, root, _outside = tree
    os.mkfifo(root / "pipe")
    assert fs.stat("/pipe").kind == "other"
    with pytest.raises(VfsError) as caught:
        fs.read_bytes("/pipe")  # opened without blocking, refused on its handle
    assert caught.value.errno == errno.EPERM
    assert list(fs.walk()) == ["/readme.md", "/docs/plan.md"]


@pytest.mark.skipif(not WINDOWS, reason="junctions")
def test_a_junction_is_a_link(tree):
    import _winapi

    fs, root, outside = tree
    _winapi.CreateJunction(str(outside), str(root / "junction"))
    assert {e.name: e.kind for e in fs.list("/")}["junction"] == "link"
    for refused in (lambda: fs.read_bytes("/junction/secret.txt"), lambda: fs.list("/junction"),
                    lambda: fs.write_bytes("/junction/x.txt", b"x")):
        with pytest.raises(VfsError):
            refused()
    assert list(fs.walk()) == ["/readme.md", "/docs/plan.md"]
    fs.delete("/junction")
    assert (outside / "secret.txt").exists()


@pytest.mark.skipif(not WINDOWS, reason="a held folder cannot be renamed")
def test_a_held_folder_cannot_be_renamed_on_windows(tree):
    fs, root, _outside = tree
    walk = fs.walk()
    assert next(walk) == "/readme.md"
    with pytest.raises(OSError):
        os.rename(root, root.with_name("moved"))  # the root is held for the workspace's life
