# SPDX-License-Identifier: GPL-3.0-or-later
# Adapted from divengine/divide, tests/test_i18n.py (fields, the translated-with-its-marks, single-width,
# unique-hotkey and local-underscore checks), 44f714b131395d3528155268cfb4ebc6fb877e01; and TurboFrame's
# tests/test_catalogue.py (marked, the .po reader, the compiled-catalogue check);
# changes: functions that return what is wrong, for any domain; a .po reader without Babel, plurals included.
"""Checks of an application's catalogues, for its tests: every function returns what is wrong (an empty list
when nothing is), so a test asserts ``== []`` and the failure names each problem.

    from turboframe.testing.i18n import catalogue_problems, local_underscore_problems

    def test_the_spanish_catalogue():
        assert catalogue_problems(LOCALE / "es/LC_MESSAGES/myapp.po", src=SRC) == []

    def test_no_local_underscore():
        assert local_underscore_problems(SRC) == []

A catalogue is right when every text the code marks (``_()``, ``N_()``, ``ngettext()``) is in it and nothing
else is, every entry is translated and not fuzzy, a translation keeps the text's ``{placeholders}`` and its
``~hotkey~`` marks (the hotkey one letter, or a key such as ``F2``), every character takes one cell of the
screen, and the compiled ``.mo`` says the same as the ``.po``.
"""

from __future__ import annotations

import ast
import gettext
import string
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path

from rich.cells import cell_len

__all__ = ["HOTKEY", "KEYWORDS", "Entry", "read_po", "marked_msgids", "fields", "catalogue_problems",
           "hotkey_problems", "unique_hotkeys", "local_underscore_problems"]

HOTKEY = "~"
KEYWORDS = ("_", "N_", "ngettext")  # the calls whose literal arguments are texts to translate


@dataclass
class Entry:
    """A .po entry: ``ids`` is the msgid (and the plural's msgid_plural), ``strs`` the translation (one per
    plural form)."""

    ids: tuple[str, ...]
    strs: tuple[str, ...]
    fuzzy: bool = False
    flags: set[str] = field(default_factory=set)


def _unquote(text: str) -> str:
    return ast.literal_eval(text)


def read_po(po: Path) -> list[Entry]:
    """The entries of a .po file, without its header. A ``#,`` comment (``fuzzy``) belongs to the entry after
    it."""
    entries: list[Entry] = []
    current: dict[str, str] = {}
    flags: set[str] = set()
    key = None

    def close() -> None:
        nonlocal current
        if current.get("msgid"):
            plural = "msgid_plural" in current
            ids = (current["msgid"], current["msgid_plural"]) if plural else (current["msgid"],)
            strs = (tuple(current[k] for k in sorted(c for c in current if c.startswith("msgstr[")))
                    if plural else (current.get("msgstr", ""),))
            entries.append(Entry(ids, strs, "fuzzy" in current_flags, set(current_flags)))
        current = {}

    current_flags: set[str] = set()
    for line in po.read_text(encoding="utf-8").splitlines() + [""]:
        starts_entry = line.startswith(("#", "msgid ")) and any(k.startswith("msgstr") for k in current)
        if starts_entry or not line.strip():
            close()
            key = None
        if line.startswith("#,"):
            flags = {f.strip() for f in line[2:].split(",")}
        elif line.startswith(("msgid ", "msgid_plural ", "msgstr ", "msgstr[")):
            key, rest = line.split(" ", 1)
            if key == "msgid":
                current_flags, flags = flags, set()
            current[key] = _unquote(rest)
        elif line.startswith('"') and key:
            current[key] += _unquote(line)
    close()
    return entries


def marked_msgids(src: Path, keywords: Iterable[str] = KEYWORDS) -> set[str]:
    """The texts of ``src``'s ``_()``, ``N_()`` and ``ngettext()`` calls on literals (both of a plural)."""
    names = set(keywords)
    found = set()
    for path in sorted(Path(src).rglob("*.py")):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Call) and getattr(node.func, "id", getattr(node.func, "attr", "")) in names:
                found.update(a.value for a in node.args[:2] if isinstance(a, ast.Constant) and isinstance(a.value, str))
    return found


