# SPDX-License-Identifier: GPL-3.0-or-later
# Adapted from divengine/divide, tests/test_fswatch.py (the watcher's tests), 568f7901ea9329b5f1e4e8fdd991842926719ba9;
# changes: turboframe.watch; the project window's tests stay with divide's project tree; the tests that need
# watchdog are skipped without it.
"""Changes made outside the application, through the system's own notifications (watchdog).

The tests use the real native observer of the platform they run on (inotify, FSEvents,
ReadDirectoryChangesW): nothing is polled, and nothing is faked except where a refusal is needed.
"""

import importlib.util
import os
import shutil
import sys
import threading
import time
from pathlib import Path

import pytest

from turboframe.watch import Batch, FolderWatcher

needs_watchdog = pytest.mark.skipif(importlib.util.find_spec("watchdog") is None,
                                    reason="watchdog is not installed (the watch extra)")

WAIT = 5.0  # seconds a notification may take on a loaded CI machine


class Collector:
    def __init__(self) -> None:
        self.batches: list[Batch] = []
        self.errors: list[tuple[Path, str]] = []
        self.lock = threading.Lock()

    def change(self, batch: Batch) -> None:
        with self.lock:
            self.batches.append(batch)

    def error(self, folder: Path, why: str) -> None:
        self.errors.append((folder, why))

    def folders(self) -> set[Path]:
        with self.lock:
            return set().union(*(b.folders for b in self.batches)) if self.batches else set()

    def wait_for(self, condition, timeout: float = WAIT) -> bool:
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            if condition():
                return True
            time.sleep(0.02)
        return condition()


@pytest.fixture
def tree(tmp_path):
    root = tmp_path / "p"
    for folder in ("a", "b", "a/deep"):
        (root / folder).mkdir(parents=True)
    (root / "a" / "x.txt").write_text("x")
    return root.resolve()


@pytest.fixture
def watching():
    made = []

    def make(folders, **kwargs):
        seen = Collector()
        watcher = FolderWatcher(seen.change, seen.error, **kwargs)
        watcher.set_folders(folders)
        made.append(watcher)
        time.sleep(0.15)  # the native watch is in place (FSEvents takes a moment)
        return watcher, seen

    yield make
    for watcher in made:
        watcher.stop()


@needs_watchdog
def test_created_deleted_and_renamed_entries_affect_their_folder(tree, watching):
    watcher, seen = watching([tree, tree / "a"])
    (tree / "new.txt").write_text("n")
    assert seen.wait_for(lambda: tree in seen.folders())
    seen.batches.clear()
    (tree / "a" / "x.txt").rename(tree / "a" / "y.txt")
    assert seen.wait_for(lambda: tree / "a" in seen.folders())
    seen.batches.clear()
    (tree / "new.txt").unlink()
    assert seen.wait_for(lambda: tree in seen.folders())


@needs_watchdog
def test_a_move_affects_both_folders(tree, watching):
    watcher, seen = watching([tree / "a", tree / "b"])
    os.replace(tree / "a" / "x.txt", tree / "b" / "x.txt")
    assert seen.wait_for(lambda: {tree / "a", tree / "b"} <= seen.folders())


@needs_watchdog
def test_folders_are_watched_alone_not_recursively(tree, watching):
    watcher, seen = watching([tree])
    (tree / "a" / "deep" / "inside.txt").write_text("i")  # two levels down: not watched
    (tree / "a" / "z.txt").write_text("z")  # one level down: a's own entry, not the root's
    time.sleep(1.0)
    if sys.platform == "darwin":  # FSEvents may call the root's own entry "a" changed: still only the root
        assert seen.folders() <= {tree}
    else:
        assert seen.batches == []
    seen.batches.clear()
    (tree / "c").mkdir()
    assert seen.wait_for(lambda: tree in seen.folders())
    assert seen.folders() <= {tree}  # never a folder that is not watched


@needs_watchdog
def test_contents_changing_is_not_a_change_of_the_folder(tree, watching):
    watcher, seen = watching([tree / "a"])
    with open(tree / "a" / "x.txt", "a") as f:
        f.write("more")
    time.sleep(1.0)
    if sys.platform == "darwin":  # FSEvents may report a recently created file as created again
        assert seen.folders() <= {tree / "a"}  # at most its own folder: one listing, compared, no refresh
    else:
        assert seen.batches == []


@needs_watchdog
def test_a_burst_is_one_batch_without_repeats(tree, watching):
    watcher, seen = watching([tree / "a"], delay=0.3)
    for i in range(300):
        (tree / "a" / f"f{i}.txt").write_text("")
    assert seen.wait_for(lambda: seen.batches)
    time.sleep(0.6)
    assert 1 <= len(seen.batches) <= 3 and all(b.folders == frozenset({tree / "a"}) for b in seen.batches)
    # Windows' ReadDirectoryChangesW merges events in a busy folder: fewer arrive, the batch is the same
    assert watcher.events >= (1 if sys.platform == "win32" else 300)


