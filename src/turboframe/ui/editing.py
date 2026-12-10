# SPDX-License-Identifier: GPL-3.0-or-later
# Adapted from divengine/turbodoo, src/turbodoo/tui/app.py (editors, active_editor, editor_for, goto_location,
# select_in_lf, select_in, editor_changed, cursor_moved, request_close, open_file, save, save_as, discard_editor,
# close_editor, goto_line, the File commands of run_command), d3e92f8d8683ce493726d0947dcc60ef7f07119b (the
# baseline), and src/turbodoo/tui/dialogs.py (save_changes, overwrite_changed),
# 01391c0d3b2634f67bf759ab1ea0829cb9f92b40; and divengine/divide, src/divide/app.py (new_file and its untitled
# windows, save's way to Save As, confirm_close, close_window, Go to line), bdb5697d5c0a11f6ea02786bf2dd50faddd160d7;
# changes: one mixin with hooks and defaults (the window's class, where it goes, what follows an open, a save
# or a close, the folder); divide's untitled windows saved through Save As; the explorer's members and git's
# state refreshed after a save when the application has them; the Outline, the debugger and the language
# server stay out (an application, or turboframe.ui.lsp, extends the hooks); the commands in TurboFrame's
# range; TurboFrame's i18n.
"""The editors' application flows: File > New, Open, Save, Save as, Save all, closing, Search > Go to line.

``EditorMixin`` is part of the application (a ``DesktopApp``). It owns the editor windows
(``turboframe.ui.editor.EditorWindow``):

- **New** opens an untitled window (``NONAME00``, ``NONAME01``...); saving it asks for a name (Save as).
- **Open** reads a file safely (``turboframe.files.read_source``: not binary, UTF-8, not too large) into its
  window, or brings up the window that already has it.
- **Save** writes atomically (``turboframe.files.write_source``) and, when another program changed the file
  since it was read, asks before overwriting it. **Save as** asks before replacing a file, and refuses a file
  open in another window. **Save all** saves every window with changes.
- Closing a window with unsaved changes asks: Yes saves, No discards, Cancel keeps it open (the close icon
  goes through ``request_close``). ``close_all()`` does it for every editor, before the application exits.
- **Go to line** (``CM_GOTO_LINE``) moves the cursor of the active editor; ``goto_location(path, start, end)``
  opens a file and selects a range in it (Find in files' results, references, problems).

The application's parts are hooks with defaults: ``EDITOR_WINDOW`` (the window's class), ``editor_root()``
(the folder the titles are relative to), ``place_editor(window)``, ``after_open(window)``,
``after_save(window)`` and ``after_close(window)``. The ``after_*`` hooks, ``editor_changed`` and
``cursor_moved`` are cooperative: an override calls ``super()``, so other mixins (``turboframe.ui.git``,
``turboframe.ui.lsp``) hear them too. ``editor_command(command, info)`` runs the File commands and Go to line
for the application's ``run_command``.

``editors``, ``open_file`` and ``discard_editor`` are this mixin's whatever the order of the bases: the
explorer's (``turboframe.ui.explorer.ExplorerMixin``) and git's (``turboframe.ui.git.GitMixin``) defer to them.
"""

from __future__ import annotations

from pathlib import Path

from textual import work
from textual.widgets.text_area import Selection
from textual_vision.constants import Command
from textual_vision.window import Window

from turboframe import workspace
from turboframe.files import ChangedOnDisk, FileProblem, write_source
from turboframe.i18n import _
from turboframe.ui.desktop import FRAMEWORK_COMMANDS
from turboframe.ui.dialogs import FileDialog, GotoLineDialog, MessageBox, information
from turboframe.ui.editor import EditorWindow

__all__ = ["CM_GOTO_LINE", "EDITOR_COMMANDS", "save_changes", "overwrite_changed", "lf_location", "EditorMixin"]

CM_GOTO_LINE = FRAMEWORK_COMMANDS[38]
# what editor_command() runs: textual-vision's File commands and Go to line
EDITOR_COMMANDS = frozenset({Command.NEW, Command.OPEN, Command.SAVE, Command.SAVE_AS, Command.SAVE_ALL,
                             Command.CLOSE, CM_GOTO_LINE})


def save_changes(name: str) -> MessageBox:
    """Closing a window (or the application) with unsaved changes: Yes saves, No discards, Cancel keeps it."""
    return MessageBox(_('Unsaved changes'), _('{name} has been modified. Save it?').format(name=name),
                      [(_('~Y~es'), Command.YES, "yes"), (_('~N~o'), Command.NO, "no"),
                       (_('~C~ancel'), Command.CANCEL, "cancel")], width=56)


