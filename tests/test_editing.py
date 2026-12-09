# SPDX-License-Identifier: GPL-3.0-or-later
# Adapted from divengine/divide, tests/test_app.py (test_open_edit_save, test_close_dirty_window_asks,
# test_close_dirty_cancel_and_yes_letter, test_new_and_save_as, test_save_as_with_ok_button,
# test_exit_asks_about_unsaved), f36964447a8d3b38033a9c9002036409e1cedac4, tests/test_search.py,
# 2ead023d1c25a2e59441f83aa1a0688380fcc153, and tests/test_messagebox.py
# (test_the_replace_prompts_all_ends_it_with_change_all), 6692766cdfe5a055a2a99061abe139c5a5f53ab1; and
# divengine/turbodoo, tests/test_ide.py (test_closing_with_unsaved_changes_asks_and_cancel_keeps_the_text,
# test_find_selects_the_next_match, the save of test_explorer_member_opens_the_file_at_the_method_then_edit_and_save),
# 55f26beb9ed62dc09ceb0715ad6faf8c921b6cbd; changes: turboframe.ui.editing and turboframe.ui.searching on a small
# DesktopApp instead of divide or turbodoo; the files written as bytes; waits bounded with wait_for, keys typed once
# the dialog is ready; Search again wraps around (turbodoo's find_wrapping) where divide said "not found"; adds
# the overwrite question, Save as's checks, the close icon, Go to a location in a file with \r\n newlines, the
# cooperation with the explorer and Find in files, and Spanish.
"""The editors' flows on a small desktop: open, save, save as, close, exit, go to line, find and replace."""

from __future__ import annotations

from pathlib import Path

import pytest
from textual import work
from textual.binding import Binding
from textual_vision.constants import Command
from textual_vision.events import CommandMessage
from textual_vision.menus import Menu, MenuItem, SubMenu
from textual_vision.status_line import StatusDef, StatusItem

from turboframe import i18n
from turboframe.testing import dialog_ready, wait_for
from turboframe.ui import history
from turboframe.ui.app import DesktopApp
from turboframe.ui.desktop import FRAMEWORK_COMMANDS
from turboframe.ui.dialogs import CM_CHANGE_ALL, DialogScreen, FileDialog, GotoLineDialog, MessageBox, SearchDialog
from turboframe.ui.editing import (
    CM_GOTO_LINE, EDITOR_COMMANDS, EditorMixin, lf_location, overwrite_changed, save_changes,
)
from turboframe.ui.editor import CodeEditor, EditorWindow
from turboframe.ui.explorer import ExplorerMixin, ExplorerTree, ExplorerWindow
from turboframe.ui.findfiles import FindInFilesMixin
from turboframe.ui.windows import TVWindow
from turboframe.ui.searching import CM_FIND, CM_REPLACE, CM_SEARCH_AGAIN, SEARCH_COMMANDS, SearchMixin, initial_query

SIZE = (100, 30)


@pytest.fixture(autouse=True)
def memory_histories():
    history.set_store(history.MemoryStore())
    yield
    history.set_store(history.MemoryStore())
    i18n.use("en")


# ---------------------------------------------------------------- the host
def key(binding: str, command: int) -> Binding:
    return Binding(binding, f"cmd({int(command)})", show=False, priority=True)


