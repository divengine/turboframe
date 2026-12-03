# SPDX-License-Identifier: GPL-3.0-or-later
# Adapted from divengine/turbodoo, src/turbodoo/tui/lsp.py (Place, ReferencesWindow, ProblemsWindow, _lf_offset,
# reference_items, LspMixin, _collapse, signature_layout, completion_result),
# 7de5bc78b56da688133e04ee2d4700bcc15afea1 (the baseline), itself adapted from divide's at ecad7e0; and
# divengine/divide, src/divide/ui/lsp.py (lsp_settings, LspMixin's servers by language, its progress bar,
# lsp_status, completion_result's prefixes), 705453d2bf4dceed35bb7ccd3987052057042675;
# changes: divide's several servers, one session each, chosen per editor by a hook (lsp_server_for) from the
# application's ServerSpecs and its settings' store, with turbodoo's fixes (references, the problems window, go
# back, the pending-stop and exiting guards, lsp_restart, signature_layout's _collapse); the session's class, the
# folder, which editors and characters ask, the call test, the no-server message and the diagnostics' filter are
# hooks with defaults; divide's "$" and "\" prefixes are completion_result's normalize hook; a definition that
# spans lines selects the name in its first line (divide's); a file renamed by Save as is closed in the server;
# divide's ServersDialog, turbodoo's PythonSetupDialog, Odoo's and PHP's idioms stay in the applications; the
# commands in TurboFrame's range; TurboFrame's i18n.
"""A language server in the editor: its documents, diagnostics, completions, signatures, hovers, definitions,
references and problems.

``LspMixin`` is part of the application (a ``DesktopApp`` with ``turboframe.ui.editing.EditorMixin``). It
implements the hooks ``turboframe.ui.editor.CodeEditor`` looks for on the application (``lsp_complete``,
``lsp_document``, ``lsp_signature_changed``, ``lsp_go_to_definition``) and follows the editors
(``after_open``, ``editor_changed``, ``after_save``, ``after_close``):

- a server starts when the first file of its language opens (the status line's spinner says so) and learns of
  every change; its errors and warnings are drawn in the editor (``set_diagnostics``) and listed in the
  Problems window (``CM_LSP_PROBLEMS``);
- its completions fill the completion list as you type (or with Ctrl+Space), with the selected one's
  documentation beside it; a call's signature shows over the line while its arguments are typed;
- Symbol information (``CM_LSP_HOVER``) shows its hover under the cursor; Go to definition (``CM_LSP_DEFINITION``,
  or Ctrl+click) opens the definition; Find references (``CM_LSP_REFERENCES``) lists the uses in the References
  window; Go back (``CM_LSP_BACK``) returns to where the last jump started; ``CM_LSP_RESTART`` starts the
  servers again.

Several servers can run, one per ``ServerSpec`` (the application's ``LSP_SERVERS``, each with its
``language``); ``lsp_server_for(editor)`` says which one an editor's file goes to, and the settings' store
(``lsp_store``: ``load()`` and ``save(dict)``) can choose a server per language (``"lsp"``: language to a server's
name, ``"auto"`` or ``"off"``) and give a server's command (``"lsp_commands"``). The other hooks:
``lsp_session_class`` (an ``LspSession`` subclass), ``lsp_root(editor)``, ``lsp_wants(editor)``,
``lsp_trigger(editor, char)``, ``lsp_in_call(editor)``, ``lsp_quiet_here(editor, line)``,
``lsp_no_server_message(editor)``, ``lsp_diagnostics_filter(text, items)``, ``lsp_clean(text)``,
``lsp_normalize(name)`` and ``place_lsp_window(window)``. ``lsp_command(command, info)`` runs the commands for
the application's ``run_command``; ``lsp_shutdown()`` stops every server before the application exits.

The pure parts are exported: ``completion_result`` (a server's items as the completion list),
``signature_layout`` (a signature as the box shows it, its parameter marked), ``reference_items`` and the two
windows. It needs pygls (the ``lsp`` extra).
"""

from __future__ import annotations

import asyncio
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from lsprotocol import types
from textual import work

from turboframe.i18n import _, ngettext
from turboframe.lsp import clean_hover, from_snippet, plain_markup, to_offset
from turboframe.lsp.session import (
    Location, LspRequestFailed, LspSession, LspTimeout, ServerSpec, diagnostics_in, find_command,
)
from turboframe.ui.completion import CARET, Completion, CompletionResult, InfoPopup, signature_lines
from turboframe.ui.desktop import FRAMEWORK_COMMANDS
from turboframe.ui.dialogs import information, shown_path
from turboframe.ui.progress import bar_text
from turboframe.ui.windows import LocationsWindow, MessageItem

__all__ = ["CM_LSP_DEFINITION", "CM_LSP_REFERENCES", "CM_LSP_HOVER", "CM_LSP_BACK", "CM_LSP_PROBLEMS",
           "CM_LSP_RESTART", "LSP_COMMANDS", "AUTO", "OFF", "KIND", "Place", "ReferencesWindow", "ProblemsWindow",
           "lf_offset", "reference_items", "signature_layout", "completion_result", "LspMixin"]

CM_LSP_DEFINITION = FRAMEWORK_COMMANDS[42]
CM_LSP_REFERENCES = FRAMEWORK_COMMANDS[43]
CM_LSP_HOVER = FRAMEWORK_COMMANDS[44]
CM_LSP_BACK = FRAMEWORK_COMMANDS[45]
CM_LSP_PROBLEMS = FRAMEWORK_COMMANDS[46]
CM_LSP_RESTART = FRAMEWORK_COMMANDS[47]
LSP_COMMANDS = frozenset({CM_LSP_DEFINITION, CM_LSP_REFERENCES, CM_LSP_HOVER, CM_LSP_BACK, CM_LSP_PROBLEMS,
                          CM_LSP_RESTART})

