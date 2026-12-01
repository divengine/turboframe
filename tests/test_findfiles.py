# SPDX-License-Identifier: GPL-3.0-or-later
# Adapted from divengine/divide, tests/test_findfiles.py, 303f798bc2e6ffb1e021edcbf8c885ab80777eb7;
# changes: turboframe.ui.findfiles on a small DesktopApp instead of divide; adds the bounds, the hooks' defaults,
# an untitled editor, no folder and the Spanish dialog.
"""Find in files: a text in every file of a folder, its results in a window that goes to each one."""

from __future__ import annotations

from pathlib import Path

import pytest
from textual import work
from textual.app import ComposeResult
from textual.widgets import TextArea
from textual_vision.constants import Command
from textual_vision.menus import Menu, MenuItem, SubMenu
from textual_vision.status_line import StatusDef, StatusItem

from turboframe import i18n
from turboframe.search import SearchOptions, compile_pattern
from turboframe.testing import dialog_ready, wait_for
from turboframe.ui import history
from turboframe.ui.app import DesktopApp
from turboframe.ui.dialogs import MessageBox
from turboframe.ui.findfiles import (
    FindInFilesDialog, FindInFilesMixin, FindResultsWindow, Hit, masks, result_items, search, wanted,
)
from turboframe.ui.windows import TVWindow


@pytest.fixture(autouse=True)
def memory_histories():
    history.set_store(history.MemoryStore())
    yield
    history.set_store(history.MemoryStore())


class Editor(TVWindow):
    """An editor window as the defaults expect it: a ``path`` (None when untitled) and an ``editor``."""

    def __init__(self, path: Path | None, text: str, number: int) -> None:
        super().__init__(path.name if path else "NONAME", number=number)
        self.path = path
        self.editor = TextArea(text)

    def compose_content(self) -> ComposeResult:
        yield self.editor


class Desk(FindInFilesMixin, DesktopApp):
    def __init__(self, folder: Path | None) -> None:
        super().__init__()
        self.folder = folder
        self.went: list[tuple[Path, int, int | None]] = []

    def init_menu_bar(self):
        return Menu([SubMenu("~F~ile", MenuItem("E~x~it", Command.QUIT, "alt+x"))])

    def init_status_line(self):
        return [StatusDef(0, 0xFFFF, [StatusItem("~Alt+X~ Exit", "alt+x", Command.QUIT)])]

    def goto_location(self, path: Path, start: int, end: int | None = None) -> None:
        self.went.append((path, start, end))

    def open_editor(self, path: Path | None, text: str) -> Editor:
        window = Editor(path, text, self.free_number())
        self.insert_window(window)
        return window

    @work
    async def find(self) -> None:
        await self.find_in_files()


def project(tmp_path: Path) -> Path:
    root = tmp_path / "project"
    (root / "parts").mkdir(parents=True)
    (root / "page.tpl").write_text("{% parts/header %}\nbody\n", encoding="utf-8")
    (root / "parts" / "header.tpl").write_text("<h1>{$title}</h1>\n<p>header</p>\n", encoding="utf-8")
    return root


def test_search(tmp_path):
    (tmp_path / "a.tpl").write_text("one\nTitle: {$title}\nend title\n", encoding="utf-8")
    (tmp_path / "b.php").write_text("<?php\n$title = 'x';\n", encoding="utf-8")
    (tmp_path / "c.bin").write_bytes(b"title\0\0")
    files = ["a.tpl", "b.php", "c.bin"]
    hits, in_files = search(tmp_path, files, compile_pattern("title", SearchOptions()))
    assert in_files == 2 and [(h.rel, h.line) for h in hits] == [("a.tpl", 2), ("a.tpl", 2), ("a.tpl", 3), ("b.php", 2)]
    first = hits[0]
    assert (tmp_path / "a.tpl").read_text(encoding="utf-8")[first.start:first.end] == "Title"
    assert first.text == "Title: {$title}" and first.label == "a.tpl(2): Title: {$title}"
    whole = compile_pattern("title", SearchOptions(case_sensitive=True, whole_words=True))
    assert [h.line for h in search(tmp_path, ["a.tpl"], whole)[0]] == [2, 3]
    # what an editor holds wins over the file
    assert search(tmp_path, ["b.php"], whole, edited={"b.php": "nothing"})[0] == []
    rows = result_items(tmp_path, "title", "*", hits, in_files)
    assert rows[0].text == '"title" in *: 4 matches in 2 files' and len(rows) == 4  # a row per line
    assert rows[1].path == tmp_path / "a.tpl" and (rows[1].start, rows[1].end) == (first.start, first.end)
    assert masks(" *.tpl; *.php ") == ["*.tpl", "*.php"] and masks("") == ["*"]
    assert wanted("parts/a.tpl", ["*.tpl"]) and wanted("parts/a.tpl", ["parts/*"]) and not wanted("a.php", ["*.tpl"])


