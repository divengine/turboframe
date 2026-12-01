# SPDX-License-Identifier: GPL-3.0-or-later
# Adapted from divengine/divide, tests/test_git.py, 44f714b131395d3528155268cfb4ebc6fb877e01;
# changes: turboframe.git.
"""turboframe.git: what git prints, read; and git's commands on real repositories."""

import subprocess
import sys
from pathlib import Path

import pytest

from turboframe import git

pytestmark = pytest.mark.skipif(git.program() is None, reason="git is not installed")


def sh(root: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=root, check=True, capture_output=True, text=True).stdout


def repo(root: Path) -> Path:
    sh(root, "init", "-q", "-b", "main")
    sh(root, "config", "user.name", "Test")
    sh(root, "config", "user.email", "test@example.com")
    sh(root, "config", "commit.gpgsign", "false")
    return root


def commit_file(root: Path, name: str, text: str, message: str) -> None:
    (root / name).parent.mkdir(parents=True, exist_ok=True)
    (root / name).write_text(text, encoding="utf-8")
    sh(root, "add", name)
    sh(root, "commit", "-q", "-m", message)


# ------------------------------------------------------------------ reading
def test_status_lines_become_changes_in_their_areas():
    text = "\0".join([
        "# branch.oid 1234567890abcdef", "# branch.head main", "# branch.upstream origin/main", "# branch.ab +2 -1",
        "1 M. N... 100644 100644 100644 aaa bbb staged.tpl",
        "1 .M N... 100644 100644 100644 aaa bbb changed.tpl",
        "1 MM N... 100644 100644 100644 aaa bbb both.tpl",
        "2 R. N... 100644 100644 100644 aaa bbb R100 new name.tpl", "old name.tpl",
        "u UU N... 100644 100644 100644 100644 aaa bbb ccc fight.tpl",
        "? fresh/file.tpl", "",
    ])
    status = git.parse_status(text)
    assert (status.branch, status.oid, status.upstream, status.ahead, status.behind) == (
        "main", "1234567890abcdef", "origin/main", 2, 1)
    assert status.area("staged") == [git.Change("staged", "staged.tpl", "M"), git.Change("staged", "both.tpl", "M"),
                                     git.Change("staged", "new name.tpl", "R", "old name.tpl")]
    assert status.area("changes") == [git.Change("changes", "changed.tpl", "M"), git.Change("changes", "both.tpl", "M")]
    assert status.area("conflicts") == [git.Change("conflicts", "fight.tpl", "U")]
    assert status.area("untracked") == [git.Change("untracked", "fresh/file.tpl", "?")]


def test_a_new_repository_and_a_detached_head():
    assert git.parse_status("# branch.oid (initial)\0# branch.head main\0").oid == ""
    detached = git.parse_status("# branch.oid abc\0# branch.head (detached)\0")
    assert detached.detached and detached.clean


def test_the_log_keeps_the_graph_and_its_connecting_rows():
    text = "\n".join([
        f"*   {git.REC}" + git.SEP.join(["a" * 40, "aaaaaaa", "b" * 40 + " " + "c" * 40, "Ana", "ana@x", "100",
                                         "HEAD -> main, origin/main, tag: v1", "Merge branch 'x'"]),
        "|\\  ",
        f"| * {git.REC}" + git.SEP.join(["c" * 40, "ccccccc", "b" * 40, "Bo", "bo@x", "90", "", "On x"]),
        "|/  ",
    ])
    rows = git.parse_log(text)
    assert [r.graph for r in rows] == ["*", "|\\", "| *", "|/"]
    merge, link, side, _end = rows
    assert merge.short == "aaaaaaa" and len(merge.parents) == 2 and merge.time == 100
    assert merge.refs == ("HEAD -> main", "origin/main", "tag: v1")
    assert merge.subject == "Merge branch 'x'"
    assert link.oid == "" and side.author == "Bo" and side.refs == ()


def test_diff_lines_are_told_apart_by_the_hunk_counts():
    text = "\n".join([
        "diff --git a/a.tpl b/a.tpl", "index 1..2 100644", "--- a/a.tpl", "+++ b/a.tpl",
        "@@ -1,3 +1,3 @@ title", " same", "--- a line that was '-- x'", "+new", " same", "\\ No newline at end of file",
        "diff --git a/b.tpl b/b.tpl", "@@ -5 +5 @@", "-old", "+new",
    ])
    assert git.diff_kinds(text) == ["meta", "meta", "meta", "meta", "hunk", "", "del", "add", "", "meta",
                                    "meta", "hunk", "del", "add"]


