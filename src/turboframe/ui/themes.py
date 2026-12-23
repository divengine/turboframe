# SPDX-License-Identifier: GPL-3.0-or-later
# Adapted from divengine/divide, src/divide/themes.py, 1d59adf359eea5a8aab8542fba4eed00bb93542b;
# and divengine/turbodoo, src/turbodoo/tui/themes.py, a7c65ca882a3fd627f12d880a5ef6a85d03e054e;
# changes: the palettes, roles and colour logic shared; each application registers its own token kinds
# (token()) and phosphor attributes (PHOSPHOR_ATTRS); the CSS variables are $tf-<role>, and an
# application's old prefix ($divide-, $turbodoo-) is kept as an alias (add_css_alias()); TurboFrame's i18n.
# treesitter_tokens: turbodoo's capture table, src/turbodoo/tui/themes.py,
# d3e92f8d8683ce493726d0947dcc60ef7f07119b; divide's (prefixed ts.) is the same.
"""Colour themes: every colour a Turbo Vision desktop draws, in one place.

A theme (``Palette``) has four parts:

- ``ansi``: its 16 colours, by the names of the BIOS text-mode slots (black,
  blue, ... yellow, white). File marks and the Borland themes speak in slots.
- ``chrome``: the Textual theme of textual-vision's widgets (menus, dialogs,
  buttons, frames, status line). The Borland themes are textual-vision's own.
- ``ui``: the roles of the desktop's windows (desktop, editor, output, debug
  and help windows, lists, progress bar, shadow...). Each is a slot name or a
  ``#RRGGBB``; the CSS sees them as ``$tf-<role>`` and the code asks
  ``palette.colour(role)``.
- ``syntax``: the colours of the syntax roles (keyword, variable, string...).
  ``TOKENS`` says which role, and which attributes, each token kind takes,
  the same in every theme: a theme only chooses colours.

TurboFrame registers only the token kinds it draws itself (diagnostics and
diffs). An application registers its own with ``token()`` when it starts
(its lexer's or tree-sitter's names), and its phosphor attributes in
``PHOSPHOR_ATTRS``. An application whose CSS says ``$myapp-<role>`` calls
``add_css_alias("myapp")`` and keeps it.

Colours are written in full RGB; Textual (through Rich) sends them as the
terminal can show them: true colour, the 256-colour cube or the 16 ANSI
colours (``set_ansi16``), by what the terminal says it supports.
"""

from __future__ import annotations

import dataclasses
from dataclasses import dataclass, field
from typing import Mapping

from rich.style import Style
from textual.theme import Theme
from textual_vision.themes import THEME_TURBO_C, THEME_TURBO_PASCAL

from turboframe.i18n import N_

__all__ = ["BUILT_IN", "CGA", "CONSOLE_SLOTS", "CSS_PREFIX", "DEFAULT", "DEPTHS", "DEPTH_LABELS", "MIN_CONTRAST", "NO_COLOR_THEME", "PHOSPHORS", "PHOSPHOR_ATTRS", "SLOTS",
           "SYNTAX_ROLES", "THEMES", "TOKENS", "UI_ROLES", "WINDOW_PALETTES", "WINDOW_ROLES", "Palette", "Phosphor", "add_css_alias", "ansi16", "current",
           "base_of", "derive", "get", "is_colour", "legibility_problems", "load_user_themes", "recolour", "register", "set_ansi16", "theme_data",
           "theme_from_data", "token", "treesitter_tokens", "unregister", "use"]

SLOTS = (
    "black", "blue", "green", "cyan", "red", "magenta", "brown", "lightgray",
    "darkgray", "lightblue", "lightgreen", "lightcyan", "lightred", "lightmagenta", "yellow", "white",
)  # in BIOS order: slot i is attribute colour i

# The 16 CGA/VGA text-mode colours, as Turbo Pascal and Turbo C showed them.
CGA = dict(zip(SLOTS, (
    "#000000", "#0000AA", "#00AA00", "#00AAAA", "#AA0000", "#AA00AA", "#AA5500", "#AAAAAA",
    "#555555", "#5555FF", "#55FF55", "#55FFFF", "#FF5555", "#FF55FF", "#FFFF55", "#FFFFFF",
)))

# Windows Terminal's Campbell scheme: the console colours Free Pascal's IDE gets
# on today's Windows.
CAMPBELL = dict(zip(SLOTS, (
    "#0C0C0C", "#0037DA", "#13A10E", "#3A96DD", "#C50F1F", "#881798", "#C19C00", "#CCCCCC",
    "#767676", "#3B78FF", "#16C60C", "#61D6D6", "#E74856", "#B4009E", "#F9F1A5", "#F2F2F2",
)))

# modern-dark's own 16, for the file marks and anything that asks for a slot.
MODERN = dict(zip(SLOTS, (
    "#16181D", "#4D8FE0", "#7EB866", "#3FA7B5", "#D4515D", "#B072D1", "#C98A4B", "#B6BCC8",
    "#5F6673", "#7DB4F5", "#A8DC8C", "#7FD8E3", "#FF7A85", "#D9A2F2", "#E8C77D", "#F3F5F8",
)))

# --------------------------------------------------------------------------
# Syntax: token kind -> (foreground role, background role, attributes). TurboFrame's own kinds are below;
# an application adds its lexer's or tree-sitter's with token().
TOKENS: dict[str, tuple[str | None, str | None, dict[str, bool]]] = {}


def token(fg: str | None, *kinds: str, bg: str | None = None, **attrs: bool) -> None:
    """Each of ``kinds`` takes the syntax role ``fg`` (and ``bg``) and ``attrs`` (bold, italic...)."""
    for kind in kinds:
        TOKENS[kind] = (fg, bg, attrs)
    for palette in THEMES.values() if "THEMES" in globals() else ():
        palette._styles.clear()  # the next token_styles() sees the new kinds


B = {"bold": True}
token("error", "diag.error", bg="error-bg")  # diagnostics, over the syntax colours
token("warning", "diag.warning", bg="warning-bg")  # its own colour: a number or a constant may be brown too
token("diff-add", "diff.add", bg="diff-add-bg")  # a diff's lines (Git): added, removed
token("diff-del", "diff.del", bg="diff-del-bg")
token("diff-mod", "diff.mod", bg="diff-mod-bg")  # our side of a conflict
token("diff-hunk", "diff.hunk")  # @@ -1,3 +1,4 @@
token("diff-meta", "diff.meta", **B)  # diff --git, index, ---, +++, a commit's header
del B

