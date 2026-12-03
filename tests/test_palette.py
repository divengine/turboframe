# SPDX-License-Identifier: GPL-3.0-or-later
# Adapted from divengine/divide, tests/test_palette.py, d37c227515120535e7e3dcf76d7c557d6693dc23;
# changes: turboframe.ui.palette on a small DesktopApp instead of divide; project_files is tested in
# tests/test_files.py; waits bounded with wait_for, keys typed once the dialog is ready; files written as bytes;
# adds the hooks' defaults, no folder, a disabled entry, items given to the dialog, and Spanish.
"""Go to file and the command palette (a > in Go to file)."""

from __future__ import annotations

import threading
from pathlib import Path

import pytest
from textual import work
from textual.binding import Binding
from textual_vision.constants import Command
from textual_vision.events import CommandMessage
from textual_vision.menus import Menu, MenuItem, Separator, SubMenu
from textual_vision.status_line import StatusDef, StatusItem

from turboframe import i18n
from turboframe.testing import dialog_ready, wait_for
from turboframe.ui import history
from turboframe.ui.app import DesktopApp
from turboframe.ui.desktop import FRAMEWORK_COMMANDS
from turboframe.ui.dialogs import MessageBox, information
from turboframe.ui.palette import (
    CM_COMMANDS, CM_GOTO_FILE, COMMANDS_TITLE, FILES_TITLE, PALETTE_COMMANDS, Item, PaletteDialog, PaletteMixin,
    file_item, match, menu_items, rank,
)
from turboframe.ui.windows import TVWindow

SIZE = (100, 30)
CM_ABOUT = Command.USER + 1
CM_NEVER = Command.USER + 2


@pytest.fixture(autouse=True)
def memory_histories():
    history.set_store(history.MemoryStore())
    yield
    history.set_store(history.MemoryStore())
    i18n.use("en")


def key(binding: str, command: int) -> Binding:
    return Binding(binding, f"cmd({int(command)})", show=False, priority=True)


class FileWindow(TVWindow):
    """An open file, as the defaults see it: a window with a ``path``."""

    def __init__(self, path: Path, number: int) -> None:
        super().__init__(path.name, number=number)
        self.path = path


class Desk(PaletteMixin, DesktopApp):
    BINDINGS = [key("ctrl+p", CM_GOTO_FILE), key("alt+p", CM_COMMANDS)]

    def __init__(self, folder: Path | None) -> None:
        super().__init__()
        self.folder = folder
        self.opened: list[Path] = []

    def init_menu_bar(self):
        return Menu([
            SubMenu("~F~ile", MenuItem("~O~pen file...", Command.OPEN, "F3"), Separator(),
                    MenuItem("~N~ever", CM_NEVER, disabled=True), MenuItem("E~x~it", Command.QUIT, "Alt+X")),
            SubMenu("~H~elp", MenuItem("~A~bout...", CM_ABOUT)),
        ])

    def init_status_line(self):
        return [StatusDef(0, 0xFFFF, [StatusItem("~Alt+X~ Exit", "", Command.QUIT)])]

    def action_cmd(self, command: int) -> None:
        if not self.dialog_open():
            self.post_message(CommandMessage(command))

    def on_command_message(self, message: CommandMessage) -> None:
        message.stop()
        message.prevent_default()
        if message.command != Command.VALID:
            self.run_command(message.command, message.info)

    @work(group="command")
    async def run_command(self, command: int, info: object = None) -> None:
        if command == CM_ABOUT:
            await self.run_dialog(information("About", "A test desk"))
        else:
            await self.palette_command(command)

    async def open_file(self, path: Path) -> None:
        self.opened.append(path)
        self.insert_window(FileWindow(path, self.free_number()))


def project(tmp_path: Path) -> Path:
    root = tmp_path / "project"
    (root / "parts").mkdir(parents=True)
    for name in ("page.tpl", "parts/header.tpl", "parts/footer.tpl", "notes.txt"):
        (root / name).write_bytes(name.encode("utf-8"))
    return root


async def palette_up(pilot, app) -> PaletteDialog:
    await wait_for(pilot, lambda: dialog_ready(app) and isinstance(app.screen.dialog, PaletteDialog),
                   what="the palette")
    dialog = app.screen.dialog
    await wait_for(pilot, lambda: dialog.list_ready and dialog.list.rows == dialog.shown and dialog.hint.content,
                   what="the list")
    return dialog