class Desk(SearchMixin, EditorMixin, DesktopApp):
    BINDINGS = [key("f2", Command.SAVE), key("ctrl+s", Command.SAVE), key("alt+f3", Command.CLOSE),
                key("ctrl+w", Command.CLOSE), key("alt+x", Command.QUIT), key("ctrl+f", CM_FIND),
                key("ctrl+r", CM_REPLACE), key("ctrl+l", CM_SEARCH_AGAIN), key("ctrl+g", CM_GOTO_LINE)]

    def __init__(self, folder: Path | None, opened: tuple[Path, ...] = ()) -> None:
        super().__init__()
        self.folder = folder
        self.opened = opened
        self.heard: list[tuple[str, object]] = []
        self.started = False

    def init_menu_bar(self):
        return Menu([SubMenu("~F~ile", MenuItem("~N~ew", Command.NEW), MenuItem("E~x~it", Command.QUIT))])

    def init_status_line(self):
        return [StatusDef(0, 0xFFFF, [StatusItem("~Alt+X~ Exit", "", Command.QUIT)])]

    def on_mount(self) -> None:
        self.call_after_refresh(self.start)

    @work
    async def start(self) -> None:
        for path in self.opened:
            await self.open_file(path)
        self.started = True

    def action_cmd(self, command: int) -> None:
        if not self.dialog_open():
            self.post_message(CommandMessage(command))

    def on_command_message(self, message: CommandMessage) -> None:
        message.stop()
        message.prevent_default()  # textual-vision's own handler would exit on QUIT
        if message.command != Command.VALID:
            self.run_command(message.command, message.info)

    @work(group="command")
    async def run_command(self, command: int, info: object = None) -> None:
        if command == Command.QUIT:
            if await self.close_all():
                self.exit(0)
        elif not await self.editor_command(command, info):
            await self.search_command(command)

    # the hooks, heard
    def after_open(self, window) -> None:
        super().after_open(window)
        self.heard.append(("open", window.path))

    def after_save(self, window) -> None:
        super().after_save(window)
        self.heard.append(("save", window.path))

    def after_close(self, window) -> None:
        super().after_close(window)
        self.heard.append(("close", window.path))


def write(path: Path, text: str) -> Path:
    path.write_bytes(text.encode("utf-8"))  # as given: no \r\n on Windows
    return path.resolve()


def read(path: Path) -> str:
    return path.read_bytes().decode("utf-8")


async def started(pilot, app) -> None:
    await wait_for(pilot, lambda: app.started, what="the files to open")


async def question(pilot, app, after=None):
    """The dialog once it takes keys (``after``: another one than that dialog)."""
    await wait_for(pilot, lambda: dialog_ready(app) and app.screen.dialog is not after, what="the dialog")
    return app.screen.dialog


async def no_dialog(pilot, app) -> None:
    await wait_for(pilot, lambda: not isinstance(app.screen, DialogScreen), what="the dialog to close")


# ---------------------------------------------------------------- pure parts
def test_the_commands_are_turboframes_own():
    taken = [CM_CHANGE_ALL, *range(FRAMEWORK_COMMANDS[2], FRAMEWORK_COMMANDS[38])]
    ours = [CM_GOTO_LINE, CM_FIND, CM_REPLACE, CM_SEARCH_AGAIN]
    assert all(c in FRAMEWORK_COMMANDS for c in ours) and not set(ours) & set(taken)
    assert len(set(ours)) == len(ours)
    assert CM_GOTO_LINE in EDITOR_COMMANDS and Command.SAVE in EDITOR_COMMANDS
    assert SEARCH_COMMANDS == {CM_FIND, CM_REPLACE, CM_SEARCH_AGAIN}


def test_lf_locations_count_one_newline_per_line():
    text = "ab\r\ncd\r\nef"
    assert lf_location(text, 0) == (0, 0)
    assert lf_location(text, 3) == (1, 0)  # "ab\ncd": the c
    assert lf_location(text, 7) == (2, 1)
    assert lf_location(text, 99) == (2, 2)


def test_the_questions_in_spanish():
    i18n.use("es")
    box = save_changes("a.txt")
    assert box.title == "Cambios sin guardar" and "a.txt" in box._text
    assert "otro programa" in overwrite_changed("a.txt")._text