def treesitter_tokens(prefix: str = "") -> None:
    """Register the capture names of Textual's tree-sitter highlight queries (Python, XML, HTML, JavaScript,
    CSS, JSON, YAML, TOML, Markdown, SQL, Bash...) as token kinds, each with its syntax role, ``prefix`` before
    each name (an application whose own highlighter renames them: ``"ts."``). ``turboframe.ui.editor``
    registers them without a prefix."""
    def kinds(*names: str) -> list[str]:
        return [prefix + n for n in names]

    bold = {"bold": True}
    # in this order: a later line wins for a kind named twice (toml.type is a type)
    token("keyword", *kinds("keyword", "keyword.function", "keyword.return", "keyword.operator", "conditional",
                            "repeat", "exception", "include", "storageclass", "import", "media", "charset",
                            "keyframes", "supports", "namespace", "preproc", "toml.type", "heading",
                            "markup.heading"), **bold)
    token("markup", *kinds("tag", "markup"))
    token("name", *kinds("tag.attribute", "attribute", "property", "css.property", "yaml.field", "field", "label",
                         "function", "function.builtin", "function.method", "method", "constructor", "json.label"))
    token("builtin", *kinds("function.call", "method.call"))
    token("string", *kinds("string", "string.special", "string.special.symbol", "text.literal", "markup.raw",
                           "inline_code"))
    token("comment", *kinds("string.documentation"), italic=True)
    token("string", *kinds("text.uri", "link.uri", "markup.link"), underline=True)
    token("special", *kinds("string.escape", "link.label", "embedded", "punctuation.special", "regex.operator"))
    token("comment", *kinds("comment"))
    token("number", *kinds("number", "float", "toml.datetime"))
    token("constant", *kinds("constant", "boolean", "json.null"))
    token("constant", *kinds("constant.builtin"), **bold)
    token("type", *kinds("type", "type.builtin", "type.definition", "type.qualifier", "class", "type.class",
                         "toml.type"))
    token("variable", *kinds("variable", "parameter"))
    token("variable", *kinds("variable.builtin"), **bold)
    token("operator", *kinds("operator"))
    token("punct", *kinds("punctuation.bracket", "punctuation.delimiter", "tag.delimiter", "list.marker",
                          "heading.marker", "regex.punctuation.bracket"))
    token("error", *kinds("error", "html.end_tag_error", "toml.error"), bg="error-bg")
    PHOSPHOR_ATTRS.update({prefix + "comment": {"italic": True}, prefix + "string.documentation": {"italic": True}})


SYNTAX_ROLES = (
    "keyword", "name", "variable", "builtin", "string", "type", "number", "constant", "modifier",
    "comment", "operator", "punct", "special", "markup", "module",
    "error", "error-bg", "warning", "warning-bg", "focus", "focus-bg", "inserted", "inserted-bg", "deleted", "deleted-bg",
    "diff-add", "diff-add-bg", "diff-del", "diff-del-bg", "diff-hunk", "diff-meta", "diff-mod", "diff-mod-bg",
    # the diff viewer: a line's background, the words that changed in it
    "diff-text", "diff-add-line", "diff-add-word", "diff-del-line", "diff-del-word", "diff-mod-line",
    "diff-file", "diff-file-bg",
)

# The roles of the UI; every theme gives every one (tests/test_themes.py checks).
UI_ROLES = (
    "desktop", "desktop-pattern", "shadow", "shadow-text",
    "editor-bg", "editor-text", "editor-gutter", "editor-cursor", "editor-cursor-bg", "editor-cursor-line",
    "editor-bracket", "editor-bracket-bg", "editor-selection", "editor-selection-bg",
    "breakpoint", "breakpoint-bg", "execution", "execution-bg",
    "output-bg", "output-text", "output-gutter", "output-cursor", "output-cursor-bg",
    "output-selection", "output-selection-bg", "output-frame", "output-frame-passive",
    "debug-bg", "debug-text", "debug-frame", "debug-frame-passive", "debug-title", "debug-selected", "debug-selected-bg",
    "help-bg", "help-text", "help-bold", "help-code", "help-link", "help-url", "help-rule",
    "help-selected", "help-selected-bg", "help-frame", "help-frame-passive",
    "progress-fill", "progress-track", "progress-text", "verdict-error",
    "list-bg", "list-text", "list-selected", "list-focused", "list-focused-bg", "list-scroll",
    "list-match", "list-match-focused", "list-dim",
    "info-bg", "info-text",
    "history-bg", "history-text", "history-frame", "history-focused", "history-focused-bg",
    "dialog-frame", "dialog-title",
    # the console (turboframe.ui.console): its text, its background, its selection, and its 16 colours
    "console-bg", "console-text", "console-selection", "console-selection-bg",
    *(f"console-{name}" for name in (
        "black", "red", "green", "yellow", "blue", "magenta", "cyan", "white",
        "bright-black", "bright-red", "bright-green", "bright-yellow", "bright-blue", "bright-magenta", "bright-cyan",
        "bright-white")),
)

# The console's 16 colours, in ANSI order (0 black ... 15 bright white), as the slots of a palette: a program's
# red is the theme's red.
CONSOLE_SLOTS = ("black", "red", "green", "brown", "blue", "magenta", "cyan", "lightgray",
                 "darkgray", "lightred", "lightgreen", "yellow", "lightblue", "lightmagenta", "lightcyan", "white")


def _console_roles(bg: str, text: str, selection: str, selection_bg: str) -> dict[str, str]:
    names = UI_ROLES[-16:]
    return {"console-bg": bg, "console-text": text, "console-selection": selection,
            "console-selection-bg": selection_bg, **dict(zip(names, CONSOLE_SLOTS))}


# --------------------------------------------------------------------------
# Turbo Pascal's roles, in slots: the colours Borland's IDEs had.
BORLAND_UI = {
    "desktop": "lightgray", "desktop-pattern": "blue",  # TBackground 0x71: the ░ blue on gray
    "shadow": "black", "shadow-text": "darkgray",
    "editor-bg": "blue", "editor-text": "yellow", "editor-gutter": "cyan",
    "editor-cursor": "blue", "editor-cursor-bg": "yellow", "editor-cursor-line": "yellow",
    "editor-bracket": "white", "editor-bracket-bg": "cyan",
    "editor-selection": "blue", "editor-selection-bg": "lightgray",
    "breakpoint": "white", "breakpoint-bg": "red",  # Turbo Pascal's bars
    "execution": "black", "execution-bg": "cyan",
    "output-bg": "black", "output-text": "white", "output-gutter": "darkgray",  # the Output window
    "output-cursor": "black", "output-cursor-bg": "lightgray",
    "output-selection": "black", "output-selection-bg": "lightgray",
    "output-frame": "white", "output-frame-passive": "lightgray",
    "debug-bg": "cyan", "debug-text": "black", "debug-frame": "white", "debug-frame-passive": "black",
    "debug-title": "black", "debug-selected": "white", "debug-selected-bg": "red",  # Watches, Call stack
    "help-bg": "cyan", "help-text": "black", "help-bold": "white", "help-code": "blue",
    "help-link": "yellow", "help-url": "black", "help-rule": "lightgray",
    "help-selected": "yellow", "help-selected-bg": "blue", "help-frame": "white", "help-frame-passive": "lightgray",
    "progress-fill": "blue", "progress-track": "darkgray", "progress-text": "black",  # on the gray dialog
    "verdict-error": "lightred",
    # a dialog's lists (the files of File > Open, the histories): Turbo Pascal's own
    "list-bg": "cyan", "list-text": "black", "list-selected": "yellow",  # the chosen one, the list elsewhere
    "list-focused": "white", "list-focused-bg": "green", "list-scroll": "blue",  # the chosen one, in the list
    "list-match": "white", "list-match-focused": "yellow", "list-dim": "blue",  # Go to file: the letters typed, the folders
    "info-bg": "blue", "info-text": "cyan",  # File > Open's pane: the folder, the file under the bar
    "history-bg": "blue", "history-text": "white", "history-frame": "white",  # an input line's earlier entries
    "history-focused": "black", "history-focused-bg": "cyan",
    "dialog-frame": "white", "dialog-title": "white",  # a dialog's double frame and its title, on the gray
    **_console_roles("black", "lightgray", "black", "lightgray"),  # a DOS box: gray on black
}

