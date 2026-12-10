# SPDX-License-Identifier: GPL-3.0-or-later
"""TurboFrame's file components in a hosted session (docs/multiuser-web.md, 10, "Use"): virtual paths, every
operation through the session's VFS, nothing outside the workspace. A fake hosting context; no server."""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path

import pytest
from test_dialogs import Desk as DialogDesk
from test_dialogs import settle
from test_explorer import Desk, UnwatchedWindow, answer, message, names, on_tree, ready
from textual_vision.constants import Command

from turboframe import files, git, hosting, workspace
from turboframe.hosting import HostedWorkspace, HostingContext, Identity
from turboframe.recent import Recent
from turboframe.testing import dialog_ready, wait_for
from turboframe.ui import history
from turboframe.ui.dialogs import FileDialog, shown_path
from turboframe.ui.explorer import find_in_tree
from turboframe.workspace import WorkspacePath

links = pytest.mark.skipif(sys.platform == "win32", reason="symbolic links need a privilege on Windows")


def context(root: Path, workspace_id: str = "docs") -> HostingContext:
    return HostingContext(user=Identity("ana", "Ana", (workspace_id,)),
                          workspace=HostedWorkspace(workspace_id, "Documentation", root), home=root.parent / "home",
                          started=time.time(), ends=None)


@pytest.fixture
def hosted(tmp_path):
    """A workspace (``tmp_path/ws``) with a secret beside it, and the session's context."""
    root = tmp_path / "ws"
    (root / "notes").mkdir(parents=True)
    (root / "notes" / "plan.md").write_bytes(b"plan\n")  # bytes: the same on every system
    (root / "readme.txt").write_bytes(b"hello\n")
    (tmp_path / "secret.txt").write_text("secret\n", encoding="utf-8")
    history.set_store(history.MemoryStore())
    hosting.use(context(root))
    workspace.use()
    yield root
    hosting.use()
    workspace.use()


# ---------------------------------------------------------------- paths
def test_natively_nothing_changes(tmp_path):
    hosting.use()
    workspace.use()
    assert workspace.path(tmp_path) == tmp_path and type(workspace.path("x")) is type(Path("x"))
    assert workspace.start() == Path.cwd() and not workspace.hosted()


def test_a_workspace_path_is_never_a_path_of_this_computer(hosted):
    path = workspace.path("notes/plan.md")
    assert isinstance(path, WorkspacePath) and str(path) == "/notes/plan.md"
    for use in (open, os.fspath, os.stat, lambda p: Path(os.fspath(p))):
        with pytest.raises(TypeError):
            use(path)
    with pytest.raises(TypeError):
        path.open()
    # .. never climbs above the root: the secret beside the workspace cannot be named
    escape = workspace.path("../../secret.txt")
    assert escape == WorkspacePath("/secret.txt") and not escape.exists()
    assert workspace.typed("../../../secret.txt", WorkspacePath("/notes")) == WorkspacePath("/secret.txt")
    # a real path reaching a hosted component: the workspace's root is /, anything else is refused
    assert workspace.path(hosted) == WorkspacePath("/") and workspace.path(hosted / "notes") == WorkspacePath("/notes")
    with pytest.raises(OSError):
        workspace.path(hosted.parent / "secret.txt")
    assert workspace.real(WorkspacePath("/notes")) == hosted / "notes"
    assert shown_path(WorkspacePath("/notes/plan.md")) == "/notes/plan.md"


def test_operations_go_through_the_vfs(hosted):
    root = WorkspacePath("/")
    assert sorted(p.name for p in root.iterdir()) == ["notes", "readme.txt"]
    plan = root / "notes" / "plan.md"
    assert plan.is_file() and plan.parent.is_dir() and plan.stat().st_size == 5
    (root / "a" / "b").mkdir(parents=True)
    (root / "a" / "b" / "c.txt").write_text("c", encoding="utf-8")
    workspace.copy(root / "a", root / "a2")
    assert (hosted / "a2" / "b" / "c.txt").read_text(encoding="utf-8") == "c"
    assert workspace.count(root / "a2") == 2
    (root / "a2").rename(root / "a3")
    workspace.rmtree(root / "a3")
    assert not (hosted / "a3").exists() and (hosted / "a").is_dir()


def test_reading_saving_and_listing(hosted):
    plan = workspace.path("/notes/plan.md")
    source = files.read_source(plan)
    assert source.text == "plan\n" and source.path == plan
    saved = files.write_source(plan, "new plan\n", expected=source.stamp)
    assert (hosted / "notes" / "plan.md").read_text(encoding="utf-8") == "new plan\n"
    with pytest.raises(files.ChangedOnDisk):
        files.write_source(plan, "stale", expected=source.stamp)
    assert files.write_source(plan, "x", expected=saved.stamp).text == "x"
    assert files.project_files(WorkspacePath("/")) == ["readme.txt", "notes/plan.md"]  # as os.walk: top down
    assert files.read_text(WorkspacePath("/readme.txt")) == "hello\n"
    assert not files.changed_on_disk(WorkspacePath("/gone.txt"), None)


