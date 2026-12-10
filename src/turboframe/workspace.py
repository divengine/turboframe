# SPDX-License-Identifier: GPL-3.0-or-later
"""The files TurboFrame's components show: the computer's natively, the workspace's in a hosted session
(docs/multiuser-web.md, 10, "Use").

``path(text)`` is what a component makes a path with. Natively and in the local web mode it is ``pathlib.Path``
and nothing changes. In a hosted session it is a ``WorkspacePath``: a virtual path (``/notes/plan.md``, ``/`` the
workspace's root) whose operations go through the session's ``turboframe.vfs.RootedFS``. So the file dialog, the
explorer, find in files, the recent files and the editors open and save inside the workspace, and show virtual
paths; the real root never appears.

A ``WorkspacePath`` refuses to be a path of the computer: ``os.fspath`` (and so ``open``, ``os.*``, ``shutil``)
raises ``TypeError``. A component that forgot to go through this module fails, instead of reaching a real path
that happens to share the virtual path's name.

``start()`` is where components begin (the current folder natively, ``/`` hosted); ``real(p)`` gives a program the
real path of a workspace path (a snapshot, after the VFS's checks).
"""

from __future__ import annotations

import errno
import os
import shutil
import stat as stat_mod
from collections.abc import Iterator
from pathlib import Path, PurePosixPath
from types import SimpleNamespace
from typing import Any

from turboframe import hosting
from turboframe.i18n import _

__all__ = ["WorkspacePath", "copy", "count", "hosted", "normal", "path", "real", "rmtree", "shown", "start", "typed",
           "use", "vfs", "walk"]

_fs: Any = None  # the session's RootedFS, opened once (it holds the root's descriptor)
_fs_root: Path | None = None

_MODES = {"folder": stat_mod.S_IFDIR | 0o755, "file": stat_mod.S_IFREG | 0o644, "link": stat_mod.S_IFLNK | 0o777,
          "other": stat_mod.S_IFIFO | 0o600}


def vfs():
    """The hosted session's ``RootedFS``, or None natively. ``OSError`` when the context cannot be read."""
    global _fs, _fs_root
    try:
        context = hosting.current()
    except hosting.HostingError as exc:
        raise OSError(errno.EACCES, str(exc)) from None
    if context is None:
        return None
    root = Path(context.workspace.root)
    if _fs is None or _fs_root != root:
        if _fs is not None:
            _fs.close()
        _fs, _fs_root = context.workspace.fs(), root
    return _fs


def use(fs: Any = None) -> None:
    """Forget the cached workspace (tests, a new context); with ``fs``, use it."""
    global _fs, _fs_root
    if _fs is not None and _fs is not fs:
        _fs.close()
    _fs = fs
    _fs_root = None if fs is None else Path(fs.root)


def hosted() -> bool:
    """Components work on a hosted workspace (an unreadable context counts as hosted: refused, never the disk)."""
    return hosting.current_or_refused() is not None


