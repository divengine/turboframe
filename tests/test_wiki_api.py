# SPDX-License-Identifier: GPL-3.0-or-later
"""tools/wiki_api.py: every module of turboframe.ui has its page in the wiki's API reference."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

import wiki_api  # noqa: E402


def test_every_ui_module_is_in_the_reference():
    ui = ROOT / "src" / "turboframe" / "ui"
    modules = {f"turboframe.ui.{p.stem}" for p in ui.glob("*.py")
               if not p.stem.startswith("_") and "__all__" in p.read_text(encoding="utf-8")}
    assert modules - set(wiki_api.MODULES) == set()
    assert set(wiki_api.MODULES) - set(wiki_api.SUMMARY) == set()  # each with its line in the index