@links
def test_links_are_listed_never_followed(hosted):
    os.symlink(hosted.parent / "secret.txt", hosted / "secret-link.txt")
    os.symlink(hosted.parent, hosted / "up")
    link = WorkspacePath("/secret-link.txt")
    assert link.is_symlink() and not link.is_file()
    with pytest.raises(files.FileProblem):
        files.read_source(link)
    assert files.read_text(link) is None
    assert "secret-link.txt" not in files.project_files(WorkspacePath("/"))
    assert find_in_tree(WorkspacePath("/"), "secret", lambda p: True) == [link]  # shown, as a link
    assert not any("secret.txt" == p.name for p in find_in_tree(WorkspacePath("/"), "", lambda p: True))
    with pytest.raises(OSError):
        workspace.copy(link, WorkspacePath("/copy.txt"))
    os.symlink(hosted.parent / "secret.txt", hosted / "notes" / "inner-link")
    with pytest.raises(OSError, match="links"):  # refused before anything is copied
        workspace.copy(WorkspacePath("/notes"), WorkspacePath("/notes2"))
    assert not (hosted / "notes2").exists()
    assert workspace.count(WorkspacePath("/notes")) == 2


def test_recent_files_are_virtual_and_kept_per_workspace(hosted):
    class Store:
        data: dict = {}

        def load(self):
            return dict(self.data)

        def save(self, data):
            self.data = data

    store = Store()
    recent = Recent(store)
    recent.add("files", WorkspacePath("/notes/plan.md"))
    assert store.data == {"recent:docs": {"folders": [], "files": ["/notes/plan.md"]}}
    assert recent.entries("files") == [WorkspacePath("/notes/plan.md")]
    hosting.use(context(hosted, "other"))
    assert Recent(store).entries("files") == []  # another workspace, another list


def test_git_and_language_servers_are_off(hosted):
    assert git.program() is None


# ---------------------------------------------------------------- the components
async def test_the_file_dialog_shows_the_workspace_only(hosted):
    app = DialogDesk()
    async with app.run_test(size=(100, 30)) as pilot:
        dialog = FileDialog("Open", workspace.start())
        app.run_dialog(dialog)
        await settle(pilot)
        assert dialog.directory == WorkspacePath("/") and dialog._entries == ["notes/", "readme.txt"]  # no ".."
        assert dialog.info_lines[0] == "/*"
        dialog.input.data = "../../.."
        await pilot.press("enter")
        await settle(pilot)
        assert dialog.directory == WorkspacePath("/")  # still the root
        dialog.input.data = "notes/plan.md"
        await pilot.press("enter")
        await settle(pilot)
        assert app.results == [Command.OK] and dialog.chosen == WorkspacePath("/notes/plan.md")


async def test_the_explorer_and_the_editor_work_on_the_workspace(hosted):
    app = Desk(hosted, explorer=UnwatchedWindow)  # the application's folder: the real root, as from its cwd
    async with app.run_test(size=(100, 30)) as pilot:
        tree = await ready(pilot, app)
        assert tree.PATH(tree.path) == WorkspacePath("/") and names(tree.root) == ["notes", "readme.txt"]
        await pilot.press("insert")
        await wait_for(pilot, lambda: dialog_ready(app), what="New file")
        await pilot.press(*"docs/new.md", "enter")
        new = WorkspacePath("/docs/new.md")
        await wait_for(pilot, lambda: [w.path for w in app.editors()] == [new], timeout=30, what="the new file")
        assert (hosted / "docs" / "new.md").is_file() and app.editors()[0].title == "docs/new.md"

        await on_tree(pilot, app, new)
        await pilot.press("f2")
        await answer(pilot, app, *"../../../../outside", "enter")  # a rename cannot leave the workspace
        moved = WorkspacePath("/outside.md")  # (F2 selects the name without its extension)
        await wait_for(pilot, lambda: tree.selected_path == moved, what="the bar on the renamed file")
        assert (hosted / "outside.md").is_file() and not (hosted.parent / "outside.md").exists()
        assert app.editors()[0].path == moved

        await pilot.press("delete")
        await wait_for(pilot, lambda: dialog_ready(app), what="the question")
        assert message(app) == "Delete outside.md?"
        await pilot.press("y")
        await wait_for(pilot, lambda: not (hosted / "outside.md").exists() and app.editors() == [], what="the delete")


def test_the_explorer_watches_the_real_folders(hosted):
    from turboframe.ui.explorer import ExplorerTree

    assert ExplorerTree._real_folders([WorkspacePath("/"), WorkspacePath("/notes"), WorkspacePath("/gone")]) == [
        hosted, hosted / "notes"]  # (a folder gone meanwhile is left out)
    assert workspace.path(hosted / "notes") == WorkspacePath("/notes")  # what it reports, mapped back
