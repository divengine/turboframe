# SPDX-License-Identifier: GPL-3.0-or-later
# Adapted from divengine/turbodoo, src/turbodoo/tui/app.py (_initial_query, search_dialog, _select, search,
# _replace, the Find, Replace and Search again commands of run_command),
# d3e92f8d8683ce493726d0947dcc60ef7f07119b (the baseline), itself adapted from divide's; and divengine/divide,
# src/divide/app.py (the same functions), bdb5697d5c0a11f6ea02786bf2dd50faddd160d7;
# changes: one mixin; the editor searched is a hook (the active editor by default); the text and the options
# are search_text and search_options, which Find in files shares (divide's search_query); turbodoo's wording,
# wrap-around (find_wrapping), raise and focus; the commands in TurboFrame's range; TurboFrame's i18n.
"""Search > Find, Replace and Search again, in the text of the editor being edited.

``SearchMixin`` is part of the application (a ``DesktopApp``):

- **Find** (``CM_FIND``) opens the Find dialog (``turboframe.ui.dialogs.SearchDialog``) with the selection, or
  the word under the cursor, or the last text; OK selects the next match (the previous one, backward), from the
  cursor or from the scope's edge (Entire scope), wrapping around the text's end (the status says so).
- **Replace** (``CM_REPLACE``) replaces the next match; **Change all** every one, as one edit that a single Undo
  restores, or one at a time asking (Prompt on replace: Yes, No, All, Cancel; ``replace_prompt``).
- **Search again** (``CM_SEARCH_AGAIN``) repeats the last Find or Replace from the cursor (the dialog when
  nothing was searched yet).

The text and the options are kept in ``search_text`` and ``search_options``, the attributes
``turboframe.ui.findfiles.FindInFilesMixin`` keeps, so both share them; the replacement in
``search_replacement``. The search itself is ``turboframe.search``. ``search_target()`` is the hook that says
which editor window is searched (the active editor); ``search_command(command)`` runs the three commands for
the application's ``run_command``.
"""

from __future__ import annotations

import re

from textual.widgets.text_area import Selection
from textual_vision.constants import Command

from turboframe.i18n import _
from turboframe.search import SearchError, SearchOptions, compile_pattern, expand, find, find_wrapping, replace_all
from turboframe.ui.desktop import FRAMEWORK_COMMANDS
from turboframe.ui.dialogs import CM_CHANGE_ALL, SearchDialog, information, replace_prompt

__all__ = ["CM_FIND", "CM_REPLACE", "CM_SEARCH_AGAIN", "SEARCH_COMMANDS", "initial_query", "SearchMixin"]

CM_FIND = FRAMEWORK_COMMANDS[39]
CM_REPLACE = FRAMEWORK_COMMANDS[40]
CM_SEARCH_AGAIN = FRAMEWORK_COMMANDS[41]
SEARCH_COMMANDS = frozenset({CM_FIND, CM_REPLACE, CM_SEARCH_AGAIN})


def initial_query(editor, last: str) -> str:
    """What the Find dialog starts with: the selection when it is on one line, else the word under the
    cursor, else ``last``."""
    selected = editor.selected_text
    if selected and "\n" not in selected:
        return selected
    row, col = editor.cursor_location
    for m in re.finditer(r"\w+", editor.document.get_line(row)):
        if m.start() <= col <= m.end():
            return m.group()
    return last


