# SPDX-License-Identifier: GPL-3.0-or-later
# Adapted from divengine/divide, tests/test_selection.py and tests/test_reveal.py,
# 44f714b131395d3528155268cfb4ebc6fb877e01; and divengine/turbodoo, tests/test_ide.py (the editor window's
# dirty state and saving), 5aa257f5a7b343b38855f5cd519c164451d17ac0;
# changes: turboframe.ui.editor on a small DesktopApp; adds the themes, marks, diagnostics, gutter marks,
# completion host, untitled, output and log windows.
"""The editor: its colours, what it draws over the text and in the gutter, its keys, its completion, its window."""

from __future__ import annotations

from pathlib import Path

from textual import events
from textual.widgets.text_area import Selection
from textual_vision.constants import Command
from textual_vision.events import CommandMessage
from textual_vision.menus import Menu, MenuItem, SubMenu
from textual_vision.status_line import StatusDef, StatusItem

from turboframe import i18n
from turboframe.files import read_source, write_source
from turboframe.testing import wait_for
from turboframe.ui import themes
from turboframe.ui.app import DesktopApp
from turboframe.ui.completion import CARET, Completion, CompletionResult
from turboframe.ui.editor import (
    EDITOR, OUTPUT, SELECTION, CodeEditor, EditorWindow, LogWindow, OutputWindow, all_themes, language_for,
    theme_name,
)


class Smart(CodeEditor):
    SMART_LANGUAGES = frozenset({"python"})
    BREAKPOINT_LANGUAGES = frozenset({"python"})
    INDENT_AFTER = (":",)


class SmartWindow(EditorWindow):
    EDITOR = Smart


class Desk(DesktopApp):
    def __init__(self) -> None:
        super().__init__()
        self.heard: list[tuple[str, object]] = []
        self.items: list[Completion] = []

    def init_menu_bar(self):
        return Menu([SubMenu("~F~ile", MenuItem("E~x~it", Command.QUIT, "alt+x"))])

    def init_status_line(self):
        return [StatusDef(0, 0xFFFF, [StatusItem("~Alt+X~ Exit", "alt+x", Command.QUIT)])]

    def open(self, window: EditorWindow) -> EditorWindow:
        self.insert_window(window)
        return window

    # what the editor asks the application for
    def lsp_complete(self, editor: CodeEditor, explicit: bool) -> None:
        offset = editor._caret_index()
        start = offset
        while start and editor.text[start - 1].isalnum():
            start -= 1
        prefix = editor.text[start:offset]
        found = [i for i in self.items if i.label.startswith(prefix)]
        editor.show_completion(CompletionResult(start, prefix, found), explicit)

    def lsp_go_to_definition(self, editor: CodeEditor) -> None:
        self.heard.append(("definition", editor.cursor_location))

    def toggle_breakpoint_at(self, editor: CodeEditor, row: int) -> None:
        self.heard.append(("breakpoint", row))

    def editor_changed(self, window: EditorWindow) -> None:
        self.heard.append(("changed", window.path))

    def request_close(self, window: EditorWindow) -> None:
        self.heard.append(("close", window.path))


def source(tmp_path: Path, name: str, text: str):
    path = tmp_path / name
    path.write_bytes(text.encode("utf-8"))  # as given: no \r\n on Windows, so offsets into ``text`` hold
    return read_source(path)


def styles_of(strip) -> list[tuple[str, object]]:
    return [(seg.text, seg.style) for seg in strip if seg.text.strip()]


# ------------------------------------------------------------------ pure parts
def test_every_palette_has_an_editor_and_an_output_theme():
    names = {t.name for t in all_themes()}
    assert names == {theme_name(p, kind) for p in themes.THEMES.values() for kind in (EDITOR, OUTPUT)}
    assert "keyword" in themes.TOKENS and "comment" in themes.PHOSPHOR_ATTRS  # Textual's capture names
    assert SELECTION in next(iter(all_themes())).syntax_styles


