# SPDX-License-Identifier: GPL-3.0-or-later
# Adapted from divengine/turbodoo, src/turbodoo/services/files.py, d3e92f8d8683ce493726d0947dcc60ef7f07119b,
# and src/turbodoo/tui/findfiles.py (project_files, read_text) and tui/explorer.py (HIDDEN_NAMES), the same
# commit; and divengine/divide, src/divide/ui/palette.py (project_files, the same function without skipping
# compiled Python), 303f798bc2e6ffb1e021edcbf8c885ab80777eb7; changes: the messages in TurboFrame's i18n; the
# temporary file's suffix is TurboFrame's; project_files takes the names and suffixes it hides.
"""A project's files: list them, read them without altering a byte, save them without losing one.

Opening and saving (an editor's files):

- A file is opened only if it is UTF-8 text (``read_source``). Binary or
  non-UTF-8 files are refused with a reason, never decoded with
  replacements: saving them would rewrite bytes the user never changed. The
  text keeps its ``\\r\\n`` if the file has it.
- Or, asked for (``read_source(path, lf=True)``), the text comes with ``\\n``
  newlines and ``SourceFile.newline`` says which the file had; saving with
  ``write_source(..., newline=source.newline)`` writes them back. An
  application then counts offsets in ``\\n`` text and the file keeps its
  newlines (``newline_of``, ``lf_text``).
- A save (``write_source``) writes a temporary file next to the target, then
  replaces the target. An interrupted save leaves the old file whole. The
  permissions are kept. On Windows a target another program holds open for a
  moment (git, an antivirus) is tried again a few times, about one second in
  all, before the save reports it.
- A save first checks that the file on disk is still the one that was opened
  (its ``Stamp``). If another program changed it, the save is refused
  (``ChangedOnDisk``), so the interface can ask before overwriting.

Listing and searching (find in files, go to file):

- ``project_files`` lists a folder's files: git's list when the folder is a
  repository (what it tracks and what it does not ignore), else a walk that
  skips ``HIDDEN_NAMES`` (caches, virtual environments, ``node_modules``).
- ``read_text`` reads a file to search it: anything that is not text comes
  back as None, and the newlines are made ``\\n``.

``FileProblem`` messages are for the user, in TurboFrame's language.
"""

from __future__ import annotations

import errno
import os
import stat
import subprocess
import sys
import tempfile
import time
from collections.abc import Collection
from dataclasses import dataclass
from pathlib import Path

from turboframe import hosting, workspace
from turboframe.i18n import _

__all__ = ["MAX_BYTES", "MAX_FILES", "MAX_TEXT_BYTES", "HIDDEN_NAMES", "HIDDEN_SUFFIXES", "FileProblem",
           "ChangedOnDisk", "Stamp", "SourceFile", "read_source", "changed_on_disk", "write_source",
           "project_files", "read_text", "newline_of", "lf_text"]

MAX_BYTES = 5_000_000  # larger files are not opened in an editor
MAX_FILES = 20000  # what project_files lists at most
MAX_TEXT_BYTES = 2_000_000  # larger files are not text to search
SAVE_SUFFIX = ".turboframe-save"  # the temporary file of a save in progress

HIDDEN_NAMES = frozenset({".git", ".hg", ".svn", "__pycache__", ".venv", "venv", "node_modules", ".pytest_cache",
                          ".mypy_cache", ".ruff_cache", ".idea", ".tox", ".eggs"})
HIDDEN_SUFFIXES = (".pyc", ".pyo")  # files project_files leaves out of a walk


class FileProblem(Exception):
    """A file could not be opened or saved; the message says why, for the user."""


class ChangedOnDisk(FileProblem):
    """The file changed on disk since it was opened or last saved."""


@dataclass(frozen=True)
class Stamp:
    """What the file on disk was when the editor read or wrote it."""

    mtime_ns: int
    size: int


@dataclass(frozen=True)
class SourceFile:
    """A file's text and its stamp; ``stamp`` is None for a new file, not on disk yet.

    ``newline`` is None when ``text`` is the file's exactly (its newlines included); else ``text`` has ``\\n``
    newlines and ``newline`` is the one the file has (``"\\r\\n"``, ``"\\n"`` or ``"\\r"``): ``read_source(lf=True)``."""

    path: Path
    text: str
    stamp: Stamp | None
    newline: str | None = None