class SearchMixin:
    """Find, Replace and Search again over an editor window's ``editor`` (a ``TextArea``), mixed into a
    ``DesktopApp``: ``await self.find()`` (``replace()``, ``search_again()``) from a worker."""

    search_text: str = ""
    search_options: SearchOptions = SearchOptions()
    search_replacement: str = ""
    last_search: str = "find"  # what Search again repeats: "find" or "replace"

    # ------------------------------------------------------------- hooks
    def search_target(self):
        """The editor window searched: the application's ``active_editor()`` when it has one, else the active
        window when it has an ``editor``."""
        active = getattr(self, "active_editor", None)
        if active is not None:
            return active()
        window = self.active_window()  # type: ignore[attr-defined]
        return window if getattr(window, "editor", None) is not None else None

    # ------------------------------------------------------------- the commands
    async def find(self, window=None) -> None:
        """Search > Find."""
        window = window or self.search_target()
        if window is not None:
            await self.search_dialog(window, replace=False)

    async def replace(self, window=None) -> None:
        """Search > Replace."""
        window = window or self.search_target()
        if window is not None:
            await self.search_dialog(window, replace=True)

    async def search_again(self, window=None) -> None:
        """Search > Search again: the last Find or Replace from the cursor (the Find dialog before any)."""
        window = window or self.search_target()
        if window is None:
            return
        if not self.search_text:
            await self.search_dialog(window, replace=False)
        else:
            await self.search(window, first=False)

    async def search_command(self, command: int) -> bool:
        """Run one of ``SEARCH_COMMANDS`` (from a worker); False for another command."""
        if command == CM_FIND:
            await self.find()
        elif command == CM_REPLACE:
            await self.replace()
        elif command == CM_SEARCH_AGAIN:
            await self.search_again()
        else:
            return False
        return True

    # ------------------------------------------------------------- the search
    async def search_dialog(self, window, *, replace: bool) -> None:
        dialog = SearchDialog(replace=replace, query=initial_query(window.editor, self.search_text),
                              replacement=self.search_replacement, options=self.search_options)
        result = await self.run_dialog(dialog)  # type: ignore[attr-defined]
        if result not in (Command.OK, CM_CHANGE_ALL):
            return
        self.search_text, self.search_options = dialog.search_text, dialog.options
        if replace:
            self.search_replacement = dialog.replacement
        self.last_search = "replace" if replace else "find"
        await self.search(window, first=True, change_all=result == CM_CHANGE_ALL)

    @staticmethod
    def _select_match(editor, start: int, end: int) -> None:
        doc = editor.document
        editor.selection = Selection(doc.get_location_from_index(start), doc.get_location_from_index(end))
        editor.call_after_refresh(editor.reveal_cursor)

    async def search(self, window, *, first: bool, change_all: bool = False) -> None:
        """Run the stored find or replace from the cursor (or the scope's edge on the first run)."""
        editor, opts = window.editor, self.search_options
        try:
            pattern = compile_pattern(self.search_text, opts)
        except SearchError as exc:
            await self.run_dialog(information(_('Find'), str(exc)))  # type: ignore[attr-defined]
            return
        doc, text = editor.document, editor.text
        if first and opts.entire_scope:
            pos = len(text) if opts.backward else 0
        else:
            sel_start, sel_end = sorted((editor.selection.start, editor.selection.end))
            pos = doc.get_index_from_location(sel_start if opts.backward else sel_end)
        wrapped = False
        try:
            if self.last_search == "replace":
                count, found = await self._replace(editor, pattern, pos, change_all)
            else:
                m, wrapped = find_wrapping(text, pattern, pos, backward=opts.backward)
                found, count = m is not None, 0
                if m:
                    self._select_match(editor, m.start(), m.end())
        except SearchError as exc:
            await self.run_dialog(information(_('Find'), str(exc)))  # type: ignore[attr-defined]
            return
        self.raise_window(window)  # type: ignore[attr-defined]
        editor.focus()
        if not found:
            await self.run_dialog(information(_('Find'), _('Search string not found: {text}').format(
                text=self.search_text)))  # type: ignore[attr-defined]
        elif count > 1:
            self.notify(_('{count} occurrences replaced').format(count=count), timeout=2)  # type: ignore[attr-defined]
        elif wrapped:
            self.notify(_('Search wrapped around'), timeout=2)  # type: ignore[attr-defined]

    async def _replace(self, editor, pattern: re.Pattern[str], pos: int, change_all: bool) -> tuple[int, bool]:
        """Replace one occurrence, or all of them with ``change_all``. Returns (replaced, found)."""
        opts, repl, doc = self.search_options, self.search_replacement, editor.document
        loc = doc.get_location_from_index
        if change_all and not opts.prompt:
            # One edit, so a single undo restores everything.
            text = editor.text
            if opts.backward:
                new, count = replace_all(text[:pos], pattern, repl, opts)
                if count:
                    editor.replace(new, (0, 0), loc(pos), maintain_selection_offset=False)
            else:
                new, count = replace_all(text, pattern, repl, opts, start=pos)
                if count:
                    editor.replace(new[pos:], loc(pos), doc.end, maintain_selection_offset=False)
            return count, count > 0
        count, found, ask = 0, False, opts.prompt
        while (m := find(editor.text, pattern, pos, backward=opts.backward)) is not None:
            found = True
            self._select_match(editor, m.start(), m.end())
            if ask:
                answer = await self.run_dialog(replace_prompt())  # type: ignore[attr-defined]
                if answer == Command.CANCEL:
                    break
                if answer == CM_CHANGE_ALL:
                    ask, change_all = False, True
                elif answer == Command.NO:
                    pos = m.start() if opts.backward else m.end()
                    if change_all:
                        continue
                    break
            new = expand(m, repl, opts)
            result = editor.replace(new, loc(m.start()), loc(m.end()), maintain_selection_offset=False)
            editor.selection = Selection(loc(m.start()), result.end_location)
            count += 1
            pos = m.start() if opts.backward else m.start() + len(new)
            if not change_all:
                break
        return count, found
