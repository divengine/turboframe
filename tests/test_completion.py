# SPDX-License-Identifier: GPL-3.0-or-later
"""The completion list and the information box: what they show, how they move, where they go."""

from textual.app import App, ComposeResult
from textual.widgets import Static

from turboframe.ui.completion import (
    CARET, Completion, CompletionPopup, CompletionResult, InfoPopup, signature_lines,
)
from turboframe.ui.shadow import casts_tv_shadow

ITEMS = [Completion(f"name{i:02}", f"name{i:02}", detail="str" if i % 2 else "") for i in range(25)]


class Host(App):
    """An editor stand-in: it owns the popups and counts what is accepted."""

    def __init__(self) -> None:
        super().__init__()
        self.accepted: list[str] = []
        self.popup = CompletionPopup(self)
        self.info = InfoPopup("doc")

    def compose(self) -> ComposeResult:
        yield Static("editor")
        yield self.popup
        yield self.info

    def on_mount(self) -> None:
        self.popup.display = False
        self.info.display = False

    def accept_completion(self) -> None:
        self.accepted.append(self.popup.selected.label)


def test_data_classes():
    item = Completion("print", f"print({CARET})", after=")")
    assert item.detail == "" and item.extra == () and item.data is None and not item.retrigger
    result = CompletionResult(3, "pri", [item])
    assert result.items[0] is item and result.context == ""
    assert CompletionResult(0, "").items == []


def test_wrap_breaks_words_paragraphs_and_cuts():
    assert InfoPopup.wrap("one two three four", 9, 5) == ["one two", "three", "four"]
    assert InfoPopup.wrap("abcdefghijkl", 5, 5) == ["abcde", "fghij", "kl"]
    assert InfoPopup.wrap("a\n\n\nb\n\n", 10, 5) == ["a", "", "b"]
    cut = InfoPopup.wrap("w " * 50, 10, 2)
    assert len(cut) == 2 and cut[-1].endswith("...")


def test_signature_lines_mark_the_parameter():
    lines, mark = signature_lines("f(a, b)", 5, 6, "", 40)
    assert lines == ["f(a, b)"] and mark == (0, 5, 6)
    lines, mark = signature_lines("f()", 0, 0, "Does f.", 40)
    assert lines == ["f()", "", "Does f."] and mark is None


def test_signature_lines_cut_around_the_parameter():
    label = "function(" + ", ".join(f"argument{i}" for i in range(10)) + ")"
    start = label.index("argument7")
    lines, mark = signature_lines(label, start, start + 9, "", 30)
    assert len(lines[0]) == 30 and lines[0].startswith("...")
    assert lines[0][mark[1]:mark[2]] == "argument7"


def test_popups_cast_a_shadow_and_never_take_the_focus():
    host = Host()
    assert casts_tv_shadow(host.popup) and casts_tv_shadow(host.info)
    assert not CompletionPopup.can_focus and not InfoPopup.can_focus


async def test_list_moves_pages_and_keeps_the_selection():
    host = Host()
    async with host.run_test(size=(80, 25)) as pilot:
        popup = host.popup
        popup.show(CompletionResult(0, "", ITEMS), explicit=True, at=(10, 3), screen_size=(80, 25))
        await pilot.pause()
        assert popup.display and popup.selected.label == "name00"
        assert popup.size.height == CompletionPopup.MAX_ROWS + 2
        popup.move(-1)
        assert popup.index == 0
        popup.page(1)
        assert popup.index == 9 and popup.top == 0
        popup.move(1)
        assert popup.index == 10 and popup.top == 1
        popup.move(100)
        assert popup.selected.label == "name24"
        await pilot.pause()
        bottom = "".join(s.text for s in popup.render_line(popup.size.height - 1))
        assert " 25/25 " in bottom
        # the same start again (more typed): the selected label stays selected
        popup.show(CompletionResult(0, "name2", ITEMS[20:]), explicit=False, at=(10, 3), screen_size=(80, 25))
        assert popup.selected.label == "name24" and not popup.explicit
        # a new start: back to the first item
        popup.show(CompletionResult(5, "", ITEMS), explicit=False, at=(10, 3), screen_size=(80, 25))
        assert popup.index == 0


async def test_list_goes_above_the_cursor_near_the_bottom():
    host = Host()
    async with host.run_test(size=(80, 25)) as pilot:
        popup = host.popup
        popup.show(CompletionResult(0, "", ITEMS[:3]), explicit=True, at=(78, 22), screen_size=(80, 25))
        await pilot.pause()
        assert popup.region.y + popup.region.height <= 22  # above the cursor's row
        assert popup.region.x + popup.region.width <= 80 - 2  # room for the shadow


async def test_rows_draw_label_and_detail_and_a_click_accepts():
    host = Host()
    async with host.run_test(size=(80, 25)) as pilot:
        popup = host.popup
        popup.show(CompletionResult(0, "", ITEMS[:3]), explicit=True, at=(2, 1), screen_size=(80, 25))
        await pilot.pause()
        row = "".join(s.text for s in popup.render_line(2))
        assert row.startswith("│ name01") and row.rstrip("│").rstrip().endswith("str")
        assert "".join(s.text for s in popup.render_line(0)).startswith("┌")
        await pilot.click(CompletionPopup, offset=(3, 3))
        assert host.accepted == ["name02"]


async def test_info_box_shows_and_hides_with_its_mark():
    host = Host()
    async with host.run_test(size=(80, 25)) as pilot:
        info = host.info
        lines, mark = signature_lines("f(a, b)", 5, 6, "Does f.", 40)
        info.show(lines, x=4, y=2, mark=mark)
        await pilot.pause()
        assert info.display and info.box_size == (len("Does f.") + 4, 5)
        first = info.render_line(1)
        marked = [s.text for s in first if s.style == info.get_component_rich_style("info--mark")]
        assert marked == ["b"]
        info.hide()
        assert not info.display and info.lines == []