# ---------------------------------------------------------------- open, save, close
async def test_open_edit_save(tmp_path):
    path = write(tmp_path / "notes.txt", "hello\n")
    app = Desk(tmp_path, (path,))
    async with app.run_test(size=SIZE) as pilot:
        await started(pilot, app)
        window = app.active_editor()
        assert window.path == path and window.title == "notes.txt" and app.heard == [("open", path)]
        await wait_for(pilot, lambda: app.focused is window.editor, what="the editor's focus")
        window.editor.move_cursor((0, 0))
        await pilot.press("X")
        assert window.dirty
        await wait_for(pilot, lambda: window.frame.indicator == "* 1:2", what="the indicator")
        await pilot.press("f2")
        await wait_for(pilot, lambda: not window.dirty, what="the save")
        assert read(path) == "Xhello\n" and ("save", path) in app.heard
        await pilot.press("Y", "ctrl+s")
        await wait_for(pilot, lambda: read(path) == "XYhello\n", what="the second save")
        assert await app.open_file(path) is window and len(app.editors()) == 1  # the same window, raised


async def test_a_window_raised_over_a_new_editor_keeps_the_focus(tmp_path):
    """#60: open_file focused its editor after the next refresh even when the application had put a window of
    its own over it meanwhile (a view of the file): the next key went to the editor below."""
    from textual.widgets import Input

    class View(TVWindow):
        def __init__(self) -> None:
            super().__init__("View", number=9)
            self.line = Input()

        def compose_content(self):
            yield self.line

    path = write(tmp_path / "notes.txt", "hello\n")
    app = Desk(tmp_path)
    async with app.run_test(size=SIZE) as pilot:
        await started(pilot, app)
        view = View()
        app.insert_window(view)
        await wait_for(pilot, lambda: view.line.is_attached, what="the view")
        window = await app.open_file(path)  # its editor's focus comes after the next refresh
        app.raise_window(view)  # in the same moment, the view over it, focused
        view.line.focus()
        for _ in range(3):
            await pilot.pause()  # the refreshes after which open_file's focus came
        assert app.active_window() is view and app.focused is view.line
        await pilot.press("x")
        assert view.line.value == "x" and not window.dirty
        # alone, a file opened still gets the focus
        other = await app.open_file(write(tmp_path / "other.txt", "x\n"))
        await wait_for(pilot, lambda: app.focused is other.editor, what="the new editor focused")


class LfWindow(EditorWindow):
    LF = True


class LfDesk(Desk):
    EDITOR_WINDOW = LfWindow


async def test_an_lf_editor_counts_newlines_as_one_and_the_file_keeps_its_own(tmp_path):
    """EditorWindow.LF: the editor holds \\n text whatever the file uses, and Save writes the file's newlines."""
    path = tmp_path / "dos.txt"
    path.write_bytes(b"uno\r\ndos\r\n")
    app = LfDesk(tmp_path, (path,))
    async with app.run_test(size=SIZE) as pilot:
        await started(pilot, app)
        window = app.active_editor()
        assert window.editor.text == "uno\ndos\n" and window.newline == "\r\n" and not window.dirty
        await wait_for(pilot, lambda: app.focused is window.editor, what="the editor's focus")
        window.editor.move_cursor((2, 0))
        await pilot.press(*"tres", "enter")
        await wait_for(pilot, lambda: window.dirty, what="the change")
        await pilot.press("f2")
        await wait_for(pilot, lambda: not window.dirty, what="the save")
        assert path.read_bytes() == b"uno\r\ndos\r\ntres\r\n" and window.newline == "\r\n"
        # Save as keeps them too; a new file (no newline known) is written as typed, \\n
        await app.save(window, tmp_path / "copy.txt")
        assert (tmp_path / "copy.txt").read_bytes() == b"uno\r\ndos\r\ntres\r\n"
        untitled = app.new_file("a\nb\n")
        await app.save(untitled, tmp_path / "new.txt")
        assert (tmp_path / "new.txt").read_bytes() == b"a\nb\n"


