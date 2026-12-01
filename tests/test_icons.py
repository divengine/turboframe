# SPDX-License-Identifier: GPL-3.0-or-later
"""File marks: one ASCII cell each, by name before extension, coloured by the theme; an application adds its own."""

from pathlib import Path

import pytest
from rich.cells import cell_len

from turboframe.ui import icons, themes


@pytest.fixture
def true_colour():
    """In full colour, whatever an earlier test detected (a CI terminal has 16 colours)."""
    was = themes.ansi16()
    themes.set_ansi16(False)
    yield
    themes.set_ansi16(was)


def test_marks_by_name_then_extension_in_the_theme(true_colour):
    palette = themes.get("turbo-pascal")
    assert icons.mark_for(Path("a/b.PY"), palette) == ("@", palette.hex("yellow"))  # the case of the suffix
    assert icons.mark_for(Path("LICENSE"), palette) == ("c", palette.hex("lightgray"))
    assert icons.mark_for(Path("x.unknown"), palette) == ("-", palette.hex("lightgray"))
    amber = themes.get("phosphor-amber")
    assert icons.mark_for(Path("b.py"), amber)[1] == amber.hex("yellow") != palette.hex("yellow")


def test_every_mark_is_one_ascii_cell():
    for mark, slot in [*icons.BY_EXTENSION.values(), *icons.BY_NAME.values(), icons.FILE]:
        assert len(mark) == 1 and mark.isascii() and cell_len(mark) == 1 and slot in themes.SLOTS


def test_an_application_adds_its_own(monkeypatch):
    monkeypatch.setattr(icons, "BY_EXTENSION", {**icons.BY_EXTENSION, ".po": ('"', "lightmagenta")})
    monkeypatch.setattr(icons, "BY_NAME", {**icons.BY_NAME, "__manifest__.py": ("&", "lightred")})
    palette = themes.get("turbo-pascal")
    assert icons.mark_for(Path("es.po"), palette)[0] == '"'
    assert icons.mark_for(Path("addon/__manifest__.py"), palette)[0] == "&"  # the name wins over .py
    assert icons.mark_for(Path("models.py"), palette)[0] == "@"
