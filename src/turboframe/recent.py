# SPDX-License-Identifier: GPL-3.0-or-later
# Adapted from divengine/divide, src/divide/recent.py, d37c227515120535e7e3dcf76d7c557d6693dc23;
# changes: a class over any store (load/save) instead of divide's config, its key, limit and kinds parameters;
# a store that cannot save keeps nothing and says nothing, as divide's config.set_value.
"""The folders and files opened lately, newest first, in the application's store.

``Recent(store)`` keeps, under the store's ``"recent"``, a list of paths per
kind (``{"folders": [...], "files": [...]}``): ``add`` puts a
path first (once, resolved), ``forget`` takes it out, ``entries`` reads those
still on disk. Only real paths are kept; one that no longer exists is left out
when the list is read. The store is any object with ``load() -> dict`` and
``save(dict)`` (``turboframe.config.JsonStore``).
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

__all__ = ["KINDS", "LIMIT", "Recent"]

LIMIT = 12
KINDS = ("folders", "files")
# what a path of each kind must still be on disk to be listed; another kind, only that it exists
_ON_DISK: dict[str, Callable[[Path], bool]] = {"folders": Path.is_dir, "files": Path.is_file}


class Recent:
    """The recent paths of ``kinds`` in ``store[key]``, at most ``limit`` of each."""

    def __init__(self, store: Any, key: str = "recent", *, limit: int = LIMIT,
                 kinds: tuple[str, ...] = KINDS) -> None:
        self.store = store
        self.key = key
        self.limit = limit
        self.kinds = tuple(kinds)

    def _check(self, kind: str) -> None:
        if kind not in self.kinds:
            raise ValueError(f"unknown kind {kind!r}: one of {self.kinds}")

    def stored(self) -> dict[str, list[str]]:
        """Every kind's list as kept, without what is not a path's text."""
        data = self.store.load().get(self.key)
        if not isinstance(data, dict):
            return {kind: [] for kind in self.kinds}
        lists = {kind: data.get(kind, []) for kind in self.kinds}
        return {kind: [p for p in found if isinstance(p, str)] if isinstance(found, list) else []
                for kind, found in lists.items()}

    def _keep(self, stored: dict[str, list[str]]) -> None:
        data = self.store.load()
        data[self.key] = stored
        try:
            self.store.save(data)
        except OSError:
            pass  # a read-only home: the list is not kept

    def entries(self, kind: str) -> list[Path]:
        """The ``kind`` (``"folders"``, ``"files"``) still on disk, newest first."""
        self._check(kind)
        test = _ON_DISK.get(kind, Path.exists)
        return [Path(p) for p in self.stored()[kind] if test(Path(p))]

    def add(self, kind: str, path: Path) -> None:
        """``path`` first in its list (and only once), resolved."""
        self._check(kind)
        stored = self.stored()
        text = str(Path(path).expanduser().resolve())
        stored[kind] = [text, *(p for p in stored[kind] if p != text)][:self.limit]
        self._keep(stored)

    def forget(self, kind: str, path: Path) -> None:
        """``path`` out of its list (as it is listed: ``entries`` gives it)."""
        self._check(kind)
        stored = self.stored()
        text = str(path)
        stored[kind] = [p for p in stored[kind] if p != text]
        self._keep(stored)
