# SPDX-License-Identifier: GPL-3.0-or-later
"""Window palettes (#652): TVWindow(palette=...) with blue, cyan, gray, red, magenta and green, the same names
and roles in every theme (docs/window-palettes.md)."""

from __future__ import annotations

import dataclasses
import time

import pytest
from textual_vision.constants import Command
from textual_vision.list_box import ListBox
from textual_vision.menus import Menu, MenuItem, SubMenu

from turboframe.ui import themes
from turboframe.ui.app import DesktopApp
from turboframe.ui.debugwindows import CallStackWindow, ListWindow
from turboframe.ui.themes import CGA, THEMES, WINDOW_PALETTES, WINDOW_ROLES, _light
from turboframe.ui.windows import TVWindow

COLOURED = [p for p in WINDOW_PALETTES if p != "blue"]


@pytest.fixture(autouse=True)
def full_colour():
    """In true colour, whatever an earlier test (a 16-colour desktop) left behind, and left that way."""
    themes.set_ansi16(False)
    yield
    themes.set_ansi16(False)
    themes.use(themes.DEFAULT)


def ratio(a: str, b: str) -> float:
    la, lb = _light(a), _light(b)
    return (max(la, lb) + 0.05) / (min(la, lb) + 0.05)


@pytest.mark.parametrize("theme", list(THEMES))
def test_every_theme_has_every_palette_and_role(theme):
    palette = THEMES[theme]
    variables = palette.textual_theme().variables
    for name in WINDOW_PALETTES:
        roles = palette.window_roles(name)
        assert list(roles) == list(WINDOW_ROLES)
        assert all(v.startswith("#") and len(v) == 7 for v in roles.values())
        assert all(variables[f"tf-window-{name}-{role}"] == roles[role] for role in WINDOW_ROLES)


@pytest.mark.parametrize("theme", list(THEMES))
def test_the_palettes_are_legible_and_tell_their_states_apart(theme):
    palette = THEMES[theme]
    for name in COLOURED:
        r = palette.window_roles(name)
        where = f"{theme}/{name}"
        assert ratio(r["text"], r["bg"]) >= 4.5, where
        assert ratio(r["list-text"], r["list-bg"]) >= 4.5, where
        assert ratio(r["selected"], r["selected-bg"]) >= 4.5, where
        assert ratio(r["selected-passive"], r["selected-passive-bg"]) >= 3.0, where
        assert ratio(r["title"], r["bg"]) >= 3.0, where
        assert ratio(r["frame"], r["bg"]) >= 2.2, where  # Turbo Vision's white frame on gray is 2.3
        assert r["frame"] != r["frame-passive"], where  # the active window is told from the others
        assert r["selected-bg"] != r["list-bg"] and r["selected-passive-bg"] != r["list-bg"], where
        assert (r["selected"], r["selected-bg"]) != (r["selected-passive"], r["selected-passive-bg"]), where


@pytest.mark.parametrize("theme", list(THEMES))
def test_the_six_palettes_differ_in_each_theme(theme):
    palette = THEMES[theme]
    looks = {name: tuple(palette.window_roles(name)[r] for r in ("bg", "text", "frame", "selected-bg"))
             for name in WINDOW_PALETTES}
    assert len(set(looks.values())) == len(WINDOW_PALETTES), looks


@pytest.mark.parametrize("theme", list(THEMES))
def test_blue_is_the_window_the_theme_always_drew(theme):
    palette = THEMES[theme]
    blue = palette.window_roles("blue")
    chrome = palette.chrome
    assert blue["bg"] == palette.hex(chrome.variables["window-content-background"])
    assert blue["frame"] == blue["title"] == palette.hex(str(chrome.foreground))
    assert blue["icon"] == palette.hex(chrome.variables["frame-icon"])


@pytest.mark.parametrize("theme", list(THEMES))
def test_cyan_is_the_debugger_windows_colours(theme):
    """The debugger's windows take the cyan palette: it is made of their roles, so they look as before."""
    palette = THEMES[theme]
    cyan = palette.window_roles("cyan")
    for role, debug in (("bg", "debug-bg"), ("text", "debug-text"), ("title", "debug-title"),
                        ("frame", "debug-frame"), ("frame-passive", "debug-frame-passive")):
        assert cyan[role] == palette.colour(debug), (theme, role)
    assert cyan["icon"] == palette.hex(palette.chrome.variables["frame-icon"])


def test_the_classic_cyan_window_is_turbo_visions():
    cyan = THEMES["turbo-pascal"].window_roles("cyan")
    assert (cyan["bg"], cyan["title"], cyan["frame"], cyan["frame-passive"]) == (
        CGA["cyan"], CGA["black"], CGA["white"], CGA["black"])
    assert (cyan["list-text"], cyan["list-bg"]) == (CGA["black"], CGA["cyan"])
    assert (cyan["selected"], cyan["selected-bg"]) == (CGA["cyan"], CGA["black"])


