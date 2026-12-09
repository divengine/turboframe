# SPDX-License-Identifier: GPL-3.0-or-later
"""A workspace's files under one root, named by virtual paths: ``/`` is the root and nothing outside it can be
named (docs/multiuser-web.md, 10).

``RootedFS(root)`` lists, reads, writes, makes, moves and deletes inside ``root``. A path is always ``/``-separated
and absolute from the root (``/notes/plan.md``); ``..`` never climbs above ``/``. The rules, against a tree that
may change while an operation runs:

- Refused names: control characters, ``\\``, ``:`` (drives, Windows' alternate streams), a UNC or device prefix,
  Windows' device names (``CON``, ``NUL``, ``COM1``... with or without an extension, everywhere, for portability),
  a name ending in a dot or a space, a name over 255 bytes, a path over 4096.
- Symbolic links, junctions and other reparse points are never followed, inside the root or not: listed as
  ``link`` and refused on use (deleting one removes the link only). FIFOs, sockets and devices are ``other``.
- A regular file with more than one hard link is refused by default (``hard_links="refuse"``): its other name may
  be outside the root. Saves replace the file (a new one renamed over the name), so they never write through a
  hard link.
- Crossing into another file system below the root is refused by default (``cross_mounts="refuse"``).
- POSIX: every operation walks from a descriptor of the root, one component at a time, with ``O_NOFOLLOW``; no
  path string is resolved by the kernel past a held descriptor, so a link swapped in after a check is not
  followed. Windows: each folder of the path is opened without following reparse points and held, without
  delete sharing, for the operation, so it cannot be renamed or replaced meanwhile; files are opened the same way
  and checked on their handle.

Errors are ``VfsError`` (an ``OSError``) and name the virtual path only, never the real root.
"""

from __future__ import annotations

import errno
import os
import secrets
import stat
import sys
from collections.abc import Iterator
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace

from turboframe.files import Stamp
from turboframe.i18n import _

__all__ = ["Entry", "MAX_NAME", "MAX_PATH", "RootedFS", "VfsChanged", "VfsError", "normalize"]

MAX_NAME = 255  # bytes of one name, in UTF-8
MAX_PATH = 4096  # characters of a virtual path
WINDOWS = sys.platform == "win32"
_DEVICES = ({"CON", "PRN", "AUX", "NUL", "CONIN$", "CONOUT$"}
            | {f"{port}{n}" for port in ("COM", "LPT")  # digits, and superscript 1, 2, 3
               for n in [*"123456789", *map(chr, (0xB9, 0xB2, 0xB3))]})
_SAVE = ".tfsave"


class VfsError(OSError):
    """An operation the workspace refuses or cannot do; the message names the virtual path only."""

    def __init__(self, code: int, message: str, path: str = "") -> None:
        super().__init__(code, message)
        self.virtual = path

    def __str__(self) -> str:
        return f"{self.virtual}: {self.strerror}" if self.virtual else str(self.strerror)


class VfsChanged(VfsError):
    """The file changed on disk since it was read or last saved."""


@dataclass(frozen=True)
class Entry:
    """One name in a folder: ``kind`` is ``file``, ``folder``, ``link`` or ``other`` (a FIFO, a socket, a device)."""

    name: str
    path: str
    kind: str
    size: int
    mtime_ns: int
    links: int = 1

    @property
    def stamp(self) -> Stamp:
        return Stamp(self.mtime_ns, self.size)


def _refuse(path: str, message: str, code: int = errno.EINVAL) -> VfsError:
    return VfsError(code, message, path)


def _check_name(name: str, path: str) -> None:
    if any(ord(c) < 32 or ord(c) == 127 for c in name):
        raise _refuse(path, _("a name with control characters"))
    if "\\" in name or ":" in name:
        raise _refuse(path, _("'\\' and ':' are not allowed in a name"))
    if name.endswith((".", " ")):
        raise _refuse(path, _("a name cannot end with a dot or a space"))
    if name.split(".", 1)[0].rstrip(" ").upper() in _DEVICES:
        raise _refuse(path, _("{name} is a device name on Windows").format(name=name))
    if len(name.encode("utf-8", "surrogatepass")) > MAX_NAME:
        raise _refuse(path, _("a name longer than {n} bytes").format(n=MAX_NAME), errno.ENAMETOOLONG)