AUTO = "auto"  # the settings' choice for a language: its first server found
OFF = "off"  # no server for the language

KIND = {k.value: k.name.lower() for k in types.CompletionItemKind}
_WORD = re.compile(r"\w*$")


@dataclass(frozen=True)
class Place:
    """Where the cursor was, for Go back."""

    path: Path
    row: int
    column: int


class ReferencesWindow(LocationsWindow):
    """Where a symbol is used, one row per place: Enter goes there (Go back comes back)."""

    def __init__(self, number: int = 0) -> None:
        super().__init__(_('References'), number=number)
        self.EMPTY = _('(no references)')  # translated when made, in the language of the moment
        self.HINT = _('Enter go to the place · Alt+Left back')

    def activate(self, index: int) -> None:
        remember = getattr(self.app, "remember_place", None)
        if remember is not None:
            remember()
        super().activate(index)


class ProblemsWindow(LocationsWindow):
    """The language servers' errors and warnings in the open files."""

    def __init__(self, number: int = 0) -> None:
        super().__init__(_('Problems'), number=number)
        self.EMPTY = _('(no problems in the open files)')
        self.HINT = _('Enter go to the problem')


def lf_offset(text: str, line: int, character: int) -> int:
    """A protocol position as an offset into ``text`` with ``\\n`` newlines (what ``goto_location`` takes)."""
    return to_offset(text.replace("\r\n", "\n").replace("\r", "\n"), line, character)


def reference_items(root: Path | None, found: list[Location], texts: dict[Path, str]) -> list[MessageItem]:
    """The heading, then a row per place: ``path:line: the line's text`` (``texts``: each file's text)."""
    count = len(found)
    files = len({place.path for place in found})
    rows = [MessageItem(ngettext("{n} reference", "{n} references", count).format(n=count) + " · "
                        + ngettext("{n} file", "{n} files", files).format(n=files))]
    for place in sorted(found, key=lambda p: (str(p.path), p.line, p.character)):
        text = texts.get(place.path, "")
        lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
        source = lines[place.line].strip() if place.line < len(lines) else ""
        shown = place.path
        if root is not None:
            try:
                shown = place.path.relative_to(root)
            except ValueError:
                shown = Path(shown_path(place.path))
        start = lf_offset(text, place.line, place.character)
        end = lf_offset(text, place.end_line, place.end_character) if place.end_line == place.line else start
        rows.append(MessageItem(f"{shown.as_posix()}:{place.line + 1}: {source}", place.path, start, end))
    return rows


def _collapse(raw: str) -> tuple[str, list[int]]:
    """``raw`` with its runs of white space made one space, and where each of its characters went."""
    out: list[str] = []
    where: list[int] = []
    for ch in raw:
        if ch.isspace():
            if out and out[-1] != " ":
                out.append(" ")
            where.append(len(out) - 1 if out else 0)
        else:
            where.append(len(out))
            out.append(ch)
    where.append(len(out))
    return "".join(out).strip(), where


def signature_layout(found: types.SignatureHelp | None, width: int, *,
                     clean: Callable[[str], str] = clean_hover):
    """``(lines, mark)`` for the signature box (``turboframe.ui.completion.signature_lines``), or None (not in
    a call). The label's white space is collapsed, and the active parameter's span follows it; ``clean`` makes
    the documentation text (``turboframe.lsp.clean_hover``)."""
    if found is None or not found.signatures:
        return None
    index = found.active_signature or 0
    sig = found.signatures[index if index < len(found.signatures) else 0]
    label, where = _collapse(sig.label)
    active = sig.active_parameter if sig.active_parameter is not None else found.active_parameter
    start = end = 0
    param_doc = ""
    params = list(sig.parameters or [])
    if active is not None and 0 <= active < len(params):
        param = params[active]
        if isinstance(param.label, str):
            name = " ".join(param.label.split())
            at = label.find("(") + 1  # after the opening parenthesis, and after the parameters before it
            for before in params[:active]:
                if isinstance(before.label, str):
                    found_at = label.find(" ".join(before.label.split()), at)
                    if found_at >= 0:
                        at = found_at + len(" ".join(before.label.split()))
            start = label.find(name, at)
            end = start + len(name) if start >= 0 else 0
            start = max(start, 0)
        else:
            a, b = (max(0, min(len(sig.label), n)) for n in param.label)
            start, end = where[a], where[b]
        param_doc = clean(plain_markup(param.documentation))
        if " ".join(param_doc.split()) in label:
            param_doc = ""  # it only repeats the parameter as the signature shows it
    doc = "\n".join(t for t in (param_doc, clean(plain_markup(sig.documentation))) if t)
    return signature_lines(label, start, end, doc, width)


_NAME = re.compile(r"[A-Za-z0-9_]*$")  # what a completion replaces by default: the name before the cursor