# Keywords in the reserved-word white, names in light cyan, markup
# around it in the quieter cyan.
BORLAND_SYNTAX = {
    "keyword": "white", "name": "white", "variable": "lightcyan", "builtin": "lightgreen",
    "string": "lightgreen", "type": "lightgreen", "number": "lightmagenta", "constant": "lightmagenta",
    "modifier": "lightmagenta", "comment": "lightgray", "operator": "yellow", "punct": "yellow",
    "special": "lightred", "markup": "cyan", "module": "cyan",
    "error": "white", "error-bg": "red", "warning": "white", "warning-bg": "brown", "focus": "black", "focus-bg": "lightcyan",
    "inserted": "black", "inserted-bg": "lightgreen", "deleted": "white", "deleted-bg": "red",
    "diff-add": "white", "diff-add-bg": "green", "diff-del": "white", "diff-del-bg": "red",
    "diff-hunk": "lightcyan", "diff-meta": "yellow", "diff-mod": "white", "diff-mod-bg": "brown",
    "diff-text": "white", "diff-add-line": "#005A00", "diff-add-word": "#00A000",
    "diff-del-line": "#6A0000", "diff-del-word": "#B00000", "diff-mod-line": "#5A4A00",
    "diff-file": "black", "diff-file-bg": "cyan",
}

# Campbell's blue is lighter than CGA's: its cyan, light red and light magenta
# no longer read on it, so those roles take the Campbell colours that do.
FREE_PASCAL_SYNTAX = {
    **BORLAND_SYNTAX,
    "number": "brown", "constant": "brown", "modifier": "brown",
    "special": "lightcyan", "markup": "lightgray", "module": "lightgray",
}

FREE_PASCAL_UI = {
    **BORLAND_UI, "editor-gutter": "lightgray", "info-text": "lightcyan",  # Campbell's cyan is faint on its blue
    "dialog-frame": "black", "dialog-title": "black",  # its white is nearly its light gray
}

# --------------------------------------------------------------------------
# modern-dark: deep gray surfaces, light text, one blue accent.
_BG, _PANEL, _SURFACE, _RAISED = "#1A1D23", "#22262E", "#2B3039", "#3A404B"
_TEXT, _MUTED, _BRIGHT, _ACCENT = "#D8DCE3", "#8F97A5", "#F3F5F8", "#3D7BC4"

MODERN_CHROME = dataclasses.replace(
    THEME_TURBO_PASCAL,
    name="modern-dark",
    primary="#7DB4F5", secondary=_RAISED, accent=_ACCENT, foreground=_BRIGHT, background=_BG,
    surface=_SURFACE, panel=_PANEL, warning="#E8C77D", error="#FF7A85", success="#A8DC8C",
    variables={
        "text": _TEXT, "text-muted": _MUTED,
        "window-content-background": _BG,
        "block-cursor-foreground": _BG, "block-cursor-background": "#7DB4F5", "block-cursor-text-style": "bold",
        "input-cursor-foreground": _BG, "input-cursor-background": _TEXT, "input-cursor-text-style": "none",
        "scrollbar": _MUTED, "scrollbar-active": "#7DB4F5", "scrollbar-background": _PANEL,
        "scrollbar-background-hover": _PANEL, "scrollbar-background-active": _PANEL,
        "scrollbar-corner-color": _PANEL, "scrollbar-color-hover": "#7DB4F5",
        "input-fg": _BRIGHT, "input-bg": "#11141A", "input-selected-fg": _BRIGHT, "input-selected-bg": _ACCENT,
        "input-arrow": "#A8DC8C",
        "button-face-fg": _BRIGHT, "button-face-bg": "#355E8F", "button-default-fg": "#9FD0FF",
        "button-focused-fg": _BRIGHT, "button-focused-bg": "#4D8FE0",
        "button-disabled-fg": _MUTED, "button-disabled-bg": _RAISED, "button-hotkey": "#E8C77D",
        "button-shadow-fg": "#0E1014", "button-shadow-bg": _SURFACE,
        "label-highlight": _BRIGHT, "label-hotkey": "#E8C77D",
        "frame-icon": "#A8DC8C",
        "combo-arrow-fg": _BRIGHT, "combo-arrow-bg": "#355E8F", "combo-sides-fg": "#355E8F", "combo-sides-bg": _SURFACE,
        "cluster-fg": _TEXT, "cluster-bg": _RAISED, "cluster-focused-fg": _BRIGHT, "cluster-focused-bg": _RAISED,
        "cluster-hotkey": "#E8C77D", "cluster-disabled-fg": _MUTED, "cluster-disabled-bg": _RAISED,
        "link-color": "#7DB4F5", "link-background": "transparent", "link-color-hover": _BRIGHT,
        "link-background-hover": _ACCENT,
        "footer-foreground": _TEXT, "footer-background": _SURFACE, "footer-key-foreground": "#E8C77D",
        "footer-key-background": _SURFACE, "footer-description-foreground": _TEXT,
        "footer-description-background": _SURFACE,
        "menu-hotkey": "#E8C77D", "menu-hotkey-background": _SURFACE,
        "desktop-pattern-color": _PANEL,
    },
)

MODERN_UI = {
    "desktop": "#121419", "desktop-pattern": "#252932",
    "shadow": "#07080A", "shadow-text": "#4A505C",
    "editor-bg": _BG, "editor-text": _TEXT, "editor-gutter": "#5F6673",
    "editor-cursor": _BG, "editor-cursor-bg": "#7DB4F5", "editor-cursor-line": "#E8C77D",
    "editor-bracket": _BRIGHT, "editor-bracket-bg": "#3F4A5C",
    "editor-selection": _BRIGHT, "editor-selection-bg": "#2F4B70",
    "breakpoint": _BRIGHT, "breakpoint-bg": "#8E2B36", "execution": "#101216", "execution-bg": "#5FB8C4",
    "output-bg": "#101216", "output-text": _TEXT, "output-gutter": "#5F6673",
    "output-cursor": "#101216", "output-cursor-bg": _TEXT,
    "output-selection": _BRIGHT, "output-selection-bg": "#2F4B70",
    "output-frame": _TEXT, "output-frame-passive": "#5F6673",
    "debug-bg": _PANEL, "debug-text": _TEXT, "debug-frame": "#5FB8C4", "debug-frame-passive": "#5F6673",
    "debug-title": _TEXT, "debug-selected": "#101216", "debug-selected-bg": "#E8C77D",
    "help-bg": _PANEL, "help-text": _TEXT, "help-bold": _BRIGHT, "help-code": "#E8C77D",
    "help-link": "#7DB4F5", "help-url": "#B6BCC8", "help-rule": "#5F6673",
    "help-selected": "#101216", "help-selected-bg": "#7DB4F5", "help-frame": "#7DB4F5", "help-frame-passive": "#5F6673",
    "progress-fill": "#4D8FE0", "progress-track": _RAISED, "progress-text": _TEXT,
    "verdict-error": "#FF7A85",
    "list-bg": "#11141A", "list-text": _TEXT, "list-selected": "#E8C77D",
    "list-focused": _BRIGHT, "list-focused-bg": "#2F5F9E", "list-scroll": "#5F6673",
    "list-match": "#7DB4F5", "list-match-focused": "#E8C77D", "list-dim": "#8B93A1",
    "info-bg": "#1E3350", "info-text": "#9FD0FF",
    "history-bg": "#1E3350", "history-text": _TEXT, "history-frame": "#7DB4F5",
    "history-focused": _BRIGHT, "history-focused-bg": "#2F5F9E",
    "dialog-frame": _BRIGHT, "dialog-title": _BRIGHT,
    **_console_roles("#101216", _TEXT, _BRIGHT, "#2F4B70"),
}