def test_branch_rows():
    line = git.SEP.join(["*", "refs/heads/main", "main", "origin/main", "ahead 1", "abc1234", "100", "Hi", ""])
    remote = git.SEP.join([" ", "refs/remotes/origin/main", "origin/main", "", "", "abc1234", "100", "Hi", ""])
    head = git.SEP.join([" ", "refs/remotes/origin/HEAD", "origin", "", "", "abc1234", "100", "Hi", "refs/remotes/origin/main"])
    rows = git.parse_branches("\n".join([line, remote, head]))
    assert rows == [git.Branch("main", False, True, "origin/main", "ahead 1", "abc1234", 100, "Hi"),
                    git.Branch("origin/main", True, False, "", "", "abc1234", 100, "Hi")]


@pytest.mark.parametrize("name, ok", [
    ("feature/login", True), ("fix-12", True), ("", False), ("-x", False), ("a..b", False), ("a b", False),
    ("a.lock", False), ("a/", False), (".hidden", False), ("a/.b", False), ("a~1", False), ("a:b", False), ("@", False),
])
def test_branch_names(name, ok):
    assert git.valid_branch_name(name) is ok


def test_the_repository_is_found_from_inside_it(tmp_path):
    root = repo(tmp_path)
    (root / "a" / "b").mkdir(parents=True)
    assert git.find_root(root / "a" / "b") == root.resolve()
    assert git.find_root(tmp_path.parent) is None or git.find_root(tmp_path.parent) != root


# ------------------------------------------------------------------ git's commands
async def test_stage_commit_and_history(tmp_path):
    root = repo(tmp_path)
    assert await git.log(root) == []
    (root / "index.tpl").write_text("Hello\n", encoding="utf-8")
    status = await git.status(root)
    assert status.oid == "" and status.area("untracked") == [git.Change("untracked", "index.tpl", "?")]
    diff = await git.diff_of(root, status.changes[0])
    assert "+Hello" in diff and "@@ -0,0 +1,1 @@" in diff

    await git.stage(root, ["index.tpl"])
    assert (await git.status(root)).area("staged") == [git.Change("staged", "index.tpl", "A")]
    await git.unstage(root, ["index.tpl"])  # before the first commit: there is no HEAD to restore from
    assert (await git.status(root)).area("untracked")
    await git.stage(root, ["index.tpl"])

    result = await git.commit(root, "First page\n\nWith a body.")
    assert result.ok, result.output
    status = await git.status(root)
    assert status.clean and status.branch == "main" and status.oid
    rows = await git.log(root)
    assert [r.subject for r in rows] == ["First page"]
    assert "HEAD -> main" in rows[0].refs
    info = await git.details(root, rows[0].oid)
    assert info.message == "First page\n\nWith a body."
    assert info.files == [("A", "index.tpl")]
    assert "+Hello" in await git.diff_of_commit(root, rows[0].oid)


async def test_changes_diff_and_discard(tmp_path):
    root = repo(tmp_path)
    commit_file(root, "a.tpl", "one\ntwo\n", "a")
    (root / "a.tpl").write_text("one\nTWO\n", encoding="utf-8")
    (root / "junk.txt").write_text("x", encoding="utf-8")
    status = await git.status(root)
    change = status.area("changes")[0]
    diff = await git.diff_of(root, change)
    assert git.diff_kinds(diff).count("add") == 1 and "-two" in diff and "+TWO" in diff
    await git.discard(root, change)
    await git.discard(root, status.area("untracked")[0])
    assert (await git.status(root)).clean
    assert (root / "a.tpl").read_text(encoding="utf-8") == "one\ntwo\n"


async def test_amend_keeps_one_commit(tmp_path):
    root = repo(tmp_path)
    commit_file(root, "a.tpl", "1", "first")
    (root / "b.tpl").write_text("2", encoding="utf-8")
    await git.stage(root, ["b.tpl"])
    assert await git.last_message(root) == "first"
    assert (await git.commit(root, "first, with b", amend=True)).ok
    rows = await git.log(root)
    assert [r.subject for r in rows] == ["first, with b"]
    assert sorted(p for _c, p in (await git.details(root, rows[0].oid)).files) == ["a.tpl", "b.tpl"]