def overwrite_changed(name: str) -> MessageBox:
    """The file changed on disk since it was opened: replace it, or keep the disk's version."""
    return MessageBox(_('File changed on disk'),
                      _('{name} was changed by another program since it was opened.\n'
                        "Overwrite it with the editor's text?").format(name=name),
                      [(_('~O~verwrite'), Command.YES, "yes"), (_('Cancel'), Command.CANCEL, "cancel")], width=60)


def lf_location(text: str, offset: int) -> tuple[int, int]:
    """The (row, column) in ``text`` of an offset counted with ``\\n`` newlines: a file with ``\\r\\n`` newlines
    counts one character less per line than the editor's text."""
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    offset = max(0, min(offset, len(text)))
    row = text.count("\n", 0, offset)
    return row, offset - (text.rfind("\n", 0, offset) + 1)


class EditorMixin:
    """Open, save, save as, close, go to line and select, mixed into a ``DesktopApp``.

    Hooks (with defaults): ``EDITOR_WINDOW``, ``editor_root()``, ``place_editor(window)``, ``after_open(window)``,
    ``after_save(window)``, ``after_close(window)``; ``editor_changed(window)`` and ``cursor_moved(window)`` are
    the editor windows' own. The ``after_*`` hooks and the editor's two are cooperative (call ``super()``)."""

    EDITOR_WINDOW: type[EditorWindow] = EditorWindow
    untitled_count = 0  # the number of the next untitled window

    # ------------------------------------------------------------- hooks
    def editor_root(self) -> Path | None:
        """The folder the windows' titles are relative to: the application's ``folder`` by default."""
        return getattr(self, "folder", None)

    def place_editor(self, window: EditorWindow) -> None:
        """Put a new editor window on the desktop (an application places it, or tiles the editors)."""
        self.insert_window(window)  # type: ignore[attr-defined]

    def after_open(self, window: EditorWindow) -> None:
        """A new editor window is on the desktop (its file read, or untitled). Cooperative."""
        parent = getattr(super(), "after_open", None)
        if parent is not None:
            parent(window)

    def after_save(self, window: EditorWindow) -> None:
        """``window``'s text was written to ``window.path`` (maybe a new one: Save as). Cooperative."""
        parent = getattr(super(), "after_save", None)
        if parent is not None:
            parent(window)

    def after_close(self, window: EditorWindow) -> None:
        """``window`` was closed (its ``path`` still says which file it had). Cooperative."""
        parent = getattr(super(), "after_close", None)
        if parent is not None:
            parent(window)

    def editor_changed(self, window: EditorWindow) -> None:
        """An editor's text changed (``EditorWindow`` says so). Cooperative."""
        parent = getattr(super(), "editor_changed", None)
        if parent is not None:
            parent(window)

    def cursor_moved(self, window: EditorWindow) -> None:
        """An editor's cursor or selection moved (``EditorWindow`` says so). Cooperative."""
        parent = getattr(super(), "cursor_moved", None)
        if parent is not None:
            parent(window)

    # ------------------------------------------------------------- the windows
    def editors(self) -> list[EditorWindow]:
        """The editor windows, bottom to top."""
        return [w for w in self.windows() if isinstance(w, EditorWindow)]  # type: ignore[attr-defined]

    def editor_for(self, path: Path | None) -> EditorWindow | None:
        """The editor of ``path`` (resolved), if one has it open."""
        if path is None:
            return None
        return next((w for w in self.editors() if w.path == path), None)

    def active_editor(self) -> EditorWindow | None:
        """The active window when it is an editor, else the editor nearest the top (None without editors)."""
        window = self.active_window()  # type: ignore[attr-defined]
        if isinstance(window, EditorWindow):
            return window
        editors = self.editors()
        return editors[-1] if editors else None

    def _show_editor(self, window: EditorWindow) -> None:
        self.raise_window(window)  # type: ignore[attr-defined]
        # focused unless a window opened over it meanwhile (#60)
        self._focus_when_active(window, window.editor)  # type: ignore[attr-defined]

    def _update_status(self) -> None:
        update = getattr(self, "update_status", None)
        if update is not None:
            update()

    # ------------------------------------------------------------- File
    def new_file(self, text: str = "") -> EditorWindow:
        """An untitled window (``NONAME00``...) holding ``text``, which counts as unsaved."""
        window = self.EDITOR_WINDOW(None, root=self.editor_root(), untitled=self.untitled_count,
                                    number=self.free_number())  # type: ignore[attr-defined]
        self.untitled_count += 1
        if text:
            window.editor.load_text(text)
        self.place_editor(window)
        self.after_open(window)
        self._show_editor(window)
        return window

    async def open_file(self, path: Path) -> EditorWindow | None:
        """``path`` in its editor (opened if it is not), on top; None when it cannot be opened (said)."""
        path = workspace.path(path).resolve()
        window = self.editor_for(path)
        if window is None:
            try:
                source = self.EDITOR_WINDOW.read(path)  # as it is, or with \n newlines (EditorWindow.LF)
            except FileProblem as exc:
                await self.run_dialog(information(_('Open File'), str(exc)))  # type: ignore[attr-defined]
                return None
            window = self.EDITOR_WINDOW(source, root=self.editor_root(),
                                        number=self.free_number())  # type: ignore[attr-defined]
            self.place_editor(window)
            refresh = getattr(self, "refresh_git_state", None)
            if refresh is not None:
                refresh()  # its gutter marks
            self.after_open(window)
        self._show_editor(window)
        return window

    async def choose_and_open(self) -> EditorWindow | None:
        """File > Open: the file dialog, from the folder of the file being edited (or the open folder)."""
        editor = self.active_editor()
        start = (editor.path.parent if editor is not None and editor.path is not None
                 else self.editor_root() or workspace.start())
        dialog = FileDialog(_('Open File'), workspace.path(start))
        if await self.run_dialog(dialog) != Command.OK or dialog.chosen is None:  # type: ignore[attr-defined]
            return None
        return await self.open_file(dialog.chosen)

    async def save(self, window: EditorWindow, path: Path | None = None) -> bool:
        """Write the editor's text (to ``path``: Save as). An untitled window asks for a name. Asks before
        overwriting a file another program changed. False when nothing was written."""
        target = path or window.path
        if target is None:
            return await self.save_as(window)
        new_place = target != window.path
        text = window.editor.text
        newline = getattr(window, "newline", None)  # the file's own, for an LF window
        try:
            try:
                source = write_source(target, text, expected=None if new_place else window.stamp,
                                      overwrite=new_place, newline=newline)
            except ChangedOnDisk:
                if await self.run_dialog(overwrite_changed(target.name)) != Command.YES:  # type: ignore[attr-defined]
                    return False
                source = write_source(target, text, expected=window.stamp, overwrite=True, newline=newline)
        except FileProblem as exc:
            await self.run_dialog(information(_('Save'), str(exc)))  # type: ignore[attr-defined]
            return False
        window.saved(source)
        await self._others_follow_save(window, new_place)
        self.after_save(window)
        self.notify(_('Saved {name}').format(name=window.display_name), timeout=2)  # type: ignore[attr-defined]
        self._update_status()
        return True

    async def _others_follow_save(self, window: EditorWindow, new_place: bool) -> None:
        """The explorer's members and git's marks and windows, when the application has them."""
        finder = getattr(self, "explorer_window", None)
        explorer = finder() if finder is not None else None
        tree = getattr(explorer, "explorer_tree", None)
        if tree is not None and window.path is not None:
            tree.refresh_members(window.path)
            if new_place:
                await tree.reveal(window.path)
        refresh = getattr(self, "refresh_git_state", None)
        if refresh is not None:
            refresh()  # the explorer's marks, the border, the gutter (in the background)
        git_windows = getattr(self, "git_windows", None)
        for view in git_windows() if git_windows is not None else ():
            view.reload()

    async def save_as(self, window: EditorWindow) -> bool:
        """Save under a name the file dialog asks for: a file there is replaced only when the user says so, and
        never one open in another window."""
        if window.path is not None:
            start, name = window.path.parent, window.path.name
        else:
            start, name = workspace.path(self.editor_root() or workspace.start()), ""
        dialog = FileDialog(_('Save File As'), start, name=name, ok_label=_('~S~ave'))
        if await self.run_dialog(dialog) != Command.OK or dialog.chosen is None:  # type: ignore[attr-defined]
            return False
        target = dialog.chosen.resolve()
        if target != window.path and target.exists():
            box = MessageBox(_('Save As'), _('{name} exists. Replace it?').format(name=target.name),
                             [(_('~Y~es'), Command.YES, "yes"), (_('~N~o'), Command.NO, "no")])
            if await self.run_dialog(box) != Command.YES:  # type: ignore[attr-defined]
                return False
        if self.editor_for(target) not in (None, window):
            await self.run_dialog(information(_('Save As'), _('{name} is open in another window').format(
                name=target.name)))  # type: ignore[attr-defined]
            return False
        return await self.save(window, target)

    async def save_all(self) -> bool:
        """Save every window with unsaved changes; False when one was not saved (the rest are not tried)."""
        for window in self.editors():
            if window.dirty and not await self.save(window):
                return False
        return True

    def discard_editor(self, window: EditorWindow) -> None:
        """Close ``window`` without asking (its file was deleted or replaced, or its changes were declined)."""
        window.close()
        self.after_close(window)

    async def close_editor(self, window: EditorWindow) -> bool:
        """Close ``window``; with unsaved changes, ask first. False when the user kept it open."""
        if window.dirty:
            self.raise_window(window)  # type: ignore[attr-defined]
            answer = await self.run_dialog(save_changes(window.display_name))  # type: ignore[attr-defined]
            if answer not in (Command.YES, Command.NO):
                return False
            if answer == Command.YES and not await self.save(window):
                return False
        self.discard_editor(window)
        return True

    def request_close(self, window: Window) -> None:
        """The close icon of ``window`` (an editor asks about unsaved changes first)."""
        self._close_window(window)

    @work(group="editor-close")
    async def _close_window(self, window: Window) -> None:
        await self.close_window(window)

    async def close_window(self, window: Window) -> bool:
        """Close ``window``: an editor through ``close_editor``. False when it stays open."""
        if isinstance(window, EditorWindow):
            return await self.close_editor(window)
        window.close()
        return True

    async def close_all(self) -> bool:
        """Close every editor, asking about each one with unsaved changes (before the application exits).
        False when the user kept one open: the rest stay too."""
        for window in self.editors():
            if not await self.close_editor(window):
                return False
        return True

    # ------------------------------------------------------------- places
    async def goto_line(self, window: EditorWindow | None = None) -> None:
        """Search > Go to line: the dialog, then the cursor on that line of ``window`` (the active editor)."""
        window = window or self.active_editor()
        if window is None:
            return
        dialog = GotoLineDialog(window.editor.cursor_location[0] + 1)
        if await self.run_dialog(dialog) == Command.OK and dialog.line is not None:  # type: ignore[attr-defined]
            window.editor.go_to(dialog.line - 1)
            self.raise_window(window)  # type: ignore[attr-defined]
            window.editor.focus()

    def goto_location(self, path: Path | None, start: int, end: int | None = None) -> None:
        """Open ``path`` and select ``start`` to ``end``, offsets counted with ``\\n`` newlines (what Find in
        files' results, the references and the problems give)."""
        if path is not None:
            self._goto_location(workspace.path(path), start, end)

    @work(group="editor-open")
    async def _goto_location(self, path: Path, start: int, end: int | None) -> None:
        window = await self.open_file(path)
        if window is not None:
            self.select_in_lf(window, start, end)

    def _select(self, window: EditorWindow, first: tuple[int, int], last: tuple[int, int]) -> None:
        self.raise_window(window)  # type: ignore[attr-defined]
        editor = window.editor
        editor.selection = Selection(first, last)
        editor.call_after_refresh(editor.reveal_cursor)
        editor.focus()

    def select_in(self, window: EditorWindow, start: int, end: int | None = None) -> None:
        """Raise ``window`` and select ``start`` to ``end`` in it (offsets into its text)."""
        doc = window.editor.document
        self._select(window, doc.get_location_from_index(start),
                     doc.get_location_from_index(end if end is not None else start))

    def select_in_lf(self, window: EditorWindow, start: int, end: int | None = None) -> None:
        """``select_in`` for offsets counted with ``\\n`` newlines (``lf_location``)."""
        text = window.editor.text
        self._select(window, lf_location(text, start), lf_location(text, end if end is not None else start))

    # ------------------------------------------------------------- commands
    async def editor_command(self, command: int, info: object = None) -> bool:
        """Run one of ``EDITOR_COMMANDS`` (from a worker): ``info`` is a path for Open, a window for Close.
        False when the command is not one of them, or needs an editor and there is none."""
        if command == Command.NEW:
            self.new_file()
        elif command == Command.OPEN:
            if isinstance(info, Path | workspace.WorkspacePath):
                await self.open_file(info)
            else:
                await self.choose_and_open()
        elif command == Command.SAVE_ALL:
            await self.save_all()
        elif command == Command.CLOSE:
            target = info if isinstance(info, Window) else self.active_window()  # type: ignore[attr-defined]
            if target is None:
                return False
            await self.close_window(target)
        elif command not in EDITOR_COMMANDS:
            return False
        else:
            window = self.active_editor()
            if window is None:
                return False
            if command == Command.SAVE:
                await self.save(window)
            elif command == Command.SAVE_AS:
                await self.save_as(window)
            elif command == CM_GOTO_LINE:
                await self.goto_line(window)
        return True