def test_language_for():
    assert language_for(Path("a.py")) == "python" and language_for(Path("A.JSON")) == "json"
    assert language_for(Path("notes.txt")) is None and language_for(None) is None
    assert language_for(Path("x.tpl"), {".tpl": "html"}) == "html"


def test_treesitter_tokens_with_a_prefix():
    themes.treesitter_tokens("tst.")
    assert themes.TOKENS["tst.keyword"][0] == "keyword" and themes.PHOSPHOR_ATTRS["tst.comment"] == {"italic": True}


# ------------------------------------------------------------------ the editor
async def test_the_window_tracks_its_file(tmp_path):
    app = Desk()
    async with app.run_test(size=(80, 24)) as pilot:
        window = app.open(EditorWindow(source(tmp_path / "", "a.py", "x = 1\n"), root=tmp_path, number=1))
        await pilot.pause()
        assert window.title == "a.py" and not window.dirty and window.editor.path == tmp_path / "a.py"
        assert window.editor.theme == theme_name(themes.current(), EDITOR)
        window.editor.insert("# ")
        await wait_for(pilot, lambda: window.dirty and ("changed", window.path) in app.heard, what="dirty")
        await wait_for(pilot, lambda: window.frame.indicator.startswith("* 1:3"), what="the indicator")
        saved = write_source(window.path, window.editor.text, expected=window.stamp)
        window.saved(saved)
        assert not window.dirty and window.stamp == saved.stamp
        (tmp_path / "sub").mkdir()
        window.moved(tmp_path / "sub" / "b.txt")
        assert window.title == "sub/b.txt" and window.editor.language is None  # plain text now
        window.post_message(CommandMessage(Command.CLOSE))
        await wait_for(pilot, lambda: ("close", window.path) in app.heard, what="the close request")
        assert window.is_attached  # the application decides


async def test_untitled_and_output_windows(tmp_path):
    app = Desk()
    async with app.run_test(size=(80, 24)) as pilot:
        untitled = app.open(EditorWindow(untitled=1, number=1))
        output = OutputWindow(number=2)
        app.insert_window(output)
        await pilot.pause()
        assert untitled.title == "NONAME01" and untitled.path is None and untitled.editor.text == ""
        assert output.view.read_only and output.view.theme == theme_name(themes.current(), OUTPUT)
        output.show("Output: run", "done\n")
        assert output.title == "Output: run" and output.view.text == "done\n"
        app.theme = "phosphor-green"  # Options > Colors: the editors follow
        await pilot.pause()
        assert untitled.editor.theme == "phosphor-green-editor" and output.view.theme == "phosphor-green-output"



class SmallLog(LogWindow):
    LIMIT = 3


async def test_a_log_window_keeps_its_last_lines_and_follows_them():
    app = Desk()
    async with app.run_test(size=(80, 24)) as pilot:
        log = SmallLog("Log", number=1)
        log.add("before it shows")  # lines added before the window is on the desktop are not lost
        app.insert_window(log)
        await wait_for(pilot, lambda: log.view.text == "before it shows", what="the first line")
        assert log.title == "Log" and log.view.read_only and log.view.theme == theme_name(themes.current(), OUTPUT)
        for n in range(1, 6):
            log.add(f"line {n}")
        await wait_for(pilot, lambda: log.view.text == "line 3\nline 4\nline 5", what="the last LIMIT lines")
        assert log.lines == ["line 3", "line 4", "line 5"] and log.view.cursor_location == (2, 6)  # at the end
        log.set_lines(f"row {n}" for n in range(10))
        await wait_for(pilot, lambda: log.view.text == "row 7\nrow 8\nrow 9", what="the lines replaced")
        assert log.view.cursor_location == (2, 5)
        log.set_lines([])
        await wait_for(pilot, lambda: log.view.text == "", what="no lines")
        assert LogWindow.LIMIT == 2000