async def test_branches_switch_create_delete(tmp_path):
    root = repo(tmp_path)
    commit_file(root, "a.tpl", "1", "first")
    await git.create_branch(root, "feature/x")
    assert (await git.status(root)).branch == "feature/x"
    commit_file(root, "b.tpl", "2", "on x")
    names = {b.name: b for b in await git.branches(root)}
    assert set(names) == {"main", "feature/x"} and names["feature/x"].current
    await git.switch(root, names["main"])
    assert (await git.status(root)).branch == "main"
    with pytest.raises(git.GitError, match="not fully merged"):
        await git.delete_branch(root, "feature/x")
    await git.delete_branch(root, "feature/x", force=True)
    assert [b.name for b in await git.branches(root)] == ["main"]
    graph = await git.log(root)
    assert graph[0].graph.startswith("*")


async def test_push_pull_and_a_remote_branch(tmp_path):
    origin = tmp_path / "origin.git"
    sh(tmp_path, "init", "-q", "--bare", "-b", "main", str(origin))
    (tmp_path / "one").mkdir()
    one = repo(tmp_path / "one")
    commit_file(one, "a.tpl", "1", "first")
    sh(one, "remote", "add", "origin", str(origin))
    lines: list[str] = []
    result = await git.push(one, await git.status(one), on_line=lines.append)
    assert result.ok, result.output
    status = await git.status(one)
    assert status.upstream == "origin/main" and status.ahead == 0  # the first push set it up

    (tmp_path / "two").mkdir()
    sh(tmp_path, "clone", "-q", str(origin), "two")
    two = tmp_path / "two"
    sh(two, "config", "user.name", "Two")
    sh(two, "config", "user.email", "two@example.com")
    sh(two, "switch", "-q", "-c", "topic")
    commit_file(two, "t.tpl", "t", "topic work")
    sh(two, "push", "-q", "-u", "origin", "topic")
    commit_file(one, "b.tpl", "2", "second")
    assert (await git.push(one, await git.status(one))).ok

    assert (await git.fetch(two)).ok
    remote = next(b for b in await git.branches(two) if b.name == "origin/main")
    await git.switch(two, remote)  # main exists: switch to it
    assert (await git.status(two)).behind == 1
    assert (await git.pull(two)).ok
    assert (two / "b.tpl").exists()

    assert (await git.fetch(one)).ok
    topic = next(b for b in await git.branches(one) if b.name == "origin/topic")
    await git.switch(one, topic)  # no local topic yet: one that tracks it
    status = await git.status(one)
    assert status.branch == "topic" and status.upstream == "origin/topic"


def test_marks_for_the_project_window(tmp_path):
    root = tmp_path
    status = git.parse_status("\0".join([
        "1 M. N... 100644 100644 100644 a b parts/nav.tpl",
        "1 .M N... 100644 100644 100644 a b parts/nav.tpl",  # staged and changed again: the working tree's
        "u UU N... 100644 100644 100644 100644 a b c fight.tpl",
        "? parts/deep/new.tpl", "! vendor/", "",
    ]))
    files, folders, ignored = git.marks(status, root)
    assert files == {root / "parts/nav.tpl": "M", root / "fight.tpl": "U", root / "parts/deep/new.tpl": "?"}
    assert folders == {root / "parts", root / "parts/deep"}
    assert ignored == {root / "vendor"}


async def test_status_with_the_ignored(tmp_path):
    root = repo(tmp_path)
    (root / ".gitignore").write_text("vendor/\n*.log\n", encoding="utf-8")
    (root / "vendor" / "x").mkdir(parents=True)
    (root / "vendor" / "x" / "a.php").write_text("a", encoding="utf-8")
    (root / "debug.log").write_text("a", encoding="utf-8")
    assert (await git.status(root)).ignored == []
    assert sorted((await git.status(root, ignored=True)).ignored) == ["debug.log", "vendor/"]


def test_line_changes_against_the_last_commit():
    old = "a\nb\nc\nd\n"
    assert git.line_changes(old, old) == {}
    assert git.line_changes(old, "a\nB\nc\nd\n") == {1: "mod"}
    assert git.line_changes(old, "a\nb\nnew\nc\nd\n") == {2: "add"}
    assert git.line_changes(old, "a\nd\n") == {1: "del"}
    assert git.line_changes(old, "a\nb\nc\n") == {2: "del"}
    assert git.line_changes("x\n", "X\ny\n") == {0: "mod", 1: "add"}  # the end removed: on the last row
    assert git.line_changes(old, "") == {}