def test_a_phosphor_theme_keeps_its_hue_in_every_palette():
    for name in ("phosphor-green", "phosphor-amber-black"):
        palette = THEMES[name]
        allowed = {v.upper() for v in dataclasses.asdict(themes.PHOSPHORS[name]).values() if isinstance(v, str)}
        for window in COLOURED:
            assert {v.upper() for v in palette.window_roles(window).values()} <= allowed, (name, window)


def test_a_theme_without_window_palettes_gets_coherent_ones():
    """An older or an application's theme: cyan from its debugger roles, the others from the classic table in
    its own slots, blue from its chrome."""
    base = THEMES["modern-dark"]
    older = dataclasses.replace(base, name="older", windows={}, _styles={})
    assert older.window_roles("cyan")["bg"] == base.colour("debug-bg")
    assert older.window_roles("red")["bg"].upper() == base.ansi["red"].upper()
    assert older.window_roles("blue") == base.window_roles("blue")
    assert "tf-window-green-frame" in older.textual_theme().variables


def test_16_colours_snap_the_palettes_to_slots():
    themes.set_ansi16(True)
    red = THEMES["modern-dark"].window_roles("red")
    assert {v.upper() for v in red.values()} <= {v.upper() for v in CGA.values()}


def test_an_unknown_palette_is_refused():
    with pytest.raises(ValueError):
        TVWindow("x", palette="purple")
    with pytest.raises(ValueError):
        THEMES["turbo-pascal"].window_roles("purple")
    window = TVWindow("x")
    with pytest.raises(ValueError):
        window.palette = "yellow"
    assert window.palette == "blue"


def test_the_palette_is_a_class_of_the_window_and_blue_adds_none():
    window = TVWindow("x")
    assert window.palette == "blue" and not any(c.startswith("-palette-") for c in window.classes)
    window.palette = "red"
    assert "-palette-red" in window.classes
    window.palette = "green"
    assert "-palette-green" in window.classes and "-palette-red" not in window.classes
    window.palette = "blue"
    assert not any(c.startswith("-palette-") for c in window.classes)
    assert TVWindow("y", palette="magenta").palette == "magenta"
    assert ListWindow("Watches").palette == CallStackWindow("Call stack").palette == "cyan"


async def wait_for(pilot, predicate, *, timeout: float = 10.0, what: str = "") -> None:
    deadline = time.monotonic() + timeout
    while not predicate():
        if time.monotonic() > deadline:
            raise AssertionError(f"timed out waiting for {what or predicate}")
        await pilot.pause(0.02)


class Desk(DesktopApp):
    def init_menu_bar(self):
        return Menu([SubMenu("~F~ile", MenuItem("E~x~it", Command.QUIT, "alt+x"))])


class Listing(TVWindow):
    def compose_content(self):
        yield ListBox(["one", "two"])


async def test_each_window_takes_its_palette_and_its_siblings_keep_theirs():
    app = Desk(palette="turbo-pascal")
    async with app.run_test(size=(100, 30)) as pilot:
        red, blue = Listing("Red", palette="red"), Listing("Blue")
        app.insert_window(blue)
        app.insert_window(red)
        colours = THEMES["turbo-pascal"]
        await wait_for(pilot, lambda: red.query(ListBox) and red.query_one(ListBox).is_mounted, what="the list")
        assert red.styles.background.hex.upper() == colours.window_roles("red")["bg"].upper()
        assert blue.styles.background.hex.upper() == colours.hex(
            colours.chrome.variables["window-content-background"]).upper()
        normal = red.query_one(ListBox).get_component_rich_style("list-viewer--normal")
        assert normal.bgcolor.triplet.hex.upper() == colours.window_roles("red")["list-bg"].upper()
        red.palette = "cyan"
        cyan = colours.window_roles("cyan")["bg"].upper()
        await wait_for(pilot, lambda: red.styles.background.hex.upper() == cyan, what="the cyan palette")
        app.theme = "modern-dark"
        dark = THEMES["modern-dark"].window_roles("cyan")["bg"].upper()
        await wait_for(pilot, lambda: red.styles.background.hex.upper() == dark, what="the new theme")


async def test_the_demo_shows_the_six_palettes_and_changes_theme_and_state():
    import importlib.util
    from pathlib import Path

    spec = importlib.util.spec_from_file_location(
        "palettes_demo", Path(__file__).resolve().parents[1] / "examples" / "palettes.py")
    demo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(demo)
    app = demo.Palettes("turbo-pascal")
    async with app.run_test(size=(150, 45)) as pilot:
        windows = [w for w in app.windows() if isinstance(w, TVWindow)]
        assert sorted(w.palette for w in windows) == sorted(WINDOW_PALETTES)

        def active() -> list:
            return [w for w in windows if w.query_one("IndicatorFrame").active]

        await wait_for(pilot, lambda: len(active()) == 1, what="one active window")
        first = app.active_window()
        assert active() == [first]
        await pilot.press("f6")
        await wait_for(pilot, lambda: app.active_window() is not first, what="F6")
        app.active_window().palette = "green"
        app.theme = "phosphor-amber"
        green = THEMES["phosphor-amber"].window_roles("green")["bg"].upper()
        await wait_for(pilot, lambda: app.active_window().styles.background.hex.upper() == green, what="repaint")