async def test_by_default_an_editor_keeps_the_files_text_as_it_is(tmp_path):
    """Without LF (the default, v0.2.0's contract), the editor's text has the file's \\r\\n, and saves it."""
    path = tmp_path / "dos.txt"
    path.write_bytes(b"uno\r\ndos\r\n")
    app = Desk(tmp_path, (path,))
    async with app.run_test(size=SIZE) as pilot:
        await started(pilot, app)
        window = app.active_editor()
        assert window.editor.text == "uno\r\ndos\r\n" and window.newline is None
        await wait_for(pilot, lambda: app.focused is window.editor, what="the editor's focus")
        window.editor.move_cursor((0, 0))
        await pilot.press("X")  # with the focus elsewhere, X was lost and F2 saved the text unchanged (Windows)
        await wait_for(pilot, lambda: window.dirty, what="the change")
        await pilot.press("f2")
        await wait_for(pilot, lambda: not window.dirty, what="the save")
        assert path.read_bytes() == b"Xuno\r\ndos\r\n"


async def test_a_file_that_cannot_be_opened_is_said(tmp_path):
    binary = tmp_path / "a.bin"
    binary.write_bytes(b"\0\1\2")
    app = Desk(tmp_path)
    async with app.run_test(size=SIZE) as pilot:
        app.run_command(Command.OPEN, binary)
        dialog = await question(pilot, app)
        assert isinstance(dialog, MessageBox) and "binary" in dialog._text
        await pilot.press("enter")
        await no_dialog(pilot, app)
        assert app.editors() == []


async def test_a_file_changed_on_disk_is_overwritten_only_when_asked(tmp_path):
    path = write(tmp_path / "a.txt", "one\n")
    app = Desk(tmp_path, (path,))
    async with app.run_test(size=SIZE) as pilot:
        await started(pilot, app)
        window = app.active_editor()
        write(path, "changed elsewhere\n")  # another size: the stamp no longer matches
        window.editor.insert("mine ", (0, 0))
        await pilot.press("f2")
        dialog = await question(pilot, app)
        assert dialog.title == "File changed on disk"
        await pilot.press("escape")  # Cancel: the disk keeps its text
        await no_dialog(pilot, app)
        assert read(path) == "changed elsewhere\n" and window.dirty
        await pilot.press("f2")
        await question(pilot, app)
        await pilot.press("o")  # Overwrite
        await wait_for(pilot, lambda: not window.dirty, what="the save")
        assert read(path) == "mine one\n"


async def test_new_and_save_as(tmp_path):
    app = Desk(tmp_path)
    async with app.run_test(size=SIZE) as pilot:
        app.run_command(Command.NEW)
        await wait_for(pilot, lambda: app.active_editor() is not None, what="the new window")
        window = app.active_editor()
        assert window.path is None and window.title == "NONAME00" and app.heard == [("open", None)]
        await wait_for(pilot, lambda: app.focused is window.editor, what="the editor's focus")
        await pilot.press("H", "i", "f2")  # untitled: Save goes to Save as
        dialog = await question(pilot, app)
        assert isinstance(dialog, FileDialog) and dialog.directory == tmp_path.resolve()
        dialog.input.data = "hello.txt"
        await pilot.press("enter")
        await wait_for(pilot, lambda: (tmp_path / "hello.txt").is_file(), what="the file")
        assert read(tmp_path / "hello.txt") == "Hi"
        assert window.path == (tmp_path / "hello.txt").resolve() and window.title == "hello.txt"
        await wait_for(pilot, lambda: not window.dirty, what="the window saved")
        second = app.new_file("generated")
        assert second.title == "NONAME01" and second.dirty  # generated text counts as unsaved


async def test_save_as_with_the_ok_button(tmp_path):
    app = Desk(tmp_path)
    async with app.run_test(size=SIZE) as pilot:
        window = app.new_file("A")
        app.run_command(Command.SAVE)
        dialog = await question(pilot, app)
        dialog.input.data = "new.txt"
        await pilot.click("#ok")
        await no_dialog(pilot, app)
        await wait_for(pilot, lambda: (tmp_path / "new.txt").is_file(), what="the file")
        assert read(tmp_path / "new.txt") == "A" and not window.dirty