def completion_result(items: list[types.CompletionItem], text: str, offset: int, *, prefix: str | None = None,
                      normalize: Callable[[str], str] | None = None, limit: int = 200) -> CompletionResult:
    """The server's ``items`` as the completion list at ``offset`` in ``text``, filtered by what is typed.

    ``prefix`` is what the items replace (the name before the cursor by default); an item is kept when its
    name starts with it, case ignored, or when it does once both pass through ``normalize`` (a language's
    sigils: ``"$"``, a namespace's ``"\\"``). Snippets become text with the caret in place; the other edits that
    come with an item (an import line) are kept as offsets. At most ``limit`` items, in the server's order."""
    if prefix is None:
        prefix = _NAME.search(text[:offset]).group(0)  # type: ignore[union-attr]
    start = offset - len(prefix)
    key = prefix.lower()
    out: list[tuple[str, Completion]] = []
    for item in items:
        insert = item.insert_text or item.label
        edit = item.text_edit
        if edit is not None:
            insert = edit.new_text
            rng = getattr(edit, "range", None) or getattr(edit, "insert", None)
            if rng is not None:
                edit_start = to_offset(text, rng.start.line, rng.start.character)
                if edit_start < start:  # the server replaces more than the word: keep it
                    if text[edit_start:start] == insert[:start - edit_start]:
                        insert = insert[start - edit_start:]
        if item.insert_text_format == types.InsertTextFormat.Snippet:
            insert = from_snippet(insert, CARET)
        name = (item.filter_text or item.insert_text or item.label).lower()
        if key and not name.startswith(key) and not (
                normalize is not None and normalize(name).startswith(normalize(key))):
            continue
        detail = item.label_details.description if item.label_details and item.label_details.description else ""
        detail = detail or KIND.get(item.kind or 0, "")
        detail = " ".join(detail.split())[:40]
        extra = tuple(
            (to_offset(text, e.range.start.line, e.range.start.character),
             to_offset(text, e.range.end.line, e.range.end.character), e.new_text)
            for e in (item.additional_text_edits or ())
        )
        out.append((item.sort_text or item.label, Completion(item.label, insert, detail, extra=extra, data=item)))
    out.sort(key=lambda pair: pair[0])
    return CompletionResult(start, prefix, [c for _, c in out[:limit]], context="lsp")


@dataclass
class _State:
    """What the mixin keeps (in the application's ``__dict__``: a mixin has no ``__init__`` of its own)."""

    sessions: dict[str, LspSession] = field(default_factory=dict)  # server name -> running session
    starting: dict[str, asyncio.Future] = field(default_factory=dict)
    pending: dict[str, LspSession] = field(default_factory=dict)  # being started: stopped if a stop comes
    failed: dict[str, str] = field(default_factory=dict)  # server name -> why
    warned: set[str] = field(default_factory=set)  # languages told there is no server
    servers: dict[int, tuple[ServerSpec, list[str]] | None] = field(default_factory=dict)  # id(editor) -> server
    told: dict[int, tuple[str, Path]] = field(default_factory=dict)  # id(window) -> (server, path) it was told
    timers: dict[int, object] = field(default_factory=dict)
    completion_gen: dict[int, int] = field(default_factory=dict)
    completing: dict[int, object] = field(default_factory=dict)  # id(editor) -> its completion's worker
    signature_gen: dict[int, int] = field(default_factory=dict)
    doc_gen: dict[int, int] = field(default_factory=dict)
    docs: dict[int, list[str]] = field(default_factory=dict)  # id(server item) -> its documentation, laid out
    progress: dict[tuple[str, str], int] = field(default_factory=dict)  # (server, token) -> busy token
    back: list[Place] = field(default_factory=list)
    exiting: bool = False