class WorkspacePath(PurePosixPath):
    """A path in the hosted workspace; ``/`` is its root. Pure operations (``name``, ``parent``, ``/``,
    ``relative_to``...) are ``PurePosixPath``'s; the others go through the VFS."""

    __slots__ = ()

    # -------------------------------------------------------------- never a path of this computer
    def __fspath__(self) -> str:
        raise TypeError(f"{self}: a workspace path, not a path on this computer (turboframe.workspace)")

    # -------------------------------------------------------------- lexical
    def _virtual(self) -> str:
        text = str(self)
        return text if text.startswith("/") else "/" + text

    def resolve(self, strict: bool = False) -> WorkspacePath:
        from turboframe.vfs import normalize

        try:
            return WorkspacePath("/", *normalize(self._virtual()))
        except OSError:
            if strict:
                raise
            return WorkspacePath(self._virtual())

    def absolute(self) -> WorkspacePath:
        return self if self.is_absolute() else WorkspacePath("/", self)

    def expanduser(self) -> WorkspacePath:
        return self

    @classmethod
    def cwd(cls) -> WorkspacePath:
        return cls("/")

    # -------------------------------------------------------------- through the VFS
    @staticmethod
    def _fs():
        fs = vfs()
        if fs is None:
            raise OSError(errno.EACCES, _("not in a hosted session"))
        return fs

    def entry(self):
        """The VFS's ``Entry`` (``OSError`` when it is not there or refused)."""
        return self._fs().stat(self._virtual())

    def stat(self, *, follow_symlinks: bool = True) -> SimpleNamespace:
        """What ``os.stat`` gives that components read: mode (the kind only), size, times, link count."""
        entry = self.entry()
        seconds = entry.mtime_ns / 1e9
        return SimpleNamespace(st_mode=_MODES[entry.kind], st_size=entry.size, st_mtime=seconds,
                               st_mtime_ns=entry.mtime_ns, st_atime=seconds, st_ctime=seconds, st_nlink=entry.links)

    def lstat(self) -> SimpleNamespace:
        return self.stat()

    def _kind(self) -> str | None:
        try:
            return self.entry().kind
        except (OSError, ValueError):
            return None

    def exists(self, *, follow_symlinks: bool = True) -> bool:
        return self._kind() is not None

    def is_dir(self, *, follow_symlinks: bool = True) -> bool:
        return self._kind() == "folder"

    def is_file(self, *, follow_symlinks: bool = True) -> bool:
        return self._kind() == "file"

    def is_symlink(self) -> bool:
        return self._kind() == "link"

    def samefile(self, other: Any) -> bool:
        return isinstance(other, WorkspacePath) and self.resolve() == other.resolve() and self.exists()

    def iterdir(self) -> Iterator[WorkspacePath]:
        base = self.resolve()
        for entry in self._fs().list(base._virtual()):
            yield base / entry.name

    def read_bytes(self, limit: int | None = None) -> bytes:
        return self._fs().read_bytes(self._virtual(), limit=limit)

    def read_text(self, encoding: str | None = "utf-8", errors: str | None = "strict") -> str:
        return self.read_bytes().decode(encoding or "utf-8", errors or "strict")

    def write_bytes(self, data: bytes) -> int:
        self._fs().write_bytes(self._virtual(), data, overwrite=True)
        return len(data)

    def write_text(self, data: str, encoding: str | None = "utf-8", errors: str | None = "strict",
                   newline: str | None = None) -> int:
        return self.write_bytes(data.encode(encoding or "utf-8", errors or "strict"))

    def touch(self, exist_ok: bool = True) -> None:
        if self.exists():
            if not exist_ok:
                raise FileExistsError(errno.EEXIST, _("already exists"), str(self))
            return
        self._fs().write_bytes(self._virtual(), b"")

    def mkdir(self, mode: int = 0o777, parents: bool = False, exist_ok: bool = False) -> None:
        target = self.resolve()
        if target.is_dir():
            if exist_ok:
                return
            raise FileExistsError(errno.EEXIST, _("already exists"), str(target))
        if parents and target.parent != target and not target.parent.is_dir():
            target.parent.mkdir(parents=True, exist_ok=True)
        self._fs().mkdir(target._virtual())

    def rename(self, target: Any) -> WorkspacePath:
        target = path(target) if not isinstance(target, WorkspacePath) else target
        if not target.is_absolute():
            target = self.parent / target
        self._fs().move(self._virtual(), target._virtual())
        return target

    def replace(self, target: Any) -> WorkspacePath:
        return self.rename(target)

    def unlink(self, missing_ok: bool = False) -> None:
        if missing_ok and not self.exists():
            return
        if self.is_dir():
            raise IsADirectoryError(errno.EISDIR, _("a folder, not a file"), str(self))
        self._fs().delete(self._virtual())

    def rmdir(self) -> None:
        if not self.is_dir():
            raise NotADirectoryError(errno.ENOTDIR, _("not a folder"), str(self))
        self._fs().delete(self._virtual())

    def open(self, *args, **kwargs):
        raise TypeError(f"{self}: open workspace files with read_bytes and turboframe.files")


def path(value: Any = ".") -> Path | WorkspacePath:
    """A component's path: ``Path(value)`` natively; hosted, the virtual path (a relative one is from ``/``)."""
    if not hosted():
        return value if isinstance(value, Path) else Path(value)
    if isinstance(value, WorkspacePath):
        return value
    if isinstance(value, Path):  # a real path reached a hosted component: only one under the root means anything
        fs = vfs()
        try:
            return WorkspacePath(fs.virtual(value)) if fs is not None else WorkspacePath("/")
        except OSError:
            raise OSError(errno.EACCES, _("not in the workspace")) from None
    text = os.fspath(value) if not isinstance(value, str) else value
    if text in ("", "."):
        return WorkspacePath("/")
    return WorkspacePath("/", text).resolve() if not text.startswith("/") else WorkspacePath(text).resolve()


def start() -> Path | WorkspacePath:
    """Where components begin: the current folder natively, the workspace's root hosted."""
    return WorkspacePath("/") if hosted() else Path.cwd()


