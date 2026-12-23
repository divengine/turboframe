# SPDX-License-Identifier: GPL-3.0-or-later
# Adapted from divengine/divide, src/divide/ui/dialogs.py, 44f714b131395d3528155268cfb4ebc6fb877e01;
# and divengine/turbodoo, src/turbodoo/tui/dialogs.py, 1b0171c4e7b3bf3cba7124116f01ccca42d3d9b1;
# changes: one module for both (turbodoo's Enter on the focused control and cell widths, divide's default
# button and extra FileDialog buttons, turbodoo's select_name as an option); _Dialog is TVDialog (the old name
# kept); the applications' own boxes (about, unsaved changes) left out; CM_CHANGE_ALL and CM_BROWSE in
# TurboFrame's command range; $tf- colour roles; TurboFrame's i18n.
"""Turbo Vision dialogs over the desktop: message boxes, the file and folder dialog, Find and Replace,
Go to line, a one-line input with Browse.

- ``DialogScreen`` runs one dialog modally: the desktop stays visible behind it (with Turbo Vision's
  shadows) and Esc cancels it. In a worker, ``await app.push_screen_wait(DialogScreen(dialog))``
  returns the command the dialog ended with.
- ``TVDialog`` composes its controls inside the window content; Enter in an input line or a cluster presses
  the default button; what its input lines held joins their histories when it ends with anything but Cancel.
  An application's own dialogs subclass ``TVDialog`` and yield their controls from ``compose_content()``.
"""

from __future__ import annotations

import fnmatch
import os
from collections.abc import Sequence
from datetime import datetime
from pathlib import Path

from textual import events
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Container, Horizontal, Vertical
from textual.message import Message
from textual.screen import ModalScreen
from textual.strip import Strip
from textual.widget import Widget
from textual.widgets import Static
from textual_vision.button import Button
from textual_vision.cluster import CheckBoxes, Cluster, RadioButtons
from textual_vision.combo_box import ComboBox
from textual_vision.constants import Command
from textual_vision.dialogs import Dialog
from textual_vision.input_line import InputLine
from textual_vision.label import Label
from textual_vision.list_box import ListBox

from rich.cells import cell_len
from rich.segment import Segment

from turboframe import workspace
from turboframe.i18n import _
from turboframe.search import SearchOptions
from turboframe.text import cell_width, fit_cells
from turboframe.ui.desktop import FRAMEWORK_COMMANDS
from turboframe.ui.filter import Filtered, FilteredList
from turboframe.ui.history import HistoryInput
from turboframe.ui.shadow import install_shadows
from turboframe.ui.windows import PassiveScrollBar, RuleFrame, WheelList

__all__ = ["CM_BROWSE", "CM_CHANGE_ALL", "CM_SHOW_HIDDEN", "CM_SORT_DATE", "CM_SORT_EXTENSION", "CM_SORT_NAME",
           "CM_SORT_SIZE", "DialogScreen", "FileDialog", "FileList", "GotoLineDialog", "InputDialog", "MessageBox",
           "PathBar", "SearchDialog", "TVDialog", "browse_into", "choose_folder", "confirm", "file_info",
           "information", "name_problem", "open_file", "open_files", "replace_prompt", "save_file", "shown_path"]

# TurboFrame's commands, in its range (turboframe.ui.desktop.FRAMEWORK_COMMANDS): an application's never clash.
CM_CHANGE_ALL = FRAMEWORK_COMMANDS[0]  # Replace's Change all; replace_prompt's All
CM_BROWSE = FRAMEWORK_COMMANDS[1]  # InputDialog's Browse


# Textual runs the handler of every class in the MRO unless prevent_default()
# is called, so handlers here never call super(): they prevent_default() when
# they replace the base behaviour and simply return when they extend it.


class DialogScreen(ModalScreen[Command]):
    """Runs one Dialog modally over the desktop (no dimming, centred)."""

    DEFAULT_CSS = """
    DialogScreen { align: center middle; background: transparent; layers: windows; }
    """
    BINDINGS = [Binding("escape", "cancel", show=False)]

    def __init__(self, dialog: Dialog) -> None:
        super().__init__()
        install_shadows(self)
        self.dialog = dialog
        self._dismissed = False

    def compose(self) -> ComposeResult:
        yield self.dialog

    def action_cancel(self) -> None:
        self.dialog.end_modal(Command.CANCEL)

    def on_dialog_dialog_closed(self, message: Dialog.DialogClosed) -> None:
        message.stop()
        if not self._dismissed:
            self._dismissed = True
            self.dismiss(message.result)


class TVDialog(Dialog):
    """Dialog whose children are composed inside the window content."""

    DEFAULT_CSS = """
    TVDialog > .tv-window-content { margin: 1 2; layout: vertical; }
    TVDialog RuleFrame .frame--active, TVDialog RuleFrame .frame--passive { color: $tf-dialog-frame; }
    TVDialog RuleFrame .frame--title { color: $tf-dialog-title; }
    TVDialog .dlg-text { color: $text; background: $surface; width: 1fr; height: auto; }
    TVDialog .dlg-buttons { height: 2; align-horizontal: center; margin-top: 1; }
    TVDialog .dlg-buttons Button { margin: 0 1; }
    """

    ready = False  # True once the dialog's own start-up (a text selected again after the first refresh) is done

    def compose_content(self) -> ComposeResult:
        yield from ()

    def on_mount(self) -> None:
        # Textual runs a subclass's on_mount first: what it queues for after the refresh (selecting a line's
        # text) runs before this, so a key pressed once the dialog is ready is never selected and replaced.
        self.call_after_refresh(setattr, self, "ready", True)

    def compose(self) -> ComposeResult:
        yield RuleFrame(title=self._title, flags=self._window_flags, active=True)
        with Container(classes="tv-window-content"):
            yield from self.compose_content()

    def end_modal(self, command: Command) -> None:
        if command != Command.CANCEL and self.valid(command):
            for line in self.query(HistoryInput):
                line.remember()  # what was accepted joins the line's history
        super().end_modal(command)

    def on_key(self, event: events.Key) -> None:
        # Enter in an input line or a cluster presses the default button, as in Turbo Vision.
        # The widget with the focus counts: ``current`` can still name a button that a hotkey pressed (Alt+A
        # pressing Add field, then focusing a line again), and Enter would press that button a second time.
        focused = self.screen.focused if self.is_attached else None
        if event.key == "enter" and isinstance(focused if focused is not None else self.current,
                                               (InputLine, Cluster, HistoryInput)):
            default = next((b for b in self.query(Button) if b.is_default), None)
            if default is not None:
                event.stop()
                event.prevent_default()
                default.press()