MODERN_SYNTAX = {
    "keyword": "#C792EA", "name": "#82AAFF", "variable": "#7FD8E3", "builtin": "#5FB8C4",
    "string": "#A8DC8C", "type": "#E8C77D", "number": "#F2A36B", "constant": "#F2A36B",
    "modifier": "#E8C77D", "comment": "#8A93A3", "operator": "#89DDFF", "punct": "#A3ACBA",
    "special": "#FF7A85", "markup": "#F07178", "module": "#E8C77D",
    "error": _BRIGHT, "error-bg": "#8E2B36", "warning": _BRIGHT, "warning-bg": "#5A4A1F", "focus": "#101216", "focus-bg": "#7DB4F5",
    "inserted": "#101216", "inserted-bg": "#A8DC8C", "deleted": _BRIGHT, "deleted-bg": "#8E2B36",
    "diff-add": "#D8F0CC", "diff-add-bg": "#1F3A24", "diff-del": "#F5C6CB", "diff-del-bg": "#4A1F26",
    "diff-hunk": "#7FD8E3", "diff-meta": "#E8C77D", "diff-mod": _BRIGHT, "diff-mod-bg": "#5A4A1F",
    "diff-text": _TEXT, "diff-add-line": "#1C3326", "diff-add-word": "#2F6B40",
    "diff-del-line": "#3D1E24", "diff-del-word": "#83303C", "diff-mod-line": "#3D3520",
    "diff-file": _BRIGHT, "diff-file-bg": _RAISED,
}


# --------------------------------------------------------------------------
# Window palettes (TVWindow(palette=...)): the same six names in every theme, each with the same roles, so an
# application names a palette and every theme draws it in its own colours (docs/window-palettes.md has the matrix).
WINDOW_PALETTES = ("blue", "cyan", "gray", "red", "magenta", "green")
WINDOW_ROLES = (
    "bg", "text", "title", "frame", "frame-passive", "icon",  # the window and its frame
    "list-bg", "list-text",  # a list in it
    "selected", "selected-bg",  # the list's current item while the list has the focus
    "selected-passive", "selected-passive-bg",  # the same item when the focus is elsewhere
)


def _window(bg: str, text: str, title: str, frame: str, passive: str, icon: str, selected: str, selected_bg: str,
            selected_passive: str, selected_passive_bg: str, *, list_bg: str | None = None,
            list_text: str | None = None) -> dict[str, str]:
    return {"bg": bg, "text": text, "title": title, "frame": frame, "frame-passive": passive, "icon": icon,
            "list-bg": list_bg or bg, "list-text": list_text or text, "selected": selected,
            "selected-bg": selected_bg, "selected-passive": selected_passive,
            "selected-passive-bg": selected_passive_bg}


# The 16-colour palettes, in slots: Turbo Vision's blue, cyan and gray windows, and red, magenta and green
# drawn the same way (a bright frame, a title that stands out, a list item shown in reverse).
CLASSIC_WINDOWS = {
    # the debugger's windows: frame icons as on every window (the chrome's light green)
    "cyan": _window("cyan", "black", "black", "white", "black", "lightgreen", "cyan", "black", "black",
                    "lightcyan"),
    "gray": _window("lightgray", "black", "black", "white", "black", "green", "lightgray", "black", "black",
                    "white"),
    "red": _window("red", "white", "yellow", "white", "lightgray", "yellow", "red", "white", "black", "lightred"),
    "magenta": _window("magenta", "white", "lightcyan", "white", "lightgray", "lightcyan", "magenta", "white",
                       "black", "lightmagenta"),
    "green": _window("green", "black", "white", "white", "black", "yellow", "green", "black", "black",
                     "lightgreen"),
}

# Campbell's white is nearly its light gray: on the gray window the active frame is blue, as Free Pascal draws
# a focused frame on gray, and the item away from the focus is white on blue.
FREE_PASCAL_WINDOWS = {
    **CLASSIC_WINDOWS,
    "gray": _window("lightgray", "black", "black", "blue", "black", "green", "lightgray", "black", "white", "blue"),
}

# modern-dark: near-neutral surfaces, each palette told by its accent (frame, title, selection) and a faint
# tint of it in the background. Cyan is the debugger windows' panel with their cyan frame.
MODERN_WINDOWS = {
    "cyan": _window(_PANEL, _TEXT, _TEXT, "#5FB8C4", "#5F6673", "#A8DC8C", "#101216", "#5FB8C4", _BRIGHT,
                    "#24474C"),
    "gray": _window(_SURFACE, _TEXT, _BRIGHT, "#B6BCC8", "#5F6673", _BRIGHT, "#101216", "#B6BCC8", _BRIGHT,
                    _RAISED),
    "red": _window("#2A1A1E", _TEXT, "#FF7A85", "#FF7A85", "#6B4A50", "#E8C77D", _BRIGHT, "#8E2B36", _BRIGHT,
                   "#4A2A30"),
    "magenta": _window("#251C2E", _TEXT, "#D9A2F2", "#D9A2F2", "#5E4E6B", "#7FD8E3", _BRIGHT, "#6B3F86", _BRIGHT,
                       "#3C2D4A"),
    "green": _window("#1B261E", _TEXT, "#A8DC8C", "#A8DC8C", "#4E6352", "#E8C77D", "#101216", "#A8DC8C", _BRIGHT,
                     "#2F4A35"),
}


CSS_PREFIX = "tf"  # $tf-<role>
_aliases: list[str] = []


def add_css_alias(prefix: str) -> None:
    """The roles are ``$<prefix>-<role>`` too, for an application whose CSS already says so."""
    if prefix != CSS_PREFIX and prefix not in _aliases:
        _aliases.append(prefix)