def newline_of(text: str) -> str:
    """The newline ``text`` uses: the most frequent of ``\\r\\n``, ``\\n`` and ``\\r`` (``\\n`` when it has none; the first
    one in the order above on a tie)."""
    crlf = text.count("\r\n")
    counts = {"\r\n": crlf, "\n": text.count("\n") - crlf, "\r": text.count("\r") - crlf}
    best = max(counts, key=lambda k: counts[k])
    return best if counts[best] else "\n"


def lf_text(text: str) -> str:
    """``text`` with ``\\n`` newlines (``\\r\\n`` and a lone ``\\r`` become ``\\n``)."""
    return text.replace("\r\n", "\n").replace("\r", "\n")


def _missing(exc: OSError) -> bool:
    return isinstance(exc, FileNotFoundError) or exc.errno == errno.ENOENT


def _stamp(path: Path) -> Stamp | None:
    try:
        st = path.stat()
    except OSError as exc:
        if _missing(exc):
            return None
        raise
    return Stamp(st.st_mtime_ns, st.st_size)


def read_source(path: Path, *, lf: bool = False) -> SourceFile:
    """The text of ``path``, exactly as on disk (newlines included). With ``lf``, the text with ``\\n`` newlines
    and, in ``newline``, the one the file uses (a file of mixed newlines is saved with its most frequent)."""
    try:
        st = path.stat()
        if not stat.S_ISREG(st.st_mode):
            raise FileProblem(_("{name} is not a regular file").format(name=path.name))
        if st.st_size > MAX_BYTES:
            raise FileProblem(_("{name} is {size:,} bytes: larger than {limit:,}, not opened").format(
                name=path.name, size=st.st_size, limit=MAX_BYTES))
        data = path.read_bytes()
    except FileProblem:
        raise
    except OSError as exc:
        raise FileProblem(_("{name} cannot be read: {reason}").format(
            name=path.name, reason=exc.strerror or exc)) from exc
    if b"\0" in data[:8192]:
        raise FileProblem(_("{name} looks binary: not opened").format(name=path.name))
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise FileProblem(_("{name} is not UTF-8 (byte {at}): not opened, so that saving cannot rewrite it").format(
            name=path.name, at=exc.start)) from exc
    # Python's universal newlines are not used: the text keeps \r\n if the file has it, unless lf is asked
    if lf:
        return SourceFile(path, lf_text(text), Stamp(st.st_mtime_ns, st.st_size), newline_of(text))
    return SourceFile(path, text, Stamp(st.st_mtime_ns, st.st_size))


def changed_on_disk(path: Path, stamp: Stamp | None) -> bool:
    """The file on disk is not the one described by ``stamp`` (created, changed or deleted since)."""
    return _stamp(path) != stamp


# On Windows a file another program has open (git reading it for a status, an antivirus scanning it) cannot be
# replaced for a moment: the save tries again a few times, about one second in all, then reports the problem.
REPLACE_DELAYS = (0.05, 0.1, 0.2, 0.25, 0.4)


def _replace(source: str, target: Path) -> None:
    for delay in REPLACE_DELAYS if sys.platform == "win32" else ():
        try:
            os.replace(source, target)
            return
        except PermissionError:
            time.sleep(delay)
    os.replace(source, target)


