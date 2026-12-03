# SPDX-License-Identifier: GPL-3.0-or-later
# Adapted from divengine/divide, tests/test_git_ui.py, bc3b020b3f2ee149d44bf555d2b35e94957bc114; and
# divengine/turbodoo, tests/test_git.py (its windows' test and its scope test),
# 2586afe399de84b044a7c5ba9ea45b34cb56ed9a; changes: turboframe.ui.git on a small DesktopApp with the explorer
# instead of divide or turbodoo; the files written as bytes; waits bounded with wait_for (long enough for git on
# Windows), and the bar put on a row once the windows have settled; turbodoo's scope test asserts GIT_FEATURES
# instead of a service without operations; adds the hooks, the Git menu and Spanish.
"""The Git menu's windows on real repositories: stage, commit, branches, discard, history, push and pull."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest
from textual import work
from textual_vision.constants import Command
from textual_vision.menus import Menu, MenuItem, SubMenu
from textual_vision.status_line import StatusDef, StatusItem

from turboframe import git, i18n
from turboframe.files import write_source
from turboframe.testing import dialog_ready, wait_for
from turboframe.ui import git as gitui
from turboframe.ui import history
from turboframe.ui.app import DesktopApp
from turboframe.ui.desktop import FRAMEWORK_COMMANDS
from turboframe.ui.dialogs import DialogScreen
from turboframe.ui.explorer import ExplorerMixin, ExplorerTree, ExplorerWindow
from turboframe.ui.localmenu import menu_commands
from turboframe.ui.windows import IndicatorFrame

pytestmark = pytest.mark.skipif(git.program() is None, reason="git is not installed")

GIT = 60.0 if sys.platform == "win32" else 30.0  # a wait on git's work (processes start slowly on Windows)
SIZE = (120, 40)
HOME = b"<h1>{$title}</h1>\n"


@pytest.fixture(autouse=True)
def memory_histories():
    history.set_store(history.MemoryStore())
    yield
    history.set_store(history.MemoryStore())
    i18n.use("en")


# ---------------------------------------------------------------- the host
class StillTree(ExplorerTree):
    watcher_factory = None  # git's own writes are not what these tests watch


class StillExplorer(ExplorerWindow):
    TREE = StillTree


class Desk(gitui.GitMixin, ExplorerMixin, DesktopApp):
    EXPLORER = StillExplorer

    def __init__(self, folder: Path | None, opened: tuple[Path, ...] = (),
                 features: frozenset[str] = gitui.FEATURES) -> None:
        super().__init__()
        self.folder = folder
        self.opened = opened
        self.GIT_FEATURES = features
        self.statuses = 0

    def init_menu_bar(self):
        return Menu([SubMenu("~F~ile", MenuItem("E~x~it", Command.QUIT, "alt+x"))])

    def init_status_line(self):
        return [StatusDef(0, 0xFFFF, [StatusItem("~Alt+X~ Exit", "alt+x", Command.QUIT)])]

    def on_mount(self) -> None:
        self.call_after_refresh(self.start)

    @work
    async def start(self) -> None:
        self.show_explorer(focus=False)
        for path in self.opened:
            await self.open_file(path)
        self.start_git_watch()

    def update_status(self) -> None:  # the status hook's default calls it
        self.statuses += 1


def sh(root: Path, *args: str, check: bool = True) -> str:
    return subprocess.run(["git", *args], cwd=root, check=check, capture_output=True, text=True,
                          timeout=GIT).stdout


def identity(root: Path, name: str = "Test", email: str = "test@example.invalid") -> None:
    for key, value in (("user.name", name), ("user.email", email), ("commit.gpgsign", "false"),
                       ("core.autocrlf", "false")):
        sh(root, "config", key, value)


def repo(root: Path) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    sh(root, "init", "-q", "-b", "main")
    identity(root)
    (root / "index.tpl").write_bytes(HOME)
    sh(root, "add", ".")
    sh(root, "commit", "-q", "-m", "The home page")
    return root.resolve()


def text_of(path: Path) -> bytes | None:
    """A file's bytes, None while it is not there (git rewrites a file by replacing it)."""
    try:
        return path.read_bytes()
    except OSError:
        return None


def window(app, kind):
    return next((w for w in app.windows() if isinstance(w, kind)), None)


def dialog(app):
    return app.screen.dialog if isinstance(app.screen, DialogScreen) else None