def test_search_is_bounded(tmp_path):
    (tmp_path / "a.txt").write_text("x\n" * 10, encoding="utf-8")
    (tmp_path / "b.txt").write_text("x\n", encoding="utf-8")
    pattern = compile_pattern("x", SearchOptions())
    hits, in_files = search(tmp_path, ["a.txt", "b.txt"], pattern, limit=3)
    assert len(hits) == 3 and in_files == 1
    assert search(tmp_path, ["a.txt", "b.txt"], pattern, seconds=-1) == ([], 0)  # out of time before the first
    many = [Hit("a.txt", 1, 0, 1, "x")] * 2000
    assert result_items(tmp_path, "x", "*", many, 1)[0].text == '"x" in *: 2000+ matches in 1 file'
    long = tmp_path / "long.txt"
    long.write_text("x" + "y" * 300 + "\n", encoding="utf-8")
    [hit] = search(tmp_path, ["long.txt"], pattern)[0]
    assert len(hit.text) == 200 and hit.text.endswith("...")


async def test_find_in_files_window(tmp_path):
    root = project(tmp_path)
    app = Desk(root)
    async with app.run_test(size=(100, 30)) as pilot:
        app.find()
        await wait_for(pilot, lambda: dialog_ready(app), what="the dialog")
        dialog = app.screen.query_one(FindInFilesDialog)
        assert dialog.query("Label")[1].text == "~F~iles (*.py;*.md)"
        await pilot.press(*"header", "enter")
        await wait_for(pilot, lambda: app.find_results_window() is not None, what="the results")
        window = app.find_results_window()
        assert isinstance(window, FindResultsWindow) and window.number == 1
        texts = [i.text for i in window.items]
        assert texts[0] == '"header" in *: 2 matches in 2 files'
        assert texts[1:] == ["page.tpl(1): {% parts/header %}", "parts/header.tpl(2): <p>header</p>"]
        assert window.list.focused == 1 and app.search_text == "header"
        await pilot.press("down", "enter")
        await wait_for(pilot, lambda: app.went, what="the jump")
        path, start, end = app.went[0]
        text = (root / "parts" / "header.tpl").read_text(encoding="utf-8")
        assert path == root / "parts" / "header.tpl" and text[start:end] == "header"
        # a second search reuses the window, and starts from the last text
        app.find()
        await wait_for(pilot, lambda: dialog_ready(app), what="the dialog again")
        assert app.screen.query_one(FindInFilesDialog).query_input.data == "header"
        await pilot.press("escape")
        await pilot.pause()
        assert [w for w in app.windows() if isinstance(w, FindResultsWindow)] == [window]


async def test_open_editors_are_searched_as_edited_and_their_selection_starts(tmp_path):
    root = project(tmp_path)
    app = Desk(root)
    async with app.run_test(size=(100, 30)) as pilot:
        app.open_editor(None, "header in an untitled editor")  # no path: not searched
        page = app.open_editor(root / "page.tpl", "nothing here\nbut the footer\n")
        await pilot.pause()
        page.editor.select_all()
        assert app.find_files_selection() == ""  # two lines: not a text to find
        page.editor.selection = page.editor.selection.__class__((1, 8), (1, 14))
        assert app.find_files_selection() == "footer"
        page.editor.selection = page.editor.selection.__class__((0, 0), (0, 0))
        app.find()
        await wait_for(pilot, lambda: dialog_ready(app), what="the dialog")
        await pilot.press(*"header", "enter")
        await wait_for(pilot, lambda: app.find_results_window() is not None, what="the results")
        texts = [i.text for i in app.find_results_window().items]
        assert texts == ['"header" in *: 1 match in 1 file', "parts/header.tpl(2): <p>header</p>"]


async def test_masks_narrow_the_files_and_a_bad_pattern_is_said(tmp_path):
    root = project(tmp_path)
    (root / "notes.md").write_text("header\n", encoding="utf-8")
    app = Desk(root)
    async with app.run_test(size=(100, 30)) as pilot:
        app.find()
        await wait_for(pilot, lambda: dialog_ready(app), what="the dialog")
        dialog = app.screen.query_one(FindInFilesDialog)
        dialog.mask_input.data = "*.md"
        await pilot.press(*"header", "enter")
        await wait_for(pilot, lambda: app.find_results_window() is not None, what="the results")
        assert [i.text for i in app.find_results_window().items][1:] == ["notes.md(1): header"]
        app.find()
        await wait_for(pilot, lambda: dialog_ready(app), what="the dialog")
        dialog = app.screen.query_one(FindInFilesDialog)
        dialog.query_input.data = "("
        dialog.flags.value = 4  # a regular expression
        await pilot.press("enter")
        await wait_for(pilot, lambda: bool(app.screen.query(MessageBox)), what="the error")
        assert "(" not in app.search_text


async def test_without_a_folder_it_says_so(tmp_path):
    app = Desk(None)
    async with app.run_test(size=(100, 30)) as pilot:
        app.find()
        await wait_for(pilot, lambda: bool(app.screen.query(MessageBox)), what="the message")
        assert "Open a folder first." in app.screen.query_one(MessageBox)._text
        assert not app.screen.query(FindInFilesDialog)


async def test_the_dialog_speaks_the_framework_language(tmp_path):
    app = Desk(project(tmp_path))
    i18n.use("es")
    try:
        async with app.run_test(size=(100, 30)) as pilot:
            app.find()
            await wait_for(pilot, lambda: dialog_ready(app), what="the dialog")
            dialog = app.screen.query_one(FindInFilesDialog)
            assert dialog.title == "Buscar en archivos" and FindResultsWindow().EMPTY == "(no se encontró nada)"
    finally:
        i18n.use("en")
