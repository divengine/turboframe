# SPDX-License-Identifier: GPL-3.0-or-later
"""TurboFrame's Spanish catalogue: every text the code marks is in it, translated with the same placeholders and
hotkey marks, one cell wide, nothing it holds is stale, the template lists the same texts, and the compiled .mo
says the same as the .po (turboframe.testing.i18n; python -m turboframe.i18n_tools --domain turboframe
--src src/turboframe all)."""

from __future__ import annotations

from pathlib import Path

from turboframe.testing.i18n import catalogue_problems, local_underscore_problems, read_po

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src" / "turboframe"
LOCALE = SRC / "locale"
PO = LOCALE / "es" / "LC_MESSAGES" / "turboframe.po"


def test_the_spanish_catalogue():
    assert catalogue_problems(PO, src=SRC) == []


def test_the_template_lists_the_catalogues_texts():
    assert {e.ids for e in read_po(LOCALE / "turboframe.pot")} == {e.ids for e in read_po(PO)}


def test_no_local_underscore_hides_gettext():
    assert local_underscore_problems(SRC) == []