def label(tree, node) -> str:
    return tree.render_label(node, tree.rich_style, tree.rich_style).plain.lstrip("►▼ ").strip()


def rows(win) -> list[str]:
    if win is None:
        return []
    tree = win.git_tree
    return [label(tree, node) for line in range(tree.last_line + 1)
            if (node := tree.get_node_at_line(line)) is not None]


def shown(app, win):
    """For a failure's message: the rows and any dialog over them."""
    return rows(win), getattr(dialog(app), "_text", None)


def settled(app) -> bool:
    """No Git action and no window's reload at work."""
    return not any(w.is_running and w.group in ("git", "git-changes", "git-history", "git-branches")
                   for w in app.workers)


async def bar_on(pilot, app, win, text: str) -> None:
    """Put the bar on the row that reads ``text``, once the window has put its own (it stays there)."""
    tree = win.git_tree
    still = [0]

    def on_it() -> bool:
        if not settled(app) or text not in rows(win):
            still[0] = 0
            return False
        node = tree.cursor_node
        if node is None or label(tree, node) != text:
            still[0] = 0
            target = next(tree.get_node_at_line(i) for i in range(tree.last_line + 1)
                          if tree.get_node_at_line(i) is not None and label(tree, tree.get_node_at_line(i)) == text)
            tree.move_cursor(target)
            return False
        still[0] += 1
        return still[0] >= 3 and win.row is node.data

    await wait_for(pilot, on_it, timeout=GIT, what=f"the bar on {text!r}: {rows(win)}")
    tree.focus()
    await wait_for(pilot, lambda: app.focused is tree, what="the tree focused")


async def git_window(pilot, app, kind, command):
    await app.git_command(command)
    await wait_for(pilot, lambda: window(app, kind) is not None, what=kind.__name__)
    return window(app, kind)


# ---------------------------------------------------------------- the windows
async def test_the_explorer_says_the_branch_and_what_changed(tmp_path):
    root = repo(tmp_path / "site")
    (root / "new.tpl").write_bytes(b"x")
    app = Desk(root)
    async with app.run_test(size=SIZE) as pilot:
        await wait_for(pilot, lambda: app.explorer_window() is not None and app.explorer_window().frame is not None,
                       what="the explorer and its border")
        frame = app.explorer_window().query_one(IndicatorFrame)
        await wait_for(pilot, lambda: frame.indicator == "main · 1 changed", timeout=GIT,
                       what=f"the border: {frame.indicator!r}")
        assert app.git_state is not None and app.statuses  # the status hook heard it


async def test_stage_unstage_and_commit(tmp_path):
    root = repo(tmp_path / "site")
    (root / "index.tpl").write_bytes(b'<h1 class="t">{$title}</h1>\n')
    (root / "card.tpl").write_bytes(b"card\n")
    app = Desk(root)
    async with app.run_test(size=SIZE) as pilot:
        win = await git_window(pilot, app, gitui.GitChangesWindow, gitui.CM_GIT_CHANGES)
        await wait_for(pilot, lambda: "? card.tpl" in rows(win), timeout=GIT, what=f"the changes: {rows(win)}")
        assert rows(win) == ["Changes  1", "M index.tpl", "Untracked  1", "? card.tpl"]

        await bar_on(pilot, app, win, "M index.tpl")
        await wait_for(pilot, lambda: '+<h1 class="t">{$title}</h1>' in win.diff.text, timeout=GIT,
                       what=f"the diff: {win.diff.text!r}")
        assert {r.left.kind for r in win.diff.rows if r.kind == "line"} <= {" ", "+", "-"}
        await pilot.press("space")
        await wait_for(pilot, lambda: rows(win)[:2] == ["Staged (the next commit)  1", "M index.tpl"],
                       timeout=GIT, what=f"staged: {rows(win)}")
        await bar_on(pilot, app, win, "M index.tpl")
        await pilot.press("space")  # back out
        await wait_for(pilot, lambda: rows(win)[:1] == ["Changes  1"], timeout=GIT, what=f"{shown(app, win)}")
        await bar_on(pilot, app, win, "Untracked  1")
        await pilot.press("space")  # an area: all of it
        await wait_for(pilot, lambda: rows(win)[:2] == ["Staged (the next commit)  1", "A card.tpl"],
                       timeout=GIT, what=f"the area staged: {rows(win)}")

        await bar_on(pilot, app, win, "A card.tpl")
        await pilot.press("ctrl+k")
        await wait_for(pilot, lambda: dialog_ready(app) and isinstance(dialog(app), gitui.CommitDialog),
                       timeout=GIT, what="the commit dialog")
        commit = dialog(app)
        await pilot.press("ctrl+j")  # an empty message is refused
        await wait_for(pilot, lambda: "Write a message" in str(commit.what.render()), what="the refusal")
        await wait_for(pilot, lambda: app.focused is commit.message, what="the message focused")
        await pilot.press(*"A card")
        await pilot.press("ctrl+j")
        await wait_for(pilot, lambda: rows(win)[:2] == ["Changes  1", "M index.tpl"], timeout=GIT,
                       what=f"committed: {rows(win)}")
        assert sh(root, "log", "-1", "--format=%s").strip() == "A card"
        assert sh(root, "show", "--name-only", "--format=").split() == ["card.tpl"]
        log = window(app, gitui.GitLogWindow)
        assert log is not None and log.lines[0] == "$ git commit" and log.lines[-1] == "[exit code 0]"


