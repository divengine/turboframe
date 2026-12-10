# SPDX-License-Identifier: GPL-3.0-or-later
# Adapted from divengine/turbodoo, src/turbodoo/tui/editor.py (theme_name, editor_theme, all_themes,
# language_for, CodeEditor, EditorWindow), 7de5bc78b56da688133e04ee2d4700bcc15afea1, itself adapted from
# divengine/divide's editor (DivEditor._render_line and reveal_cursor, editor/theme.py, ui/windows.py's
# EditorView marks and completion, EditorWindow); and divengine/divide, src/divide/editor/theme.py
# (output_theme), src/divide/ui/windows.py (EditorWindow's untitled files, OutputWindow) and
# src/divide/editor/div_editor.py (set_marks), 44f714b131395d3528155268cfb4ebc6fb877e01;
# changes: what an application says about its languages are class attributes (LANGUAGES, SMART_LANGUAGES,
# NAVIGABLE, BREAKPOINT_LANGUAGES, INDENT_AFTER) and a hook (register_languages); divide's output colours
# (kind=OUTPUT) and offset marks, drawn like the diagnostics; untitled windows; the window's editor class an
# attribute; the application's callbacks optional; TurboFrame's files, themes, completion and i18n; new
# diagnostics or marks clear TextArea's line cache (its key does not know them: they showed late).
# LogWindow adapted from divengine/divide, src/divide/ui/git.py (GitLogWindow), src/divide/ui/composer.py
# (ComposerLogWindow) and src/divide/ui/webserver.py (ServerLogWindow), bdb5697d5c0a11f6ea02786bf2dd50faddd160d7;
# and divengine/turbodoo, src/turbodoo/tui/git.py (GitLogWindow), 7de5bc78b56da688133e04ee2d4700bcc15afea1;
# changes: one class for the four copies, an OutputWindow; the bound is LIMIT; set_lines() for a log kept elsewhere.
"""The editor: a Textual ``TextArea`` with syntax colours, in a Turbo Vision window.

``CodeEditor`` is a ``TextArea`` as a selectable Turbo Vision view: the
current palette's colours (Options > Colors), Borland's block selection drawn
over the syntax colours, Enter that keeps the indentation, Esc that stays in
the editor, and the cursor revealed with its line in the middle. Over the
syntax it draws a language server's diagnostics and the application's marks;
in the gutter, git's changed lines and a debugger's breakpoints and current
line. It hosts the completion list, a call's signature, a completion's
documentation and a hover (``turboframe.ui.completion``), asking the
application for them.

``EditorWindow`` owns one file: the text it was read with (``saved_text``),
the stamp of the file on disk (``turboframe.files``), and its editor. It is
*dirty* while the editor's text differs from the saved one; its bottom border
shows ``* 12:5``. A window without a file is untitled (``NONAME01``).
``OutputWindow`` shows text read-only in Turbo Pascal's Output colours.
``LogWindow`` is an Output window that follows a log: the last ``LIMIT``
lines, the cursor at the end.

Textual's tree-sitter grammars colour the languages it knows when
``textual[syntax]`` is installed; their capture names are TurboFrame's token
kinds (``themes.treesitter_tokens``).
"""

from __future__ import annotations

from pathlib import Path

from rich.segment import Segment
from textual import events
from textual.app import ComposeResult
from textual.binding import Binding
from textual.geometry import Region, Spacing
from textual.strip import Strip
from textual.widgets import TextArea
from textual.widgets.text_area import TextAreaTheme
from textual_vision.constants import Command, OptionFlag
from textual_vision.events import CommandMessage
from textual_vision.group import TVViewMixin

from turboframe import workspace
from turboframe.files import SourceFile, Stamp, read_source
from turboframe.i18n import N_, _
from turboframe.ui import themes
from turboframe.ui.completion import CARET, CompletionPopup, CompletionResult, InfoPopup
from turboframe.ui.windows import IndicatorFrame, TVWindow

__all__ = ["EDITOR", "OUTPUT", "SELECTION", "MARGIN_MARKS", "COMPLETE_KEYS", "LANGUAGES", "theme_name",
           "editor_theme", "output_theme", "all_themes", "language_for", "CodeEditor", "EditorWindow",
           "OutputWindow", "LogWindow"]

LANGUAGES: dict[str, str | None] = {
    ".py": "python", ".xml": "xml", ".js": "javascript", ".css": "css", ".json": "json", ".md": "markdown",
    ".yml": "yaml", ".yaml": "yaml", ".toml": "toml", ".sql": "sql", ".sh": "bash", ".html": "html",
    ".htm": "html", ".go": "go", ".rs": "rust", ".java": "java", ".rst": None, ".csv": None, ".txt": None,
}
MARGIN_MARKS = {"add": "+", "del": "-", "mod": "~"}  # a line Git sees changed, on a monochrome theme
SELECTION = "turboframe.selection"  # the selection, drawn over the syntax colours (CodeEditor._render_line)
EDITOR, OUTPUT = "editor", "output"
OUTPUT_TOKENS: tuple[str, ...] = ()  # the token kinds' prefixes an Output window still colours (an application's)