# ---------------------------------------------------------------- matching and items
def test_match_scores_words_runs_and_names():
    assert match("xyz", "abc") is None
    assert match("ba", "ab") is None  # the letters in order
    score, offsets = match("fop", "File > Open...")
    assert offsets == [0, 7, 8]
    assert match("", "anything") == (0.0, [])
    # the file name over its folders, word starts over letters inside words
    names = [file_item(n) for n in ("history/notes.md", "src/ui/history.py", "dialogs.py")]
    assert [i.text for i in rank("hist", names)][0] == "src/ui/history.py"
    assert [i.text for i in rank("dp", names)] == ["dialogs.py"]
    assert rank("dp", names)[0].offsets == (0, 8)
    # long paths cost little: no combinations are tried
    long = "a/" * 200 + "a" * 300
    assert match("a" * 40, long) is not None


def test_file_item_dims_the_folders():
    assert file_item("parts/header.tpl") == Item("parts/header.tpl", "parts/header.tpl", name_from=6)
    assert file_item("page.tpl").name_from == 0


def test_menu_items():
    found = menu_items(Desk(None).init_menu_bar())
    by_text = {i.text: i for i in found}
    assert by_text["File > Open file..."].key == "F3"
    assert by_text["Help > About..."].value == (CM_ABOUT, None)
    assert "File > Never" not in by_text  # disabled entries are not offered
    assert not any(t.endswith(" > ") for t in by_text)


def test_commands_in_turboframes_range():
    assert PALETTE_COMMANDS == {CM_GOTO_FILE, CM_COMMANDS}
    assert all(c in FRAMEWORK_COMMANDS for c in PALETTE_COMMANDS)


def test_the_dialog_takes_items_and_paths():
    dialog = PaletteDialog(["a.py", file_item("b/c.py")], [], recent_files=["b/c.py", "gone.py"])
    assert [f.value for f in dialog.files] == ["a.py", "b/c.py"]
    assert dialog.recent_files == ["b/c.py"]  # a file not listed is not offered
    assert [f.value for f in dialog.candidates()] == ["b/c.py", "a.py"]


# ---------------------------------------------------------------- the dialog on a desktop
async def test_go_to_file_and_commands(tmp_path):
    root = project(tmp_path)
    app = Desk(root)
    async with app.run_test(size=SIZE) as pilot:
        await pilot.press("ctrl+p")
        dialog = await palette_up(pilot, app)
        assert dialog.title == FILES_TITLE and len(dialog.shown) == 4
        await pilot.press(*"phd")
        await wait_for(pilot, lambda: [i.text for i in dialog.shown] == ["parts/header.tpl"], what="the match")
        await pilot.press("enter")
        await wait_for(pilot, lambda: app.opened == [root.resolve() / "parts" / "header.tpl"], what="the file")
        # the open ones first; a > turns it into the commands; the keys stay in the line
        await pilot.press("ctrl+p")
        dialog = await palette_up(pilot, app)
        assert dialog.shown[0].text == "parts/header.tpl"
        await pilot.press(">", *"about")
        await wait_for(pilot, lambda: dialog.title == COMMANDS_TITLE and dialog.shown[:1]
                       and dialog.shown[0].text == "Help > About...", what="the command")
        await pilot.press("enter")
        await wait_for(pilot, lambda: isinstance(getattr(app.screen, "dialog", None), MessageBox), what="About")
        assert history.entries("commands") == ["Help > About..."]
        await pilot.press("escape")
        await wait_for(pilot, lambda: not app.dialog_open(), what="About to close")
        # a command run lately is the first one shown; deleting the > goes back to the files
        await pilot.press("alt+p")
        dialog = await palette_up(pilot, app)
        assert dialog.input.data == ">" and dialog.shown[0].text == "Help > About..."
        await pilot.press("backspace")
        await wait_for(pilot, lambda: dialog.title == FILES_TITLE, what="the files")
        await pilot.press(*"zzz")
        await wait_for(pilot, lambda: str(dialog.hint.content) == "No file matches", what="no match")
        await pilot.press("escape")
        await wait_for(pilot, lambda: not app.dialog_open(), what="the palette to close")
        assert len(app.opened) == 1


async def test_no_folder_offers_only_the_commands(tmp_path):
    app = Desk(None)
    async with app.run_test(size=SIZE) as pilot:
        assert app.palette_items(commands=False) == [] and app.palette_recent_files() == []
        await pilot.press("ctrl+p")
        dialog = await palette_up(pilot, app)
        assert dialog.files == [] and str(dialog.hint.content) == "No file matches"
        await pilot.press(">")
        await wait_for(pilot, lambda: len(dialog.shown) == 3, what="the commands")
        assert [i.text for i in dialog.shown] == ["File > Open file...", "File > Exit", "Help > About..."]
        await pilot.press("escape")
        await wait_for(pilot, lambda: not app.dialog_open(), what="the palette to close")