async def test_commit_can_stage_everything_first(tmp_path):
    root = repo(tmp_path / "site")
    (root / "index.tpl").write_bytes(b"changed\n")
    app = Desk(root)
    async with app.run_test(size=SIZE) as pilot:
        await app.git_command(gitui.CM_GIT_COMMIT)
        await wait_for(pilot, lambda: dialog_ready(app) and isinstance(dialog(app), gitui.CommitDialog),
                       timeout=GIT, what="the commit dialog")
        commit = dialog(app)
        assert commit.flags.value == commit.STAGE_ALL == 2  # nothing staged: stage every change, ticked
        await wait_for(pilot, lambda: app.focused is commit.message, what="the message focused")
        await pilot.press(*"Everything")
        await pilot.press("ctrl+j")
        await wait_for(pilot, lambda: sh(root, "log", "-1", "--format=%s").strip() == "Everything", timeout=GIT,
                       what="the commit")
        assert sh(root, "status", "--porcelain") == ""


async def test_discard_reads_the_open_file_again(tmp_path):
    root = repo(tmp_path / "site")
    (root / "index.tpl").write_bytes(b"oops\n")
    app = Desk(root, (root / "index.tpl",))
    async with app.run_test(size=SIZE) as pilot:
        await wait_for(pilot, lambda: len(app.editors()) == 1, what="the editor")
        editor = app.editors()[0]
        assert editor.editor.text == "oops\n"
        win = await git_window(pilot, app, gitui.GitChangesWindow, gitui.CM_GIT_CHANGES)
        await bar_on(pilot, app, win, "M index.tpl")
        await pilot.press("delete")
        await wait_for(pilot, lambda: dialog_ready(app), timeout=GIT, what="the question")
        await pilot.press("y")
        await wait_for(pilot, lambda: text_of(root / "index.tpl") == HOME, timeout=GIT, what="the file discarded")
        await wait_for(pilot, lambda: editor.editor.text == HOME.decode() and not editor.dirty, timeout=GIT,
                       what="the editor read again")
        assert editor.stamp is not None and editor.stamp.size == len(HOME)  # what is on disk now


async def test_branches_new_switch_and_delete(tmp_path):
    root = repo(tmp_path / "site")
    app = Desk(root)
    async with app.run_test(size=SIZE) as pilot:
        win = await git_window(pilot, app, gitui.GitBranchesWindow, gitui.CM_GIT_BRANCHES)
        await bar_on(pilot, app, win, "* main")
        await pilot.press("insert")
        await wait_for(pilot, lambda: dialog_ready(app) and hasattr(dialog(app), "input"), timeout=GIT,
                       what="the name")
        await pilot.press(*"bad name")
        await pilot.press("enter")
        await wait_for(pilot, lambda: dialog_ready(app)
                       and "cannot be a branch name" in getattr(dialog(app), "_text", ""), what="the refusal")
        await pilot.press("enter")  # the message; the name again, to correct
        await wait_for(pilot, lambda: dialog_ready(app) and hasattr(dialog(app), "input"), what="the name again")
        assert dialog(app).input.data == "bad name"
        dialog(app).input.data = "feature/cards"
        await pilot.press("enter")
        await wait_for(pilot, lambda: "* feature/cards" in rows(win), timeout=GIT, what=f"the new branch: {rows(win)}")
        assert sh(root, "branch", "--show-current").strip() == "feature/cards"

        await bar_on(pilot, app, win, "main")
        await pilot.press("enter")
        await wait_for(pilot, lambda: "* main" in rows(win), timeout=GIT, what=f"switched: {rows(win)}")
        await bar_on(pilot, app, win, "feature/cards")
        await pilot.press("delete")
        await wait_for(pilot, lambda: dialog_ready(app), timeout=GIT, what="the question")
        await pilot.press("y")
        await wait_for(pilot, lambda: "feature/cards" not in rows(win), timeout=GIT, what=f"deleted: {rows(win)}")