async def test_enter_keeps_the_indentation_and_esc_stays(tmp_path):
    app = Desk()
    async with app.run_test(size=(80, 24)) as pilot:
        window = app.open(SmartWindow(source(tmp_path, "a.py", "    if x:"), number=1))
        await pilot.pause()
        window.editor.focus()
        window.editor.move_cursor((0, 9))
        await pilot.press("enter")
        assert window.editor.text == "    if x:\n        "  # one level more after ":"
        plain = app.open(EditorWindow(source(tmp_path, "b.txt", "  text:"), number=2))
        await pilot.pause()
        plain.editor.focus()
        plain.editor.move_cursor((0, 7))
        await pilot.press("enter", "escape")
        assert plain.editor.text == "  text:\n  " and plain.editor.has_focus


async def test_a_selection_hides_the_syntax_colours(tmp_path):
    app = Desk()
    async with app.run_test(size=(80, 24)) as pilot:
        window = app.open(EditorWindow(source(tmp_path, "a.txt", "first line\nsecond line\n"), number=1))
        await pilot.pause()
        editor = window.editor
        editor.selection = Selection((1, 0), (1, 6))
        await pilot.pause()
        selected = editor._theme.selection_style
        chosen = "".join(t for t, s in styles_of(editor.render_line(1)) if s and s.bgcolor == selected.bgcolor)
        assert "second" in chosen
        editor.selection = Selection((1, 3), (1, 3))
        await pilot.pause()
        assert not any(s and s.bgcolor == selected.bgcolor for _, s in styles_of(editor.render_line(1)))


async def test_diagnostics_and_marks_are_drawn_over_the_text(tmp_path):
    class Diagnostic:
        def __init__(self, start, end, severity):
            self.start, self.end, self.severity = start, end, severity

    app = Desk()
    async with app.run_test(size=(80, 24)) as pilot:
        text = "alpha beta\ngamma delta\n"
        window = app.open(EditorWindow(source(tmp_path, "a.txt", text), number=1))
        await pilot.pause()
        editor = window.editor
        editor.set_diagnostics([Diagnostic(text.index("beta"), text.index("beta") + 4, "error")])
        editor.set_marks([(text.index("delta"), text.index("delta") + 5, "diff.add")])
        await pilot.pause()
        error = themes.current().token_styles()["diag.error"]
        added = themes.current().token_styles()["diff.add"]
        assert any("beta" in t and s.bgcolor == error.bgcolor for t, s in styles_of(editor.render_line(0)))
        assert any("delta" in t and s.bgcolor == added.bgcolor for t, s in styles_of(editor.render_line(1)))
        assert editor.diagnostic_at(0, 7).severity == "error" and editor.diagnostic_at(1, 0) is None
        editor.set_marks([])
        await pilot.pause()
        assert not any(s.bgcolor == added.bgcolor for _, s in styles_of(editor.render_line(1)))


async def test_gutter_marks(tmp_path):
    app = Desk()
    async with app.run_test(size=(80, 24)) as pilot:
        app.theme = "phosphor-green"  # monochrome: the marks tell what hue would
        window = app.open(EditorWindow(source(tmp_path, "a.txt", "one\ntwo\nthree\n"), number=1))
        await pilot.pause()
        editor = window.editor
        editor.set_change_marks({0: "add"})
        editor.set_debug_marks({1}, 2)
        await pilot.pause()
        gutter = [editor.render_line(y).crop(0, editor.gutter_width).text for y in range(3)]
        assert gutter[0].rstrip().endswith("+") and gutter[1].rstrip().endswith("■") and gutter[2].rstrip().endswith("►")