async def test_the_palette_in_spanish(tmp_path):
    i18n.use("es")
    app = Desk(project(tmp_path))
    async with app.run_test(size=SIZE) as pilot:
        await pilot.press("alt+p")
        dialog = await palette_up(pilot, app)
        assert dialog.title == "Comandos"
        assert str(dialog.hint.content).startswith("Escribe un comando")
        await pilot.press(*"zzz")
        await wait_for(pilot, lambda: str(dialog.hint.content) == "Ningún comando coincide", what="no match")
        await pilot.press("backspace", "backspace", "backspace", "backspace")
        await wait_for(pilot, lambda: dialog.title == "Ir a archivo", what="the files")
        await pilot.press("escape")
        await wait_for(pilot, lambda: not app.dialog_open(), what="the palette to close")


class SlowDesk(Desk):
    """A folder whose listing takes until the test says so: the read is held on an event, in its thread."""

    def __init__(self, folder: Path | None) -> None:
        super().__init__(folder)
        self.release = threading.Event()
        self.listed_in: list[threading.Thread] = []

    def palette_items(self, *, commands: bool):
        if not commands:
            self.listed_in.append(threading.current_thread())
            self.release.wait(30)
        return super().palette_items(commands=commands)


async def test_the_files_are_read_off_the_event_loop_and_the_commands_do_not_wait(tmp_path):
    """#54: the palette listed the folder on the event loop each time it opened, the command palette too."""
    app = SlowDesk(project(tmp_path))
    async with app.run_test(size=SIZE) as pilot:
        try:
            await pilot.press("alt+p")  # the commands: shown while the files are still being read
            await wait_for(pilot, lambda: dialog_ready(app) and isinstance(app.screen.dialog, PaletteDialog),
                           what="the palette")
            dialog = app.screen.dialog
            await wait_for(pilot, lambda: dialog.list_ready and len(dialog.shown) == 3, what="the commands")
            assert not dialog.files_ready and app.listed_in and app.listed_in[0] is not threading.main_thread()
            await pilot.press("backspace")  # Go to file: it says it is reading
            await wait_for(pilot, lambda: str(dialog.hint.content) == "Reading the folder's files...",
                           what="the reading hint")
            assert dialog.shown == []
        finally:
            app.release.set()
        await wait_for(pilot, lambda: len(dialog.shown) == 4, what="the files, once read")
        await pilot.press("escape")
        await wait_for(pilot, lambda: not app.dialog_open(), what="the palette to close")


async def test_an_enter_typed_before_the_list_is_filled_opens_the_match(tmp_path):
    """#58: Ctrl+P, a name and Enter at once: the Enter came before the list was filled and was dropped."""
    root = project(tmp_path)
    app = SlowDesk(root)
    async with app.run_test(size=SIZE) as pilot:
        try:
            await pilot.press("ctrl+p")
            await wait_for(pilot, lambda: dialog_ready(app) and isinstance(app.screen.dialog, PaletteDialog),
                           what="the palette")
            dialog = app.screen.dialog
            await pilot.press(*"phd", "enter")  # typed at once: the files are not read yet
            await wait_for(pilot, lambda: dialog.enter_waiting and dialog.input.data == "phd", what="the keys kept")
            assert app.opened == [] and app.dialog_open()
        finally:
            app.release.set()
        await wait_for(pilot, lambda: app.opened == [root.resolve() / "parts" / "header.tpl"], what="the file")
        assert not app.dialog_open()


async def test_an_enter_before_the_first_refresh_waits_for_the_list(tmp_path):
    """#58, the dialog alone: an Enter handled before its first refilter acts once the list is filled."""
    app = Desk(None)
    async with app.run_test(size=SIZE) as pilot:
        dialog = PaletteDialog(["a.py", "b/c.py"], [], text="c")
        assert not dialog.list_ready  # not started: the list does not hold what the line asks yet
        dialog.enter_waiting = True  # what on_key does with an Enter then
        app.run_worker(app.run_dialog(dialog))
        await wait_for(pilot, lambda: dialog.chosen is not None, what="the Enter acted on")
        assert dialog.chosen.value == "b/c.py" and not dialog.enter_waiting