async def test_history_and_a_commit_s_diff(tmp_path):
    root = repo(tmp_path / "site")
    (root / "index.tpl").write_bytes(HOME + b"<p>more</p>\n")
    sh(root, "commit", "-qam", "More on the page")
    app = Desk(root)
    async with app.run_test(size=SIZE) as pilot:
        win = await git_window(pilot, app, gitui.GitHistoryWindow, gitui.CM_GIT_HISTORY)
        await wait_for(pilot, lambda: len(rows(win)) == 2, timeout=GIT, what=f"the commits: {rows(win)}")
        assert "[main]" in rows(win)[0] and rows(win)[0].endswith("More on the page")
        await bar_on(pilot, app, win, rows(win)[0])
        await wait_for(pilot, lambda: "Author  Test <test@example.invalid>" in str(win.info.render()), timeout=GIT,
                       what=f"the commit: {win.info.render()}")
        await pilot.press("enter")
        await wait_for(pilot, lambda: window(app, gitui.DiffWindow) is not None, timeout=GIT, what="the diff")
        diff = window(app, gitui.DiffWindow)
        await wait_for(pilot, lambda: "+<p>more</p>" in diff.view.text, what=f"the diff: {diff.view.text!r}")

        # Enter on the diff's added line: the file, at that line
        diff.view.focus()
        line = next(i for i, r in enumerate(diff.view.rows)
                    if r.kind in ("line", "pair") and "<p>more</p>" in (r.right or r.left).text)
        diff.view._set_cursor(line)
        await pilot.press("enter")
        await wait_for(pilot, lambda: len(app.editors()) == 1, timeout=GIT, what="the file opened")
        editor = app.editors()[0]
        assert editor.path == root / "index.tpl"
        await wait_for(pilot, lambda: editor.editor.cursor_location == (1, 0), what="the cursor on the line")


async def test_push_and_pull_with_a_remote(tmp_path):
    origin = tmp_path / "origin.git"
    sh(tmp_path, "init", "-q", "--bare", "-b", "main", str(origin))
    root = repo(tmp_path / "site")
    sh(root, "remote", "add", "origin", str(origin))
    app = Desk(root)
    async with app.run_test(size=SIZE) as pilot:
        await app.git_command(gitui.CM_GIT_PUSH)  # no upstream yet: it is set
        await wait_for(pilot, lambda: sh(root, "rev-parse", "--abbrev-ref", "main@{upstream}",
                                         check=False).strip() == "origin/main", timeout=GIT, what="the push")
        log = window(app, gitui.GitLogWindow)
        assert log is not None and log.lines[0] == "$ git push"

        other = tmp_path / "other"
        sh(tmp_path, "clone", "-q", str(origin), str(other))
        identity(other, "Other", "other@example.invalid")
        (other / "card.tpl").write_bytes(b"card\n")
        sh(other, "add", ".")
        sh(other, "commit", "-qm", "A card")
        sh(other, "push", "-q")

        await wait_for(pilot, lambda: settled(app) and not app.screen.is_modal, timeout=GIT,
                       what="the progress box closed")
        await app.git_command(gitui.CM_GIT_PULL)
        await wait_for(pilot, lambda: (root / "card.tpl").exists(), timeout=GIT, what="the pull")
        await wait_for(pilot, lambda: log.lines[-1] == "[exit code 0]", timeout=GIT, what=f"the log: {log.lines}")


async def test_outside_a_repository_it_says_so(tmp_path):
    (tmp_path / "plain").mkdir()
    if git.find_root(tmp_path / "plain") is not None:
        pytest.skip("the temporary folder is inside a repository")
    app = Desk(tmp_path / "plain")
    async with app.run_test(size=SIZE) as pilot:
        app.run_worker(app.git_command(gitui.CM_GIT_CHANGES))
        await wait_for(pilot, lambda: dialog_ready(app), what="the message")
        assert "not in a git repository" in dialog(app)._text
        await pilot.press("enter")
        await wait_for(pilot, lambda: dialog(app) is None, what="the message closed")
        assert window(app, gitui.GitChangesWindow) is None