async def test_save_as_asks_before_replacing_and_refuses_a_file_open_elsewhere(tmp_path):
    a, b, c = write(tmp_path / "a.txt", "a\n"), write(tmp_path / "b.txt", "b\n"), write(tmp_path / "c.txt", "c\n")
    app = Desk(tmp_path, (a, b))
    async with app.run_test(size=SIZE) as pilot:
        await started(pilot, app)
        first = app.editor_for(a)

        async def save_as(name: str) -> None:
            app.run_command(Command.SAVE_AS, None)
            dialog = await question(pilot, app)
            assert dialog.input.data == first.path.name
            dialog.input.data = name
            await pilot.press("enter")

        app.raise_window(first)
        await save_as("c.txt")
        replace = await question(pilot, app)
        assert replace.title == "Save As" and "c.txt exists" in replace._text
        await pilot.press("n")
        await no_dialog(pilot, app)
        assert read(c) == "c\n" and first.path == a

        await save_as("b.txt")
        await question(pilot, app)
        await pilot.press("y")  # replace it, but it is open in another window
        refused = await question(pilot, app)
        assert "open in another window" in refused._text
        await pilot.press("enter")
        await no_dialog(pilot, app)
        assert read(b) == "b\n" and first.path == a

        await save_as("c.txt")
        await question(pilot, app)
        await pilot.press("y")
        await wait_for(pilot, lambda: first.path == c, what="the window to follow its new file")
        assert read(c) == "a\n" and read(a) == "a\n" and first.title == "c.txt"


async def test_closing_with_unsaved_changes_asks(tmp_path):
    path = write(tmp_path / "x.txt", "{$a}")
    app = Desk(tmp_path, (path,))
    async with app.run_test(size=SIZE) as pilot:
        await started(pilot, app)
        window = app.active_editor()
        await wait_for(pilot, lambda: app.focused is window.editor, what="the editor's focus")
        await pilot.press("Z", "alt+f3")
        dialog = await question(pilot, app)
        assert "has been modified" in dialog._text
        await pilot.press("escape")  # Cancel
        await no_dialog(pilot, app)
        assert app.editors() == [window] and window.dirty
        await pilot.press("ctrl+w")
        await question(pilot, app)
        await pilot.press("y")  # a plain letter presses ~Y~es: saved, then closed
        await wait_for(pilot, lambda: not app.editors(), what="the window to close")
        assert read(path) == "Z{$a}" and ("close", path) in app.heard

        window = await app.open_file(path)
        window.editor.insert("W", (0, 0))
        await pilot.press("alt+f3")
        await question(pilot, app)
        await pilot.press("n")  # No: discarded
        await wait_for(pilot, lambda: not app.editors(), what="the window to close")
        assert read(path) == "Z{$a}"


async def test_the_close_icon_goes_through_request_close(tmp_path):
    path = write(tmp_path / "x.txt", "x")
    app = Desk(tmp_path, (path,))
    async with app.run_test(size=SIZE) as pilot:
        await started(pilot, app)
        window = app.active_editor()
        window.editor.insert("y", (0, 0))
        window.post_message(CommandMessage(Command.CLOSE))
        await question(pilot, app)
        await pilot.press("escape")
        await no_dialog(pilot, app)
        assert app.editors() == [window]
        window.editor.load_text("x")  # as saved: closes without asking
        window.post_message(CommandMessage(Command.CLOSE))
        await wait_for(pilot, lambda: not app.editors(), what="the window to close")