async def test_the_file_as_the_last_commit_has_it(tmp_path):
    root = repo(tmp_path)
    commit_file(root, "a.tpl", "one\ntwo\n", "a")
    assert await git.head_text(root, "a.tpl") == "one\ntwo\n"
    assert await git.head_text(root, "missing.tpl") is None


async def test_blame_says_who_changed_each_line(tmp_path):
    root = repo(tmp_path)
    commit_file(root, "a.tpl", "one\ntwo\n", "first")
    sh(root, "config", "user.name", "Other")
    commit_file(root, "a.tpl", "one\nTWO\n", "second")
    rows = await git.blame(root, "a.tpl")
    assert [(r.text, r.author, r.summary) for r in rows] == [("one", "Test", "first"), ("TWO", "Other", "second")]
    assert all(r.committed and r.time for r in rows)
    unsaved = await git.blame(root, "a.tpl", contents="one\nTWO\nthree\n")  # an editor's text
    assert unsaved[2].text == "three" and not unsaved[2].committed


async def test_a_merge_with_a_conflict_and_its_abort(tmp_path):
    root = repo(tmp_path)
    commit_file(root, "a.tpl", "title\n", "first")
    sh(root, "switch", "-q", "-c", "other")
    commit_file(root, "a.tpl", "their title\n", "theirs")
    sh(root, "switch", "-q", "main")
    commit_file(root, "a.tpl", "our title\n", "ours")
    result = await git.merge(root, "other")
    assert not result.ok and "CONFLICT" in result.output
    assert await git.merging(root)
    assert "Merge branch 'other'" in await git.merge_message(root)
    status = await git.status(root)
    assert status.area("conflicts") == [git.Change("conflicts", "a.tpl", "U")]
    text = (root / "a.tpl").read_text(encoding="utf-8")
    assert git.conflict_kinds(text) == ["meta", "mod", "meta", "add", "meta"]
    await git.abort_merge(root)
    assert not await git.merging(root) and (await git.status(root)).clean


async def test_a_clean_merge(tmp_path):
    root = repo(tmp_path)
    commit_file(root, "a.tpl", "a", "first")
    sh(root, "switch", "-q", "-c", "other")
    commit_file(root, "b.tpl", "b", "b")
    sh(root, "switch", "-q", "main")
    assert (await git.merge(root, "other")).ok
    assert (root / "b.tpl").exists() and not await git.merging(root)


async def test_stash_and_bring_it_back(tmp_path):
    root = repo(tmp_path)
    commit_file(root, "a.tpl", "a\n", "first")
    (root / "a.tpl").write_text("changed\n", encoding="utf-8")
    (root / "new.tpl").write_text("new\n", encoding="utf-8")
    await git.stash(root, "half done")
    assert (await git.status(root)).clean
    rows = await git.stashes(root)
    assert [(s.ref, s.message) for s in rows] == [("stash@{0}", "On main: half done")]
    assert [c.subject for c in await git.log(root) if c.oid] == ["first"]  # a stash is not history
    await git.unstash(root, "stash@{0}", keep=True)
    assert (root / "new.tpl").exists() and len(await git.stashes(root)) == 1
    sh(root, "checkout", "--", ".")
    (root / "new.tpl").unlink()
    await git.unstash(root, "stash@{0}")
    assert (root / "a.tpl").read_text(encoding="utf-8") == "changed\n" and await git.stashes(root) == []
    await git.stash(root)
    await git.drop_stash(root, "stash@{0}")
    assert await git.stashes(root) == []