@needs_watchdog
def test_a_storm_over_many_folders_is_bounded(tree, watching):
    folders = []
    for i in range(12):
        (tree / f"d{i}").mkdir()
        folders.append(tree / f"d{i}")
    watcher, seen = watching(folders, max_pending=4)
    for folder in folders:
        (folder / "f").write_text("")
    assert seen.wait_for(lambda: any(b.everything for b in seen.batches))
    batch = next(b for b in seen.batches if b.everything)
    assert batch.folders == frozenset(folders)  # everything watched: no more than that


@needs_watchdog
def test_the_watched_set_follows_and_old_batches_go_stale(tree, watching):
    watcher, seen = watching([tree, tree / "a"])
    (tree / "a" / "n.txt").write_text("")
    assert seen.wait_for(lambda: seen.batches)
    old = seen.batches[-1]
    assert watcher.is_current(old)
    watcher.set_folders([tree])
    assert watcher.folders == {tree} and not watcher.is_current(old)
    seen.batches.clear()
    (tree / "a" / "m.txt").write_text("")
    time.sleep(1.0)
    assert seen.batches == []


@needs_watchdog
def test_a_watched_folder_deleted(tree, watching):
    watcher, seen = watching([tree, tree / "a"])
    shutil.rmtree(tree / "a")
    assert seen.wait_for(lambda: tree in seen.folders())
    watcher.set_folders([tree])  # the tree drops it
    assert watcher.folders == {tree}


def test_refusals_are_said_once_and_the_rest_is_watched(tree, watching):
    class Refusing:
        daemon = True

        def start(self): pass

        def schedule(self, handler, path, recursive=False):
            if path.endswith("b"):
                raise OSError(28, "inotify watch limit reached")
            return object()

        def unschedule(self, watch): pass

        def unschedule_all(self): pass

        def stop(self): pass

        def join(self, timeout=None): pass

    watcher, seen = watching([tree / "a", tree / "b"], observer_factory=Refusing)
    assert watcher.folders == {tree / "a"} and [f for f, _ in seen.errors] == [tree / "b"]
    watcher.set_folders([tree / "a", tree / "b"])  # not tried again, not said again
    assert len(seen.errors) == 1


@needs_watchdog
def test_more_folders_than_the_limit(tree, watching):
    watcher, seen = watching([tree, tree / "a", tree / "b"], max_watched=2)
    assert watcher.folders == {tree, tree / "a"} and seen.errors[0][0] == tree / "b"


def observer_threads() -> list:
    from watchdog.utils import BaseThread
    return [t for t in threading.enumerate() if isinstance(t, BaseThread) and t.is_alive()]


@needs_watchdog
def test_stop_ends_everything(tree):
    seen = Collector()
    watcher = FolderWatcher(seen.change, seen.error, delay=0.5)
    watcher.set_folders([tree, tree / "a", tree / "b"])
    time.sleep(0.15)
    assert observer_threads()
    (tree / "late.txt").write_text("")  # a batch waits...
    time.sleep(0.1)
    watcher.stop()  # ...and is forgotten
    time.sleep(0.8)
    assert seen.batches == [] and watcher.folders == set()
    assert observer_threads() == []
    watcher.set_folders([tree])  # a stopped watcher stays stopped
    assert watcher.folders == set()


@needs_watchdog
def test_setting_the_same_folders_keeps_a_gathered_batch_current(tree, watching):
    watcher, seen = watching([tree, tree / "a"], delay=1.0)
    generation = watcher.generation
    (tree / "a" / "pending.txt").write_text("")
    time.sleep(0.3)  # the batch is being gathered...
    watcher.set_folders([tree, tree / "a"])  # ...and the tree asks for the same folders again
    watcher.set_folders([tree / "a", tree])  # (in another order: the same set)
    assert watcher.generation == generation
    assert seen.wait_for(lambda: seen.batches)
    assert watcher.is_current(seen.batches[-1])  # delivered, and not thrown away as stale
    watcher.set_folders([tree])  # a real change...
    assert watcher.generation == generation + 1 and not watcher.is_current(seen.batches[-1])  # ...makes it stale
    watcher.stop()
    assert not watcher.is_current(Batch(watcher.generation, frozenset({tree})))


def test_a_refused_folder_asked_again_changes_nothing(tree, watching):
    class Refusing:
        daemon = True

        def start(self): pass

        def schedule(self, handler, path, recursive=False):
            if path.endswith("b"):
                raise OSError(28, "limit")
            return object()

        def unschedule(self, watch): pass

        def unschedule_all(self): pass

        def stop(self): pass

        def join(self, timeout=None): pass

    watcher, seen = watching([tree / "a", tree / "b"], observer_factory=Refusing)
    generation = watcher.generation