themes.treesitter_tokens()  # Textual's capture names, as the editor's TextArea receives them


def theme_name(palette: themes.Palette, kind: str = EDITOR) -> str:
    return f"{palette.name}-{kind}"


def editor_theme(p: themes.Palette) -> TextAreaTheme:
    """The editor of a palette: Borland's yellow on blue in the Borland themes."""
    return TextAreaTheme(
        name=theme_name(p, EDITOR),
        base_style=p.style("editor-text", "editor-bg"),
        gutter_style=p.style("editor-gutter", "editor-bg"),
        cursor_style=p.style("editor-cursor", "editor-cursor-bg"),
        cursor_line_gutter_style=p.style("editor-cursor-line", "editor-bg"),
        bracket_matching_style=p.style("editor-bracket", "editor-bracket-bg", bold=True),
        selection_style=p.style("editor-selection", "editor-selection-bg"),
        syntax_styles={**p.token_styles(), SELECTION: p.style("editor-selection", "editor-selection-bg")},
    )


def output_theme(p: themes.Palette) -> TextAreaTheme:
    """Turbo Pascal's Output window: white on black in the Borland themes; plain text, but for the token kinds
    whose prefix is in ``OUTPUT_TOKENS``."""
    return TextAreaTheme(
        name=theme_name(p, OUTPUT),
        base_style=p.style("output-text", "output-bg"),
        gutter_style=p.style("output-gutter", "output-bg"),
        cursor_style=p.style("output-cursor", "output-cursor-bg"),
        cursor_line_gutter_style=p.style("output-cursor-bg", "output-bg"),
        bracket_matching_style=p.style("output-text", "output-bg"),
        selection_style=p.style("output-selection", "output-selection-bg"),
        syntax_styles={**{k: v for k, v in p.token_styles().items() if OUTPUT_TOKENS and k.startswith(OUTPUT_TOKENS)},
                       SELECTION: p.style("output-selection", "output-selection-bg")},
    )


_all: dict[bool, list[TextAreaTheme]] = {}  # per colour mode (themes.ansi16)


def all_themes() -> list[TextAreaTheme]:
    """Every palette's editor and output themes (made once per colour mode)."""
    mode = themes.ansi16()
    if mode not in _all:
        _all[mode] = [make(p) for p in themes.THEMES.values() for make in (editor_theme, output_theme)]
    return _all[mode]


def language_for(path: Path | None, languages: dict[str, str | None] = LANGUAGES) -> str | None:
    """Textual's language for ``path``'s suffix (None: plain text)."""
    return languages.get(path.suffix.lower()) if path is not None else None


# Ctrl+Space as terminals report it: NUL (ctrl+@), CSI u (ctrl+space) or xterm's modifyOtherKeys, which also
# gives the character " " (so TextArea would type it); Ctrl+N wherever Ctrl+Space never arrives.
COMPLETE_KEYS = ("ctrl+space", "ctrl+@", "ctrl+n")


