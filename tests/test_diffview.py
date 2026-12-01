# SPDX-License-Identifier: GPL-3.0-or-later
# Adapted from divengine/divide, tests/test_diffview.py, 44f714b131395d3528155268cfb4ebc6fb877e01;
# changes: the store and the colours are given (DiffView.store, DiffView.syntax) instead of divide's config
# and editor; highlight_spans on a stand-in editor.
"""The diff viewer: unified and side by side, numbers, the words that changed, the bar."""

import pytest
from textual.app import App, ComposeResult

from turboframe.ui.diffview import SETTING, DiffView, highlight_spans
from turboframe.ui.history import MemoryStore


@pytest.fixture
def store(monkeypatch):
    found = MemoryStore()
    monkeypatch.setattr(DiffView, "store", found)
    return found


def fake_syntax(path: str, text: str):
    """A stand-in for an editor's colours: every word starting with $ or < is a kind of its own."""
    import re

    return [[(m.start(), m.end(), "var" if m.group().startswith("{$") else "tag") for m in re.finditer(r"\{\$\w+\}|</?\w+", line)]
            for line in text.split("\n")]

DIFF = "\n".join([
    "diff --git a/index.tpl b/index.tpl", "index 1..2 100644", "--- a/index.tpl", "+++ b/index.tpl",
    "@@ -1,4 +1,5 @@ <main>", " <main>", "-  <h1>{$title}</h1>", "+  <h1 class=\"t\">{$title}</h1>",
    "+  <p>{$tagline}</p>", "   {% footer %}", " </main>",
    "@@ -20,2 +21,2 @@", " a", "-b", "+c",
    "diff --git a/logo.png b/logo.png", "Binary files a/logo.png and b/logo.png differ", "",
])


class Host(App):
    def __init__(self) -> None:
        super().__init__()
        self.view = DiffView()
        self.chosen = []

    def compose(self) -> ComposeResult:
        yield self.view

    def on_diff_view_line_chosen(self, message) -> None:
        self.chosen.append((message.path, message.line))


async def test_unified_rows(store):
    app = Host()
    async with app.run_test(size=(100, 30)) as pilot:
        view = app.view
        view.side_by_side = False
        view.show(DIFF)
        await pilot.pause()
        rows = view.rows_text()
        assert rows[0] == " M index.tpl  +3 -2"
        assert rows[1].strip() == "@@ -1 +1 @@ <main>"
        assert rows[2] == " 1  1   <main>"
        assert rows[3] == " 2    -   <h1>{$title}</h1>"
        assert rows[4] == "    2 +   <h1 class=\"t\">{$title}</h1>"
        assert rows[5] == "    3 +   <p>{$tagline}</p>"
        assert rows[-2] == " B logo.png" and rows[-1].strip() == "Binary file: not shown"
        changed = next(r for r in view.rows if r.kind == "line" and r.left.kind == "+")
        assert changed.left_spans == ((5, 15),)  # the words that came in: ' class="t"'
        assert view.rows[view.cursor].kind == "line"  # the bar starts on the first line


async def test_side_by_side_pairs_and_the_bar(store):
    app = Host()
    async with app.run_test(size=(100, 30)) as pilot:
        view = app.view
        view.side_by_side = False
        view.show(DIFF)
        view.focus()
        await pilot.pause()
        await pilot.press("down")  # on the removed h1
        await pilot.press("s")
        await pilot.pause()
        assert view.side_by_side and store.load()[SETTING] is True  # remembered
        row = view.rows[view.cursor]
        assert row.kind == "pair" and row.left.text == "  <h1>{$title}</h1>" and row.right.text.startswith("  <h1 class")
        text = view.rows_text()[view.cursor]
        assert text.index("<h1>{$title}") < text.index("│") < text.index("<h1 class")
        lonely = view.rows[view.cursor + 1]
        assert lonely.left is None and lonely.right.text == "  <p>{$tagline}</p>"
        await pilot.press("enter")
        assert app.chosen == [("index.tpl", 2)]
        await pilot.press("n")  # the next hunk
        assert view.rows[view.cursor].right.new == 21
        await pilot.press("p")
        assert view.rows[view.cursor - 1].kind == "hunk" and view.rows[view.cursor - 1].hunk.new_start == 1


async def test_a_message_and_a_conflict():
    app = Host()
    async with app.run_test(size=(80, 20)) as pilot:
        view = app.view
        view.show_message("Changes\n\nFiles changed since the last commit.")
        await pilot.pause()
        assert view.rows_text()[0] == "Changes"
        view.show("<<<<<<< HEAD\nours\n=======\ntheirs\n>>>>>>> other\n", conflict=True)
        await pilot.pause()
        assert [r.style for r in view.rows] == ["meta", "mod", "meta", "add", "meta"]
        assert view.rows_text()[1] == "2 ours"


async def test_the_code_keeps_the_editor_s_colours(monkeypatch):
    monkeypatch.setattr(DiffView, "syntax", fake_syntax)
    app = Host()
    async with app.run_test(size=(100, 30)) as pilot:
        view = app.view
        view.side_by_side = False
        view.show(DIFF)
        await pilot.pause()
        added = next(r for r in view.rows if r.kind == "line" and r.left.kind == "+")
        kinds = {kind for _s, _e, kind in added.left_syntax}
        assert kinds == {"var", "tag"}  # the colours the application's editor gives
        removed = next(r for r in view.rows if r.kind == "line" and r.left.kind == "-")
        assert removed.left_syntax  # the old side is coloured too
        binary = next(r for r in view.rows if r.kind == "file" and r.file.status == "binary")
        assert binary is not None


def test_a_tab_takes_its_room_and_the_colours_stay_on_their_letters():
    from rich.style import Style

    base, word = Style(color="white"), Style(color="red")
    segments = DiffView._code("\tab", ((1, 2),), base, word, 0)
    assert "".join(s.text for s in segments) == "    ab"
    assert [s.text for s in segments if s.style == word] == ["a"]


async def test_the_choice_is_read_from_the_store_and_a_read_only_one_is_fine(monkeypatch):
    class ReadOnly(MemoryStore):
        def save(self, data):
            raise PermissionError(13, "read-only")

    found = ReadOnly()
    found.data = {SETTING: True}
    monkeypatch.setattr(DiffView, "store", found)
    app = Host()
    async with app.run_test(size=(100, 30)) as pilot:
        view = app.view
        assert view.side_by_side  # read from the store
        view.show(DIFF)
        view.focus()
        await pilot.press("s")
        assert not view.side_by_side  # the save failed quietly: it holds for the session


async def test_without_a_store_or_colours():
    app = Host()
    async with app.run_test(size=(100, 30)) as pilot:
        view = app.view
        assert not view.side_by_side
        view.show(DIFF)
        view.focus()
        await pilot.press("s")
        assert view.side_by_side and not any(r.left_syntax for r in view.rows)


def test_highlight_spans_counts_characters_not_bytes():
    class Editor:
        def _build_highlight_map(self):
            # (start, end) in bytes, as Textual's TextArea gives them; None: to the end of the line
            self._highlights = {0: [(0, 3, "keyword"), (4, None, "name")], 1: [(5, 8, "string")]}  # bytes 5-8 of "ñá 'x'"

    assert highlight_spans(Editor(), "def run\nñá 'x'") == [[(0, 3, "keyword"), (4, 7, "name")], [(3, 6, "string")]]