class MessageBox(TVDialog):
    """Text plus a row of buttons. Plain letters also press the buttons.

    ``default`` is the button that Enter presses and that has the focus at first (the first one
    unless told otherwise: a question about running code starts on its safe answer)."""

    def __init__(self, title: str, text: str, buttons: list[tuple[str, Command, str]], *, width: int = 52,
                 default: int = 0) -> None:
        super().__init__(title=title)
        self._text = text
        self._buttons = buttons
        self._default = default
        lines = sum(max(1, -(-cell_len(part) // (width - 6))) for part in text.split("\n"))
        self.styles.width = width
        self.styles.height = lines + 7

    def compose_content(self) -> ComposeResult:
        yield Static(self._text, classes="dlg-text", markup=False)
        with Horizontal(classes="dlg-buttons"):
            for i, (label, command, bid) in enumerate(self._buttons):
                yield Button(label, command, is_default=(i == self._default), id=bid)

    def on_mount(self) -> None:
        super().on_mount()
        if self._default:
            self.call_later(self._select_default)

    def _select_default(self) -> None:
        buttons = list(self.query(Button))
        if self._default < len(buttons):
            buttons[self._default].tv_select_self()

    def on_command_message(self, message) -> None:
        # a button of the box's own (beyond OK, Cancel, Yes, No) ends it on its command too
        own = {command for _label, command, _bid in self._buttons}
        if message.command in own and message.command not in (Command.OK, Command.CANCEL, Command.YES, Command.NO):
            message.stop()
            message.prevent_default()
            self.end_modal(message.command)

    def on_key(self, event: events.Key) -> None:
        if event.character and len(event.character) == 1:
            letter = event.character.lower()
            for child in self.query(Button):
                if child.hotkey == letter:
                    event.stop()
                    event.prevent_default()
                    child.press()
                    return


class FileList(WheelList, FilteredList, ListBox):
    """The files of the folder, on Turbo Pascal's cyan: the chosen one white on
    green while the list has the focus, yellow when the focus is elsewhere.
    Reports the chosen entry and accepts on a double click. Ins marks a file
    when the dialog takes several; Backspace (with no filter typed) goes up a
    folder; a right click opens the dialog's local menu."""

    COMPONENT_CLASSES = ListBox.COMPONENT_CLASSES | {"list-viewer--selected", "list-viewer--marked"}
    DEFAULT_CSS = """
    FileList { background: $tf-list-bg; }
    FileList > .list-viewer--normal { color: $tf-list-text; background: $tf-list-bg; }
    FileList > .list-viewer--focused { color: $tf-list-focused; background: $tf-list-focused-bg; }
    FileList > .list-viewer--selected { color: $tf-list-selected; background: $tf-list-bg; }
    FileList > .list-viewer--marked { color: $tf-list-match; background: $tf-list-bg; }
    """

    can_focus = True  # Tab brings the keys here, not only Turbo Vision's focus

    def __init__(self, dialog: "FileDialog", **kwargs) -> None:
        super().__init__(**kwargs)
        self._dialog = dialog

    def focus_item(self, item: int) -> None:
        super().focus_item(item)
        self._dialog.entry_focused(self.current)

    def select_item(self, item: int) -> None:
        self._dialog.entry_chosen(self.original(item))

    def on_click(self, event: events.Click) -> None:
        if event.chain >= 2:
            self.select_item(self.focused)

    def on_mouse_down(self, event: events.MouseDown) -> None:
        if event.button == 3:
            event.stop()
            self._dialog.local_menu((event.screen_x, event.screen_y))

    def on_focus(self) -> None:
        self.refresh()

    def on_blur(self) -> None:
        self.refresh()

    def tv_handle_key(self, event: events.Key) -> bool:
        if event.key == "backspace" and not self.filter_text:
            self._dialog.go_up()
            return True
        if event.key == "insert" and self._dialog.multiple:
            self._dialog.toggle_mark(self.current)
            if self.focused < self.range - 1:
                self.focus_item(self.focused + 1)
            return True
        return super().tv_handle_key(event)

    def render_line(self, y: int) -> Strip:
        width = self.size.width
        item = self.top_item + y
        normal = self.get_component_rich_style("list-viewer--normal")
        if not 0 <= item < self.range:
            return Strip([Segment(" " * width, normal)], width)
        marked = self._dialog.is_marked(self.original(item))
        if item == self.focused:
            style = self.get_component_rich_style("list-viewer--focused" if self.has_focus else "list-viewer--selected")
        else:
            style = self.get_component_rich_style("list-viewer--marked") if marked else normal
        # a space before, as Turbo Pascal's; Turbo Vision's check mark before a marked file
        # cut and padded by cells: a wide name (CJK, emoji) neither overflows the column nor shifts the next (#22)
        text = fit_cells(("√" if marked else " ") + self.get_text(item), width, ellipsis="", pad=True)
        return Strip([Segment(text, style)], width)


class PathBar(Widget):
    """The folder as breadcrumbs: ``~/work/turboframe/*.py``; a click on a part goes to that folder."""

    DEFAULT_CSS = "PathBar { height: 1; width: 1fr; }"

    class Clicked(Message):
        def __init__(self, folder: Path) -> None:
            super().__init__()
            self.folder = folder

    def __init__(self, **kwargs) -> None:
        super().__init__(**kwargs)
        self.text = ""
        self.parts: list[tuple[int, int, Path]] = []  # (start, end, folder) of each part as shown

    def show(self, folder: Path, tail: str, width: int) -> str:
        """Show ``folder`` (and ``tail``, a wildcard) in ``width`` cells; long paths lose their start."""
        shown = shown_path(folder)
        parts: list[tuple[int, int, Path]] = []
        # Each folder up to the root, by its position in the shown text (the shown text keeps the folder's tail).
        here = folder
        end = len(shown)
        while True:
            name = here.name or str(here)
            start = max(0, end - len(name)) if shown[:end].endswith(name) else end
            if here == Path.home() and shown.startswith("~"):
                start = 0
            elif here.parent == here:  # the root: "/", or "C:\\" on Windows
                start, end = 0, min(len(str(here)), len(shown))
            parts.append((start, end, here))
            if here.parent == here or start == 0:
                break
            end = start - 1  # the separator
            here = here.parent
        text = shown_path(folder / tail) if tail else shown  # as before: Path's own separator
        if len(text) > width:
            cut = len(text) - (width - 3)
            text = "..." + text[cut:]
            parts = [(max(3, s - cut + 3), e - cut + 3, p) for s, e, p in parts if e - cut + 3 > 3]
        self.text, self.parts = text, parts
        self.refresh()
        return text

    def render(self) -> str:
        return self.text

    def folder_at(self, x: int) -> Path | None:
        return next((folder for start, end, folder in self.parts if start <= x < end), None)

    def on_click(self, event: events.Click) -> None:
        folder = self.folder_at(event.x)
        if folder is not None:
            event.stop()
            self.post_message(self.Clicked(folder))


def shown_path(path: Path) -> str:
    """``path`` with the home folder as ``~``, as a shell shows it (a hosted workspace's: its virtual path)."""
    if isinstance(path, workspace.WorkspacePath):
        return str(path.resolve())
    try:
        relative = path.relative_to(Path.home()).as_posix()
    except ValueError:
        return str(path)
    return "~" if relative == "." else "~/" + relative


def file_info(path: Path, name: str, width: int) -> str:
    """Turbo Pascal's second line: ``NAME   size   May 4, 2019  10:16pm``; a link says so instead of its size."""
    try:
        link = path.is_symlink()
    except OSError:
        link = False
    try:
        st = path.stat()
    except OSError:
        if link:
            return fit_cells(f"{name}  {_('Broken link')}", width, ellipsis="")
        return fit_cells(name, width, ellipsis="")
    t = datetime.fromtimestamp(st.st_mtime)
    when = f"{t:%b} {t.day}, {t.year}  {t.hour % 12 or 12}:{t.minute:02d}{'am' if t.hour < 12 else 'pm'}"
    size = _("Link") if link else _("Directory") if path.is_dir() else str(st.st_size)
    room = max(1, width - cell_width(when) - cell_width(size) - 4)
    return fit_cells(f"{fit_cells(name, room, pad=True)}  {size}  {when}", width, ellipsis="")


# Windows keeps these names for devices, with any extension (CON.txt too).
WINDOWS_RESERVED = frozenset({"CON", "PRN", "AUX", "NUL", *(f"COM{n}" for n in range(1, 10)),
                              *(f"LPT{n}" for n in range(1, 10))})


def name_problem(name: str, *, windows: bool | None = None) -> str | None:
    """What makes ``name`` (one file or folder name, not a path) unusable, or None. ``windows``: check Windows'
    rules too (by default, on Windows only): no ``< > : " | ? *`` nor control characters, no dot or space at the
    end, no device name (CON, NUL, COM1...)."""
    windows = os.name == "nt" if windows is None else windows
    if name in ("", ".", ".."):
        return _('A file needs a name')
    if "\0" in name or "/" in name:
        return _('A name cannot hold {char}').format(char="/" if "/" in name else "NUL")
    if windows:
        bad = next((c for c in name if c in '<>:"|?*\\' or ord(c) < 32), None)
        if bad is not None:
            return _('A name cannot hold {char}').format(char=bad if ord(bad) >= 32 else f"0x{ord(bad):02x}")
        if name[-1] in " .":
            return _('A name cannot end with a dot or a space')
        if name.split(".")[0].rstrip(" ").upper() in WINDOWS_RESERVED:
            return _('{name} is a name Windows keeps for a device').format(name=name)
    if len(name.encode("utf-8", "surrogateescape")) > 255:
        return _('A name has at most 255 bytes')
    return None


def _matches(name: str, pattern: str) -> bool:
    """``pattern`` holds one wildcard or several, separated by ``;`` (``*.py;*.pyi``)."""
    return any(fnmatch.fnmatch(name, part.strip()) for part in pattern.split(";") if part.strip())


class TypeBox(ComboBox):
    """The File type list: textual-vision's ComboBox, not editable, whose keys come through the dialog (Turbo
    Vision's dispatch, which a ComboBox answers only in Textual's ``on_key``): Up and Down choose the type,
    Ctrl+Down opens the list."""

    def tv_handle_key(self, event: events.Key) -> bool:
        if event.key in ("up", "down"):
            self._select_by_offset(-1 if event.key == "up" else 1)
            return True
        if event.key in ("ctrl+down", "alt+down"):
            self._close_popup() if self._popup is not None else self._open_popup()
            return True
        return super().tv_handle_key(event)

    def _open_popup(self) -> None:
        super()._open_popup()
        if self._popup is not None:  # placed by offset on the screen: a DialogScreen centres what is not absolute
            self._popup.styles.position = "absolute"


SORTS = ("name", "extension", "size", "date")
# The local menu's commands (Alt+F10 or a right click on the files), in TurboFrame's range.
CM_SORT_NAME, CM_SORT_EXTENSION, CM_SORT_SIZE, CM_SORT_DATE, CM_SHOW_HIDDEN = FRAMEWORK_COMMANDS[55:60]
_SORT_COMMANDS = dict(zip((CM_SORT_NAME, CM_SORT_EXTENSION, CM_SORT_SIZE, CM_SORT_DATE), SORTS))


def _sort_key(sort: str):
    def key(path: Path):
        try:
            st = path.stat()
            folder = path.is_dir()
        except OSError:  # a broken link: among the files, with nothing to measure
            st, folder = None, False
        name = path.name.lower()
        if sort == "extension":
            rest = (path.suffix.lower(), name)
        elif sort == "size":
            rest = (-(st.st_size if st and not folder else 0), name)
        elif sort == "date":
            rest = (-(st.st_mtime if st else 0), name)
        else:
            rest = (name,)
        return (not folder, *rest)
    return key


class FileDialog(TVDialog):
    """Open / Save-as dialog, laid out as Turbo Pascal's: the name line (with
    its history), the files on cyan with their scroll bar, the buttons in a
    column at the right, and the pane below with the folder and the file under
    the bar (size, date). One column of names: today's are longer than 8.3.

    Entries are ``..``, folders (``name/``) and files matching the wildcard
    (several separated by ``;``). ``chosen`` holds the resulting path once the
    dialog ends with OK. With ``folders`` it lists only folders and OK on ``.``
    chooses the one shown.

    Typing in the list filters it; Backspace goes up a folder; a click on a
    part of the folder in the pane goes there. Alt+F10 (or a right click on the
    files) sorts them by name, extension, size or date and shows or hides the
    hidden ones (Ctrl+H too).

    Options, all off by default:

    - ``filters``: (label, wildcard) pairs offered in a File type list
      (``[("Python files", "*.py;*.pyi"), ("All files", "*")]``);
    - ``save``: a Save dialog: the name is checked (``name_problem``) and an
      existing file is replaced only after a question;
    - ``must_exist``: the file must exist (an Open dialog);
    - ``multiple``: Ins marks files; OK gives the marked ones, whichever file
      the name line shows (a folder or a wildcard there still opens it);
      ``chosen_all`` holds them after OK (``chosen`` the first);
    - ``show_hidden``, ``sort``: how the list starts.

    A folder that cannot be read is not entered: the dialog says why and stays.
    """

    SELECT_NAME = False  # an application sets it once for all its file dialogs, browse_into's too

    DEFAULT_CSS = """
    FileDialog { width: 66; height: 22; }
    FileDialog.-filters { height: 24; }
    FileDialog > .tv-window-content { margin: 1 1; }
    FileDialog .fd-body { height: 1fr; padding: 0 1; }
    FileDialog .fd-left { width: 1fr; height: 1fr; }
    FileDialog .fd-files-label { margin-top: 1; }
    FileDialog .fd-files { height: 1fr; margin-bottom: 1; }
    FileDialog FileList { width: 1fr; height: 1fr; }
    FileDialog .fd-bar { width: 1; height: 1fr; background: $tf-list-bg; }
    FileDialog .fd-bar .scrollbar--arrow, FileDialog .fd-bar .scrollbar--track, FileDialog .fd-bar .scrollbar--thumb {
        color: $tf-list-scroll; background: $tf-list-bg;
    }
    FileDialog .fd-type { height: 1; margin-bottom: 1; }
    FileDialog .fd-type Label { width: auto; margin-right: 1; }
    FileDialog .fd-buttons { width: 13; height: 1fr; margin-left: 2; padding-top: 1; }
    FileDialog .fd-buttons Button { width: 12; margin-bottom: 1; }
    FileDialog .fd-info { width: 1fr; height: 2; padding: 0 1; color: $tf-info-text; background: $tf-info-bg; }
    FileDialog .fd-info > PathBar, FileDialog .fd-info > Static { color: $tf-info-text; background: $tf-info-bg; }
    FileDialog .fd-info > Static { height: 1; }
    """

    def __init__(
        self, title: str, directory: Path, *, name: str = "", pattern: str = "*", ok_label: str | None = None,
        folders: bool = False, buttons: Sequence[tuple[str, Command, str]] = (), select_name: bool | None = None,
        filters: Sequence[tuple[str, str]] = (), save: bool = False, must_exist: bool = False,
        multiple: bool = False, show_hidden: bool = False, sort: str = "name",
    ) -> None:
        super().__init__(title=title)
        if sort not in SORTS:
            raise ValueError(f"sort is one of {SORTS}, not {sort!r}")
        self.folders = folders
        self.extra_buttons = tuple(buttons)  # (label, command, id): each ends the dialog with its command
        # the name line starts selected (typing replaces the name or the wildcard): SELECT_NAME unless told
        self.select_name = self.SELECT_NAME if select_name is None else select_name
        self.filters = list(filters) if not folders else []
        if self.filters and pattern == "*":
            pattern = self.filters[0][1]
        if folders:
            pattern = "."
        self.save = save
        self.must_exist = must_exist
        self.multiple = multiple and not folders
        self.show_hidden = show_hidden
        self.sort = sort
        self.directory = workspace.path(directory).resolve()
        self.pattern = pattern
        self.ok_label = _('~O~pen') if ok_label is None else ok_label
        self.chosen: Path | None = None
        self.chosen_all: list[Path] = []
        self.marked: set[str] = set()  # the names of the marked files, in the folder shown
        self.input = InputLine(max_len=1024)
        self.input.data = name or pattern
        self.list = FileList(self)
        self.bar = PassiveScrollBar(classes="fd-bar")
        self.list.v_scroll_bar = self.bar
        self.path_bar = PathBar()
        self.info = Static("", markup=False)
        self.info_lines = ("", "")
        self.type_box = TypeBox([label for label, _wildcard in self.filters], editable=False) if self.filters \
            else None
        self._entries: list[str] = []
        self._syncing = False
        self.set_class(bool(self.filters), "-filters")

    def compose_content(self) -> ComposeResult:
        with Horizontal(classes="fd-body"):
            with Vertical(classes="fd-left"):
                yield Label(_('~N~ame (. is the folder below)') if self.folders else _('~N~ame'), link=self.input)
                yield HistoryInput(self.input, "folder" if self.folders else "file")
                yield Label(_('~F~olders') if self.folders else _('~F~iles'), link=self.list, classes="fd-files-label")
                with Horizontal(classes="fd-files"):
                    yield Filtered(self.list)
                    yield self.bar
                if self.type_box is not None:
                    with Horizontal(classes="fd-type"):
                        yield Label(_('File ~t~ype'), link=self.type_box)
                        yield self.type_box
            with Vertical(classes="fd-buttons"):
                yield Button(self.ok_label, Command.OK, is_default=True, id="ok")
                yield Button(_('Cancel'), Command.CANCEL, id="cancel")
                for label, command, ident in self.extra_buttons:
                    yield Button(label, command, id=ident)
        with Vertical(classes="fd-info"):
            yield self.path_bar
            yield self.info

    def on_mount(self) -> None:
        self.call_after_refresh(self._load)
        if self.type_box is not None:
            self.type_box.value = self.filters[0][0]
            self.type_box._selected_index = 0
        if self.select_name:
            _select_for_typing(self, self.input)

    def show_info(self, index: int | None = None) -> None:
        """The pane: the folder and its wildcard, then the entry under the bar."""
        width = max(10, (self.info.size.width or self.size.width or 64) - 2)
        first = self.path_bar.show(self.directory, "" if self.folders else self.pattern, width)
        second = ""
        if index is not None and 0 <= index < len(self._entries):
            entry = self._entries[index]
            second = file_info(self.directory / entry.rstrip("/"), entry, width)
        self.info_lines = (first, second)
        self.info.update(second)

    def say(self, text: str) -> None:
        """A problem, on the pane's second line (and as a notification)."""
        self.info_lines = (self.info_lines[0], text)
        self.info.update(text)
        self.app.notify(text, severity="error")

    # ------------------------------------------------------------ entries
    def _read(self, folder: Path) -> list[Path]:
        return sorted(folder.iterdir(), key=_sort_key(self.sort))

    def _load(self) -> None:
        try:
            children = self._read(self.directory)
            problem = None
        except OSError as exc:
            children, problem = [], exc
        entries = [] if self.directory.parent == self.directory else [".."]
        for child in children:
            if child.name.startswith(".") and not self.show_hidden:
                continue
            try:
                folder = child.is_dir()
            except OSError:
                folder = False
            if folder:
                entries.append(child.name + "/")
            elif not self.folders and _matches(child.name, self.pattern):
                entries.append(child.name)
        self._entries = entries
        self.marked &= set(entries)
        self._syncing = True
        self.list.filter_text = ""  # another folder: the filter starts again
        self.list.set_list(entries)
        self._syncing = False
        self.show_info(self.list.current if entries else None)
        if problem is not None:
            self.say(_('Cannot read {folder}: {why}').format(folder=shown_path(self.directory),
                                                             why=problem.strerror or problem))
        self.input.refresh()

    def go_to(self, folder: Path) -> bool:
        """Show ``folder``; False (and why, on the pane) when it cannot be read."""
        folder = workspace.path(folder).resolve() if not isinstance(folder, workspace.WorkspacePath) \
            else folder.resolve()
        try:
            folder.iterdir().__next__()
        except StopIteration:
            pass
        except OSError as exc:
            self.say(_('Cannot read {folder}: {why}').format(folder=shown_path(folder), why=exc.strerror or exc))
            return False
        self.directory = folder
        self.marked.clear()
        self._load()
        return True

    def go_up(self) -> None:
        if self.directory.parent != self.directory:
            here = self.directory.name + "/"
            if self.go_to(self.directory.parent) and here in self._entries:
                self.list.focus_original(self._entries.index(here))

    def entry_focused(self, index: int) -> None:
        if self._syncing or not (0 <= index < len(self._entries)):
            return
        self.show_info(index)
        entry = self._entries[index]
        if not entry.endswith("/") and entry != "..":
            self.input.data = entry
            self.input._cursor_pos = len(entry)
            self.input.refresh()

    def entry_chosen(self, index: int) -> None:
        if 0 <= index < len(self._entries):
            self.accept(self._entries[index])

    # -------------------------------------------------------------- marks
    def is_marked(self, index: int) -> bool:
        return 0 <= index < len(self._entries) and self._entries[index] in self.marked

    def toggle_mark(self, index: int) -> None:
        """Mark a file, or unmark it (folders and ``..`` are never marked)."""
        if not (0 <= index < len(self._entries)):
            return
        entry = self._entries[index]
        if entry.endswith("/") or entry == "..":
            return
        self.marked ^= {entry}
        self.list.refresh()

    # ------------------------------------------------------- the local menu
    def toggle_hidden(self) -> None:
        self.show_hidden = not self.show_hidden
        self._load()

    def sort_by(self, sort: str) -> None:
        if sort not in SORTS:
            raise ValueError(f"sort is one of {SORTS}, not {sort!r}")
        keep = self._entries[self.list.current] if 0 <= self.list.current < len(self._entries) else None
        self.sort = sort
        self._load()
        if keep in self._entries:
            self.list.focus_original(self._entries.index(keep))

    def options_menu(self):
        from textual_vision.menus import Menu, MenuItem, Separator
        mark = {sort: ("√ " if sort == self.sort else "  ") for sort in SORTS}
        return Menu([MenuItem(mark["name"] + _('Sort by ~n~ame'), CM_SORT_NAME),
                     MenuItem(mark["extension"] + _('Sort by ~e~xtension'), CM_SORT_EXTENSION),
                     MenuItem(mark["size"] + _('Sort by ~s~ize'), CM_SORT_SIZE),
                     MenuItem(mark["date"] + _('Sort by ~d~ate'), CM_SORT_DATE),
                     Separator(),
                     MenuItem(("√ " if self.show_hidden else "  ") + _('Show ~h~idden files'), CM_SHOW_HIDDEN,
                              "Ctrl+H")])

    def local_menu(self, at: tuple[int, int] | None = None) -> None:
        if at is None:
            region = self.list.region
            at = (region.x + 2, region.y + 1)
        self.run_worker(self._local_menu(at), exclusive=True, group="file-dialog-menu")

    async def _local_menu(self, at: tuple[int, int]) -> None:
        from turboframe.ui.localmenu import pop_local_menu
        command = await pop_local_menu(self.app, self.options_menu(), at)
        if command in _SORT_COMMANDS:
            self.sort_by(_SORT_COMMANDS[command])
        elif command == CM_SHOW_HIDDEN:
            self.toggle_hidden()

    def on_combo_box_changed(self, message: ComboBox.Changed) -> None:
        message.stop()
        if 0 <= message.index < len(self.filters):
            self.pattern = self.filters[message.index][1]
            if not self.input.data or any(ch in self.input.data for ch in "*?["):
                self.input.data = self.pattern
                self.input.refresh()
            self._load()

    def on_path_bar_clicked(self, message: PathBar.Clicked) -> None:
        message.stop()
        self.go_to(message.folder)

    # ------------------------------------------------------------- accept
    def accept(self, text: str) -> None:
        text = text.strip()
        if not text:
            if self.multiple and self.marked:
                self._finish_marked()
            return
        if self.folders and text == ".":
            self.chosen = self.directory
            self.chosen_all = [self.chosen]
            self.end_modal(Command.OK)
            return
        target = workspace.typed(text, self.directory)
        if any(ch in target.name for ch in "*?[") and not self.folders:
            if target.parent.is_dir():
                self.pattern = target.name
                self.go_to(target.parent)
            return
        if target.is_dir():
            if self.go_to(target):
                self.input.data = self.pattern
            return
        if self.multiple and self.marked:  # the marked files, whichever the name line shows
            self._finish_marked()
            return
        if not target.parent.is_dir():
            self.say(_('No such folder: {parent}').format(parent=target.parent))
            return
        exists = target.exists() or target.is_symlink()
        if self.must_exist and not target.exists():
            self.say(_('No such file: {name}').format(name=target.name))
            return
        if self.save and not exists:
            problem = name_problem(target.name)
            if problem is not None:
                self.say(problem)
                return
        if self.save and exists:
            self.run_worker(self._replace(target.resolve()), exclusive=True, group="file-dialog-replace")
            return
        self._finish(target.resolve())

    def _finish_marked(self) -> None:
        self.chosen_all = [(self.directory / entry).resolve() for entry in self._entries if entry in self.marked]
        self.chosen = self.chosen_all[0]
        self.end_modal(Command.OK)

    def _finish(self, target: Path) -> None:
        self.chosen = target
        self.chosen_all = [target]
        self.end_modal(Command.OK)

    async def _replace(self, target: Path) -> None:
        box = MessageBox(_('Save'), _('{name} exists. Replace it?').format(name=target.name),
                         [(_('~Y~es'), Command.YES, "yes"), (_('~N~o'), Command.NO, "no")])
        if await self.app.push_screen_wait(DialogScreen(box)) == Command.YES:
            self._finish(target)

    def on_command_message(self, message) -> None:
        if any(message.command == command for _label, command, _ident in self.extra_buttons):
            message.stop()
            message.prevent_default()
            self.end_modal(message.command)
            return
        if message.command == Command.OK:
            message.stop()
            message.prevent_default()  # Dialog would end_modal(OK) without a chosen path
            if self.current is self.list and 0 <= self.list.current < len(self._entries):
                entry = self._entries[self.list.current]
                if entry.endswith("/") or entry == "..":
                    self.accept(entry)
                    return
            self.accept(self.input.data)

    def on_key(self, event: events.Key) -> None:
        if event.key == "enter" and self.input.has_focus:
            event.stop()
            event.prevent_default()
            self.accept(self.input.data)
        elif event.key == "ctrl+h":
            event.stop()
            event.prevent_default()
            self.toggle_hidden()
        elif event.key == "alt+f10":
            event.stop()
            event.prevent_default()
            self.local_menu()


async def open_files(app, title: str, directory: Path, *, filters: Sequence[tuple[str, str]] = (),
                     multiple: bool = True, show_hidden: bool = False) -> list[Path] | None:
    """An Open dialog: the files chosen (Ins marks several), or None when cancelled. Call from a worker."""
    dialog = FileDialog(title, directory, filters=filters, must_exist=True, multiple=multiple,
                        show_hidden=show_hidden)
    if await app.push_screen_wait(DialogScreen(dialog)) != Command.OK:
        return None
    return dialog.chosen_all


async def open_file(app, title: str, directory: Path, *, filters: Sequence[tuple[str, str]] = (),
                    show_hidden: bool = False) -> Path | None:
    """An Open dialog for one file that exists: its path, or None. Call from a worker."""
    chosen = await open_files(app, title, directory, filters=filters, multiple=False, show_hidden=show_hidden)
    return chosen[0] if chosen else None


async def save_file(app, title: str, directory: Path, name: str = "", *,
                    filters: Sequence[tuple[str, str]] = ()) -> Path | None:
    """A Save dialog: the path to write (a name checked, an existing file replaced only after a question), or
    None. Call from a worker."""
    dialog = FileDialog(title, directory, name=name, filters=filters, save=True, ok_label=_('~S~ave'),
                        select_name=True)
    if await app.push_screen_wait(DialogScreen(dialog)) != Command.OK:
        return None
    return dialog.chosen


async def choose_folder(app, title: str, directory: Path) -> Path | None:
    """A folder: the one shown when OK is pressed on ``.``, or None. Call from a worker."""
    dialog = FileDialog(title, directory, folders=True, ok_label=_('~O~K'))
    if await app.push_screen_wait(DialogScreen(dialog)) != Command.OK:
        return None
    return dialog.chosen


class SearchDialog(TVDialog):
    """Find (``replace=False``) or Replace dialog, laid out like Turbo Pascal's.

    After OK / Change all: ``search_text``, ``replacement`` and ``options`` hold the input.
    """

    DEFAULT_CSS = """
    SearchDialog { width: 62; }
    SearchDialog HistoryInput { margin-bottom: 1; }
    SearchDialog .sd-row { height: auto; }
    SearchDialog .sd-col { width: 1fr; height: auto; }
    SearchDialog Cluster { margin-bottom: 1; width: 1fr; }
    """

    def __init__(self, *, replace: bool, query: str, replacement: str, options: SearchOptions) -> None:
        super().__init__(title=_("Replace") if replace else _("Find"))
        self.replace = replace
        self.styles.height = 19 if replace else 16
        self.query_input = InputLine(max_len=1024)
        self.query_input.data = query
        self.replace_input = InputLine(max_len=1024)
        self.replace_input.data = replacement
        flags = [_('~C~ase sensitive'), _('~W~hole words only'), _('~R~egular expression')]
        if replace:
            flags.append(_('~P~rompt on replace'))
        self.flags = CheckBoxes(flags)
        self.flags.value = (
            int(options.case_sensitive) | int(options.whole_words) << 1 | int(options.regex) << 2 | int(options.prompt) << 3
        ) & ((1 << len(flags)) - 1)
        self.direction = RadioButtons([_('Forwar~d~'), _('~B~ackward')])
        self.direction.value = 2 if options.backward else 1
        self.origin = RadioButtons([_('~F~rom cursor'), _('~E~ntire scope')])
        self.origin.value = 2 if options.entire_scope else 1
        self.search_text = query
        self.replacement = replacement
        self.options = options

    def compose_content(self) -> ComposeResult:
        yield Label(_('~T~ext to find'), link=self.query_input)
        yield HistoryInput(self.query_input, "find")
        if self.replace:
            yield Label(_('~N~ew text'), link=self.replace_input)
            yield HistoryInput(self.replace_input, "replace")
        with Horizontal(classes="sd-row"):
            with Vertical(classes="sd-col"):
                yield Label(_('Options'), link=self.flags)
                yield self.flags
            with Vertical(classes="sd-col"):
                yield Label(_('Direction'), link=self.direction)
                yield self.direction
                yield Label(_('Origin'), link=self.origin)
                yield self.origin
        with Horizontal(classes="dlg-buttons"):
            yield Button(_('O~K~'), Command.OK, is_default=True, id="ok")
            if self.replace:
                yield Button(_('Change ~a~ll'), CM_CHANGE_ALL, id="all")
            yield Button(_('Cancel'), Command.CANCEL, id="cancel")

    def on_mount(self) -> None:
        _select_for_typing(self, self.query_input)

    def _collect(self) -> None:
        bits = self.flags.value
        self.search_text = self.query_input.data
        self.replacement = self.replace_input.data
        self.options = SearchOptions(
            case_sensitive=bool(bits & 1),
            whole_words=bool(bits & 2),
            regex=bool(bits & 4),
            prompt=bool(bits & 8) if self.replace else self.options.prompt,
            backward=self.direction.value == 2,
            entire_scope=self.origin.value == 2,
        )

    def on_command_message(self, message) -> None:
        if message.command == Command.OK:
            self._collect()  # Dialog's own handler then ends the modal
        elif message.command == CM_CHANGE_ALL:
            message.stop()
            message.prevent_default()
            self._collect()
            self.end_modal(CM_CHANGE_ALL)


def replace_prompt() -> MessageBox:
    return MessageBox(
        _('Replace'),
        _('Replace this occurrence?'),
        [(_('~Y~es'), Command.YES, "yes"), (_('~N~o'), Command.NO, "no"), (_('~A~ll'), CM_CHANGE_ALL, "all"), (_('Cancel'), Command.CANCEL, "cancel")],
        width=50,
    )


def information(title: str, text: str) -> MessageBox:
    return MessageBox(title, text, [(_('O~K~'), Command.OK, "ok")], width=max(36, min(70, len(text) + 8)))


def _select_for_typing(dialog: TVDialog, line: InputLine) -> None:
    """Select ``line``'s text so that what the user types replaces it: at once, so keys typed while the dialog
    opens replace the text instead of joining it ("4" before "1", then "2" over both, gave line 2 for 42), and
    again after the first refresh, when the line knows its width to scroll by, unless typing has begun."""
    line.select_all()
    dialog.call_after_refresh(lambda: line.has_selection and line.select_all())


class GotoLineDialog(TVDialog):
    DEFAULT_CSS = """
    GotoLineDialog { width: 40; height: 10; }
    GotoLineDialog HistoryInput { width: 15; }
    """

    def __init__(self, line: int) -> None:
        super().__init__(title=_('Go to Line Number'))
        self.input = InputLine(max_len=9)
        self.input.data = str(line)
        self.line: int | None = None

    def compose_content(self) -> ComposeResult:
        yield Label(_('Enter new line ~n~umber'), link=self.input)
        yield HistoryInput(self.input, "line")
        with Horizontal(classes="dlg-buttons"):
            yield Button(_('O~K~'), Command.OK, is_default=True, id="ok")
            yield Button(_('Cancel'), Command.CANCEL, id="cancel")

    def on_mount(self) -> None:
        _select_for_typing(self, self.input)

    def valid(self, command: Command) -> bool:
        if command != Command.OK:
            return True
        try:
            self.line = int(self.input.data.strip())
        except ValueError:
            self.app.notify(_('Not a line number'), severity="error")
            return False
        return self.line >= 1


async def browse_into(
    dialog: TVDialog, line: InputLine, title: str, pattern: str, start: Path, *, folders: bool = False
) -> bool:
    """File dialog over ``dialog``; the chosen file's absolute path goes into ``line``.

    Call from a worker. ``start``: the folder to begin in, unless ``line`` already
    names a file or folder that exists (relative paths are taken from ``start``).
    ``folders``: choose a folder, not a file."""
    current = line.data.strip()
    if current:
        here = workspace.typed(current, start)
        if here.is_dir():
            start = here
        elif here.parent.is_dir():
            start = here.parent
    chooser = FileDialog(title, start, pattern=pattern, ok_label=_('~O~K'), folders=folders)
    if await dialog.app.push_screen_wait(DialogScreen(chooser)) != Command.OK or chooser.chosen is None:
        return False
    line.data = str(chooser.chosen)
    line._cursor_pos = len(line.data)
    line.refresh()
    return True


class InputDialog(TVDialog):
    """One line of text (a name or a path): ``value`` holds it after OK.

    With ``browse=(pattern, folder)`` a Browse button picks a file with the file
    dialog and writes its absolute path (relative paths stay welcome); with
    ``browse_folders``, a folder."""

    DEFAULT_CSS = """
    InputDialog { width: 64; height: 9; }
    InputDialog HistoryInput { width: 1fr; }
    InputDialog .dlg-hint { color: $text-muted; background: $surface; height: 1; }
    """

    def __init__(
        self,
        title: str,
        label: str,
        text: str = "",
        *,
        hint: str = "",
        select: tuple[int, int] | None = None,
        browse: tuple[str, Path] | None = None,
        browse_folders: bool = False,
        allow_empty: bool = False,
        history: str | None = None,
    ) -> None:
        super().__init__(title=title)
        self.history = history or f"input:{title}"  # one history per kind of question
        self.browse = browse
        self.browse_folders = browse_folders
        self.allow_empty = allow_empty
        self.input = InputLine(max_len=1024)
        self.input.data = text
        self.label = label
        self.hint = hint
        self.select = select
        self.value: str | None = None

    def compose_content(self) -> ComposeResult:
        yield Label(self.label, link=self.input)
        yield HistoryInput(self.input, self.history)
        yield Static(self.hint, classes="dlg-hint", markup=False)
        with Horizontal(classes="dlg-buttons"):
            yield Button(_('O~K~'), Command.OK, is_default=True, id="ok")
            if self.browse is not None:
                yield Button(_('~B~rowse...'), CM_BROWSE, id="browse")
            yield Button(_('Cancel'), Command.CANCEL, id="cancel")

    def on_mount(self) -> None:
        self.call_after_refresh(self._place_cursor)

    def on_command_message(self, message) -> None:
        if message.command == CM_BROWSE and self.browse is not None:
            message.stop()
            message.prevent_default()
            pattern, folder = self.browse
            self.run_worker(browse_into(self, self.input, self.title_text(), pattern, folder,
                                        folders=self.browse_folders), exclusive=True)

    def title_text(self) -> str:
        return _('{title}: browse').format(title=self._title)

    def _place_cursor(self) -> None:
        if self.select is None:
            self.input.select_all()
            return
        start, end = self.select
        line = self.input
        line._sel_start, line._sel_end, line._cursor_pos = start, end, end
        line.refresh()

    def valid(self, command: Command) -> bool:
        if command != Command.OK:
            return True
        self.value = self.input.data.strip()
        return bool(self.value) or self.allow_empty


def confirm(title: str, text: str) -> MessageBox:
    return MessageBox(title, text, [(_('~Y~es'), Command.YES, "yes"), (_('~N~o'), Command.NO, "no")], width=max(40, min(64, len(text) + 8)))


_Dialog = TVDialog  # the name divide and turbodoo use