def normalize(path: str) -> tuple[str, ...]:
    """``path``'s names from the root: ``/a/./b/../c`` is ``("a", "c")``; ``/`` is ``()``. ``..`` above ``/``
    stays at ``/``. ``VfsError`` for a path that is not absolute, a UNC or device prefix, or a refused name."""
    if not isinstance(path, str) or not path.startswith("/") or path.startswith("//"):
        raise _refuse(str(path), _("not a workspace path: it starts with a single '/'"))
    if len(path) > MAX_PATH:
        raise _refuse(path[:64] + "...", _("a path longer than {n}").format(n=MAX_PATH), errno.ENAMETOOLONG)
    parts: list[str] = []
    for name in path.split("/"):
        if name in ("", "."):
            continue
        if name == "..":
            if parts:
                parts.pop()
            continue
        _check_name(name, path)
        parts.append(name)
    return tuple(parts)


def _virtual(parts: tuple[str, ...] | list[str]) -> str:
    return "/" + "/".join(parts)


def _kind(mode: int) -> str:
    if stat.S_ISLNK(mode):
        return "link"
    if stat.S_ISDIR(mode):
        return "folder"
    if stat.S_ISREG(mode):
        return "file"
    return "other"


class RootedFS:
    """The workspace whose root is ``root``; ``close()`` (or ``with``) releases what it holds."""

    def __init__(self, root: str | os.PathLike, *, hard_links: str = "refuse", cross_mounts: str = "refuse") -> None:
        if hard_links not in ("refuse", "allow") or cross_mounts not in ("refuse", "allow"):
            raise ValueError("hard_links and cross_mounts are 'refuse' or 'allow'")
        self.root = Path(os.path.abspath(root))
        self.hard_links = hard_links
        self.cross_mounts = cross_mounts
        self._os = _WindowsOps(self) if WINDOWS else _PosixOps(self)

    def close(self) -> None:
        self._os.close()

    def __enter__(self) -> RootedFS:
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    # ------------------------------------------------------------ paths
    def resolve(self, path: str) -> Path:
        """The real path of ``path``, after checking that no part of it is a link. For a component that needs a
        real path (a program's argument); it is a snapshot: use the methods here to read and write."""
        parts = normalize(path)
        self._os.check(parts)
        return self.root.joinpath(*parts)

    def virtual(self, real: str | os.PathLike) -> str:
        """The virtual path of ``real``, a path under the root (compared as written, links not resolved)."""
        absolute = Path(os.path.abspath(real))
        try:
            relative = absolute.relative_to(self.root)
        except ValueError:
            raise _refuse("", _("not in the workspace")) from None
        return _virtual(relative.parts)

    # ------------------------------------------------------------ operations
    def stat(self, path: str) -> Entry:
        return self._os.stat(normalize(path))

    def list(self, path: str = "/") -> list[Entry]:
        """The folder's entries, sorted by name; links and others included, so that the user sees them."""
        return sorted(self._os.list(normalize(path)), key=lambda e: e.name)

    def read_bytes(self, path: str, *, limit: int | None = None) -> bytes:
        """The file's bytes; ``VfsError`` (EFBIG) when it is larger than ``limit``."""
        return self._os.read(normalize(path), limit)

    def write_bytes(self, path: str, data: bytes, *, expected: Stamp | None = None, overwrite: bool = False) -> Stamp:
        """Save ``data`` to ``path``, atomically: a new file in the same folder, renamed over the name. ``expected``
        is what the file was when read (None for a new one); a file that changed since raises ``VfsChanged``
        unless ``overwrite``. Returns the new stamp."""
        parts = normalize(path)
        if not parts:
            raise _refuse("/", _("the workspace's root is a folder"), errno.EISDIR)
        return self._os.write(parts, bytes(data), expected, overwrite)

    def mkdir(self, path: str) -> None:
        parts = normalize(path)
        if not parts:
            raise _refuse("/", _("already exists"), errno.EEXIST)
        self._os.mkdir(parts)

    def move(self, source: str, target: str) -> None:
        """Rename ``source`` to ``target``; an existing ``target`` is not replaced."""
        src, dst = normalize(source), normalize(target)
        if not src or not dst:
            raise _refuse("/", _("the workspace's root cannot be moved or replaced"), errno.EBUSY)
        if dst[:len(src)] == src:
            raise _refuse(_virtual(dst), _("a folder cannot be moved into itself"))
        self._os.move(src, dst)

    def delete(self, path: str) -> None:
        """Delete a file, a link (not what it points to) or an empty folder."""
        parts = normalize(path)
        if not parts:
            raise _refuse("/", _("the workspace's root cannot be deleted"), errno.EBUSY)
        self._os.delete(parts)

    def walk(self, path: str = "/", *, limit: int = 20000) -> Iterator[str]:
        """The virtual paths of the regular files below ``path``, at most ``limit``; links and other file systems
        (unless allowed) are not entered."""
        yield from self._os.walk(normalize(path), limit)

    # ------------------------------------------------------------ shared checks
    def _check_file(self, info: os.stat_result, path: str) -> None:
        if stat.S_ISLNK(info.st_mode):
            raise _refuse(path, _("a link: links are not followed"), errno.ELOOP)
        if stat.S_ISDIR(info.st_mode):
            raise _refuse(path, _("a folder, not a file"), errno.EISDIR)
        if not stat.S_ISREG(info.st_mode):
            raise _refuse(path, _("not a regular file"), errno.EPERM)
        if self.hard_links == "refuse" and info.st_nlink > 1:
            raise _refuse(path, _("a file with several hard links: refused, since one may be outside the workspace"),
                          errno.EPERM)