async def test_the_explorer_marks_what_changed(tmp_path):
    root = repo(tmp_path / "site")
    (root / ".gitignore").write_bytes(b"vendor/\n")
    (root / "vendor").mkdir()
    (root / "parts").mkdir()
    (root / "parts" / "nav.tpl").write_bytes(b"nav")
    (root / "index.tpl").write_bytes(b"changed\n")
    app = Desk(root)
    async with app.run_test(size=SIZE) as pilot:
        await wait_for(pilot, lambda: app.explorer_window() is not None, what="the explorer")
        tree = app.explorer_tree()
        await wait_for(pilot, lambda: bool(tree.git_files), timeout=GIT, what="the marks")
        await wait_for(pilot, lambda: tree._node_for(root / "index.tpl") is not None, what="the file in the tree")

        def text(path):
            return tree.render_label(tree._node_for(path), tree.rich_style, tree.rich_style)

        assert text(root / "index.tpl").plain.endswith("index.tpl M")
        assert text(root / "parts").plain.endswith("parts •")
        assert text(root / ".gitignore").plain.endswith(".gitignore ?")
        vendor = text(root / "vendor")
        assert vendor.plain.endswith("vendor") and any(getattr(s.style, "dim", False) for s in vendor.spans)


async def test_the_gutter_marks_lines_changed_since_the_last_commit(tmp_path):
    root = repo(tmp_path / "site")
    (root / "index.tpl").write_bytes(HOME + b"<p>new</p>\n")
    app = Desk(root, (root / "index.tpl",))
    async with app.run_test(size=SIZE) as pilot:
        await wait_for(pilot, lambda: len(app.editors()) == 1, what="the editor")
        editor = app.editors()[0].editor
        await wait_for(pilot, lambda: editor.change_rows == {1: "add"}, timeout=GIT, what=f"{editor.change_rows}")
        editor.focus()
        editor.move_cursor((0, 0))
        await pilot.press("X")  # typing: marked again, unsaved
        await wait_for(pilot, lambda: editor.change_rows == {0: "mod", 1: "add"}, what=f"{editor.change_rows}")
        await pilot.press("backspace")
        await wait_for(pilot, lambda: editor.change_rows == {1: "add"}, what=f"{editor.change_rows}")


async def test_blame_and_the_commit_of_a_line(tmp_path):
    root = repo(tmp_path / "site")
    (root / "index.tpl").write_bytes(HOME + b"<p>more</p>\n")
    sh(root, "commit", "-qam", "More on the page")
    app = Desk(root, (root / "index.tpl",))
    async with app.run_test(size=SIZE) as pilot:
        await wait_for(pilot, lambda: len(app.editors()) == 1 and app.active_window() is app.editors()[0],
                       what="the editor on top")
        editor = app.editors()[0]
        editor.editor.move_cursor((1, 0))
        editor.editor.insert("new line\n")  # unsaved: blamed as it is in the editor
        await app.git_command(gitui.CM_GIT_BLAME)
        await wait_for(pilot, lambda: window(app, gitui.BlameWindow) is not None, timeout=GIT, what="Blame")
        blame = window(app, gitui.BlameWindow)
        await wait_for(pilot, lambda: blame.view.text.count("\n") == 2, what=f"the lines: {blame.view.text!r}")
        lines = blame.view.text.split("\n")
        assert "Test" in lines[0] and lines[0].endswith("│ <h1>{$title}</h1>")
        assert "not committed" in lines[1] and lines[1].endswith("│ new line")
        assert lines[2].endswith("│ <p>more</p>")
        assert {kind for _start, _end, kind in blame.view.marks} == {"diff.add", "diff.meta", "diff.hunk"}
        await wait_for(pilot, lambda: blame.view.cursor_location[0] == 2, what="where the editor was")
        blame.view.move_cursor((2, 0))
        await wait_for(pilot, lambda: "More on the page" in blame.hint(), what=f"the hint: {blame.hint()}")
        blame.view.focus()
        await pilot.press("enter")
        await wait_for(pilot, lambda: window(app, gitui.DiffWindow) is not None, timeout=GIT, what="the commit")
        await wait_for(pilot, lambda: "+<p>more</p>" in window(app, gitui.DiffWindow).view.text, what="its diff")


