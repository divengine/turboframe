# SPDX-License-Identifier: GPL-3.0-or-later
"""TurboFrame's Spanish catalogue: every text the code marks is in it, translated with the same placeholders and
hotkey marks, nothing it holds is stale, and the compiled .mo says the same as the .po."""

from __future__ import annotations

import ast
import gettext
import string
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LOCALE = ROOT / "src" / "turboframe" / "locale"
PO = LOCALE / "es" / "LC_MESSAGES" / "turboframe.po"


def marked() -> set[str]:
    """The msgids of _(), N_() and ngettext() calls on a literal, in src/."""
    found = set()
    for path in (ROOT / "src").rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Call) and getattr(node.func, "id", getattr(node.func, "attr", "")) in (
                    "_", "N_", "ngettext"):
                found.update(a.value for a in node.args[:2] if isinstance(a, ast.Constant) and isinstance(a.value, str))
    return found


def po_records() -> list[dict[str, str]]:
    """The .po's entries: msgid, msgstr, and for a plural msgid_plural, msgstr[0] and msgstr[1]."""
    records, current, key = [], {}, None
    for line in PO.read_text(encoding="utf-8").splitlines() + [""]:
        if line.startswith(("msgid ", "msgid_plural ", "msgstr ", "msgstr[")):
            key, rest = line.split(" ", 1)
            if key == "msgid" and current:
                records.append(current)
                current = {}
            current[key] = ast.literal_eval(rest)
        elif line.startswith('"') and key:
            current[key] += ast.literal_eval(line)
    if current:
        records.append(current)
    return [r for r in records if r["msgid"]]  # not the header


def po_entries() -> dict[str, str]:
    """msgid -> its translation; a plural gives its singular and its plural, each with its form."""
    entries = {}
    for r in po_records():
        if "msgid_plural" in r:
            entries[r["msgid"]], entries[r["msgid_plural"]] = r["msgstr[0]"], r["msgstr[1]"]
        else:
            entries[r["msgid"]] = r["msgstr"]
    return entries


def fields(text: str) -> Counter:
    return Counter(f for _, f, _, _ in string.Formatter().parse(text) if f is not None)


def test_every_marked_text_is_in_the_catalogue_and_nothing_stale():
    ids = set(po_entries())
    assert sorted(marked() - ids) == [], "marked, not in the catalogue"
    assert sorted(ids - marked()) == [], "in the catalogue, marked nowhere"


def test_every_text_is_translated_with_its_placeholders_and_hotkey():
    for msgid, msgstr in po_entries().items():
        assert msgstr, f"untranslated: {msgid!r}"
        assert fields(msgid) == fields(msgstr), (msgid, msgstr)
        assert msgid.count("~") == msgstr.count("~"), (msgid, msgstr)


def test_the_compiled_catalogue_is_up_to_date():
    with (PO.with_suffix(".mo")).open("rb") as mo:
        compiled = gettext.GNUTranslations(mo)
    for r in po_records():
        if "msgid_plural" in r:
            got = [compiled.ngettext(r["msgid"], r["msgid_plural"], n) for n in (1, 2)]
            assert got == [r["msgstr[0]"], r["msgstr[1]"]], "pybabel compile -d src/turboframe/locale -D turboframe"
        else:
            assert compiled.gettext(r["msgid"]) == r["msgstr"], "pybabel compile -d src/turboframe/locale -D turboframe"