# --------------------------------------------------------------------------
@dataclass(frozen=True)
class Palette:
    name: str
    label: str  # with its ~hotkey~, for menus and dialogs; TurboFrame's own are msgids: show turboframe.i18n._(label)
    description: str  # the same
    ansi: Mapping[str, str]
    chrome: Theme
    ui: Mapping[str, str]
    syntax: Mapping[str, str]
    # A monochrome theme: the only ANSI slots it may become with 16 colours (None: any, each its own),
    # the attributes that tell token kinds apart where hue cannot, and marks drawn where hue was the cue.
    ansi16_slots: tuple[str, ...] | None = None
    token_attrs: Mapping[str, Mapping[str, bool]] = field(default_factory=dict)
    marks: bool = False
    menu_active: str | None = None  # the text of the menu item under the bar (default: the menus' text)
    hotkey_style: str = "none"  # menus' and buttons' hotkey letters: underlined where a brighter one is not enough
    # the window palettes' roles (WINDOW_ROLES), by palette; blue is the chrome's own window and is never
    # given here. A palette without one (an older or an application's theme) gets windows_for()'s fallback.
    windows: Mapping[str, Mapping[str, str]] = field(default_factory=dict)
    _styles: dict = field(default_factory=dict, compare=False, repr=False)

    @property
    def monochrome(self) -> bool:
        return self.ansi16_slots is not None

    def hex(self, colour: str) -> str:
        """A slot name or a ``#RRGGBB``, as ``#RRGGBB`` (as the terminal's 16
        colours, when that is all it has: see ``set_ansi16``)."""
        value = colour if colour.startswith("#") else self.ansi[colour]
        return self.snap(value) if _ansi16 else value

    def slot_of(self, value: str) -> str:
        """The slot of this palette a ``#RRGGBB`` is, or is nearest to."""
        value = value.upper()
        for slot, rgb in self.ansi.items():
            if rgb.upper() == value:
                return slot
        r, g, b = (int(value[i:i + 2], 16) for i in (1, 3, 5))

        def distance(slot: str) -> int:
            rgb = self.ansi[slot]
            return sum((int(rgb[i:i + 2], 16) - c) ** 2 for i, c in zip((1, 3, 5), (r, g, b)))

        return min(SLOTS, key=distance)

    def slot16_of(self, value: str) -> str:
        """The slot ``value`` becomes with 16 colours: its own (``slot_of``), or for a monochrome
        theme the nearest of the few it may use, by light (so it stays one hue, never another)."""
        if self.ansi16_slots is None:
            return self.slot_of(value)
        light = _light(value)
        return min(self.ansi16_slots, key=lambda slot: abs(_light(self.ansi[slot]) - light))

    def snap(self, value: str) -> str:
        """``value`` as its slot's CGA colour: Rich sends exactly that ANSI colour."""
        return CGA[self.slot16_of(value)] if value.startswith("#") else value

    def colour(self, role: str) -> str:
        """The ``#RRGGBB`` of a UI role (or a syntax role)."""
        return self.hex(self.ui[role] if role in self.ui else self.syntax[role])

    def style(self, fg: str | None = None, bg: str | None = None, **attrs: bool) -> Style:
        """A Rich style from roles."""
        return Style(color=self.colour(fg) if fg else None, bgcolor=self.colour(bg) if bg else None, **attrs)

    def token_styles(self) -> dict[str, Style]:
        """Token kind -> style, for the editor and everything that shows code."""
        if _ansi16 not in self._styles:  # one set per colour mode
            self._styles[_ansi16] = {
                kind: Style(
                    color=self.hex(self.syntax[fg]) if fg else None,
                    bgcolor=self.hex(self.syntax[bg]) if bg else None,
                    **{**attrs, **self.token_attrs.get(kind, {})},
                )
                for kind, (fg, bg, attrs) in TOKENS.items()
            }
        return self._styles[_ansi16]

    def window_roles(self, palette: str) -> dict[str, str]:
        """The ``#RRGGBB`` of each of ``WINDOW_ROLES`` in window palette ``palette`` (one of ``WINDOW_PALETTES``):
        the theme's own, else the fallback (see ``_window_fallback``)."""
        if palette not in WINDOW_PALETTES:
            raise ValueError(f"not a window palette: {palette!r} (one of {', '.join(WINDOW_PALETTES)})")
        table = _blue_window(self.chrome) if palette == "blue" else (
            self.windows.get(palette) or _window_fallback(self, palette))
        return {role: self.hex(table[role]) for role in WINDOW_ROLES}

    def textual_theme(self) -> Theme:
        """The chrome, with the roles as ``$tf-<role>`` variables (and as ``$<alias>-<role>``, for each
        ``add_css_alias``)."""
        own = {role: self.colour(role) for role in UI_ROLES}
        own["menu-active"] = self.hex(self.menu_active) if self.menu_active else self.chrome.variables["text"]
        own["hotkey-style"] = self.hotkey_style
        for palette in WINDOW_PALETTES:
            own.update({f"window-{palette}-{role}": value for role, value in self.window_roles(palette).items()})
        extra = {f"{prefix}-{name}": value for prefix in (CSS_PREFIX, *_aliases) for name, value in own.items()}
        theme = dataclasses.replace(self.chrome, name=self.name, variables={**self.chrome.variables, **extra})
        if not _ansi16:
            return theme

        def snap(value):
            return self.snap(value) if isinstance(value, str) and len(value) == 7 and value.startswith("#") else value

        colours = {f.name: snap(getattr(theme, f.name)) for f in dataclasses.fields(theme) if f.name not in ("name", "variables", "ansi")}
        return dataclasses.replace(theme, variables={k: snap(v) for k, v in theme.variables.items()}, **colours)


def _light(value: str) -> float:
    """How light a ``#RRGGBB`` is (relative luminance, 0 to 1)."""
    def channel(c: int) -> float:
        c /= 255
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4

    r, g, b = (int(value[i:i + 2], 16) for i in (1, 3, 5))
    return 0.2126 * channel(r) + 0.7152 * channel(g) + 0.0722 * channel(b)


def _blue_window(chrome: Theme) -> dict[str, str]:
    """The blue palette: the window textual-vision's chrome draws (TVWindow's default), as roles. Nothing is
    restyled for it: these are what the window already has (its text the screen's foreground, its lists the
    chrome's), given for an application that asks."""
    v = chrome.variables
    fg = str(chrome.foreground)
    surface, accent = str(chrome.surface), str(chrome.accent)
    return _window(v["window-content-background"], fg, fg, fg, v["text"], v["frame-icon"], surface, accent, surface,
                   accent, list_bg=surface, list_text=v["text"])


def _window_fallback(palette: Palette, name: str) -> dict[str, str]:
    """A window palette for a theme that does not give it: cyan from its debugger roles (so the debugger windows
    look as before), the others from the classic table in the theme's own 16 slots."""
    if name == "cyan":
        ui = palette.ui
        return _window(ui["debug-bg"], ui["debug-text"], ui["debug-title"], ui["debug-frame"],
                       ui["debug-frame-passive"], palette.chrome.variables["frame-icon"], ui["debug-bg"],
                       ui["debug-text"],
                       ui["debug-selected"], ui["debug-selected-bg"])
    return CLASSIC_WINDOWS[name]


def recolour(theme: Theme, table: Mapping[str, str], name: str) -> Theme:
    """``theme`` (in CGA colours) with each CGA colour replaced by its slot in ``table``."""
    by_hex = {v.upper(): slot for slot, v in CGA.items()}

    def swap(value):
        if isinstance(value, str) and value.upper() in by_hex:
            return table[by_hex[value.upper()]]
        return value

    fields = {f.name: swap(getattr(theme, f.name)) for f in dataclasses.fields(theme) if f.name not in ("name", "variables", "ansi")}
    return dataclasses.replace(theme, name=name, variables={k: swap(v) for k, v in theme.variables.items()}, **fields)


# Turbo Pascal's chrome in Campbell's colours, but for the labels: Campbell's light yellow and white
# vanish on its light gray, so their hotkeys are red (as the menus' are on the same gray) and the
# label of the control with the focus is blue.
_fp = recolour(THEME_TURBO_PASCAL, CAMPBELL, "free-pascal")
FREE_PASCAL_CHROME = dataclasses.replace(
    _fp, variables={**_fp.variables, "label-hotkey": CAMPBELL["red"], "label-highlight": CAMPBELL["blue"]})