async def test_a_merge_with_a_conflict_solved_and_committed(tmp_path):
    root = repo(tmp_path / "site")
    sh(root, "switch", "-q", "-c", "other")
    (root / "index.tpl").write_bytes(b"<h1>theirs</h1>\n")
    sh(root, "commit", "-qam", "Theirs")
    sh(root, "switch", "-q", "main")
    (root / "index.tpl").write_bytes(b"<h1>ours</h1>\n")
    sh(root, "commit", "-qam", "Ours")
    app = Desk(root)
    async with app.run_test(size=SIZE) as pilot:
        branches = await git_window(pilot, app, gitui.GitBranchesWindow, gitui.CM_GIT_BRANCHES)
        await bar_on(pilot, app, branches, "other")
        app.git_action(branches, "merge")
        await wait_for(pilot, lambda: dialog_ready(app), timeout=GIT, what="the question")
        await pilot.press("y")
        await wait_for(pilot, lambda: window(app, gitui.GitChangesWindow) is not None, timeout=GIT, what="Changes")
        changes = window(app, gitui.GitChangesWindow)
        await wait_for(pilot, lambda: "U index.tpl" in rows(changes), timeout=GIT, what=f"{shown(app, changes)}")
        await bar_on(pilot, app, changes, "U index.tpl")
        await wait_for(pilot, lambda: "<<<<<<< HEAD" in changes.diff.text, timeout=GIT,
                       what=f"the conflict: {changes.diff.text!r}")
        assert {"meta", "mod", "add"} <= {r.style for r in changes.diff.rows if r.kind == "conflict"}
        assert "Merging" in str(changes.state.render())

        (root / "index.tpl").write_bytes(b"<h1>both</h1>\n")  # solved
        await pilot.press("space")  # marked solved
        await wait_for(pilot, lambda: rows(changes)[:2] == ["Staged (the next commit)  1", "M index.tpl"],
                       timeout=GIT, what=f"{shown(app, changes)}")
        await bar_on(pilot, app, changes, "M index.tpl")
        await pilot.press("ctrl+k")
        await wait_for(pilot, lambda: dialog_ready(app) and isinstance(dialog(app), gitui.CommitDialog),
                       timeout=GIT, what="the commit dialog")
        assert "Merge branch 'other'" in dialog(app).message.text
        await pilot.press("ctrl+j")
        await wait_for(pilot, lambda: sh(root, "log", "-1", "--format=%P").count(" ") == 1, timeout=GIT,
                       what="the merge commit (two parents)")
        assert sh(root, "status", "--porcelain") == ""


async def test_stash_from_changes_and_back_from_branches(tmp_path):
    root = repo(tmp_path / "site")
    (root / "index.tpl").write_bytes(b"half done\n")
    app = Desk(root, (root / "index.tpl",))
    async with app.run_test(size=SIZE) as pilot:
        await wait_for(pilot, lambda: len(app.editors()) == 1, what="the editor")
        editor = app.editors()[0]
        changes = await git_window(pilot, app, gitui.GitChangesWindow, gitui.CM_GIT_CHANGES)
        await bar_on(pilot, app, changes, "M index.tpl")
        app.git_action(changes, "stash")
        await wait_for(pilot, lambda: dialog_ready(app) and hasattr(dialog(app), "input"), timeout=GIT,
                       what="the stash's name")
        await wait_for(pilot, lambda: app.focused is dialog(app).input, what="the line focused")
        await pilot.press(*"wip", "enter")
        await wait_for(pilot, lambda: text_of(root / "index.tpl") == HOME, timeout=GIT, what="the changes put aside")
        await wait_for(pilot, lambda: editor.editor.text == HOME.decode(), timeout=GIT, what="the editor read again")

        branches = await git_window(pilot, app, gitui.GitBranchesWindow, gitui.CM_GIT_BRANCHES)
        await wait_for(pilot, lambda: any("On main: wip" in r for r in rows(branches)), timeout=GIT,
                       what=f"the stash: {rows(branches)}")
        row = next(r for r in rows(branches) if "On main: wip" in r)
        await bar_on(pilot, app, branches, row)
        await pilot.press("enter")
        await wait_for(pilot, lambda: text_of(root / "index.tpl") == b"half done\n", timeout=GIT, what="back")
        await wait_for(pilot, lambda: not any("wip" in r for r in rows(branches)), timeout=GIT,
                       what=f"the stash dropped: {rows(branches)}")