class LspMixin:
    """Language servers in the editors, mixed into a ``DesktopApp`` with ``EditorMixin``.

    ``LSP_SERVERS`` are the servers the application knows; ``lsp_store`` keeps the user's choices; the hooks
    below have defaults. ``LSP_NAME`` is what a completion replaces (a regular expression ending in ``$``),
    ``LSP_SIGILS`` the characters a name may start with that are not part of it (``"$"``), ``LSP_TRIGGERS``
    the characters after which the list opens by itself (when the server says they trigger it)."""

    LSP_SERVERS: tuple[ServerSpec, ...] = ()
    lsp_store = None  # load() -> dict, save(dict): "lsp" (language -> server, AUTO, OFF), "lsp_commands"
    lsp_session_class: type[LspSession] = LspSession
    LSP_NAME = _NAME
    LSP_SIGILS = ""
    LSP_TRIGGERS = "."
    LSP_BAR = 10  # cells of the progress bar in the status line
    BACK_DEPTH = 50  # places Go back remembers
    SYNC_AFTER = 0.25  # seconds of quiet before the server hears of a change
    COMPLETION_TIMEOUT = 10.0  # seconds a completion waits for the server
    COMPLETION_RETRY = 10.0  # seconds of the one retry of an explicit completion that ran out of time

    @property
    def _ls(self) -> _State:
        state = self.__dict__.get("_lsp_state")
        if state is None:
            state = self.__dict__["_lsp_state"] = _State()
        return state

    @property
    def back_places(self) -> list[Place]:
        """Where Go back returns, the last one last."""
        return self._ls.back

    # ------------------------------------------------------------- hooks
    def lsp_settings(self) -> tuple[dict[str, str], dict[str, list[str]]]:
        """``(choice per language, command per server)`` from ``lsp_store`` (empty without one)."""
        data = self.lsp_store.load() if self.lsp_store is not None else {}
        choice = data.get("lsp") if isinstance(data.get("lsp"), dict) else {}
        commands = data.get("lsp_commands") if isinstance(data.get("lsp_commands"), dict) else {}
        return dict(choice), {k: list(v) for k, v in commands.items() if isinstance(v, list) and v}

    def lsp_root(self, editor) -> Path | None:
        """The folder a server of ``editor``'s file works in: the application's ``folder``, else the file's."""
        folder = getattr(self, "folder", None)
        if folder is not None:
            return Path(folder)
        return editor.path.parent if editor.path is not None else None

    def lsp_servers_for(self, language: str | None) -> list[ServerSpec]:
        """The servers of ``LSP_SERVERS`` for ``language``."""
        return [s for s in self.LSP_SERVERS if language and s.language == language]

    def lsp_server_for(self, editor) -> tuple[ServerSpec, list[str]] | None:
        """Which server ``editor``'s file goes to, and its command line; None: none. By default the settings'
        choice for its language (``AUTO``: the first of ``LSP_SERVERS`` whose command is found)."""
        language = editor.language
        root = self.lsp_root(editor)
        if not language or root is None:
            return None
        choice, commands = self.lsp_settings()
        wanted = choice.get(language, AUTO)
        if wanted == OFF:
            return None
        candidates = self.lsp_servers_for(language)
        if wanted != AUTO:
            candidates = [s for s in candidates if s.name == wanted]
        for server in candidates:
            command = find_command(server, root, commands.get(server.name))
            if command is not None:
                return server, command
        return None

    def lsp_make_session(self, server: ServerSpec, command: list[str], root: Path) -> LspSession:
        """A new session of ``server`` (``lsp_session_class``), its callbacks the mixin's."""
        name = server.name
        return self.lsp_session_class(
            server, command, root,
            on_diagnostics=lambda path, items: self._lsp_diagnostics(name, path, items),
            on_message=self._lsp_message,
            on_progress=lambda token, title, percentage=None: self._lsp_progress_changed(name, token, title,
                                                                                         percentage))

    def lsp_wants(self, editor) -> bool:
        """``editor``'s text goes to a server: a file (not untitled) in one of its ``SMART_LANGUAGES``."""
        return editor.path is not None and bool(getattr(editor, "intelligent", False))

    def lsp_trigger(self, editor, char: str) -> bool:
        """Typing ``char`` opens the completion list by itself: one of ``LSP_TRIGGERS`` that the server says
        triggers it."""
        if not char or char not in self.LSP_TRIGGERS:
            return False
        session = self.lsp_session(editor)
        return session is None or char in session.trigger_characters

    def lsp_in_call(self, editor) -> bool:
        """The cursor is still inside the call the server's signature is about (a language checks its
        parentheses); True by default: the server's word."""
        return True

    def lsp_quiet_here(self, editor, line: str) -> bool:
        """No list opens by itself here (``line``: the line up to the cursor; a comment or a string, where there
        are no names to complete); False by default."""
        return False

    def lsp_no_server_message(self, editor) -> str:
        """What the user is told (once per language) when no server serves ``editor``'s language."""
        language = editor.language or _('this file')
        names = ", ".join(s.name for s in self.lsp_servers_for(editor.language))
        if names:
            return _('No language server for {language}: install {names}').format(language=language, names=names)
        return _('No language server for {language}').format(language=language)

    def lsp_diagnostics_filter(self, text: str, items: list[types.Diagnostic]) -> list[types.Diagnostic]:
        """The diagnostics kept (``diagnostics_in``'s ``keep``): an application drops the idioms a static
        analyser misreads. All of them by default."""
        return items

    def lsp_clean(self, text: str) -> str:
        """A hover's or a documentation's text as the boxes show it: ``turboframe.lsp.clean_hover`` by default
        (an application also drops its language's open tags)."""
        return clean_hover(text)

    def lsp_normalize(self, name: str) -> str:
        """A name as completion compares it (``completion_result``'s ``normalize``): itself by default."""
        return name

    def place_lsp_window(self, window: LocationsWindow) -> None:
        """Put a new References or Problems window on the desktop (an application puts it along the bottom)."""
        self.insert_window(window)  # type: ignore[attr-defined]

    # ------------------------------------------------------------- the servers
    def _window_of(self, editor):
        return next((w for w in self.editors() if w.editor is editor), None)  # type: ignore[attr-defined]

    def _server_of(self, editor) -> tuple[ServerSpec, list[str]] | None:
        servers = self._ls.servers
        if id(editor) not in servers:
            servers[id(editor)] = self.lsp_server_for(editor)
        return servers[id(editor)]

    def lsp_session(self, editor=None) -> LspSession | None:
        """The running session of ``editor``'s server (without an editor: the first one running), or None."""
        if editor is None:
            return next((s for s in self._ls.sessions.values() if s.running), None)
        found = self._server_of(editor)
        session = self._ls.sessions.get(found[0].name) if found is not None else None
        return session if session is not None and session.running else None

    def _exiting(self) -> bool:
        return self._ls.exiting or bool(getattr(self, "exiting", False))

    def _update_status(self) -> None:
        update = getattr(self, "update_status", None)
        if update is not None:
            update()

    async def lsp_ensure(self, editor) -> LspSession | None:
        """The running session of ``editor``'s server, started if needed (None: no server, it failed, or the
        application is exiting)."""
        st = self._ls
        if self._exiting():
            return None  # a change still on its way must not start a server again
        found = self._server_of(editor)
        if found is None:
            language = editor.language or ""
            if language not in st.warned:
                st.warned.add(language)
                message = self.lsp_no_server_message(editor)
                self.notify(message, severity="warning", timeout=6)  # type: ignore[attr-defined]
                self._update_status()
            return None
        server, command = found
        name = server.name
        session = st.sessions.get(name)
        if session is not None and session.running:
            return session
        if name in st.failed:
            return None
        root = self.lsp_root(editor)
        if root is None:
            return None
        starting = st.starting.get(name)
        if starting is not None:
            return await asyncio.shield(starting)
        future: asyncio.Future = asyncio.get_running_loop().create_future()
        st.starting[name] = future
        session = self.lsp_make_session(server, command, root)
        st.pending[name] = session
        try:
            with self.busy(_('Starting {name}...').format(name=name)):  # type: ignore[attr-defined]
                ok = await session.start()
        finally:
            st.starting.pop(name, None)
        if st.pending.get(name) is not session:  # stopped while it started (a restart, the application exits)
            await session.stop()
            future.set_result(None)
            return None
        st.pending.pop(name, None)
        if ok:
            st.sessions[name] = session
            self.notify(_('{name} is ready').format(name=name), timeout=2)  # type: ignore[attr-defined]
        else:
            st.failed[name] = session.failed or _('it did not start')
            self.notify(_('Language server: {why}').format(why=st.failed[name]), severity="warning",
                        timeout=6)  # type: ignore[attr-defined]
            session = None
        future.set_result(session)
        if session is not None:
            for window in self.editors():  # type: ignore[attr-defined]
                same = self._server_of(window.editor)
                if same is not None and same[0].name == name and self.lsp_wants(window.editor):
                    self._tell(session, window)
        self._update_status()
        return session

    def _tell(self, session: LspSession, window) -> None:
        """``session`` learns ``window``'s text; a file it knew under another name (Save as) is closed there."""
        told = self._ls.told.get(id(window))
        name = session.server.name
        if told is not None and told != (name, window.path):
            old = self._ls.sessions.get(told[0])
            if old is not None and old.running:
                old.close(told[1])
        session.open(window.path, window.editor.text)
        self._ls.told[id(window)] = (name, window.path)

    async def lsp_stop(self, name: str | None = None) -> None:
        """Stop the server ``name`` (every one without a name): a restart, a folder changed, the exit. One still
        starting ends as soon as it can."""
        st = self._ls
        names = [name] if name is not None else sorted({*st.sessions, *st.pending})
        for key in [k for k in st.progress if k[0] in names]:
            self._lsp_progress_changed(key[0], key[1], None)
        stopping = []
        for each in names:
            session, pending = st.sessions.pop(each, None), st.pending.pop(each, None)
            stopping += [s for s in (pending, session) if s is not None]
            st.failed.pop(each, None)
        st.servers.clear()
        st.warned.clear()
        st.told = {k: v for k, v in st.told.items() if v[0] not in names}
        for window in self.editors():  # type: ignore[attr-defined]
            window.editor.set_diagnostics([])
        await asyncio.gather(*(s.stop() for s in stopping), return_exceptions=True)
        self._refresh_problems()

    async def lsp_restart(self) -> None:
        """Stop the servers and start them again for the editors that want one (new settings, a server stuck)."""
        await self.lsp_stop()
        for window in self.editors():  # type: ignore[attr-defined]
            if self.lsp_wants(window.editor):
                self.lsp_changed(window)
        self._update_status()

    async def lsp_shutdown(self) -> None:
        """The application exits: nothing starts a server again, and every one stops."""
        self._ls.exiting = True
        await self.lsp_stop()

    # ------------------------------------------------------------- documents
    def lsp_changed(self, window) -> None:
        """``window``'s text changed (or it opened): the server hears of it once the keys pause."""
        if not self.lsp_wants(window.editor):
            return
        timers = self._ls.timers
        timer = timers.pop(id(window), None)
        if timer is not None:
            timer.stop()  # type: ignore[attr-defined]
        timers[id(window)] = self.set_timer(  # type: ignore[attr-defined]
            self.SYNC_AFTER, lambda: self.lsp_sync(window))

    @work(group="lsp-sync")
    async def lsp_sync(self, window) -> None:
        self._ls.timers.pop(id(window), None)
        if not window.is_attached or window.path is None:
            return
        session = await self.lsp_ensure(window.editor)
        if session is not None and window.is_attached:
            self._tell(session, window)

    def lsp_saved(self, window) -> None:
        session = self.lsp_session(window.editor)
        if session is not None and window.path is not None:
            session.save(window.path)

    def lsp_closed(self, window) -> None:
        st = self._ls
        timer = st.timers.pop(id(window), None)
        if timer is not None:
            timer.stop()  # type: ignore[attr-defined]
        completing = st.completing.pop(id(window.editor), None)
        if completing is not None and completing.is_running:  # type: ignore[attr-defined]
            completing.cancel()  # type: ignore[attr-defined]
        told = st.told.pop(id(window), None)
        if told is not None:
            session = st.sessions.get(told[0])
            if session is not None and session.running:
                session.close(told[1])
        st.servers.pop(id(window.editor), None)
        self._refresh_problems()

    # the editor windows' events (EditorMixin's cooperative hooks)
    def after_open(self, window) -> None:
        parent = getattr(super(), "after_open", None)
        if parent is not None:
            parent(window)
        self.lsp_changed(window)  # the server learns of it (and starts with the first one)

    def editor_changed(self, window) -> None:
        parent = getattr(super(), "editor_changed", None)
        if parent is not None:
            parent(window)
        self.lsp_changed(window)

    def cursor_moved(self, window) -> None:
        parent = getattr(super(), "cursor_moved", None)
        if parent is not None:
            parent(window)
        if window.editor.diagnostics:
            self._update_status()  # the problem under the cursor, if any

    def after_save(self, window) -> None:
        parent = getattr(super(), "after_save", None)
        if parent is not None:
            parent(window)
        told = self._ls.told.get(id(window))
        if told is not None and told[1] != window.path:  # saved under another name: its language may change
            self._ls.servers.pop(id(window.editor), None)
            self.lsp_changed(window)
        self.lsp_saved(window)

    def after_close(self, window) -> None:
        parent = getattr(super(), "after_close", None)
        if parent is not None:
            parent(window)
        self.lsp_closed(window)

    def _lsp_diagnostics(self, name: str, path: Path, items: list[types.Diagnostic]) -> None:
        window = self.editor_for(path)  # type: ignore[attr-defined]
        if window is None:
            window = next((w for w in self.editors()  # type: ignore[attr-defined]
                           if w.path is not None and w.path.resolve() == path.resolve()), None)
        if window is None:
            return
        session = self._ls.sessions.get(name)
        text = session.texts.get(window.path, window.editor.text) if session is not None else window.editor.text
        if text != window.editor.text:
            return  # about an older text: the server will publish again
        window.editor.set_diagnostics(diagnostics_in(text, items, name, keep=self.lsp_diagnostics_filter))
        self._refresh_problems()
        self._update_status()

    def _lsp_progress_changed(self, server: str, token: str, title: str | None, percentage: int | None = None) -> None:
        """The server works on its own (indexing): the status line's spinner says so, with a bar when the
        server says how far it is."""
        status = getattr(self, "status_line", None)
        if not hasattr(status, "start_busy"):
            return
        key = (server, token)
        if title is not None:
            if percentage is None:
                label = f"{server}: {title}..."
            else:
                label = f"{server}: {title} {bar_text(self.LSP_BAR, percentage / 100).plain} {percentage}%"
            if key in self._ls.progress:
                status.relabel_busy(self._ls.progress[key], label)  # type: ignore[union-attr]
            else:
                self._ls.progress[key] = status.start_busy(label)  # type: ignore[union-attr]
        elif key in self._ls.progress:
            status.stop_busy(self._ls.progress.pop(key))  # type: ignore[union-attr]

    @property
    def lsp_working(self) -> bool:
        """A server is busy with work of its own (indexing)."""
        return bool(self._ls.progress)

    def _lsp_message(self, message: str) -> None:
        self.notify(message, severity="warning", timeout=4)  # type: ignore[attr-defined]

    # ------------------------------------------------------------- completion
    def lsp_complete(self, view, explicit: bool) -> None:
        """Ask the server for completions at the cursor of ``view`` (a ``CodeEditor``); shown when they come."""
        text = view.text
        offset = view._caret_index()
        if offset is None or not self.lsp_wants(view):
            view.hide_completion()
            return
        before = text[max(0, offset - 1):offset]
        prefix = self.LSP_NAME.search(text[:offset]).group(0)
        trigger = before if self.lsp_trigger(view, before) else None
        if not explicit and not trigger and not re.fullmatch(r"[A-Za-z_]\w*", prefix.lstrip(self.LSP_SIGILS)):
            view.hide_completion()
            return
        line = text[text.rfind("\n", 0, offset) + 1:offset]
        if not explicit and self.lsp_quiet_here(view, line):
            view.hide_completion()
            return
        st = self._ls
        gen = st.completion_gen[id(view)] = st.completion_gen.get(id(view), 0) + 1
        older = st.completing.pop(id(view), None)
        if older is not None and older.is_running:  # type: ignore[attr-defined]
            older.cancel()  # type: ignore[attr-defined]  # superseded: cancelled in the server too
        st.completing[id(view)] = self._lsp_completion(view, text, offset, prefix, trigger, explicit, gen)

    @work(group="lsp-completion")
    async def _lsp_completion(self, view, text: str, offset: int, prefix: str, trigger: str | None, explicit: bool,
                              gen: int) -> None:
        """One completion of ``view``: the only one in flight for it (a newer one cancels it, in the server too).
        No answer is not an empty answer: an explicit request out of time is asked once more while nothing changed
        (the same document version, text and offset), then the user is told; an automatic one shows nothing."""
        session = await self.lsp_ensure(view)
        path = view.path
        if session is None or path is None:
            if explicit and session is None:
                self.notify(self.lsp_status(view), timeout=3)  # type: ignore[attr-defined]
            return
        session.open(path, text)  # the text the cursor is in
        version = session.versions.get(path)

        def unchanged() -> bool:
            return (self._ls.completion_gen.get(id(view)) == gen and view.text == text
                    and view._caret_index() == offset and session.versions.get(path) == version)

        try:
            try:
                items, _incomplete = await session.complete(path, offset, trigger, timeout=self.COMPLETION_TIMEOUT)
            except LspTimeout:
                if not (explicit and unchanged()):
                    raise
                items, _incomplete = await session.complete(path, offset, trigger, timeout=self.COMPLETION_RETRY)
        except LspTimeout:
            if explicit and unchanged():
                self._lsp_message(_('{name} did not answer in time: no completion').format(
                    name=session.server.name))
            return
        except LspRequestFailed as exc:
            if explicit and unchanged():
                self._lsp_message(_('{name} could not complete: {why}').format(name=session.server.name, why=exc))
            return
        if not unchanged():
            return  # typed meanwhile: a newer question is on its way
        view.show_completion(completion_result(items, text, offset, prefix=prefix, normalize=self.lsp_normalize),
                             explicit)

    # ------------------------------------------------------------- signature, documentation
    def lsp_signature_changed(self, view) -> None:
        """Typed in a call (``(`` or ``,``), or moved while its signature shows: ask again."""
        session = self.lsp_session(view)
        offset = view._caret_index()
        if session is None or view.path is None or offset is None:
            view.hide_signature()
            return
        before = view.text[max(0, offset - 1):offset]
        if not view.signature_shown and before not in [c for c in session.signature_characters if c in "(,"]:
            return
        st = self._ls
        gen = st.signature_gen[id(view)] = st.signature_gen.get(id(view), 0) + 1
        self._lsp_signature(view, session, view.text, offset, gen)

    @work(group="lsp-signature")
    async def _lsp_signature(self, view, session: LspSession, text: str, offset: int, gen: int) -> None:
        session.open(view.path, text)
        found = await session.signature(view.path, offset)
        if self._ls.signature_gen.get(id(view)) != gen or view.text != text or view._caret_index() != offset:
            return
        if not self.lsp_in_call(view):
            found = None  # the call is closed, whatever the server says
        width = max(30, min(100, self.screen.size.width - 8))  # type: ignore[attr-defined]
        laid = signature_layout(found, width, clean=self.lsp_clean)
        if laid is None:
            view.hide_signature()
        else:
            view.show_signature(*laid)

    def lsp_document(self, view, item: Completion) -> None:
        """The documentation of the selected completion, beside the list."""
        laid = self._ls.docs.get(id(item.data))
        if laid is not None:
            view.show_doc(laid)
            return
        view.hide_doc()
        st = self._ls
        gen = st.doc_gen[id(view)] = st.doc_gen.get(id(view), 0) + 1
        self._lsp_document(view, item, gen)

    @work(group="lsp-doc")
    async def _lsp_document(self, view, item: Completion, gen: int) -> None:
        await asyncio.sleep(0.15)  # scrolling through the list: only where it stops
        session = self.lsp_session(view)
        if session is None or self._ls.doc_gen.get(id(view)) != gen:
            return
        resolved = await session.resolve(item.data)  # type: ignore[arg-type]
        text = self.lsp_clean(plain_markup(resolved.documentation))
        if resolved.detail and resolved.detail != item.label:
            text = f"{resolved.detail}\n\n{text}" if text else resolved.detail
        laid = InfoPopup.wrap(text, 60, 12) if text else []
        if len(self._ls.docs) > 500:
            self._ls.docs.clear()
        self._ls.docs[id(item.data)] = laid
        selected = view._popup.selected if view._popup is not None and view.completing else None
        if self._ls.doc_gen.get(id(view)) == gen and selected is item:
            view.show_doc(laid)

    # ------------------------------------------------------------- hover, definition, references
    async def _asked(self, window):
        """The session and the cursor's offset, the server up to date with the text (None: no server, said)."""
        if window is None or not self.lsp_wants(window.editor):
            return None, 0
        session = await self.lsp_ensure(window.editor)
        if session is None:
            box = information(_('Language server'), self.lsp_status(window.editor))
            await self.run_dialog(box)  # type: ignore[attr-defined]
            return None, 0
        self._tell(session, window)
        editor = window.editor
        return session, editor.document.get_index_from_location(editor.selection.end)

    async def lsp_hover(self, window) -> None:
        """Symbol information: what the server knows about the name under the cursor, in a box under it."""
        session, offset = await self._asked(window)
        if session is None:
            return
        with self.busy(_('Asking {name}...').format(name=session.server.name)):  # type: ignore[attr-defined]
            hover = await session.hover(window.path, offset)
        text = self.lsp_clean(plain_markup(hover.contents) if hover else "")
        if not text:
            word = _WORD.search(window.editor.text[:offset]).group(0)  # type: ignore[union-attr]
            self.notify(_('{name} knows nothing about {this}').format(  # type: ignore[attr-defined]
                name=session.server.name, this=word or _('this')), timeout=2)
            return
        width = max(30, min(80, self.screen.size.width - 8))  # type: ignore[attr-defined]
        window.editor.show_hover(InfoPopup.wrap(text, width, 16))

    def lsp_go_to_definition(self, view) -> None:
        """Ctrl+click in an editor: Go to definition."""
        window = self._window_of(view)
        if window is not None:
            self._definition_worker(window)

    @work(group="lsp-jump")
    async def _definition_worker(self, window) -> None:
        await self.lsp_definition(window)

    async def lsp_definition(self, window) -> None:
        """Go to definition: where the server says the name under the cursor is defined (Go back returns)."""
        session, offset = await self._asked(window)
        if session is None:
            return
        with self.busy(_('Asking {name}...').format(name=session.server.name)):  # type: ignore[attr-defined]
            found = await session.definition(window.path, offset)
        if not found:
            self.notify(_('{name} does not know where this is defined').format(  # type: ignore[attr-defined]
                name=session.server.name), timeout=3)
            return
        text = window.editor.text
        word = (_WORD.search(text[:offset]).group(0)  # type: ignore[union-attr]
                + re.match(r"\w*", text[offset:]).group(0))  # type: ignore[union-attr]
        place = found[0]
        self.remember_place(window)
        target = await self.open_file(place.path)  # type: ignore[attr-defined]
        if target is None:
            return
        text = target.editor.text
        start = to_offset(text, place.line, place.character)
        if place.end_line == place.line:
            end = to_offset(text, place.end_line, place.end_character)
        else:  # the whole declaration ("class Shop {"): the name in its first line
            line_end = text.find("\n", start)
            line = text[start:line_end if line_end >= 0 else len(text)]
            m = re.search(rf"(?<!\w){re.escape(word)}(?!\w)", line) if word else None
            start, end = (start + m.start(), start + m.end()) if m is not None else (start, start)
        self.select_in(target, start, end)  # type: ignore[attr-defined]

    async def lsp_references(self, window) -> None:
        """Find references: every use of the name under the cursor, in the References window."""
        session, offset = await self._asked(window)
        if session is None:
            return
        with self.busy(_('Looking for references...')):  # type: ignore[attr-defined]
            found = await session.references(window.path, offset)
        if found is None:
            await self.run_dialog(information(_('References'), _('{name} did not answer in time').format(
                name=session.server.name)))  # type: ignore[attr-defined]
            return
        texts = await asyncio.to_thread(self._texts_of, {place.path for place in found},
                                        {w.path: w.editor.text for w in self.editors()})  # type: ignore[attr-defined]
        windows = self.windows()  # type: ignore[attr-defined]
        results = next((w for w in windows if isinstance(w, ReferencesWindow)), None)
        if results is None:
            results = ReferencesWindow(number=self.free_number())  # type: ignore[attr-defined]
            self.place_lsp_window(results)
        results.show(reference_items(self.lsp_root(window.editor), found, texts))
        self.raise_window(results)  # type: ignore[attr-defined]
        self.call_after_refresh(results.list.focus)  # type: ignore[attr-defined]

    @staticmethod
    def _texts_of(paths: set[Path], edited: dict) -> dict[Path, str]:
        """Each file's text: the editor's when it is open (unsaved changes included), else the disk's."""
        texts: dict[Path, str] = {}
        for path in paths:
            if path in edited:
                texts[path] = edited[path]
                continue
            try:
                texts[path] = path.read_text(encoding="utf-8", errors="replace")
            except OSError:
                texts[path] = ""
        return texts

    # ------------------------------------------------------------- going back
    def remember_place(self, window=None) -> None:
        """Where the cursor is, for Go back."""
        window = window or self.active_editor()  # type: ignore[attr-defined]
        if window is None or window.path is None:
            return
        row, column = window.editor.cursor_location
        place = Place(window.path, row, column)
        back = self._ls.back
        if not back or back[-1] != place:
            back.append(place)
            del back[:-self.BACK_DEPTH]

    async def go_back(self) -> None:
        """Go back: to where the last Go to definition, or reference, was taken."""
        back = self._ls.back
        while back:
            place = back.pop()
            window = await self.open_file(place.path)  # type: ignore[attr-defined]
            if window is not None:
                window.editor.go_to(place.row, place.column)
                window.editor.focus()
                return
        self.notify(_('No place to go back to'), timeout=2)  # type: ignore[attr-defined]

    # ------------------------------------------------------------- problems
    def problems_window(self) -> ProblemsWindow | None:
        return next((w for w in self.windows() if isinstance(w, ProblemsWindow)), None)  # type: ignore[attr-defined]

    def problem_items(self) -> list[MessageItem]:
        """A row per diagnostic of the open editors: ``name:line:column: severity: message``."""
        rows = []
        for window in self.editors():  # type: ignore[attr-defined]
            text = window.editor.text
            for d in sorted(window.editor.diagnostics, key=lambda d: d.start):
                lf = text[:d.start].replace("\r\n", "\n").replace("\r", "\n")
                rows.append(MessageItem(f"{window.display_name}:{d.line + 1}:{d.column + 1}: {d.severity}: "
                                        f"{' '.join(d.message.split())}", window.path, len(lf),
                                        len(lf) + d.end - d.start))
        return rows

    def show_problems(self) -> ProblemsWindow:
        """The Problems window, opened if it is not, on top."""
        window = self.problems_window()
        if window is None:
            window = ProblemsWindow(number=self.free_number())  # type: ignore[attr-defined]
            self.place_lsp_window(window)
        window.show(self.problem_items())
        self.raise_window(window)  # type: ignore[attr-defined]
        self.call_after_refresh(window.list.focus)  # type: ignore[attr-defined]
        return window

    def _refresh_problems(self) -> None:
        window = self.problems_window()
        if window is not None:
            window.show(self.problem_items())

    # ------------------------------------------------------------- status, commands
    def lsp_status(self, editor=None) -> str:
        """For the status line and messages: ``editor``'s server (the active editor's), or why there is none."""
        if editor is None:
            window = self.active_editor()  # type: ignore[attr-defined]
            editor = window.editor if window is not None else None
        if editor is None:
            session = self.lsp_session()
            return session.server.name if session is not None else ""
        found = self._server_of(editor)
        if found is None:
            return self.lsp_no_server_message(editor)
        name = found[0].name
        if name in self._ls.failed:
            return _('{name} failed: {why}').format(name=name, why=self._ls.failed[name])
        if name in self._ls.starting:
            return _('{name} is starting...').format(name=name)
        return name

    async def lsp_command(self, command: int, info: object = None) -> bool:
        """Run one of ``LSP_COMMANDS`` (from a worker): ``info`` may be the editor window. False for another
        command, or one that needs an editor when there is none."""
        window = info if info is not None and hasattr(info, "editor") else None
        window = window or self.active_editor()  # type: ignore[attr-defined]
        if command == CM_LSP_RESTART:
            await self.lsp_restart()
        elif command == CM_LSP_PROBLEMS:
            self.show_problems()
        elif command == CM_LSP_BACK:
            await self.go_back()
        elif command not in LSP_COMMANDS or window is None:
            return False
        elif command == CM_LSP_DEFINITION:
            await self.lsp_definition(window)
        elif command == CM_LSP_REFERENCES:
            await self.lsp_references(window)
        elif command == CM_LSP_HOVER:
            await self.lsp_hover(window)
        return True