def test_a_diff_as_files_hunks_and_numbered_lines():
    text = "\n".join([
        "commit abc", "Author: A", "", "    Message", "",
        "diff --git a/a.tpl b/a.tpl", "index 1..2 100644", "--- a/a.tpl", "+++ b/a.tpl",
        "@@ -10,4 +10,3 @@ <main>", " same", "-old one", "-old two", "+new one", " same", "\\ No newline at end of file",
        "diff --git a/new.tpl b/new.tpl", "new file mode 100644", "--- /dev/null", "+++ b/new.tpl", "@@ -0,0 +1 @@", "+hello",
        "diff --git a/x.png b/x.png", "Binary files a/x.png and b/x.png differ",
        "diff --git a/old.tpl b/moved.tpl", "similarity index 100%", "rename from old.tpl", "rename to moved.tpl",
    ])
    diff = git.parse_diff(text)
    assert diff.preamble == ["commit abc", "Author: A", "", "    Message", ""]
    first, new, binary, moved = diff.files
    assert (first.path, first.status, first.added, first.removed) == ("a.tpl", "modified", 1, 2)
    hunk = first.hunks[0]
    assert hunk.header == "<main>" and (hunk.old_start, hunk.new_start) == (10, 10)
    assert [(l.kind, l.text, l.old, l.new) for l in hunk.lines] == [
        (" ", "same", 10, 10), ("-", "old one", 11, None), ("-", "old two", 12, None), ("+", "new one", None, 11),
        (" ", "same", 13, 12), ("\\", "No newline at end of file", None, None)]
    assert git.pairs(hunk) == [(hunk.lines[0], hunk.lines[0]), (hunk.lines[1], hunk.lines[3]),
                               (hunk.lines[2], None), (hunk.lines[4], hunk.lines[4])]
    assert (new.status, new.added, new.hunks[0].lines[0].new) == ("added", 1, 1)
    assert binary.status == "binary" and moved.status == "renamed" and (moved.old_path, moved.path) == ("old.tpl", "moved.tpl")


def test_the_words_that_changed_in_a_line():
    old_spans, new_spans = git.changed_spans('<h1>{$title}</h1>', '<h1 class="t">{$title}</h1>')
    assert old_spans == [] and new_spans == [(3, 13)]
    assert git.changed_spans("price: 10", "price: 12") == ([(7, 9)], [(7, 9)])


# ------------------------------------------- git's whole process group ends with it (turboframe.process)
def _alive(pid: int) -> bool:
    import os
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    if not os.path.isdir("/proc/self"):  # no /proc (macOS): ps says whether it is a zombie
        state = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True).stdout.strip()
        return bool(state) and not state.startswith("Z")
    try:  # a zombie is dead too: it only waits for its parent to read it
        with open(f"/proc/{pid}/stat", encoding="utf-8") as stat:
            return stat.read().split(")")[-1].split()[0] != "Z"
    except FileNotFoundError:  # it ended between the two looks
        return False


def _slow_alias(root: Path) -> Path:
    """`git slow`: a shell alias that starts a sleep of its own (a grandchild of the application, as ssh is for a
    push), writes its pid and waits for it."""
    repo(root)
    pidfile = root / "child.pid"
    sh(root, "config", "alias.slow", f"!sleep 30 & echo $! > '{pidfile}.part' && mv '{pidfile}.part' '{pidfile}'; wait")
    return pidfile


async def _child_pid(pidfile: Path) -> int:
    import asyncio
    for _ in range(500):
        if pidfile.exists() and pidfile.read_text(encoding="utf-8").strip():
            return int(pidfile.read_text(encoding="utf-8"))
        await asyncio.sleep(0.01)
    raise AssertionError("the alias wrote no pid")


async def _gone(pid: int) -> bool:
    import asyncio
    for _ in range(500):
        if not _alive(pid):
            return True
        await asyncio.sleep(0.01)
    return False


@pytest.mark.skipif(sys.platform == "win32", reason="process groups are POSIX's")
async def test_a_timed_out_git_ends_its_whole_group_and_stays_a_timeout(tmp_path):
    import time
    pidfile = _slow_alias(tmp_path)
    began = time.monotonic()
    with pytest.raises(TimeoutError):  # not GitError ("git could not start"): TimeoutError is an OSError
        await git.run(["slow"], tmp_path, timeout=2)
    # killing git alone would leave the sleep holding git's output open until its own 30 s end
    assert time.monotonic() - began < 15, "the run waited for the alias's sleep: its group was not ended"
    pid = await _child_pid(pidfile)
    assert await _gone(pid), "the alias's sleep outlived the timed-out git"


@pytest.mark.skipif(sys.platform == "win32", reason="process groups are POSIX's")
async def test_a_cancelled_git_ends_its_whole_group(tmp_path):
    import asyncio
    pidfile = _slow_alias(tmp_path)
    task = asyncio.ensure_future(git.run(["slow"], tmp_path, timeout=60))
    pid = await _child_pid(pidfile)
    assert _alive(pid)
    import time
    began = time.monotonic()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    # killing git alone would leave the sleep holding git's output open until its own 30 s end
    assert time.monotonic() - began < 15, "the cancel waited for the alias's sleep: its group was not ended"
    assert await _gone(pid), "the alias's sleep outlived the cancelled git"