async def test_a_subject_that_looks_like_markup(tmp_path):
    root = repo(tmp_path / "site")
    (root / "index.tpl").write_bytes(b"[$products]{$name}[/$products]\n")
    sh(root, "commit", "-qam", "The loop closes with [/$products] and [b]bold[/b] stays as typed")
    app = Desk(root)
    async with app.run_test(size=SIZE) as pilot:
        win = await git_window(pilot, app, gitui.GitHistoryWindow, gitui.CM_GIT_HISTORY)
        await wait_for(pilot, lambda: len(rows(win)) == 2, timeout=GIT, what=f"the commits: {rows(win)}")
        assert rows(win)[0].endswith("The loop closes with [/$products] and [b]bold[/b] stays as typed")


# ---------------------------------------------------------------- turbodoo's flow and its scope
async def test_a_save_marks_the_explorer_then_esc_cancels_and_the_commit_shows_in_history(tmp_path):
    root = repo(tmp_path / "site")
    path = root / "index.tpl"
    app = Desk(root, (path,))
    async with app.run_test(size=SIZE) as pilot:
        await wait_for(pilot, lambda: len(app.editors()) == 1, what="the editor")
        window_ = app.editors()[0]
        window_.editor.insert("<p>pages</p>\n", window_.editor.document.end)
        window_.saved(write_source(path, window_.editor.text, expected=window_.stamp))  # File > Save, as an app does
        app.refresh_git_state()
        tree = app.explorer_tree()
        await wait_for(pilot, lambda: tree.git_files.get(path) == "M", timeout=GIT, what="the explorer's M")
        await wait_for(pilot, lambda: window_.editor.change_rows == {1: "add"}, timeout=GIT, what="the gutter")

        changes = await git_window(pilot, app, gitui.GitChangesWindow, gitui.CM_GIT_CHANGES)
        await bar_on(pilot, app, changes, "M index.tpl")
        await wait_for(pilot, lambda: changes.change is not None, what="the change under the bar")
        await pilot.press("space")  # stage it
        await wait_for(pilot, lambda: sh(root, "status", "--porcelain")[:2] == "M ", timeout=GIT, what="staged")

        await bar_on(pilot, app, changes, "M index.tpl")
        await pilot.press("ctrl+k")
        await wait_for(pilot, lambda: dialog_ready(app) and isinstance(dialog(app), gitui.CommitDialog),
                       timeout=GIT, what="the commit dialog")
        await wait_for(pilot, lambda: app.focused is dialog(app).message, what="the message focused")
        await pilot.press("escape")  # Esc in the message cancels
        await wait_for(pilot, lambda: dialog(app) is None, what="the dialog closed")
        await wait_for(pilot, lambda: settled(app), timeout=GIT, what="the action ended")
        assert sh(root, "log", "--format=%s") == "The home page\n"

        await bar_on(pilot, app, changes, "M index.tpl")
        await pilot.press("ctrl+k")
        await wait_for(pilot, lambda: dialog_ready(app) and isinstance(dialog(app), gitui.CommitDialog),
                       timeout=GIT, what="the commit dialog")
        await wait_for(pilot, lambda: app.focused is dialog(app).message, what="the message focused")
        await pilot.press(*"Pages")
        await pilot.press("ctrl+j")
        await wait_for(pilot, lambda: sh(root, "log", "-1", "--format=%s") == "Pages\n", timeout=GIT, what="the commit")

        history_ = await git_window(pilot, app, gitui.GitHistoryWindow, gitui.CM_GIT_HISTORY)
        await wait_for(pilot, lambda: history_.commits, timeout=GIT, what="the history")
        assert [c.subject for c in history_.commits if c.oid] == ["Pages", "The home page"]