def fields(text: str) -> Counter:
    """The ``{placeholders}`` of ``text``; for a text that is not a format string (code in it), its braces."""
    try:
        return Counter(f for _, f, _, _ in string.Formatter().parse(text) if f is not None)
    except ValueError:
        return Counter(c for c in text if c in "{}")


def _one_cell(text: str) -> list[str]:
    return [c for c in text if c != "\n" and cell_len(c) != 1]


def catalogue_problems(po: Path, *, src: Path | None = None, keywords: Iterable[str] = KEYWORDS,
                       compiled: bool = True) -> list[str]:
    """What is wrong with the catalogue ``po``: against the texts ``src`` marks (when given), its
    translations, and (``compiled``) its ``.mo``."""
    po = Path(po)
    problems: list[str] = []
    entries = read_po(po)
    if src is not None:
        marked = marked_msgids(src, keywords)
        ids = {i for e in entries for i in e.ids}
        problems += [f"marked, not in the catalogue: {m!r}" for m in sorted(marked - ids)]
        problems += [f"in the catalogue, marked nowhere: {m!r}" for m in sorted(ids - marked)]
    for entry in entries:
        if not all(entry.strs) or entry.fuzzy:
            problems.append(f"untranslated{' (fuzzy)' if entry.fuzzy else ''}: {entry.ids[0]!r}")
            continue
        for n, msgstr in enumerate(entry.strs):
            msgid = entry.ids[min(n, len(entry.ids) - 1)]
            if fields(msgid) != fields(msgstr):
                problems.append(f"placeholders differ: {msgid!r} -> {msgstr!r}")
            problems += hotkey_problems(msgid, msgstr)
            bad = _one_cell(msgstr)
            if bad:
                problems.append(f"not one cell wide: {msgstr!r}: {bad}")
    if compiled:
        mo = po.with_suffix(".mo")
        if not mo.is_file():
            problems.append(f"not compiled: {mo.name}")
        else:
            with mo.open("rb") as handle:
                translations = gettext.GNUTranslations(handle)
            for entry in entries:
                if not all(entry.strs) or entry.fuzzy:
                    continue
                if len(entry.ids) == 2:
                    got = tuple(translations.ngettext(entry.ids[0], entry.ids[1], n) for n in (1, 2))
                    want = entry.strs[:2]
                else:
                    got, want = (translations.gettext(entry.ids[0]),), entry.strs
                if got != want:
                    problems.append(f"the .mo is older than the .po: {entry.ids[0]!r}")
                    break
    return problems


def hotkey_problems(msgid: str, msgstr: str) -> list[str]:
    """A translation keeps the text's ``~`` marks, and its hotkey is one letter (or a key: ``F2``,
    ``Alt+X``)."""
    if msgid.count(HOTKEY) != msgstr.count(HOTKEY):
        return [f"hotkey marks differ: {msgid!r} -> {msgstr!r}"]
    if HOTKEY in msgstr:
        hot = msgstr.split(HOTKEY)[1]
        if not hot or not (len(hot) == 1 or hot.startswith(("F", "Alt+", "Ctrl+", "Shift+"))):
            return [f"a hotkey is one letter: {msgstr!r}"]
    return []


def unique_hotkeys(items: Iterable[str]) -> list[str]:
    """The hotkeys used more than once among ``items`` (a menu's or a dialog's labels, ``~F~ile``)."""
    keys = [t.split(HOTKEY)[1].lower() for t in items if t.count(HOTKEY) >= 2]
    return sorted(k for k, n in Counter(keys).items() if n > 1)


def local_underscore_problems(src: Path) -> list[str]:
    """Functions that assign ``_`` (``x, _ = ...``) and also call ``_("...")``: the assignment hides gettext
    in the whole function, and the call breaks at run time."""
    problems = []
    for path in sorted(Path(src).rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for fn in ast.walk(tree):
            if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            body = [n for stmt in fn.body for n in ast.walk(stmt)]
            comps = {id(n) for c in body if isinstance(c, (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp))
                     for n in ast.walk(c)}
            stores = [n.lineno for n in body if isinstance(n, ast.Name) and n.id == "_"
                      and isinstance(n.ctx, ast.Store) and id(n) not in comps]
            calls = any(isinstance(n, ast.Call) and getattr(n.func, "id", "") == "_" for n in body)
            if stores and calls:
                problems.append(f"{path.name}:{fn.name} assigns _ at {stores}")
    return problems