def write_source(path: Path, text: str, *, expected: Stamp | None, overwrite: bool = False,
                 newline: str | None = None) -> SourceFile:
    """Save ``text`` to ``path``, atomically.

    ``expected`` is what the file was when it was read (None for a new one).
    If the disk no longer matches, ``ChangedOnDisk`` is raised unless
    ``overwrite`` says the user chose to replace it.

    ``newline`` None writes ``text`` as it is. Given (a ``SourceFile.newline``), ``text`` is taken as ``\\n`` text
    and every newline is written as ``newline``; the ``SourceFile`` returned has the text given and ``newline``.
    """
    if newline not in (None, "\n", "\r\n", "\r"):
        raise ValueError(f"not a newline: {newline!r}")
    if not overwrite and changed_on_disk(path, expected):
        raise ChangedOnDisk(_("{name} was changed on disk by another program since it was opened").format(
            name=path.name))
    data = (text if newline is None else lf_text(text).replace("\n", newline)).encode("utf-8")
    if isinstance(path, workspace.WorkspacePath):  # a hosted workspace: the VFS saves the same way, by descriptor
        from turboframe.vfs import VfsChanged

        try:
            stamp = workspace.WorkspacePath._fs().write_bytes(str(path.resolve()), data, expected=expected,
                                                              overwrite=overwrite)
        except VfsChanged as exc:
            raise ChangedOnDisk(_("{name} was changed on disk by another program since it was opened").format(
                name=path.name)) from exc
        except OSError as exc:
            raise FileProblem(_("{name} cannot be saved: {reason}").format(
                name=path.name, reason=exc.strerror or exc)) from exc
        return SourceFile(path, text, stamp, newline)
    folder = path.parent
    try:
        mode = stat.S_IMODE(path.stat().st_mode)
    except FileNotFoundError:
        mode = None  # a new file
    except OSError as exc:
        raise FileProblem(_("{name} cannot be saved: {reason}").format(
            name=path.name, reason=exc.strerror or exc)) from exc
    try:
        fd, temporary = tempfile.mkstemp(prefix=f".{path.name}.", suffix=SAVE_SUFFIX, dir=folder)
    except OSError as exc:
        raise FileProblem(_("{name} cannot be saved in {folder}: {reason}").format(
            name=path.name, folder=folder, reason=exc.strerror or exc)) from exc
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        if mode is not None:
            os.chmod(temporary, mode)
        _replace(temporary, path)
    except OSError as exc:
        try:
            os.unlink(temporary)
        except OSError:
            pass
        raise FileProblem(_("{name} cannot be saved: {reason}").format(
            name=path.name, reason=exc.strerror or exc)) from exc
    return SourceFile(path, text, _stamp(path), newline)


def project_files(root: Path, limit: int = MAX_FILES, *, hidden: Collection[str] = HIDDEN_NAMES,
                  hidden_suffixes: tuple[str, ...] = HIDDEN_SUFFIXES) -> list[str]:
    """The folder's files relative to ``root``, with ``/``: git's list when it is a repository (the tracked
    ones and the new ones it does not ignore), else a walk without the ``hidden`` folders, the folders whose
    name starts with a dot or ends with ``.egg-info``, and the files ending with ``hidden_suffixes``."""
    if isinstance(root, workspace.WorkspacePath):  # a hosted workspace: the VFS's walk (git sees real paths)
        found = []
        for folder, dirs, names in workspace.walk(root):
            dirs[:] = sorted(d for d in dirs if d not in hidden and not d.startswith(".")
                             and not d.endswith(".egg-info"))
            rel = folder.relative_to(root.resolve())
            for name in sorted(names):
                if hidden_suffixes and name.endswith(hidden_suffixes):
                    continue
                found.append((rel / name).as_posix() if rel.parts else name)
                if len(found) >= limit:
                    return found
        return found
    try:
        if not hosting.programs_allowed():  # a hosted session that may not run programs: the walk, without git
            raise OSError("programs are not allowed")
        done = subprocess.run(
            ["git", "-C", str(root), "ls-files", "--cached", "--others", "--exclude-standard", "-z"],
            capture_output=True, timeout=5, check=False,
        )
        if done.returncode == 0:
            names = sorted({n for n in done.stdout.decode("utf-8", "replace").split("\0") if n})
            return [n for n in names if (root / n).is_file()][:limit]
    except (OSError, subprocess.SubprocessError):
        pass
    found: list[str] = []
    for folder, dirs, files in os.walk(root):
        dirs[:] = sorted(d for d in dirs if d not in hidden and not d.startswith(".") and not d.endswith(".egg-info"))
        rel = Path(folder).relative_to(root)
        for name in sorted(files):
            if hidden_suffixes and name.endswith(hidden_suffixes):
                continue
            found.append((rel / name).as_posix() if rel.parts else name)
            if len(found) >= limit:
                return found
    return found


def read_text(path: Path, max_bytes: int = MAX_TEXT_BYTES) -> str | None:
    """The file as text to search, with ``\\n`` newlines, or None for what is not (too large, binary,
    unreadable). Bytes that are not UTF-8 are replaced: the text is read, never saved back."""
    try:
        if path.stat().st_size > max_bytes:
            return None
        data = path.read_bytes()
    except OSError:
        return None
    if b"\0" in data[:8192]:
        return None
    text = data.decode("utf-8", "replace")
    return text.replace("\r\n", "\n").replace("\r", "\n")