def real(value: Any) -> Path:
    """The real path of a component's path, for a program's argument: itself natively; hosted, the VFS's
    ``resolve`` (after it checked that no part is a link). A snapshot: read and write through the paths here."""
    if isinstance(value, WorkspacePath):
        return WorkspacePath._fs().resolve(value._virtual())
    return value if isinstance(value, Path) else Path(value)


def shown(value: Any) -> str:
    """How a path is shown: virtual in a hosted session, ``~`` for the home folder natively."""
    if isinstance(value, WorkspacePath):
        return str(value.resolve())
    text = str(value)
    home = str(Path.home())
    if text == home or text.startswith(home + os.sep):
        return "~" + text[len(home):]
    return text


def walk(root: Path | WorkspacePath, *, everything: bool = False
         ) -> Iterator[tuple[Path | WorkspacePath, list[str], list[str]]]:
    """``os.walk`` for both kinds: (folder, folder names, file names), top down; the caller may prune the folder
    names. A ``WorkspacePath`` is walked through the VFS: links are never entered, and they (and FIFOs,
    sockets, devices) are among the file names only with ``everything`` (natively ``os.walk`` lists them)."""
    if not isinstance(root, WorkspacePath):
        for folder, dirs, names in os.walk(root):
            yield Path(folder), dirs, names
        return
    pending = [root.resolve()]
    fs = WorkspacePath._fs()
    while pending:
        folder = pending.pop()
        try:
            entries = fs.list(folder._virtual())
        except OSError:
            continue
        dirs = [e.name for e in entries if e.kind == "folder"]
        names = [e.name for e in entries if e.kind != "folder" and (everything or e.kind == "file")]
        yield folder, dirs, names
        pending.extend(folder / d for d in reversed(dirs))


def typed(text: str, base: Path | WorkspacePath) -> Path | WorkspacePath:
    """A path the user typed, relative to ``base`` unless absolute (``~`` natively is the home folder)."""
    if isinstance(base, WorkspacePath) or hosted():
        target = WorkspacePath(text) if text.startswith("/") else path(base) / text
        return target.resolve()
    target = Path(text).expanduser()
    return target if target.is_absolute() else base / target


def normal(value: Path | WorkspacePath) -> Path | WorkspacePath:
    """``..`` and ``.`` resolved by the names (links followed where they exist, natively)."""
    if isinstance(value, WorkspacePath):
        return value.resolve()
    return Path(os.path.normpath(value.resolve() if value.exists() else Path(os.path.abspath(value))))


def count(folder: Path | WorkspacePath) -> int:
    """How many files and folders ``folder`` holds, at any depth."""
    if not isinstance(folder, WorkspacePath):
        return sum(1 for _entry in folder.rglob("*"))
    return sum(len(dirs) + len(names) for _folder, dirs, names in walk(folder, everything=True))


def copy(source: Path | WorkspacePath, target: Path | WorkspacePath) -> None:
    """Copy a file or a folder (natively links are copied as links; in a workspace they are left out)."""
    if not isinstance(source, WorkspacePath):
        if source.is_dir() and not source.is_symlink():
            shutil.copytree(source, target, symlinks=True)
        else:
            shutil.copy2(source, target, follow_symlinks=False)
        return
    if source.is_file():
        target.write_bytes(source.read_bytes())
        return
    if not source.is_dir():
        raise OSError(errno.EPERM, _("only files and folders are copied"), str(source))
    source = source.resolve()
    if any(len(names) != len(files) for (_f, _d, names), (_g, _e, files)
           in zip(walk(source, everything=True), walk(source))):
        raise OSError(errno.EPERM, _("it holds links or special files, which are not copied in a workspace"),
                      str(source))
    target.mkdir()
    for folder, dirs, names in walk(source):
        here = target / folder.relative_to(source)
        for name in dirs:
            (here / name).mkdir()
        for name in names:
            (here / name).write_bytes((folder / name).read_bytes())


def rmtree(folder: Path | WorkspacePath) -> None:
    """Delete a folder and what it holds (links themselves, never what they point to)."""
    if not isinstance(folder, WorkspacePath):
        shutil.rmtree(folder)
        return
    fs = WorkspacePath._fs()
    folder = folder.resolve()
    for entry in fs.list(folder._virtual()):
        child = folder / entry.name
        if entry.kind == "folder":
            rmtree(child)
        else:
            fs.delete(child._virtual())
    fs.delete(folder._virtual())