async def test_git_features_leave_out_what_is_not_offered(tmp_path):
    root = repo(tmp_path / "site")
    (root / "index.tpl").write_bytes(b"oops\n")
    app = Desk(root, features=frozenset())
    async with app.run_test(size=SIZE) as pilot:
        # the Git menu: no branches, no remote, no blame
        assert app.git_commands() == [gitui.CM_GIT_CHANGES, gitui.CM_GIT_HISTORY, gitui.CM_GIT_COMMIT,
                                      gitui.CM_GIT_DIFF_FILE, gitui.CM_GIT_FILE_HISTORY]
        items = [i for i in app.git_menu_items() if isinstance(i, MenuItem)]
        assert {int(i.command) for i in items} == set(app.git_commands())
        await app.git_command(gitui.CM_GIT_BRANCHES)
        await app.git_command(gitui.CM_GIT_PULL)
        assert window(app, gitui.GitBranchesWindow) is None and window(app, gitui.GitLogWindow) is None

        changes = await git_window(pilot, app, gitui.GitChangesWindow, gitui.CM_GIT_CHANGES)
        assert "Del" not in changes.hint()
        offered = menu_commands(app.git_menu(changes))
        assert gitui.CM_GIT_STAGE in offered and gitui.CM_GIT_COMMIT in offered
        assert not offered & {gitui.CM_GIT_DISCARD, gitui.CM_GIT_AMEND, gitui.CM_GIT_STASH, gitui.CM_GIT_ABORT_MERGE,
                              gitui.CM_GIT_PULL, gitui.CM_GIT_PUSH, gitui.CM_GIT_FETCH}
        history_ = await git_window(pilot, app, gitui.GitHistoryWindow, gitui.CM_GIT_HISTORY)
        assert menu_commands(app.git_menu(history_)) == {gitui.CM_GIT_DIFF, gitui.CM_GIT_COPY}

        # Del on a change does nothing: no question, the file as it was
        app.raise_window(changes)
        await bar_on(pilot, app, changes, "M index.tpl")
        await pilot.press("delete")
        await wait_for(pilot, lambda: settled(app), timeout=GIT, what="the action ended")
        assert dialog(app) is None and text_of(root / "index.tpl") == b"oops\n"
        for action in ("discard", "stash", "push", "new_branch"):
            app.git_action(changes, action)
            await wait_for(pilot, lambda: settled(app), timeout=GIT, what=f"{action} ignored")
            assert dialog(app) is None, action
        assert window(app, gitui.GitLogWindow) is None and sh(root, "stash", "list") == ""

        # the commit dialog does not offer amend
        await pilot.press("ctrl+k")
        await wait_for(pilot, lambda: dialog_ready(app) and isinstance(dialog(app), gitui.CommitDialog),
                       timeout=GIT, what="the commit dialog")
        commit = dialog(app)
        assert (commit.AMEND, commit.STAGE_ALL, commit.flags.value) == (0, 1, 1)
        await pilot.press("escape")
        await wait_for(pilot, lambda: dialog(app) is None, what="the dialog closed")


def test_the_commands_are_in_turboframe_s_range_and_the_menu_in_spanish():
    commands = [v for k, v in vars(gitui).items() if k.startswith("CM_GIT_")]
    assert len(set(commands)) == len(commands) == 26
    assert all(c in FRAMEWORK_COMMANDS[12:38] for c in commands)
    assert set(gitui.COMMAND_FEATURES.values()) | set(gitui.ACTION_FEATURES.values()) == gitui.FEATURES
    i18n.use("es")
    assert gitui.GitChangesWindow(Path("."))._title == "Git: cambios"
    assert gitui.area_title("staged") == "Preparados (el próximo commit)"


async def test_git_command_says_whether_the_command_was_gits(tmp_path):
    """#53: git_command returned None; it says True for its commands (offered or not), False for another, as
    the other dispatchers, so that they chain with ``or``."""
    root = repo(tmp_path / "r")
    app = Desk(root, features=frozenset())  # no feature: the commands that need one are not offered
    async with app.run_test(size=(120, 34)) as pilot:
        await pilot.pause()
        assert await app.git_command(Command.QUIT) is False
        assert await app.git_command(gitui.CM_GIT_PUSH) is True  # Git's, not offered: nothing done
        assert await app.git_command(gitui.CM_GIT_CHANGES) is True
        await wait_for(pilot, lambda: window(app, gitui.GitChangesWindow) is not None, what="Changes")


async def test_an_lf_editor_read_again_after_git_keeps_lf_text(tmp_path):
    """A file git changed is read again the way its window reads (EditorWindow.LF: \\n text, the file's newline
    kept for the next save)."""
    from turboframe.ui.editor import EditorWindow

    class LfWindow(EditorWindow):
        LF = True

    root = repo(tmp_path / "r")
    path = root / "dos.txt"
    path.write_bytes(b"uno\r\n")
    app = Desk(root)
    async with app.run_test(size=(120, 34)) as pilot:
        await pilot.pause()
        window = LfWindow(LfWindow.read(path), number=5)
        app.insert_window(window)
        await pilot.pause()
        path.write_bytes(b"uno\r\ndos\r\n")  # what a pull wrote
        app.git_files_changed([path])
        assert window.editor.text == "uno\ndos\n" and window.newline == "\r\n" and not window.dirty