async def test_exit_asks_about_unsaved_changes(tmp_path):
    path = write(tmp_path / "x.txt", "")
    app = Desk(tmp_path, (path,))
    async with app.run_test(size=SIZE) as pilot:
        await started(pilot, app)
        window = app.active_editor()
        await wait_for(pilot, lambda: app.focused is window.editor, what="the editor's focus")
        await pilot.press("Z", "alt+x")
        await question(pilot, app)
        await pilot.press("c")  # Cancel
        await no_dialog(pilot, app)
        assert app.is_running and app.editors() == [window]
        await pilot.press("alt+x")
        await question(pilot, app)
        await pilot.press("n")  # No: discard, and exit
        await wait_for(pilot, lambda: app.return_code is not None, what="the exit")
    assert read(path) == ""


# ---------------------------------------------------------------- places
async def test_goto_line(tmp_path):
    path = write(tmp_path / "s.txt", "1\n2\n3\n4\n")
    app = Desk(tmp_path, (path,))
    async with app.run_test(size=SIZE) as pilot:
        await started(pilot, app)
        editor = app.active_editor().editor
        await pilot.press("ctrl+g")
        dialog = await question(pilot, app)
        assert isinstance(dialog, GotoLineDialog)
        dialog.input.data = "3"
        await pilot.press("enter")
        await wait_for(pilot, lambda: editor.cursor_location == (2, 0), what="line 3")


async def test_goto_location_opens_the_file_and_counts_lf_offsets(tmp_path):
    path = tmp_path / "crlf.txt"
    path.write_bytes(b"one\r\ntwo\r\nthree\r\n")
    app = Desk(tmp_path)
    async with app.run_test(size=SIZE) as pilot:
        lf = "one\ntwo\nthree\n"
        app.goto_location(path, lf.index("three"), lf.index("three") + 5)  # as Find in files counts
        await wait_for(pilot, lambda: app.active_editor() is not None
                       and app.active_editor().editor.selected_text == "three", what="the selection")
        window = app.active_editor()
        app.select_in(window, window.editor.text.index("two"), window.editor.text.index("two") + 3)
        assert window.editor.selected_text == "two"


# ---------------------------------------------------------------- search
async def run_search(pilot, app, key_, query, replacement=None, *, flags=None, button="#ok"):
    await pilot.press(key_)
    dialog = await question(pilot, app)
    assert isinstance(dialog, SearchDialog)
    dialog.query_input.data = query
    if replacement is not None:
        dialog.replace_input.data = replacement
    if flags is not None:
        dialog.flags.value = flags
    await pilot.click(button)


async def searching(tmp_path, text):
    return Desk(tmp_path, (write(tmp_path / "s.txt", text),))


async def test_find_search_again_and_its_wrap_around(tmp_path):
    app = await searching(tmp_path, "{$a}\n{$b}\n{$a}\n")
    async with app.run_test(size=SIZE) as pilot:
        await started(pilot, app)
        editor = app.active_editor().editor
        await run_search(pilot, app, "ctrl+f", "{$a}")
        await wait_for(pilot, lambda: editor.selected_text == "{$a}", what="the match")
        assert editor.selection.start == (0, 0)
        await pilot.press("ctrl+l")
        await wait_for(pilot, lambda: editor.selection.start == (2, 0), what="the next match")
        await pilot.press("ctrl+l")  # no more below: from the top again
        await wait_for(pilot, lambda: editor.selection.start == (0, 0), what="the wrap around")
        await run_search(pilot, app, "ctrl+f", "nowhere")
        dialog = await question(pilot, app)
        assert isinstance(dialog, MessageBox) and dialog._text == "Search string not found: nowhere"
        await pilot.press("enter")
        await no_dialog(pilot, app)


async def test_find_starts_with_the_word_at_the_cursor(tmp_path):
    app = await searching(tmp_path, "hello world\n")
    async with app.run_test(size=SIZE) as pilot:
        await started(pilot, app)
        editor = app.active_editor().editor
        editor.move_cursor((0, 8))
        assert initial_query(editor, "last") == "world"
        await pilot.press("ctrl+f")
        dialog = await question(pilot, app)
        assert dialog.query_input.data == "world"
        await pilot.press("escape")