class CodeEditor(TextArea, TVViewMixin):
    """One file's text, highlighted, as a selectable Turbo Vision view.

    What an application says about its languages are class attributes: ``LANGUAGES`` (a file's suffix to
    Textual's language name), ``SMART_LANGUAGES`` (the languages a language server knows: completion,
    signatures, hovers, Ctrl+click), ``NAVIGABLE`` (others where Ctrl+click still goes to a definition),
    ``BREAKPOINT_LANGUAGES`` (a click on a line number toggles a breakpoint) and ``INDENT_AFTER`` (a line
    ending in one of these indents the next one more: ``":"`` for Python). ``register_languages()`` adds
    grammars Textual does not have.

    The application gives the language server's answers through methods the editor looks for on it:
    ``lsp_complete(editor, explicit)``, ``lsp_document(editor, item)``, ``lsp_signature_changed(editor)``,
    ``lsp_go_to_definition(editor)`` and ``toggle_breakpoint_at(editor, row)``. Without them the editor is a
    plain one.

    ``kind`` is ``EDITOR`` or ``OUTPUT`` (Turbo Pascal's Output window: its own colours)."""

    LANGUAGES: dict[str, str | None] = LANGUAGES
    SMART_LANGUAGES: frozenset[str] = frozenset()
    NAVIGABLE: frozenset[str] = frozenset()
    BREAKPOINT_LANGUAGES: frozenset[str] = frozenset()
    INDENT_AFTER: tuple[str, ...] = ()
    NO_COMPLETION = N_("Completion is not available in this file.")

    DEFAULT_CSS = """
    CodeEditor, CodeEditor:focus { border: none; padding: 0; width: 1fr; height: 1fr; }
    """
    BINDINGS = [
        Binding("ctrl+a", "select_all", "Select all", show=False),  # TextArea's ctrl+a is Home
        Binding("ctrl+space,ctrl+@,ctrl+n", "complete", "Complete", show=False),
    ]

    def __init__(self, text: str, *, path: Path | None = None, read_only: bool = False, kind: str = EDITOR,
                 show_line_numbers: bool = True, classes: str | None = None) -> None:
        super().__init__(text, language=None, theme="css", soft_wrap=False, tab_behavior="indent",
                         show_line_numbers=show_line_numbers, max_checkpoints=200, read_only=read_only,
                         classes=classes)
        self.kind = kind
        self._path = path  # until the editor is in a window: the window's path then
        self.register_languages()
        language = self.usable_language(language_for(path, self.LANGUAGES))
        if language is not None:  # (a watcher does not run before the editor is mounted)
            self._set_document(text, language)
            self.set_reactive(TextArea.language, language)
        self.indent_width = 4
        self.tv_options = OptionFlag.SELECTABLE
        for theme in all_themes():
            self.register_theme(theme)
        self.apply_palette()
        self.change_rows: dict[int, str] = {}  # git: the rows changed since the last commit (add, mod, del)
        self.breakpoint_rows: set[int] = set()  # the debugger's breakpoints (0-based rows)
        self.execution_row: int | None = None  # the row the debugged program is about to run
        self.diagnostics: list = []  # the language server's (turboframe.lsp.session.ServerDiagnostic)
        self._diagnostic_spans: dict[int, list[tuple[int, int, str]]] = {}  # row -> (byte start, end, style)
        self.marks: list[tuple[int, int, str]] = []  # the application's (start, end, token kind) over the syntax
        self._mark_spans: dict[int, list[tuple[int, int, str]]] = {}
        self._popup: CompletionPopup | None = None
        self._signature: InfoPopup | None = None  # the call's signature, over the line
        self._doc: InfoPopup | None = None  # the documentation of the selected completion
        self._hover: InfoPopup | None = None  # what the server knows about the name under the cursor
        self._typed = False  # the last change came from a key typed here
        self._completion_pending = False
        self._reveal_tries = 0
        self._revealed: tuple | None = None  # (selection, scroll_y) the last reveal left

    @property
    def path(self) -> Path | None:
        """The file this editor shows (its window's)."""
        window = self.parent
        while window is not None and not isinstance(window, EditorWindow):
            window = window.parent
        return window.path if window is not None else self._path

    @property
    def intelligent(self) -> bool:
        """A language server knows this text: one of ``SMART_LANGUAGES``, editable."""
        return self.language in self.SMART_LANGUAGES and not self.read_only

    def register_languages(self) -> None:
        """Register the grammars Textual does not have (``register_language``); none by default."""

    def on_mount(self) -> None:
        self.app.theme_changed_signal.subscribe(self, lambda _theme: self.apply_palette())

    def apply_palette(self) -> None:
        """The colours of the current palette (Options > Colors)."""
        self.theme = theme_name(themes.current(), self.kind)

    def usable_language(self, language: str | None) -> str | None:
        """``language``, or CSS for SCSS when the CSS grammar could not be registered as ``scss``."""
        return "css" if language == "scss" and language not in self._languages else language

    def set_path(self, path: Path | None) -> None:
        """The file was renamed or moved (or saved as another): its language may change with it."""
        self._path = path
        language = self.usable_language(language_for(path, self.LANGUAGES))
        if language != self.language:
            self.language = language

    async def _on_key(self, event: events.Key) -> None:
        """Enter keeps the line's indentation (one level more after ``INDENT_AFTER``); Esc stays in the editor.
        While the completion list shows, Up/Down/PgUp/PgDn move in it, Enter/Tab accept, Esc closes it."""
        if event.key in COMPLETE_KEYS:  # before TextArea, which would type the space some terminals report with it
            event.stop()
            event.prevent_default()
            self.action_complete()
            return
        if self.read_only:
            return
        if self.hover_shown:
            self.hide_hover()
            if event.key == "escape":
                event.stop()
                event.prevent_default()
                return
        if self.completing:
            assert self._popup is not None
            moves = {"up": (self._popup.move, -1), "down": (self._popup.move, 1),
                     "pageup": (self._popup.page, -1), "pagedown": (self._popup.page, 1)}
            if event.key in moves:
                method, delta = moves[event.key]
                method(delta)
                self._ask_doc()
            elif event.key in ("enter", "tab"):
                self.accept_completion()
            elif event.key == "escape":
                self.hide_completion()
            else:
                if event.is_printable or event.key == "backspace":
                    self._typed = True
                return
            event.stop()
            event.prevent_default()
            return
        if event.key == "escape" and self.signature_shown:
            self.hide_signature()
            event.stop()
            event.prevent_default()
            return
        if event.is_printable or event.key == "backspace":
            self._typed = True
        if event.key == "enter":
            event.stop()
            event.prevent_default()  # instead of TextArea's plain newline
            start, end = self.selection
            row, column = min(start, end)
            before = self.document.get_line(row)[:column]
            indent = before[: len(before) - len(before.lstrip())]
            if (self.INDENT_AFTER and before.rstrip().endswith(self.INDENT_AFTER)
                    and not before.lstrip().startswith("#")):
                indent += " " * self.indent_width
            self._replace_via_keyboard("\n" + indent, start, end)
        elif event.key == "escape":
            event.stop()
            event.prevent_default()  # TextArea would move the focus out of the window

    def _render_line(self, y: int):
        """The language server's diagnostics and the application's marks are drawn over the syntax colours, as more
        highlights of their lines. TextArea paints the selection before the syntax colours, so a
        selected keyword keeps its own colour on the selection's background; as Borland's editors do, a
        block is drawn in the selection's colours only: the selection goes last, as one more highlight
        of its lines.
        """
        try:
            row = self.wrapped_document._offset_to_line_info[y + self.scroll_offset.y][0]
        except (IndexError, KeyError, TypeError):
            return super()._render_line(y)
        extra = list(self._mark_spans.get(row, ())) + list(self._diagnostic_spans.get(row, ()))
        start, end = self.selection
        if start != end:
            (top_row, top_col), (bottom_row, bottom_col) = sorted((start, end))
            if top_row <= row <= bottom_row:
                text = self.document.get_line(row)
                a = top_col if row == top_row else 0
                b = bottom_col if row == bottom_row else len(text)
                if b > a:
                    extra.append((len(text[:a].encode()), len(text[:b].encode()), SELECTION))
        if not extra:
            return super()._render_line(y)
        spans = self._highlights[row]
        spans.extend(extra)
        try:
            return super()._render_line(y)
        finally:
            del spans[len(spans) - len(extra):]

    # ------------------------------------------------------------ diagnostics and marks
    def _spans(self, ranges: list[tuple[int, int, str]]) -> dict[int, list[tuple[int, int, str]]]:
        """(start, end, token kind) offsets as each row's highlights (byte offsets, as TextArea keeps them)."""
        spans: dict[int, list[tuple[int, int, str]]] = {}
        doc = self.document
        size = len(self.text)
        for start, end, kind in ranges:
            start, end = max(0, min(start, size)), max(0, min(end, size))
            (row, col), (end_row, end_col) = doc.get_location_from_index(start), doc.get_location_from_index(end)
            for r in range(row, min(end_row, doc.line_count - 1) + 1):
                line = doc.get_line(r)
                a = col if r == row else 0
                b = end_col if r == end_row else len(line)
                if b <= a:
                    b = min(len(line), a + 1) if r == row else a
                if b > a:
                    spans.setdefault(r, []).append((len(line[:a].encode()), len(line[:b].encode()), kind))
        return spans

    def set_diagnostics(self, diagnostics: list) -> None:
        """The language server's errors and warnings (``start``, ``end`` offsets and ``severity``), drawn over
        the syntax colours (``diag.error``, ``diag.warning``)."""
        self.diagnostics = list(diagnostics)
        self._diagnostic_spans = self._spans([(d.start, d.end, f"diag.{d.severity}") for d in self.diagnostics])
        self._line_cache.clear()  # TextArea caches its lines by what it knows: not these spans
        self.refresh()

    def set_marks(self, marks: list[tuple[int, int, str]]) -> None:
        """The application's marks: ``(start, end, token kind)`` offsets drawn over the syntax colours (a
        blamed line, a step of a trace). The kind is a registered token (``themes.token``)."""
        if list(marks) != self.marks:
            self.marks = list(marks)
            self._mark_spans = self._spans(self.marks)
            self._line_cache.clear()
            self.refresh()

    def diagnostic_at(self, row: int, column: int):
        """The diagnostic under (row, column), else the first one of the row."""
        offset = self.document.get_index_from_location((row, column))
        on_row = []
        for d in self.diagnostics:
            if d.start <= offset <= d.end:
                return d
            if self.document.get_location_from_index(d.start)[0] == row:
                on_row.append(d)
        return on_row[0] if on_row else None

    # ------------------------------------------------------------ completion
    @property
    def completing(self) -> bool:
        return self._popup is not None and self._popup.display and self._popup.result is not None

    def action_complete(self) -> None:
        """Ctrl+Space, Ctrl+N or Edit > Complete: the list now, or a message saying why there is none."""
        if not self.intelligent:
            self.app.notify(_(self.NO_COMPLETION), timeout=3)
            return
        self.update_completion(explicit=True)

    def _caret_index(self) -> int | None:
        sel = self.selection
        if sel.start != sel.end:
            return None
        return self.document.get_index_from_location(sel.end)

    def update_completion(self, explicit: bool = False) -> None:
        """Asked to the language server; the answer comes back in show_completion."""
        provider = getattr(self.app, "lsp_complete", None)
        if provider is None or not self.intelligent or self._caret_index() is None:
            self.hide_completion()
        else:
            provider(self, explicit)

    def show_completion(self, result: CompletionResult | None, explicit: bool) -> None:
        if result is None or not result.items or not self.has_focus:
            self.hide_completion()
            return
        if self._popup is None or not self._popup.is_attached:
            self._popup = CompletionPopup(self)
            self.screen.mount(self._popup)
        x, y = self.cursor_screen_offset
        self._popup.show(result, explicit=explicit, at=(x - len(result.prefix), y), screen_size=tuple(self.screen.size))
        self._ask_doc()

    def hide_completion(self) -> None:
        if self._popup is not None:
            self._popup.result = None
            self._popup.display = False
        self.hide_doc()

    def _info(self, which: str) -> InfoPopup:
        popup = getattr(self, "_" + which)
        if popup is None or not popup.is_attached:
            popup = InfoPopup(which)
            setattr(self, "_" + which, popup)
            self.screen.mount(popup)
        return popup

    @property
    def signature_shown(self) -> bool:
        return self._signature is not None and self._signature.display and bool(self._signature.lines)

    def show_signature(self, lines: list[str], mark: tuple[int, int, int] | None) -> None:
        """Over the cursor's line (under it when there is no room above)."""
        if not self.has_focus:
            return
        popup = self._info("signature")
        x, y = self.cursor_screen_offset
        width, height = len(max(lines, key=len)) + 4, len(lines) + 2
        sw, sh = self.screen.size
        top = y - height if y - height >= 1 else y + 1
        popup.show(lines, x=min(max(0, x - 2), max(0, sw - width - 2)), y=min(top, max(0, sh - height - 1)), mark=mark)

    def hide_signature(self) -> None:
        if self._signature is not None:
            self._signature.hide()

    def show_doc(self, lines: list[str]) -> None:
        """Beside the completion list (on its left when there is no room on its right)."""
        if not self.completing or not lines:
            self.hide_doc()
            return
        popup = self._info("doc")
        assert self._popup is not None
        px, py = int(self._popup.styles.offset.x.value), int(self._popup.styles.offset.y.value)
        pw = int(self._popup.styles.width.value)
        width = len(max(lines, key=len)) + 4
        sw, sh = self.screen.size
        x = px + pw + 2
        if x + width > sw:
            x = px - width - 1
        if x < 0:
            x = max(0, sw - width - 2)
        popup.show(lines, x=x, y=min(py, max(0, sh - len(lines) - 3)))

    @property
    def hover_shown(self) -> bool:
        return self._hover is not None and self._hover.display and bool(self._hover.lines)

    def show_hover(self, lines: list[str]) -> None:
        """Under the cursor's line (over it when there is no room below); any key or move closes it."""
        if not lines:
            return
        popup = self._info("hover")
        x, y = self.cursor_screen_offset
        width, height = len(max(lines, key=len)) + 4, len(lines) + 2
        sw, sh = self.screen.size
        top = y + 1 if y + 1 + height <= sh - 1 else max(1, y - height)
        popup.show(lines, x=min(max(0, x - 2), max(0, sw - width - 2)), y=top)

    def hide_hover(self) -> None:
        if self._hover is not None:
            self._hover.hide()

    def hide_doc(self) -> None:
        if self._doc is not None:
            self._doc.hide()

    def _ask_doc(self) -> None:
        """The selected completion changed: its documentation, when the server knows it."""
        item = self._popup.selected if self._popup is not None and self.completing else None
        provider = getattr(self.app, "lsp_document", None)
        if item is None or item.data is None or provider is None:
            self.hide_doc()
            return
        provider(self, item)

    def accept_completion(self) -> None:
        popup = self._popup
        item = popup.selected if popup is not None else None
        result = popup.result if popup is not None else None
        self.hide_completion()
        offset = self._caret_index()
        if item is None or result is None or offset is None or result.start > offset:
            return
        insert = item.insert
        caret = insert.find(CARET)
        insert = insert.replace(CARET, "")
        after = item.after if item.after and not self.text.startswith(item.after, offset) else ""
        doc = self.document
        self.replace(insert + after, doc.get_location_from_index(result.start), doc.get_location_from_index(offset))
        cursor = result.start + (caret if caret >= 0 else len(insert))
        # other edits that come with the item (an import line): before the word only, from the last to the
        # first, inserts at one place in the server's order
        extra = [(i, e) for i, e in enumerate(item.extra) if e[1] <= result.start]
        for _order, (start, end, text) in sorted(extra, key=lambda pair: (-pair[1][0], -pair[0])):
            self.replace(text, doc.get_location_from_index(start), doc.get_location_from_index(end))
            cursor += len(text) - (end - start)
        self.move_cursor(doc.get_location_from_index(cursor))
        self._typed = False
        if item.retrigger:
            self.call_after_refresh(self.update_completion, True)

    def _refresh_completion(self) -> None:
        self._completion_pending = False
        typed, self._typed = self._typed, False
        if self.completing:
            self.update_completion(self._popup.explicit)  # type: ignore[union-attr]
        elif typed:
            self.update_completion(explicit=False)

    def _schedule_completion(self) -> None:
        if not self._completion_pending and (self._typed or self.completing):
            self._completion_pending = True
            self.call_after_refresh(self._refresh_completion)

    def on_text_area_changed(self) -> None:
        if self.intelligent:
            self._schedule_completion()
            self._signature_follow()

    def on_text_area_selection_changed(self) -> None:
        self.hide_hover()
        if self.intelligent:
            self._schedule_completion()
            if self.signature_shown:
                self._signature_follow()

    def _signature_follow(self) -> None:
        hook = getattr(self.app, "lsp_signature_changed", None)
        if hook is not None:
            hook(self)

    def on_blur(self) -> None:
        self.hide_completion()
        self.hide_signature()
        self.hide_hover()

    def on_click(self, event: events.Click) -> None:
        """Ctrl+click goes to the definition, after the click has placed the cursor (where the terminal
        reports the Ctrl key with the mouse: F12 always does the same). A click on a line number toggles
        the line's breakpoint (Ctrl+F8 does the same at the cursor)."""
        if (event.ctrl and (self.intelligent or self.language in self.NAVIGABLE)
                and hasattr(self.app, "lsp_go_to_definition")):
            self.call_after_refresh(self.app.lsp_go_to_definition, self)
        elif (self.language in self.BREAKPOINT_LANGUAGES and self.show_line_numbers
              and 0 <= event.x < self.gutter_width
              and hasattr(self.app, "toggle_breakpoint_at")):
            # a click on a line's number sets (or removes) its breakpoint
            try:
                row = self.wrapped_document._offset_to_line_info[event.y + self.scroll_offset.y][0]
            except (IndexError, TypeError, ValueError):
                return
            self.app.toggle_breakpoint_at(self, row)

    def set_change_marks(self, rows: dict[int, str]) -> None:
        """git's marks in the gutter: the line number on green (added), brown (changed) or
        red (lines removed just above)."""
        if rows != self.change_rows:
            self.change_rows = rows
            self.refresh()

    def set_debug_marks(self, breakpoints: set[int], execution: int | None) -> None:
        """The debugger's bars: the breakpoints' rows in red, the row about to run in cyan (0-based rows)."""
        if breakpoints != self.breakpoint_rows or execution != self.execution_row:
            self.breakpoint_rows = set(breakpoints)
            self.execution_row = execution
            self.refresh()

    def render_line(self, y: int) -> Strip:
        strip = super().render_line(y)
        if not self.breakpoint_rows and self.execution_row is None and not self.change_rows:
            return strip
        try:
            row, section = self.wrapped_document._offset_to_line_info[y + self.scroll_offset.y]
        except (IndexError, TypeError, ValueError):
            return strip
        palette = themes.current()
        change = self.change_rows.get(row) if section == 0 and self.show_line_numbers else None
        if change is not None and self.gutter_width:
            gutter = self.gutter_width
            mark = palette.style(f"diff-{change}", f"diff-{change}-bg")
            number = strip.crop(0, gutter - 1)
            number = Strip(list(Segment.apply_style(list(number), post_style=mark)), number.cell_length)
            strip = Strip.join([number, strip.crop(gutter - 1, strip.cell_length)])
        if row == self.execution_row:
            style = palette.style("execution", "execution-bg")
        elif row in self.breakpoint_rows:
            style = palette.style("breakpoint", "breakpoint-bg")
        else:
            style = None
        if palette.marks and section == 0 and self.gutter_width:
            # hue told these apart: a mark in the margin's last cell tells them on a monochrome theme
            glyph = ("►" if row == self.execution_row else "■" if row in self.breakpoint_rows
                     else MARGIN_MARKS.get(change) if change is not None else None)
            if glyph is not None:
                gutter = self.gutter_width
                cell = palette.style("editor-gutter" if style is None else "execution" if row == self.execution_row
                                     else "breakpoint",
                                     None if style is None else "execution-bg" if row == self.execution_row
                                     else "breakpoint-bg", bold=True)
                strip = Strip.join([strip.crop(0, gutter - 1), Strip([Segment(glyph, cell)], 1),
                                    strip.crop(gutter, strip.cell_length)])
        if style is None or not self.gutter_width:
            return strip
        gutter = self.gutter_width
        code = strip.crop(gutter, strip.cell_length)
        code = Strip(list(Segment.apply_style(list(code), post_style=style)), code.cell_length)
        return Strip.join([strip.crop(0, gutter), code])

    def reveal_cursor(self) -> None:
        """The cursor in view with its line in the middle, and sideways only as far as needed."""
        if self.scrollable_content_region.width <= self.gutter_width + 3 and self._reveal_tries < 20:
            # a window just opened has no width yet: scrolled now, it would scroll sideways to the cursor
            self._reveal_tries += 1
            self.set_timer(0.05, self.reveal_cursor)
            return
        self._reveal_tries = 0
        self._recompute_cursor_offset()
        x, y = self._cursor_offset
        start_x, start_y = self.wrapped_document.location_to_offset(self.selection.start)
        left, right = x, x + 3
        if start_y == y and abs(start_x - x) + 3 <= self.scrollable_content_region.width - self.gutter_width:
            left, right = min(start_x, x), max(start_x, x) + 3
        if right <= self.scrollable_content_region.width - self.gutter_width:
            self.scroll_to(x=0, animate=False, force=True, immediate=True)  # it fits from the line's start
        else:
            self.scroll_to_region(Region(left, y, right - left, 1), spacing=Spacing(right=self.gutter_width),
                                  animate=False, force=True)
        self.scroll_to(y=max(0, y - self.scrollable_content_region.height // 2), animate=False, force=True,
                       immediate=True)
        self._revealed = (self.selection, self.scroll_y)

    def on_resize(self) -> None:
        """A new size (the window zoomed, the desktop resized) right after a reveal, untouched since: reveal again,
        so that the line is in the middle of the size it ended with. Before, a reveal that ran before a zoom's
        layout centred on the old height (#68)."""
        # untouched: the same selection and the same line on top (TextArea scrolls sideways to its cursor itself)
        if self._revealed is not None and self._revealed == (self.selection, self.scroll_y):
            # the new size is already there; after a refresh would wait for one an idle editor may never have
            self.call_later(self.reveal_cursor)

    def go_to(self, row: int, column: int = 0, length: int = 0) -> None:
        """Put the cursor at (row, column), selecting ``length`` characters on that line, and show it."""
        row = max(0, min(row, self.document.line_count - 1))
        column = max(0, min(column, len(self.document.get_line(row))))
        end = min(column + length, len(self.document.get_line(row)))
        self.selection = (row, column), (row, end)  # type: ignore[assignment]
        self.call_after_refresh(self.reveal_cursor)


class EditorWindow(TVWindow):
    """An editor for one file (``source``), or an untitled one (no ``source``). The bottom border shows
    ``* 12:5`` (modified, line:column).

    ``EDITOR`` is the editor's class (an application's ``CodeEditor``). ``root`` names the file relative to it
    in the title.

    ``LF`` (False by default: the text is the file's, newlines included) set True makes the editor hold ``\\n``
    text whatever the file uses, and its save write the file's own newlines back (``newline``): an application
    whose offsets count ``\\n`` newlines (a lexer, an outline) sets it. ``read(path)`` reads a file as it says. The application hears ``editor_changed(window)`` and ``cursor_moved(window)``, and the
    close icon asks it ``request_close(window)`` (to ask about unsaved changes), when it has them."""

    EDITOR: type[CodeEditor] = CodeEditor
    UNTITLED = "NONAME{:02d}"  # an untitled window's name, with its number
    LF = False  # True: the editor holds \n text, the file keeps its newlines on save

    @classmethod
    def read(cls, path: Path) -> SourceFile:
        """``path`` read for this window: as it is, or (``LF``) with ``\\n`` newlines and the file's in ``newline``."""
        return read_source(path, lf=cls.LF)

    def __init__(self, source: SourceFile | None = None, *, root: Path | None = None, number: int = 0,
                 untitled: int = 0, read_only: bool = False) -> None:
        self.path: Path | None = source.path if source is not None else None
        try:
            self.root = workspace.path(root) if root is not None else None  # a hosted session's: virtual
        except OSError:
            self.root = None  # (a folder outside the workspace: the file's name alone)
        self.untitled = untitled
        self.saved_text = source.text if source is not None else ""
        self.stamp: Stamp | None = source.stamp if source is not None else None
        # the newline to write back (None: the text is written as it is), from a source read with lf
        self.newline: str | None = source.newline if source is not None else None
        self.editor = self.EDITOR(self.saved_text, path=self.path, read_only=read_only)
        super().__init__(self.display_name, number=number)

    @property
    def display_name(self) -> str:
        if self.path is None:
            return self.UNTITLED.format(self.untitled)
        if self.root is not None:
            try:
                return self.path.relative_to(self.root).as_posix()
            except ValueError:
                pass
        return self.path.name

    @property
    def dirty(self) -> bool:
        return self.editor.text != self.saved_text

    def compose_content(self) -> ComposeResult:
        yield self.editor

    def on_mount(self) -> None:
        self.call_after_refresh(self.refresh_indicator)

    def refresh_indicator(self) -> None:
        frame = self.frame  # (not there while the window opens or closes)
        if not isinstance(frame, IndicatorFrame):
            return
        row, column = self.editor.cursor_location
        frame.set_indicator(f"{'*' if self.dirty else ' '} {row + 1}:{column + 1}")

    def relabel(self) -> None:
        self.title = self.display_name

    def moved(self, path: Path) -> None:
        """The file was renamed or moved (or an untitled one saved): the window follows it."""
        self.path = path
        self.editor.set_path(path)
        self.relabel()

    def saved(self, source: SourceFile) -> None:
        """The file was written: what is on disk is now the editor's text."""
        if source.path != self.path:
            self.moved(source.path)
        self.saved_text = source.text
        self.stamp = source.stamp
        if source.newline is not None:
            self.newline = source.newline
        self.refresh_indicator()

    def on_text_area_changed(self, event: TextArea.Changed) -> None:
        self.refresh_indicator()
        hook = getattr(self.app, "editor_changed", None)
        if hook is not None:
            hook(self)

    def on_text_area_selection_changed(self, event: TextArea.SelectionChanged) -> None:
        self.refresh_indicator()
        hook = getattr(self.app, "cursor_moved", None)
        if hook is not None:
            hook(self)

    def on_command_message(self, message: CommandMessage) -> None:
        # The close icon goes through the application, which asks about unsaved changes.
        if message.command == Command.CLOSE and hasattr(self.app, "request_close"):
            message.stop()
            message.prevent_default()
            self.app.request_close(self)


# Turbo Pascal's Output window: white on black in the Borland palettes.
OUTPUT_CSS = """
    {name} { background: $tf-output-bg; }
    {name} IndicatorFrame .frame--active { color: $tf-output-frame; }
    {name} IndicatorFrame .frame--passive { color: $tf-output-frame-passive; }
    {name} IndicatorFrame .frame--title { color: $tf-output-frame; }
"""


class OutputWindow(TVWindow):
    """Text to read, not to edit (what a program printed, a rendered result), in the Output window's colours.
    ``show(title, text)`` replaces it."""

    DEFAULT_CSS = OUTPUT_CSS.replace("{name}", "OutputWindow")

    def __init__(self, title: str = "", number: int = 0) -> None:
        super().__init__(title or _("Output"), number=number)
        self.view = CodeEditor("", read_only=True, kind=OUTPUT)

    def compose_content(self) -> ComposeResult:
        yield self.view

    def show(self, title: str, text: str) -> None:
        self.title = title
        self.view.load_text(text)


class LogWindow(OutputWindow):
    """What a program said, line by line (git, a package manager, a web server): read only, in the Output
    window's colours, at most ``LIMIT`` lines (the oldest go), the cursor on the last one. ``add(line)`` appends
    a line; ``set_lines(lines)`` replaces them all (a log kept elsewhere)."""

    LIMIT = 2000

    def __init__(self, title: str = "", number: int = 0) -> None:
        super().__init__(title, number=number)
        self.lines: list[str] = []

    def on_mount(self) -> None:
        super().on_mount()
        self.call_after_refresh(self._show)

    def add(self, line: str) -> None:
        self.lines.append(line)
        del self.lines[:-self.LIMIT]
        self.call_after_refresh(self._show)

    def set_lines(self, lines) -> None:
        self.lines = list(lines)[-self.LIMIT:]
        self.call_after_refresh(self._show)

    def _show(self) -> None:
        text = "\n".join(self.lines)
        if text != self.view.text:
            self.view.load_text(text)
            last = len(self.lines) - 1
            self.view.move_cursor((max(0, last), len(self.lines[last]) if self.lines else 0))  # the end: no bracket