async def test_a_reveal_before_a_zoom_ends_with_the_line_in_the_middle(tmp_path):
    """#68: on a slow machine the reveal of go_to ran before the zoom's layout, centred the line on the old height,
    and nothing revealed it again. The order is forced here: the reveal first, then the zoom."""
    lines = [f"line {n}" for n in range(200)]
    app = Desk()
    async with app.run_test(size=(60, 30)) as pilot:
        window = app.open(EditorWindow(source(tmp_path, "a.txt", "\n".join(lines)), number=1))
        await pilot.pause()
        editor = window.editor
        editor.selection = (150, 0), (150, 4)
        editor.reveal_cursor()  # now, at the window's first size
        before = editor.scrollable_content_region.height
        window.zoom()

        def centred() -> bool:
            height = editor.scrollable_content_region.height
            return height > before and abs((150 - editor.scroll_y) - height // 2) <= 1

        await wait_for(pilot, centred, what=f"the line in the middle of the zoomed editor ({editor.scroll_y})")
        # moved since, a resize leaves the view where the user put it
        editor.move_cursor((10, 0))
        editor.scroll_to(y=0, animate=False, immediate=True)
        window.unzoom()
        for _ in range(3):
            await pilot.pause()
        assert editor.scroll_y == 0


async def test_go_to_selects_and_reveals_with_the_line_in_the_middle(tmp_path):
    lines = [f"line {n}" for n in range(200)]
    lines[150] = " " * 20 + "target here"
    app = Desk()
    async with app.run_test(size=(60, 30)) as pilot:
        window = app.open(EditorWindow(source(tmp_path, "a.txt", "\n".join(lines)), number=1))
        await pilot.pause()
        window.zoom()
        editor = window.editor
        editor.go_to(150, 20, len("target"))

        def centred() -> bool:  # the line in the middle, the line's start in view
            height = editor.scrollable_content_region.height
            return editor.scroll_x == 0 and abs((150 - editor.scroll_y) - height // 2) <= 1

        await wait_for(pilot, centred, what="the line in the middle")
        assert editor.selected_text == "target"


async def test_completion_through_the_application(tmp_path):
    app = Desk()
    app.items = [Completion("print", f"print({CARET}", after=")"), Completion("property", "property")]
    async with app.run_test(size=(80, 24)) as pilot:
        window = app.open(SmartWindow(source(tmp_path, "a.py", ""), number=1))
        await pilot.pause()
        editor = window.editor
        editor.focus()
        await pilot.press("p", "r")
        await wait_for(pilot, lambda: editor.completing, what="the list")
        assert [i.label for i in editor._popup.items] == ["print", "property"]
        await pilot.press("i")
        await wait_for(pilot, lambda: [i.label for i in editor._popup.items] == ["print"], what="narrowed")
        await pilot.press("enter")
        assert editor.text == "print()" and editor.cursor_location == (0, 6) and not editor.completing
        await pilot.press("ctrl+n")  # asked for, with nothing typed: everything there is
        await wait_for(pilot, lambda: editor.completing, what="the list again")
        assert [i.label for i in editor._popup.items] == ["print", "property"] and editor._popup.explicit
        await pilot.press("escape")
        assert not editor.completing and editor.has_focus and editor.text == "print()"


async def test_no_completion_in_a_plain_file_says_why(tmp_path):
    app = Desk()
    i18n.use("es")
    try:
        async with app.run_test(size=(80, 24)) as pilot:
            window = app.open(EditorWindow(source(tmp_path, "a.txt", "x"), number=1))
            await pilot.pause()
            window.editor.focus()
            await pilot.press("ctrl+n")
            await pilot.pause()
            assert [n.message for n in app._notifications] == ["No hay completado en este archivo."]
    finally:
        i18n.use("en")


async def test_ctrl_click_and_a_click_on_a_line_number(tmp_path):
    app = Desk()
    async with app.run_test(size=(80, 24)) as pilot:
        window = app.open(SmartWindow(source(tmp_path, "a.py", "x = 1\ny = 2\n"), number=1))
        await pilot.pause()
        editor = window.editor
        editor.on_click(events.Click(editor, editor.gutter_width + 1, 0, 0, 0, 1, False, False, True))
        await wait_for(pilot, lambda: any(k == "definition" for k, _ in app.heard), what="the definition")
        editor.on_click(events.Click(editor, 0, 1, 0, 0, 1, False, False, False))
        assert ("breakpoint", 1) in app.heard