async def test_typing_replaces_the_proposed_text_and_enter_is_ok(tmp_path):
    app = await searching(tmp_path, "hello world\nworld\n")
    async with app.run_test(size=SIZE) as pilot:
        await started(pilot, app)
        editor = app.active_editor().editor
        editor.move_cursor((0, 1))
        await pilot.press("ctrl+f")
        await question(pilot, app)  # its text selected: typing replaces it
        await pilot.press(*"world", "enter")
        await wait_for(pilot, lambda: editor.selected_text == "world", what="the match")
        assert editor.selection.start == (0, 6) and app.search_text == "world"


async def test_change_all_without_prompt_is_one_undo(tmp_path):
    app = await searching(tmp_path, "x {$a} {$a} {$a}")
    async with app.run_test(size=SIZE) as pilot:
        await started(pilot, app)
        editor = app.active_editor().editor
        await run_search(pilot, app, "ctrl+r", "{$a}", "{$b}", flags=0, button="#all")
        await wait_for(pilot, lambda: editor.text == "x {$b} {$b} {$b}", what="the replacements")
        editor.undo()
        assert editor.text == "x {$a} {$a} {$a}"


async def test_replace_with_prompt(tmp_path):
    app = await searching(tmp_path, "a a a a")
    async with app.run_test(size=SIZE) as pilot:
        await started(pilot, app)
        editor = app.active_editor().editor
        await run_search(pilot, app, "ctrl+r", "a", "b", flags=8, button="#all")  # prompt on
        dialog = None
        for answer in ("y", "n"):
            dialog = await question(pilot, app, after=dialog)
            await pilot.press(answer)
        await question(pilot, app, after=dialog)
        await pilot.press("a")  # All: the rest without asking (the prompt's All is Change all)
        await wait_for(pilot, lambda: editor.text == "b a b b", what="the replacements")
        await no_dialog(pilot, app)


async def test_find_shares_its_text_with_find_in_files(tmp_path):
    class Both(FindInFilesMixin, Desk):
        pass

    app = Both(tmp_path, (write(tmp_path / "s.txt", "alpha beta\n"),))
    async with app.run_test(size=SIZE) as pilot:
        await started(pilot, app)
        editor = app.active_editor().editor
        await run_search(pilot, app, "ctrl+f", "beta")
        await wait_for(pilot, lambda: editor.selected_text == "beta", what="the match")
        assert app.search_text == "beta" and FindInFilesMixin.search_text == ""  # kept on the application


async def test_the_search_in_spanish(tmp_path):
    app = await searching(tmp_path, "abc\n")
    async with app.run_test(size=SIZE) as pilot:
        await started(pilot, app)
        i18n.use("es")
        await run_search(pilot, app, "ctrl+f", "zzz")
        dialog = await question(pilot, app)
        assert dialog.title == "Buscar" and "zzz" in dialog._text and "no se encontró" in dialog._text.lower()
        await pilot.press("enter")


# ---------------------------------------------------------------- with the explorer
class StillTree(ExplorerTree):
    watcher_factory = None


class StillExplorer(ExplorerWindow):
    TREE = StillTree


class Marked(CodeEditor):
    pass


class MarkedWindow(EditorWindow):
    EDITOR = Marked


class WithExplorer(ExplorerMixin, Desk):  # the explorer's bases first: its open_file defers to the editors'
    EXPLORER = StillExplorer
    EDITOR_WINDOW = MarkedWindow


async def test_the_explorer_opens_and_discards_through_the_editors_mixin(tmp_path):
    path = write(tmp_path / "a.txt", "a\n")
    app = WithExplorer(tmp_path)
    async with app.run_test(size=SIZE) as pilot:
        app.show_explorer(focus=False)
        window = await app.open_file(path)
        assert isinstance(window, MarkedWindow) and app.heard == [("open", path)]
        assert app.editors() == [window]
        app.discard_editor(window)
        await wait_for(pilot, lambda: not app.editors(), what="the window to close")
        assert ("close", path) in app.heard