# --------------------------------------------------------------------------
# Phosphor: one hue in levels of light, as on a monochrome CRT (white, green P1, amber P3). Where the
# other themes tell things apart by hue, these do it by light, by reverse video (a bright bar with
# dark text), by bold, underline and strike, and by marks in the editor's margin (``marks``).
@dataclass(frozen=True)
class Phosphor:
    bg: str  # the screen: #000000 on the black variants, a dark tint on the others
    panel: str  # menus, dialogs, lists: a little lit
    raised: str  # a bar, a line that stands out, a field
    mid: str  # half lit: a changed word, a dim bar
    dim: str  # gutters, comments, what is secondary
    text: str  # the text
    bright: str  # the bar, what is emphasised
    max: str  # the brightest: keywords, frames of the active window
    slots16: tuple[str, ...]  # what it may become with 16 colours: black and the hue's dark and light slots


def _phosphor_ansi(p: Phosphor) -> dict[str, str]:
    """The 16 slots in the hue: the dark ones dim, the light ones bright (file marks, Git letters...)."""
    dark, light = p.dim, p.bright
    return {"black": "#000000", "blue": dark, "green": dark, "cyan": dark, "red": dark, "magenta": dark,
            "brown": dark, "lightgray": p.text, "darkgray": p.mid, "lightblue": light, "lightgreen": light,
            "lightcyan": light, "lightred": light, "lightmagenta": light, "yellow": light, "white": p.max}


def _phosphor_chrome(name: str, p: Phosphor) -> Theme:
    return dataclasses.replace(
        THEME_TURBO_PASCAL, name=name,
        primary=p.bright, secondary=p.raised, accent=p.bright, foreground=p.max, background=p.bg,
        surface=p.panel, panel=p.panel, warning=p.bright, error=p.max, success=p.bright,
        variables={
            "text": p.text, "text-muted": p.dim,
            "window-content-background": p.bg,
            "block-cursor-foreground": p.bg, "block-cursor-background": p.bright, "block-cursor-text-style": "bold",
            "input-cursor-foreground": p.bg, "input-cursor-background": p.text, "input-cursor-text-style": "none",
            "scrollbar": p.dim, "scrollbar-active": p.bright, "scrollbar-background": p.panel,
            "scrollbar-background-hover": p.panel, "scrollbar-background-active": p.panel,
            "scrollbar-corner-color": p.panel, "scrollbar-color-hover": p.bright,
            "input-fg": p.bright, "input-bg": p.raised, "input-selected-fg": p.bg, "input-selected-bg": p.bright,
            "input-arrow": p.bright,
            "button-face-fg": p.max, "button-face-bg": p.raised, "button-default-fg": p.max,
            "button-focused-fg": p.bg, "button-focused-bg": p.bright,
            "button-disabled-fg": p.mid, "button-disabled-bg": p.panel, "button-hotkey": p.bright,
            "button-shadow-fg": "#000000", "button-shadow-bg": p.panel,
            "label-highlight": p.max, "label-hotkey": p.bright,
            "frame-icon": p.bright,
            "combo-arrow-fg": p.max, "combo-arrow-bg": p.raised, "combo-sides-fg": p.raised, "combo-sides-bg": p.panel,
            "cluster-fg": p.text, "cluster-bg": p.panel, "cluster-focused-fg": p.max, "cluster-focused-bg": p.panel,
            "cluster-hotkey": p.bright, "cluster-disabled-fg": p.mid, "cluster-disabled-bg": p.panel,
            "link-color": p.bright, "link-background": "transparent", "link-color-hover": p.bg,
            "link-background-hover": p.bright,
            "footer-foreground": p.text, "footer-background": p.panel, "footer-key-foreground": p.bright,
            "footer-key-background": p.panel, "footer-description-foreground": p.text,
            "footer-description-background": p.panel,
            "menu-hotkey": p.max, "menu-hotkey-background": p.panel,
            "desktop-pattern-color": p.raised,
        },
    )


def _phosphor_ui(p: Phosphor) -> dict[str, str]:
    return {
        "desktop": p.bg, "desktop-pattern": p.raised,
        "shadow": "#000000", "shadow-text": p.dim,
        "editor-bg": p.bg, "editor-text": p.text, "editor-gutter": p.dim,
        "editor-cursor": p.bg, "editor-cursor-bg": p.bright, "editor-cursor-line": p.bright,
        "editor-bracket": p.max, "editor-bracket-bg": p.raised,
        "editor-selection": p.bg, "editor-selection-bg": p.text,  # reverse video
        "breakpoint": p.max, "breakpoint-bg": p.raised,  # and its mark in the margin
        "execution": p.bg, "execution-bg": p.bright,  # reverse: the brightest bar there is, and its mark
        "output-bg": p.bg, "output-text": p.text, "output-gutter": p.dim,
        "output-cursor": p.bg, "output-cursor-bg": p.text,
        "output-selection": p.bg, "output-selection-bg": p.text,
        "output-frame": p.bright, "output-frame-passive": p.dim,
        "debug-bg": p.panel, "debug-text": p.text, "debug-frame": p.bright, "debug-frame-passive": p.dim,
        "debug-title": p.max, "debug-selected": p.bg, "debug-selected-bg": p.bright,
        "help-bg": p.panel, "help-text": p.text, "help-bold": p.max, "help-code": p.bright,
        "help-link": p.max, "help-url": p.bright, "help-rule": p.dim,
        "help-selected": p.bg, "help-selected-bg": p.bright, "help-frame": p.bright, "help-frame-passive": p.dim,
        "progress-fill": p.bright, "progress-track": p.raised, "progress-text": p.text,
        "verdict-error": p.max,
        "list-bg": p.panel, "list-text": p.text, "list-selected": p.max,
        "list-focused": p.bg, "list-focused-bg": p.bright, "list-scroll": p.dim,
        "list-match": p.max, "list-match-focused": p.raised, "list-dim": p.dim,
        "info-bg": p.raised, "info-text": p.bright,
        "history-bg": p.raised, "history-text": p.text, "history-frame": p.bright,
        "history-focused": p.bg, "history-focused-bg": p.bright,
        "dialog-frame": p.bright, "dialog-title": p.max,
        **_console_roles(p.bg, p.text, p.bg, p.text),  # the program's colours become the phosphor's shades
    }


def _phosphor_windows(p: Phosphor) -> dict[str, dict[str, str]]:
    """One hue: the palettes differ by light (the background's level, the text's and the frame's), not by colour.
    Cyan is the debugger windows' panel; red is the loudest (the brightest frame and text on a half-lit ground)."""
    return {
        "cyan": _window(p.panel, p.text, p.max, p.bright, p.dim, p.bright, p.bg, p.bright, p.text, p.raised),
        "gray": _window(p.raised, p.text, p.max, p.bright, p.dim, p.max, p.bg, p.text, p.max, p.mid),
        "red": _window(p.mid, p.max, p.max, p.max, p.text, p.max, p.bg, p.max, p.max, p.raised),
        "magenta": _window(p.panel, p.bright, p.max, p.max, p.dim, p.bright, p.bg, p.max, p.bright, p.mid),
        "green": _window(p.bg, p.bright, p.max, p.text, p.dim, p.bright, p.bg, p.text, p.bright, p.raised),
    }