# ---------------------------------------------------------------------------------------------------------- POSIX
_DIR = getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_CLOEXEC", 0) | os.O_RDONLY
_NOFOLLOW = getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_CLOEXEC", 0)


class _PosixOps:
    """Every operation from the root's descriptor, one name at a time, never following a link."""

    def __init__(self, fs: RootedFS) -> None:
        self.fs = fs
        self.root_fd = os.open(fs.root, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_CLOEXEC", 0))
        self.dev = os.fstat(self.root_fd).st_dev

    def close(self) -> None:
        if self.root_fd >= 0:
            os.close(self.root_fd)
            self.root_fd = -1

    def _folder(self, parts: tuple[str, ...], stack: ExitStack) -> int:
        """A descriptor of the folder ``parts`` (closed with ``stack``); never through a link."""
        fd = self.root_fd
        for i, name in enumerate(parts):
            where = _virtual(parts[:i + 1])
            try:
                fd = os.open(name, _DIR, dir_fd=fd)
            except OSError as exc:
                if exc.errno in (errno.ELOOP, errno.ENOTDIR, errno.EMLINK):
                    info = self._lstat(fd, name, where, quiet=True)
                    if info is not None and stat.S_ISLNK(info.st_mode):
                        raise _refuse(where, _("a link: links are not followed"), errno.ELOOP) from None
                    raise _refuse(where, _("not a folder"), errno.ENOTDIR) from None
                raise VfsError(exc.errno or errno.EIO, exc.strerror or str(exc), where) from None
            stack.callback(os.close, fd)
            self._same_device(os.fstat(fd), where)
        return fd

    def _same_device(self, info: os.stat_result, where: str) -> None:
        if self.fs.cross_mounts == "refuse" and info.st_dev != self.dev:
            raise _refuse(where, _("on another file system: not entered"), errno.EXDEV)

    @staticmethod
    def _lstat(dir_fd: int, name: str, where: str, *, quiet: bool = False) -> os.stat_result | None:
        try:
            return os.stat(name, dir_fd=dir_fd, follow_symlinks=False)
        except FileNotFoundError:
            if quiet:
                return None
            raise _refuse(where, _("not found"), errno.ENOENT) from None
        except OSError as exc:
            if quiet:
                return None
            raise VfsError(exc.errno or errno.EIO, exc.strerror or str(exc), where) from None

    def check(self, parts: tuple[str, ...]) -> None:
        with ExitStack() as stack:
            if parts:
                parent = self._folder(parts[:-1], stack)
                info = self._lstat(parent, parts[-1], _virtual(parts))
                if stat.S_ISLNK(info.st_mode):
                    raise _refuse(_virtual(parts), _("a link: links are not followed"), errno.ELOOP)

    def stat(self, parts: tuple[str, ...]) -> Entry:
        with ExitStack() as stack:
            if not parts:
                info = os.fstat(self.root_fd)
                return Entry("", "/", "folder", info.st_size, info.st_mtime_ns, info.st_nlink)
            parent = self._folder(parts[:-1], stack)
            info = self._lstat(parent, parts[-1], _virtual(parts))
            return Entry(parts[-1], _virtual(parts), _kind(info.st_mode), info.st_size, info.st_mtime_ns,
                         info.st_nlink)

    def list(self, parts: tuple[str, ...]) -> list[Entry]:
        with ExitStack() as stack:
            fd = self._folder(parts, stack)
            entries = []
            with os.scandir(fd) as found:
                for item in found:
                    try:
                        info = item.stat(follow_symlinks=False)
                    except OSError:
                        continue
                    entries.append(Entry(item.name, _virtual((*parts, item.name)), _kind(info.st_mode),
                                         info.st_size, info.st_mtime_ns, info.st_nlink))
            return entries

    def _open_file(self, parts: tuple[str, ...], stack: ExitStack) -> tuple[int, os.stat_result]:
        where = _virtual(parts)
        if not parts:
            raise _refuse("/", _("a folder, not a file"), errno.EISDIR)
        parent = self._folder(parts[:-1], stack)
        try:
            fd = os.open(parts[-1], os.O_RDONLY | _NOFOLLOW | getattr(os, "O_NONBLOCK", 0), dir_fd=parent)
        except FileNotFoundError:
            raise _refuse(where, _("not found"), errno.ENOENT) from None
        except OSError as exc:
            info = self._lstat(parent, parts[-1], where, quiet=True)
            if info is not None:
                self.fs._check_file(info, where)  # says what it is: a link, a folder
            raise VfsError(exc.errno or errno.EIO, exc.strerror or str(exc), where) from None
        stack.callback(os.close, fd)
        info = os.fstat(fd)
        self.fs._check_file(info, where)
        self._same_device(info, where)
        return fd, info

    def read(self, parts: tuple[str, ...], limit: int | None) -> bytes:
        with ExitStack() as stack:
            fd, info = self._open_file(parts, stack)
            if limit is not None and info.st_size > limit:
                raise _refuse(_virtual(parts), _("larger than {n:,} bytes").format(n=limit), errno.EFBIG)
            chunks = []
            while chunk := os.read(fd, 1 << 20):
                chunks.append(chunk)
                if limit is not None and sum(map(len, chunks)) > limit:
                    raise _refuse(_virtual(parts), _("larger than {n:,} bytes").format(n=limit), errno.EFBIG)
            return b"".join(chunks)

    def write(self, parts: tuple[str, ...], data: bytes, expected: Stamp | None, overwrite: bool) -> Stamp:
        where = _virtual(parts)
        with ExitStack() as stack:
            parent = self._folder(parts[:-1], stack)
            name = parts[-1]
            current = self._lstat(parent, name, where, quiet=True)
            if current is not None:
                self.fs._check_file(current, where)
            now = Stamp(current.st_mtime_ns, current.st_size) if current is not None else None
            if not overwrite and now != expected:
                raise VfsChanged(errno.EAGAIN, _("changed on disk since it was opened"), where)
            mode = stat.S_IMODE(current.st_mode) if current is not None else 0o666 & ~_umask()
            temporary = f".{name[:200]}.{secrets.token_hex(4)}{_SAVE}"
            fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | _NOFOLLOW, 0o600, dir_fd=parent)
            try:
                try:
                    view = memoryview(data)
                    while view:
                        view = view[os.write(fd, view):]
                    os.fsync(fd)
                    os.fchmod(fd, mode)
                finally:
                    os.close(fd)
                os.replace(temporary, name, src_dir_fd=parent, dst_dir_fd=parent)
            except OSError as exc:
                try:
                    os.unlink(temporary, dir_fd=parent)
                except OSError:
                    pass
                raise VfsError(exc.errno or errno.EIO, exc.strerror or str(exc), where) from None
            info = self._lstat(parent, name, where)
            return Stamp(info.st_mtime_ns, info.st_size)

    def mkdir(self, parts: tuple[str, ...]) -> None:
        with ExitStack() as stack:
            parent = self._folder(parts[:-1], stack)
            try:
                os.mkdir(parts[-1], 0o777, dir_fd=parent)
            except FileExistsError:
                raise _refuse(_virtual(parts), _("already exists"), errno.EEXIST) from None
            except OSError as exc:
                raise VfsError(exc.errno or errno.EIO, exc.strerror or str(exc), _virtual(parts)) from None

    def move(self, src: tuple[str, ...], dst: tuple[str, ...]) -> None:
        with ExitStack() as stack:
            a = self._folder(src[:-1], stack)
            b = self._folder(dst[:-1], stack)
            info = self._lstat(a, src[-1], _virtual(src))
            if stat.S_ISLNK(info.st_mode):
                raise _refuse(_virtual(src), _("a link: links are not followed"), errno.ELOOP)
            if self._lstat(b, dst[-1], _virtual(dst), quiet=True) is not None:
                raise _refuse(_virtual(dst), _("already exists"), errno.EEXIST)
            try:
                if not _rename_noreplace(a, src[-1], b, dst[-1]):
                    os.rename(src[-1], dst[-1], src_dir_fd=a, dst_dir_fd=b)
            except FileExistsError:
                raise _refuse(_virtual(dst), _("already exists"), errno.EEXIST) from None
            except OSError as exc:
                raise VfsError(exc.errno or errno.EIO, exc.strerror or str(exc), _virtual(dst)) from None

    def delete(self, parts: tuple[str, ...]) -> None:
        where = _virtual(parts)
        with ExitStack() as stack:
            parent = self._folder(parts[:-1], stack)
            info = self._lstat(parent, parts[-1], where)
            try:
                if stat.S_ISDIR(info.st_mode):
                    os.rmdir(parts[-1], dir_fd=parent)
                else:
                    os.unlink(parts[-1], dir_fd=parent)
            except OSError as exc:
                raise VfsError(exc.errno or errno.EIO, exc.strerror or str(exc), where) from None

    def walk(self, parts: tuple[str, ...], limit: int) -> Iterator[str]:
        """Files of each folder by name, then its folders by name (depth first)."""
        count = 0
        with ExitStack() as stack:
            pending: list[tuple[int, tuple[str, ...], bool]] = [(self._folder(parts, stack), parts, False)]
            try:
                while pending and count < limit:
                    fd, where, owned = pending.pop()
                    try:
                        with os.scandir(fd) as found:
                            items = sorted(found, key=lambda e: e.name)
                        files = [i.name for i in items if not i.is_symlink() and i.is_file(follow_symlinks=False)]
                        folders = [i.name for i in items if not i.is_symlink() and i.is_dir(follow_symlinks=False)]
                        # the folders are opened (held) before this folder's files are given: what the walk enters
                        # next is what was listed, whatever is renamed or swapped for a link meanwhile
                        for name in reversed(folders):
                            try:
                                child = os.open(name, _DIR, dir_fd=fd)
                            except OSError:
                                continue
                            if self.fs.cross_mounts == "refuse" and os.fstat(child).st_dev != self.dev:
                                os.close(child)
                                continue
                            pending.append((child, (*where, name), True))
                        for name in files:
                            count += 1
                            yield _virtual((*where, name))
                            if count >= limit:
                                return
                    finally:
                        if owned:
                            os.close(fd)
            finally:
                for fd, _where, owned in pending:
                    if owned:
                        os.close(fd)


