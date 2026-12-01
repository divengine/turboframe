# SPDX-License-Identifier: GPL-3.0-or-later
# Adapted from divengine/divide, tests/test_themes.py (the palette tests), 1d59adf359eea5a8aab8542fba4eed00bb93542b;
# changes: turboframe.ui.themes; $tf-* variables; Div's token kinds left out (divide keeps them); adds the
# registration of an application's token kinds, the CSS alias and the translated labels.
"""Colour themes: the same roles in every theme, legible syntax, 16- and 256-colour fallbacks, the
monochrome phosphor themes, $tf-* variables and an application's own tokens and prefix."""

import dataclasses

import pytest
from rich.color import Color, ColorSystem
from textual_vision.themes import THEME_TURBO_C, THEME_TURBO_PASCAL

from turboframe import i18n
from turboframe.ui import themes


@pytest.fixture(autouse=True)
def reset():
    yield
    themes.set_ansi16(False)
    themes.use(themes.DEFAULT)


def luminance(hex_: str) -> float:
    def channel(c: int) -> float:
        c /= 255
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4

    r, g, b = (int(hex_[i:i + 2], 16) for i in (1, 3, 5))
    return 0.2126 * channel(r) + 0.7152 * channel(g) + 0.0722 * channel(b)


def contrast(a: str, b: str) -> float:
    la, lb = sorted((luminance(a), luminance(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)



@pytest.mark.parametrize("name", ["turbo-pascal", "turbo-c"])
def test_borland_themes_keep_their_colours(name):
    palette = themes.get(name)
    library = {"turbo-pascal": THEME_TURBO_PASCAL, "turbo-c": THEME_TURBO_C}[name]
    theme = palette.textual_theme()
    for f in dataclasses.fields(library):  # the chrome is textual-vision's own theme, untouched
        if f.name != "variables":
            assert getattr(theme, f.name) == getattr(library, f.name), f.name
    assert library.variables.items() <= theme.variables.items()
    assert (palette.colour("desktop"), palette.colour("desktop-pattern")) == ("#AAAAAA", "#0000AA")
    assert (palette.colour("editor-text"), palette.colour("editor-bg")) == ("#FFFF55", "#0000AA")
    assert (palette.colour("output-text"), palette.colour("output-bg")) == ("#FFFFFF", "#000000")
    assert (palette.colour("shadow-text"), palette.colour("shadow")) == ("#555555", "#000000")
    styles = palette.token_styles()  # the framework's own kinds, as divide and turbodoo drew them
    assert (styles["diag.error"].color.name.upper(), styles["diag.error"].bgcolor.name.upper()) == (themes.CGA["white"], themes.CGA["red"])
    assert styles["diag.warning"].bgcolor.name.upper() == themes.CGA["brown"]
    assert styles["diff.meta"].bold


@pytest.mark.parametrize("palette", themes.THEMES.values(), ids=list(themes.THEMES))
def test_every_theme_gives_every_colour(palette):
    assert set(palette.ansi) == set(themes.SLOTS)
    assert set(palette.ui) == set(themes.UI_ROLES)
    assert set(palette.syntax) == set(themes.SYNTAX_ROLES)
    for fg, bg, _ in themes.TOKENS.values():
        assert fg is None or fg in themes.SYNTAX_ROLES
        assert bg is None or bg in themes.SYNTAX_ROLES
    for role in (*themes.UI_ROLES, *themes.SYNTAX_ROLES):
        Color.parse(palette.colour(role))  # a real colour, slot or RGB
    variables = palette.textual_theme().variables
    library_keys = set(THEME_TURBO_PASCAL.variables)
    assert library_keys <= set(variables)  # textual-vision's widgets find theirs


@pytest.mark.parametrize("palette", themes.THEMES.values(), ids=list(themes.THEMES))
def test_syntax_is_legible(palette):
    bg = palette.colour("editor-bg")
    assert contrast(palette.colour("editor-text"), bg) >= 4.5
    for role in ("keyword", "name", "variable", "builtin", "string", "type", "number", "constant",
                 "modifier", "comment", "operator", "punct", "special", "markup", "module"):
        assert contrast(palette.colour(role), bg) >= 3.0, role
    for fg, back in (("error", "error-bg"), ("focus", "focus-bg"), ("inserted", "inserted-bg"), ("deleted", "deleted-bg"),
                     ("info-text", "info-bg"), ("list-focused", "list-focused-bg"),
                     ("history-focused", "history-focused-bg"), ("history-frame", "history-bg")):
        assert contrast(palette.colour(fg), palette.colour(back)) >= 3.0, fg
    # the chosen file of a list elsewhere: Turbo Vision's yellow on cyan is 2.7
    assert contrast(palette.colour("list-selected"), palette.colour("list-bg")) >= 2.5
    for fg, back in (("help-text", "help-bg"), ("debug-text", "debug-bg"), ("output-text", "output-bg"),
                     ("list-text", "list-bg"), ("history-text", "history-bg")):
        assert contrast(palette.colour(fg), palette.colour(back)) >= 4.5, fg


def test_modern_dark_chrome_is_legible():
    theme = themes.get("modern-dark").textual_theme()
    v = theme.variables
    assert contrast(v["text"], theme.surface) >= 4.5  # menus, dialogs
    assert contrast(v["text"], theme.accent) >= 3.0  # the selected menu item
    assert contrast(theme.surface, theme.accent) >= 3.0  # the selected list item
    assert contrast(theme.foreground, theme.background) >= 4.5  # frames
    assert contrast(v["input-fg"], v["input-bg"]) >= 4.5
    assert contrast(v["button-face-fg"], v["button-face-bg"]) >= 4.5


ANSI_INDEX = dict(zip(themes.SLOTS, (0, 4, 2, 6, 1, 5, 3, 7, 8, 12, 10, 14, 9, 13, 11, 15)))
PAIRS = [("editor-text", "editor-bg"), ("help-text", "help-bg"), ("debug-text", "debug-bg"), ("output-text", "output-bg")]


COLOURED = [p for p in themes.THEMES.values() if not p.monochrome]
MONOCHROME = [p for p in themes.THEMES.values() if p.monochrome]


@pytest.mark.parametrize("palette", COLOURED, ids=[p.name for p in COLOURED])
def test_16_colours_keep_the_slots(palette):
    themes.set_ansi16(True)
    for slot, rgb in palette.ansi.items():
        assert Color.parse(palette.hex(rgb)).downgrade(ColorSystem.STANDARD).number == ANSI_INDEX[slot], slot
    for fg, bg in PAIRS:  # still two colours, not one
        a, b = (Color.parse(palette.colour(r)).downgrade(ColorSystem.STANDARD).number for r in (fg, bg))
        assert a != b, fg
    themes.set_ansi16(False)
    for fg, bg in PAIRS:  # and in the 256-colour cube
        a, b = (Color.parse(palette.colour(r)).downgrade(ColorSystem.EIGHT_BIT).number for r in (fg, bg))
        assert a != b, fg


# ------------------------------------------------------------------ the phosphor themes
def number16(palette, value: str) -> int:
    return Color.parse(palette.hex(value)).downgrade(ColorSystem.STANDARD).number


def every_colour(palette) -> list[str]:
    """Every colour the theme draws: its slots, roles, token styles and textual-vision's chrome."""
    theme = palette.textual_theme()
    out = [palette.ansi[s] for s in themes.SLOTS] + [palette.colour(r) for r in (*themes.UI_ROLES, *themes.SYNTAX_ROLES)]
    out += [getattr(theme, f.name) for f in dataclasses.fields(theme)
            if isinstance(getattr(theme, f.name), str) and getattr(theme, f.name).startswith("#")]
    out += [v for v in theme.variables.values() if isinstance(v, str) and v.startswith("#") and len(v) == 7]
    for style in palette.token_styles().values():
        out += [c.name for c in (style.color, style.bgcolor) if c is not None]
    return out


def hue_of(value: str) -> float | None:
    import colorsys
    r, g, b = (int(value[i:i + 2], 16) / 255 for i in (1, 3, 5))
    h, l, s = colorsys.rgb_to_hls(r, g, b)
    return None if s < 0.08 or l < 0.02 else h * 360


@pytest.mark.parametrize("palette", MONOCHROME, ids=[p.name for p in MONOCHROME])
def test_a_phosphor_theme_is_one_hue_everywhere(palette):
    hues = {round(h) for h in (hue_of(v) for v in every_colour(palette)) if h is not None}
    if palette.name == "phosphor-white":
        assert hues == set()  # grays only
    else:
        assert max(hues) - min(hues) <= 12, hues  # green or amber, nothing else


@pytest.mark.parametrize("palette", MONOCHROME, ids=[p.name for p in MONOCHROME])
def test_16_colours_stay_in_the_hue(palette):
    """With 16 colours a monochrome theme uses only black and its hue's slots (white: the grays),
    and keeps text apart from its background."""
    themes.set_ansi16(True)
    allowed = {ANSI_INDEX[s] for s in palette.ansi16_slots}
    assert {number16(palette, v) for v in every_colour(palette)} <= allowed
    for fg, bg in PAIRS + [("editor-selection", "editor-selection-bg"), ("execution", "execution-bg"),
                           ("breakpoint", "breakpoint-bg"), ("list-focused", "list-focused-bg"),
                           ("error", "error-bg"), ("focus", "focus-bg"), ("history-focused", "history-focused-bg")]:
        a, b = (Color.parse(palette.colour(r)).downgrade(ColorSystem.STANDARD).number for r in (fg, bg))
        assert a != b, fg
    themes.set_ansi16(False)
    for fg, bg in PAIRS:  # the 256-colour cube keeps them apart too
        a, b = (Color.parse(palette.colour(r)).downgrade(ColorSystem.EIGHT_BIT).number for r in (fg, bg))
        assert a != b, fg


@pytest.mark.parametrize("palette", MONOCHROME, ids=[p.name for p in MONOCHROME])
def test_a_phosphor_theme_is_legible_without_hue(palette):
    theme = palette.textual_theme()
    v = theme.variables
    assert contrast(v["text"], theme.surface) >= 4.5  # menus, dialogs
    assert contrast(v["tf-menu-active"], theme.accent) >= 4.5  # the menu item under the bar: reverse
    assert contrast(theme.surface, theme.accent) >= 4.5  # a list's chosen item: reverse
    assert contrast(v["menu-hotkey"], theme.surface) >= 4.5
    assert contrast(v["input-fg"], v["input-bg"]) >= 4.5
    assert contrast(v["button-face-fg"], v["button-face-bg"]) >= 4.5
    assert contrast(v["button-focused-fg"], v["button-focused-bg"]) >= 4.5
    assert contrast(v["button-disabled-fg"], v["button-disabled-bg"]) < contrast(v["button-face-fg"], v["button-face-bg"])
    for fg, bg in (("editor-selection", "editor-selection-bg"), ("execution", "execution-bg"),
                   ("breakpoint", "breakpoint-bg"), ("debug-selected", "debug-selected-bg"),
                   ("help-selected", "help-selected-bg"), ("diff-text", "diff-add-line"), ("diff-text", "diff-del-line"),
                   ("diff-text", "diff-mod-line"), ("diff-text", "diff-add-word"), ("diff-file", "diff-file-bg")):
        assert contrast(palette.colour(fg), palette.colour(bg)) >= 4.5, fg
    # states told apart by light, not hue: an error's bar is brighter than a warning's
    assert luminance(palette.colour("error-bg")) > luminance(palette.colour("warning-bg"))
    assert luminance(palette.colour("execution-bg")) > luminance(palette.colour("breakpoint-bg"))
    assert luminance(palette.colour("diff-add-line")) != luminance(palette.colour("diff-del-line"))


@pytest.mark.parametrize("palette", MONOCHROME, ids=[p.name for p in MONOCHROME])
def test_a_phosphor_theme_tells_states_apart_by_attributes(palette):
    styles = palette.token_styles()
    error, warning = styles["diag.error"], styles["diag.warning"]
    assert (error.bgcolor, error.bold, error.underline) != (warning.bgcolor, warning.bold, warning.underline)
    assert warning.underline and error.bold
    assert styles["diff.del"].strike and not styles["diff.add"].strike
    assert palette.marks  # breakpoints, the execution line and Git's changes get a mark in the margin


@pytest.mark.parametrize("pair", [("phosphor-green", "phosphor-green-black"), ("phosphor-amber", "phosphor-amber-black")])
def test_a_tinted_theme_and_its_black_one_differ_only_in_the_dark(pair):
    tinted, black = (themes.get(n) for n in pair)
    assert black.colour("editor-bg") == "#000000" and black.colour("desktop") == "#000000"
    assert tinted.colour("editor-bg") != "#000000" and hue_of(tinted.colour("editor-bg")) is not None
    dark = {themes.PHOSPHORS[pair[0]].bg, themes.PHOSPHORS[pair[0]].panel, themes.PHOSPHORS[pair[0]].raised}
    for role in (*themes.UI_ROLES, *themes.SYNTAX_ROLES):
        a, b = tinted.colour(role), black.colour(role)
        assert a == b or a in dark, role  # the same light for text and states; only the surfaces change
    assert tinted.token_attrs == black.token_attrs and tinted.ansi16_slots == black.ansi16_slots


def test_the_existing_themes_did_not_change():
    for name in ("turbo-pascal", "turbo-c", "free-pascal", "modern-dark"):
        palette = themes.get(name)
        assert not palette.monochrome and not palette.marks and not palette.token_attrs
        assert palette.textual_theme().variables["tf-menu-active"] == palette.chrome.variables["text"]
        assert palette.textual_theme().variables["tf-hotkey-style"] == "none"
        assert palette.syntax["warning"] == palette.syntax["error"]  # a warning's text as before



# ------------------------------------------------------------------ what an application adds
def test_an_application_registers_its_own_token_kinds():
    palette = themes.get("turbo-pascal")
    assert "myapp.keyword" not in palette.token_styles()
    themes.token("keyword", "myapp.keyword", bold=True)
    themes.PHOSPHOR_ATTRS["myapp.comment"] = {"italic": True}
    themes.token("comment", "myapp.comment")
    try:
        style = palette.token_styles()["myapp.keyword"]  # the cache saw the new kind
        assert style.bold and style.color.name.upper() == themes.CGA["white"]
        assert themes.get("phosphor-green").token_styles()["myapp.comment"].italic
        assert not palette.token_styles()["myapp.comment"].italic  # only the phosphor themes take the attributes
    finally:
        del themes.TOKENS["myapp.keyword"], themes.TOKENS["myapp.comment"], themes.PHOSPHOR_ATTRS["myapp.comment"]
        for p in themes.THEMES.values():
            p._styles.clear()


def test_the_roles_are_tf_variables_and_an_old_prefix_is_kept():
    variables = themes.get("turbo-pascal").textual_theme().variables
    for role in themes.UI_ROLES:
        assert variables[f"tf-{role}"] == themes.get("turbo-pascal").colour(role)
    assert "myapp-desktop" not in variables
    themes.add_css_alias("myapp")
    themes.add_css_alias("myapp")  # once
    try:
        variables = themes.get("modern-dark").textual_theme().variables
        for name in (*themes.UI_ROLES, "menu-active", "hotkey-style"):
            assert variables[f"myapp-{name}"] == variables[f"tf-{name}"], name
    finally:
        themes._aliases.remove("myapp")


def test_the_labels_are_translated_where_they_are_shown():
    palette = themes.get("modern-dark")
    assert palette.label == "~M~odern dark"  # a msgid, made at import before any language was chosen
    try:
        i18n.use("es")
        assert i18n._(palette.label) != palette.label
        assert i18n._(themes.DEPTH_LABELS["16"]) != themes.DEPTH_LABELS["16"]
    finally:
        i18n.use("en")