def _phosphor_syntax(p: Phosphor) -> dict[str, str]:
    """Light, not hue: keywords brightest and bold, names and values bright, text normal, comments dim."""
    return {
        "keyword": p.max, "name": p.text, "variable": p.bright, "builtin": p.bright,
        "string": p.text, "type": p.bright, "number": p.bright, "constant": p.bright,
        "modifier": p.text, "comment": p.dim, "operator": p.text, "punct": p.dim,
        "special": p.max, "markup": p.text, "module": p.text,
        # states: an error is the brightest bar (reverse), a warning a raised one, underlined
        "error": p.bg, "error-bg": p.bright, "warning": p.max, "warning-bg": p.raised, "focus": p.bg, "focus-bg": p.bright,
        "inserted": p.bg, "inserted-bg": p.bright, "deleted": p.text, "deleted-bg": p.raised,
        "diff-add": p.bg, "diff-add-bg": p.bright, "diff-del": p.text, "diff-del-bg": p.raised,
        "diff-hunk": p.bright, "diff-meta": p.max, "diff-mod": p.max, "diff-mod-bg": p.mid,
        "diff-text": p.text, "diff-add-line": p.raised, "diff-add-word": p.mid,
        "diff-del-line": p.panel, "diff-del-word": p.raised, "diff-mod-line": p.mid,
        "diff-file": p.bg, "diff-file-bg": p.text,
    }


# What hue told apart, told apart otherwise: comments in italics, a warning underlined (an error is a
# bright bar), what a mutation took away struck through, a deleted diff line too.
# An application adds its own kinds (its comments in italics...): PHOSPHOR_ATTRS.update({...}).
PHOSPHOR_ATTRS = {
    "diag.error": {"bold": True}, "diag.warning": {"underline": True}, "diff.del": {"strike": True},
}

_GREEN = dict(mid="#1C5A26", dim="#2FA043", text="#4FE065", bright="#8CFF96", max="#D4FFD8",
              slots16=("black", "green", "lightgreen"))
_AMBER = dict(mid="#553300", dim="#B07000", text="#F0A020", bright="#FFC24D", max="#FFE6B0",
              slots16=("black", "brown", "yellow"))
PHOSPHORS = {
    "phosphor-white": Phosphor(bg="#000000", panel="#141414", raised="#2A2A2A", mid="#4A4A4A", dim="#8E8E8E",
                               text="#C8C8C8", bright="#EEEEEE", max="#FFFFFF",
                               slots16=("black", "darkgray", "lightgray", "white")),
    "phosphor-green": Phosphor(bg="#06140A", panel="#0C2412", raised="#143A1C", **_GREEN),
    "phosphor-green-black": Phosphor(bg="#000000", panel="#0A1E0E", raised="#123419", **_GREEN),
    "phosphor-amber": Phosphor(bg="#140C02", panel="#241606", raised="#3A240A", **_AMBER),
    "phosphor-amber-black": Phosphor(bg="#000000", panel="#1E1205", raised="#33200A", **_AMBER),
}


def _phosphor_palette(name: str, label: str, description: str) -> Palette:
    p = PHOSPHORS[name]
    return Palette(name, label, description, _phosphor_ansi(p), _phosphor_chrome(name, p), _phosphor_ui(p),
                   _phosphor_syntax(p), ansi16_slots=p.slots16, token_attrs=PHOSPHOR_ATTRS, marks=True,
                   menu_active=p.bg, hotkey_style="underline", windows=_phosphor_windows(p))


THEMES: dict[str, Palette] = {
    p.name: p
    for p in (
        Palette("turbo-pascal", N_('Turbo ~P~ascal'), N_("Turbo Vision's colours: gray menus, blue windows, yellow text."),
                CGA, THEME_TURBO_PASCAL, BORLAND_UI, BORLAND_SYNTAX, windows=CLASSIC_WINDOWS),
        Palette("turbo-c", N_('Turbo ~C~'), N_("Turbo C 2.01's: as Turbo Pascal, white-on-black menu hotkeys."),
                CGA, THEME_TURBO_C, BORLAND_UI, BORLAND_SYNTAX, windows=CLASSIC_WINDOWS),
        Palette("free-pascal", N_('~F~ree Pascal'), N_("Turbo Vision's layout in Windows Terminal's Campbell colours."),
                CAMPBELL, FREE_PASCAL_CHROME,
                FREE_PASCAL_UI, FREE_PASCAL_SYNTAX, windows=FREE_PASCAL_WINDOWS),
        Palette("modern-dark", N_('~M~odern dark'), N_('Deep grays, light text and a blue accent, high contrast.'),
                MODERN, MODERN_CHROME, MODERN_UI, MODERN_SYNTAX, windows=MODERN_WINDOWS),
        _phosphor_palette("phosphor-white", N_('Phosphor ~W~hite'),
                          N_('A monochrome screen: white and grays on black, nothing told by hue.')),
        _phosphor_palette("phosphor-green", N_('Phosphor ~G~reen'),
                          N_('Green phosphor on dark green glass, nothing told by hue.')),
        _phosphor_palette("phosphor-green-black", N_('Phosphor Green ~B~lack'),
                          N_('The same green phosphor on a black screen.')),
        _phosphor_palette("phosphor-amber", N_('Phosphor Ambe~r~'),
                          N_('Amber phosphor on dark amber glass, nothing told by hue.')),
        _phosphor_palette("phosphor-amber-black", N_('Phosphor Amber B~l~ack'),
                          N_('The same amber phosphor on a black screen.')),
    )
}
DEFAULT = "turbo-pascal"

_current = DEFAULT
_ansi16 = False  # the terminal has only the 16 ANSI colours


def set_ansi16(only16: bool) -> None:
    """With 16 colours, each colour goes to the slot it stands for in its palette
    (Campbell's light green stays light green, modern-dark's surfaces black),
    not to the ANSI colour nearest in RGB, which loses what it meant."""
    global _ansi16
    _ansi16 = bool(only16)


def ansi16() -> bool:
    return _ansi16


def get(name: str | None) -> Palette:
    return THEMES.get(name or DEFAULT, THEMES[DEFAULT])


def current() -> Palette:
    """The palette of the running app (one app runs at a time)."""
    return THEMES[_current]


def use(name: str) -> Palette:
    global _current
    _current = name if name in THEMES else DEFAULT
    return THEMES[_current]


# ---------------------------------------------------------------- themes of the user's (#17)
BUILT_IN = frozenset(THEMES)  # the themes TurboFrame ships: a user's theme never takes one of their names
_HEX = "0123456789abcdefABCDEF"


def is_colour(value: object) -> bool:
    """A slot name (``"blue"``) or a ``#RRGGBB``."""
    return isinstance(value, str) and (value in SLOTS or (
        len(value) == 7 and value[0] == "#" and all(c in _HEX for c in value[1:])))