def _umask() -> int:
    mask = os.umask(0o022)
    os.umask(mask)
    return mask


def _rename_noreplace(src_dir: int, src: str, dst_dir: int, dst: str) -> bool:
    """``renameat2(RENAME_NOREPLACE)`` on Linux, through libc; False when it is not available (then the caller
    checks and renames, with the race docs/multiuser-web.md, 10 states)."""
    if not sys.platform.startswith("linux"):
        return False
    try:
        import ctypes

        libc = ctypes.CDLL(None, use_errno=True)
        renameat2 = libc.renameat2
    except (OSError, AttributeError):
        return False
    renameat2.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint]
    if renameat2(src_dir, os.fsencode(src), dst_dir, os.fsencode(dst), 1) == 0:  # RENAME_NOREPLACE
        return True
    code = ctypes.get_errno()
    if code in (errno.ENOSYS, errno.EINVAL):  # an old kernel or a file system without it
        return False
    raise OSError(code, os.strerror(code))


# -------------------------------------------------------------------------------------------------------- Windows
class _WindowsOps:
    """Each folder of a path opened without following reparse points and held, without delete sharing, while the
    operation runs; files opened the same way and checked on their handle (Win32 through ctypes)."""

    def __init__(self, fs: RootedFS) -> None:
        import ctypes
        from ctypes import wintypes

        self.fs = fs
        self.ctypes = ctypes
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p,
                                    wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
        k32.CreateFileW.restype = wintypes.HANDLE
        k32.CloseHandle.argtypes = [wintypes.HANDLE]
        k32.GetFinalPathNameByHandleW.argtypes = [wintypes.HANDLE, wintypes.LPWSTR, wintypes.DWORD, wintypes.DWORD]
        k32.GetFinalPathNameByHandleW.restype = wintypes.DWORD

        class Info(ctypes.Structure):
            _fields_ = [("attributes", wintypes.DWORD), ("created", wintypes.FILETIME),
                        ("accessed", wintypes.FILETIME), ("written", wintypes.FILETIME),
                        ("volume", wintypes.DWORD), ("size_high", wintypes.DWORD), ("size_low", wintypes.DWORD),
                        ("links", wintypes.DWORD), ("index_high", wintypes.DWORD), ("index_low", wintypes.DWORD)]

        k32.GetFileInformationByHandle.argtypes = [wintypes.HANDLE, ctypes.POINTER(Info)]
        self.k32, self.Info = k32, Info
        self.invalid = wintypes.HANDLE(-1).value
        root = self._open(str(fs.root), folder=True, follow=True)
        self.root_handle = root
        self.root_final = self._final(root)
        self.volume = self._info(root).volume

    # Win32 constants
    _READ, _WRITE, _SHARE = 0x80000000, 0x40000000, 0x1 | 0x2  # GENERIC_*, FILE_SHARE_READ | FILE_SHARE_WRITE
    _BACKUP, _NO_REPARSE, _OPEN_EXISTING = 0x02000000, 0x00200000, 3
    _ATTR_DIR, _ATTR_REPARSE = 0x10, 0x400

    def close(self) -> None:
        if self.root_handle is not None:
            self.k32.CloseHandle(self.root_handle)
            self.root_handle = None

    def _open(self, path: str, *, folder: bool, follow: bool = False, write: bool = False) -> int:
        flags = (self._BACKUP if folder else 0) | (0 if follow else self._NO_REPARSE)
        access = self._READ | (self._WRITE if write else 0)
        handle = self.k32.CreateFileW("\\\\?\\" + path if not path.startswith("\\\\?\\") else path, access,
                                      self._SHARE, None, self._OPEN_EXISTING, flags, None)
        if handle in (None, self.invalid):
            code = self.ctypes.get_last_error()
            raise OSError(None, self.ctypes.FormatError(code).strip(), path, code)
        return handle

    def _final(self, handle: int) -> str:
        buffer = self.ctypes.create_unicode_buffer(32768)
        size = self.k32.GetFinalPathNameByHandleW(handle, buffer, 32768, 0)
        if not size:
            raise OSError(self.ctypes.get_last_error(), "GetFinalPathNameByHandleW")
        return buffer.value

    def _info(self, handle: int):
        info = self.Info()
        if not self.k32.GetFileInformationByHandle(handle, self.ctypes.byref(info)):
            raise OSError(self.ctypes.get_last_error(), "GetFileInformationByHandle")
        return info

    def _inside(self, handle: int, where: str) -> None:
        final = self._final(handle).casefold()
        root = self.root_final.casefold().rstrip("\\")
        if final != root and not final.startswith(root + "\\"):
            raise _refuse(where, _("outside the workspace"), errno.EACCES)

    def _hold(self, parts: tuple[str, ...], stack: ExitStack) -> str:
        """Open and hold each folder of ``parts``; the real path of the last one."""
        path = str(self.fs.root)
        for i, name in enumerate(parts):
            where = _virtual(parts[:i + 1])
            path = os.path.join(path, name)
            try:
                handle = self._open(path, folder=True)
            except OSError as exc:
                raise self._error(exc, where) from None
            stack.callback(self.k32.CloseHandle, handle)
            info = self._info(handle)
            if info.attributes & self._ATTR_REPARSE:
                raise _refuse(where, _("a link: links are not followed"), errno.ELOOP)
            if not info.attributes & self._ATTR_DIR:
                raise _refuse(where, _("not a folder"), errno.ENOTDIR)
            if self.fs.cross_mounts == "refuse" and info.volume != self.volume:
                raise _refuse(where, _("on another file system: not entered"), errno.EXDEV)
            self._inside(handle, where)
        return path

    @staticmethod
    def _error(exc: OSError, where: str) -> VfsError:
        if getattr(exc, "winerror", None) in (2, 3):  # ERROR_FILE_NOT_FOUND, ERROR_PATH_NOT_FOUND
            return _refuse(where, _("not found"), errno.ENOENT)
        return VfsError(exc.errno or errno.EIO, exc.strerror or str(exc), where)

    def _lstat(self, path: str, where: str, *, quiet: bool = False):
        """``os.lstat``, with a junction or any other reparse point given as a link."""
        try:
            info = os.lstat(path)
        except FileNotFoundError:
            if quiet:
                return None
            raise _refuse(where, _("not found"), errno.ENOENT) from None
        except OSError as exc:
            if quiet:
                return None
            raise VfsError(exc.errno or errno.EIO, exc.strerror or str(exc), where) from None
        mode = info.st_mode
        if getattr(info, "st_reparse_tag", 0) or getattr(info, "st_file_attributes", 0) & self._ATTR_REPARSE:
            mode = stat.S_IFLNK | 0o777
        return SimpleNamespace(st_mode=mode, st_size=info.st_size, st_mtime_ns=info.st_mtime_ns,
                               st_nlink=info.st_nlink)

    def check(self, parts: tuple[str, ...]) -> None:
        with ExitStack() as stack:
            if parts:
                folder = self._hold(parts[:-1], stack)
                info = self._lstat(os.path.join(folder, parts[-1]), _virtual(parts))
                if stat.S_ISLNK(info.st_mode):
                    raise _refuse(_virtual(parts), _("a link: links are not followed"), errno.ELOOP)

    def stat(self, parts: tuple[str, ...]) -> Entry:
        with ExitStack() as stack:
            if not parts:
                info = os.stat(self.fs.root)
                return Entry("", "/", "folder", info.st_size, info.st_mtime_ns, 1)
            folder = self._hold(parts[:-1], stack)
            info = self._lstat(os.path.join(folder, parts[-1]), _virtual(parts))
            return Entry(parts[-1], _virtual(parts), _kind(info.st_mode), info.st_size, info.st_mtime_ns,
                         info.st_nlink)

    def list(self, parts: tuple[str, ...]) -> list[Entry]:
        with ExitStack() as stack:
            folder = self._hold(parts, stack)
            entries = []
            with os.scandir(folder) as found:
                for item in found:
                    info = self._lstat(item.path, "", quiet=True)
                    if info is not None:
                        entries.append(Entry(item.name, _virtual((*parts, item.name)), _kind(info.st_mode),
                                             info.st_size, info.st_mtime_ns, info.st_nlink))
            return entries

    @contextmanager
    def _file(self, parts: tuple[str, ...]):
        where = _virtual(parts)
        if not parts:
            raise _refuse("/", _("a folder, not a file"), errno.EISDIR)
        with ExitStack() as stack:
            folder = self._hold(parts[:-1], stack)
            path = os.path.join(folder, parts[-1])
            try:
                handle = self._open(path, folder=False)
            except OSError as exc:
                info = self._lstat(path, where, quiet=True)
                if info is not None:
                    self.fs._check_file(info, where)
                raise self._error(exc, where) from None
            import msvcrt

            fd = msvcrt.open_osfhandle(handle, os.O_RDONLY | os.O_BINARY)
            stack.callback(os.close, fd)
            info = self._info(handle)
            if info.attributes & self._ATTR_REPARSE:
                raise _refuse(where, _("a link: links are not followed"), errno.ELOOP)
            if info.attributes & self._ATTR_DIR:
                raise _refuse(where, _("a folder, not a file"), errno.EISDIR)
            if self.fs.hard_links == "refuse" and info.links > 1:
                raise _refuse(where, _("a file with several hard links: refused, since one may be outside the "
                                       "workspace"), errno.EPERM)
            self._inside(handle, where)
            yield fd

    def read(self, parts: tuple[str, ...], limit: int | None) -> bytes:
        with self._file(parts) as fd:
            size = os.fstat(fd).st_size
            if limit is not None and size > limit:
                raise _refuse(_virtual(parts), _("larger than {n:,} bytes").format(n=limit), errno.EFBIG)
            chunks = []
            while chunk := os.read(fd, 1 << 20):
                chunks.append(chunk)
                if limit is not None and sum(map(len, chunks)) > limit:
                    raise _refuse(_virtual(parts), _("larger than {n:,} bytes").format(n=limit), errno.EFBIG)
            return b"".join(chunks)

    def write(self, parts: tuple[str, ...], data: bytes, expected: Stamp | None, overwrite: bool) -> Stamp:
        where = _virtual(parts)
        with ExitStack() as stack:
            folder = self._hold(parts[:-1], stack)
            path = os.path.join(folder, parts[-1])
            current = self._lstat(path, where, quiet=True)
            if current is not None:
                self.fs._check_file(current, where)
            now = Stamp(current.st_mtime_ns, current.st_size) if current is not None else None
            if not overwrite and now != expected:
                raise VfsChanged(errno.EAGAIN, _("changed on disk since it was opened"), where)
            temporary = os.path.join(folder, f".{parts[-1][:200]}.{secrets.token_hex(4)}{_SAVE}")
            try:
                fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_BINARY, 0o600)
                try:
                    view = memoryview(data)
                    while view:
                        view = view[os.write(fd, view):]
                    os.fsync(fd)
                finally:
                    os.close(fd)
                os.replace(temporary, path)  # replaces a name: a link swapped in is replaced, not followed
            except OSError as exc:
                try:
                    os.unlink(temporary)
                except OSError:
                    pass
                raise VfsError(exc.errno or errno.EIO, exc.strerror or str(exc), where) from None
            info = self._lstat(path, where)
            return Stamp(info.st_mtime_ns, info.st_size)

    def mkdir(self, parts: tuple[str, ...]) -> None:
        with ExitStack() as stack:
            folder = self._hold(parts[:-1], stack)
            try:
                os.mkdir(os.path.join(folder, parts[-1]))
            except FileExistsError:
                raise _refuse(_virtual(parts), _("already exists"), errno.EEXIST) from None
            except OSError as exc:
                raise VfsError(exc.errno or errno.EIO, exc.strerror or str(exc), _virtual(parts)) from None

    def move(self, src: tuple[str, ...], dst: tuple[str, ...]) -> None:
        with ExitStack() as stack:
            a = self._hold(src[:-1], stack)
            b = self._hold(dst[:-1], stack)
            source = os.path.join(a, src[-1])
            info = self._lstat(source, _virtual(src))
            if stat.S_ISLNK(info.st_mode):
                raise _refuse(_virtual(src), _("a link: links are not followed"), errno.ELOOP)
            try:
                os.rename(source, os.path.join(b, dst[-1]))  # never replaces on Windows
            except FileExistsError:
                raise _refuse(_virtual(dst), _("already exists"), errno.EEXIST) from None
            except OSError as exc:
                raise VfsError(exc.errno or errno.EIO, exc.strerror or str(exc), _virtual(dst)) from None

    def delete(self, parts: tuple[str, ...]) -> None:
        where = _virtual(parts)
        with ExitStack() as stack:
            folder = self._hold(parts[:-1], stack)
            path = os.path.join(folder, parts[-1])
            info = self._lstat(path, where)
            try:
                if stat.S_ISDIR(info.st_mode):
                    os.rmdir(path)
                else:
                    os.unlink(path)  # a link: the link itself
            except OSError as exc:
                if stat.S_ISLNK(info.st_mode):  # a junction to a folder is removed with rmdir
                    try:
                        os.rmdir(path)
                        return
                    except OSError:
                        pass
                raise VfsError(exc.errno or errno.EIO, exc.strerror or str(exc), where) from None

    def walk(self, parts: tuple[str, ...], limit: int) -> Iterator[str]:
        count = 0
        pending = [parts]
        while pending:
            where = pending.pop()
            try:
                entries = self.list(where)
            except VfsError:
                continue
            for entry in entries:
                if entry.kind == "file":
                    count += 1
                    yield entry.path
                    if count >= limit:
                        return
            pending += [(*where, e.name) for e in reversed(entries) if e.kind == "folder"]