def derive(base: Palette, name: str, label: str = "", description: str = "", *,
           ansi: Mapping[str, str] | None = None, ui: Mapping[str, str] | None = None,
           syntax: Mapping[str, str] | None = None) -> Palette:
    """A theme made from ``base`` with some colours changed: ``ansi`` slots, ``ui`` roles, ``syntax`` roles
    (each a slot name or a ``#RRGGBB``). The chrome (menus, dialogs, buttons) and the window palettes stay
    ``base``'s. ValueError: an unknown role or slot, or not a colour."""
    for table, known in ((ansi, SLOTS), (ui, UI_ROLES), (syntax, SYNTAX_ROLES)):
        for role, value in (table or {}).items():
            if role not in known:
                raise ValueError(f"no role {role!r}")
            if not is_colour(value) or (table is ansi and not value.startswith("#")):
                raise ValueError(f"{role}: {value!r} is not a colour")
    return dataclasses.replace(
        base, name=name, label=label or name, description=description or base.description,
        ansi={**base.ansi, **(ansi or {})}, ui={**base.ui, **(ui or {})}, syntax={**base.syntax, **(syntax or {})},
        _styles={})


_bases: dict[str, str] = {}  # a user's theme -> the built-in theme it was made from


def register(palette: Palette, app=None, *, base: str | None = None) -> None:
    """``palette`` among the themes (Options > Colors lists it), and in ``app``'s Textual themes when given;
    ``base``: the built-in theme it was made from (``base_of``). ValueError: it would take a built-in theme's
    name."""
    if palette.name in BUILT_IN:
        raise ValueError(f"{palette.name!r} is a built-in theme")
    THEMES[palette.name] = palette
    if base is not None:
        _bases[palette.name] = base_of(base)
    if app is not None:
        app.register_theme(palette.textual_theme())


def base_of(name: str) -> str:
    """The built-in theme ``name`` was made from (a built-in theme: itself)."""
    return name if name in BUILT_IN else _bases.get(name, DEFAULT)


def unregister(name: str, app=None) -> None:
    """Take a user's theme away (a built-in one stays)."""
    if name in BUILT_IN:
        return
    THEMES.pop(name, None)
    _bases.pop(name, None)
    if app is not None and name in app.available_themes:
        app.unregister_theme(name)


def theme_data(palette: Palette, base: str | None = None) -> dict:
    """A user's theme as settings keep it: its base (``base_of`` by default) and only the colours that differ
    from it."""
    base = base_of(base or palette.name)
    origin = THEMES.get(base) or get(None)
    return {"name": palette.name, "label": palette.label, "base": base,
            **{part: diff for part in ("ansi", "ui", "syntax")
               if (diff := {k: v for k, v in getattr(palette, part).items() if getattr(origin, part).get(k) != v})}}


def theme_from_data(data: Mapping) -> Palette:
    """The theme ``theme_data`` gave (ValueError: not one, or its base is unknown)."""
    if not isinstance(data, Mapping) or not isinstance(data.get("name"), str) or not data["name"]:
        raise ValueError("a theme needs a name")
    base = data.get("base")
    if base not in THEMES:
        raise ValueError(f"{data['name']}: no base theme {base!r}")
    tables = {part: data.get(part) or {} for part in ("ansi", "ui", "syntax")}
    if not all(isinstance(t, Mapping) for t in tables.values()):
        raise ValueError(f"{data['name']}: colours are objects")
    return derive(THEMES[base], data["name"], str(data.get("label") or data["name"]), **tables)


def load_user_themes(items, app=None) -> list[str]:
    """Register the themes ``items`` holds (``theme_data``'s, from settings); returns why any was refused."""
    problems = []
    for data in items or ():
        try:
            register(theme_from_data(data), app, base=data["base"])
        except ValueError as exc:
            problems.append(str(exc))
    return problems


# ---------------------------------------------------------------- legible in every colour mode (#22)
NO_COLOR_THEME = "phosphor-white"  # the desktop's theme under NO_COLOR when none was chosen: made for greys
MIN_CONTRAST = 3.0  # without colour: the least contrast between a text and its background (WCAG's, for large text)
_SELECTIONS = (("editor-selection-bg", "editor-bg"), ("output-selection-bg", "output-bg"),
               ("console-selection-bg", "console-bg"), ("list-focused-bg", "list-bg"),
               ("history-focused-bg", "history-bg"), ("help-selected-bg", "help-bg"), ("debug-selected-bg", "debug-bg"))
_WINDOW_PAIRS = (("text", "bg"), ("list-text", "list-bg"), ("selected", "selected-bg"),
                 ("selected-passive", "selected-passive-bg"))


def _text_pairs() -> list[tuple[str, str]]:
    """Each UI role drawn on a background role: ``x`` or ``x-text`` on ``x-bg``."""
    return [(fg, bg) for bg in UI_ROLES if bg.endswith("-bg")
            for fg in (bg[:-3], bg[:-3] + "-text") if fg in UI_ROLES]


def _contrast(a: str, b: str) -> float:
    light, dark = sorted((_light(a), _light(b)), reverse=True)
    return (light + 0.05) / (dark + 0.05)


def legibility_problems(palette: Palette, *, no_colour: bool = True) -> list[str]:
    """Where ``palette`` cannot be read in a colour mode TurboFrame supports, as ``mode: fg on bg``; empty when
    it can. With 16 colours a text and its background must not become the same ANSI colour (``slot16_of``);
    without colour (``NO_COLOR``, where Textual draws in greys) their greys must keep ``MIN_CONTRAST``; and a
    selection must not take its window's own background. ``no_colour=False`` leaves out the greys, for a theme
    that is not meant for ``NO_COLOR`` (the desktop starts in ``NO_COLOR_THEME`` there). The theme editor shows
    these; a test asserts that an application's themes have none. The mode's name is translated."""
    from textual.color import Color

    from turboframe.i18n import _

    def raw(value: str) -> str:
        return value if value.startswith("#") else palette.ansi[value]

    def grey(value: str) -> str:
        return Color.parse(raw(value)).monochrome.hex

    pairs = [(fg, bg, palette.ui[fg], palette.ui[bg]) for fg, bg in _text_pairs()
             if fg in palette.ui and bg in palette.ui]
    for name in WINDOW_PALETTES:
        table = _blue_window(palette.chrome) if name == "blue" else (
            palette.windows.get(name) or _window_fallback(palette, name))
        pairs += [(f"{name} window {fg}", f"{bg}", table[fg], table[bg]) for fg, bg in _WINDOW_PAIRS]
    problems = []
    for fg, bg, fg_value, bg_value in pairs:
        if palette.slot16_of(raw(fg_value)) == palette.slot16_of(raw(bg_value)):
            problems.append(f"{_('16 colours')}: {fg} on {bg}")
        if no_colour and _contrast(grey(fg_value), grey(bg_value)) < MIN_CONTRAST:
            problems.append(f"{_('no colour')}: {fg} on {bg}")
    for selection, bg in _SELECTIONS:
        if selection in palette.ui and bg in palette.ui and raw(palette.ui[selection]) == raw(palette.ui[bg]):
            problems.append(f"{_('selection')}: {selection} is {bg}")
    return problems

# Colour depth: what Rich (and so Textual) sends to the terminal. The labels are msgids: show i18n._(label).
DEPTHS = {"auto": "auto", "truecolor": "truecolor", "256": "256", "16": "standard"}
DEPTH_LABELS = {"auto": N_('~A~utomatic (what the terminal says)'), "truecolor": N_('~T~rue colour (24-bit)'),
                "256": N_('~2~56 colours'), "16": N_('~1~6 colours (ANSI)')}
