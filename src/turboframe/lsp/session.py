# SPDX-License-Identifier: GPL-3.0-or-later
# Adapted from divengine/turbodoo, src/turbodoo/services/lsp.py (ServerSpec, section_of, ServerDiagnostic,
# Location, uri_of, _locations, LspSession, diagnostics_in, temp_root, _alive, _alive_windows, server_temp_dir),
# a8fc86ffca3ad67eac3e3afeee0e7173142a61cd; and divengine/divide, src/divide/lsp/client.py (the same session,
# with initialization options and translated failures) and src/divide/lsp/__init__.py (ServerSpec,
# find_command), 705453d2bf4dceed35bb7ccd3987052057042675;
# changes: the application's parts are class attributes and hooks (CLIENT_NAME, CLIENT_VERSION, APP_NAME,
# settings(), prepare(temp)); ServerSpec has both apps' fields; find_command takes folders to look in and
# leaves .phar handling to the application; diagnostics_in takes a filter (keep); TurboFrame's i18n.
"""A language server's session: the Language Server Protocol, on pygls's client.

``LspSession`` starts the server, says hello (initialize), keeps it informed
of the documents open in the editor (open, change, save, close: the whole
text each time) and asks it for completions, hovers, signatures,
definitions and references. What the server publishes on its own
(diagnostics, messages, progress) goes to callbacks. The server never
prompts: its questions are answered as dismissed.

The server runs in a process group of its own and is tracked by
``turboframe.process``: it ends with the application, and its own children
(node, for pyright) with it. A ``stop()`` that comes while ``start()`` is
still making the process ends that process too, and so does cancelling
``start()``.

Each server gets a temporary directory of its own (``TMPDIR``, ``TEMP``,
``TMP``), on disk under the user's cache, removed when it stops; those of
applications no longer running are removed when the next server starts.

An application describes its servers with ``ServerSpec`` and finds their
command with ``find_command``; it subclasses ``LspSession`` to name itself
(``CLIENT_NAME``, ``CLIENT_VERSION``, ``APP_NAME``) and, if its servers ask,
to answer their settings (``settings()``) or to prepare their files
(``prepare(temp)``).

It needs pygls, which comes with the ``lsp`` extra:
``pip install "turboframe[lsp] @ git+..."``.
"""

from __future__ import annotations

import asyncio
import logging
import os
import shutil
import sys
import tempfile
import uuid
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from pathlib import Path

from lsprotocol import types
from pygls.lsp.client import BaseLanguageClient
from pygls.uris import from_fs_path, to_fs_path

from turboframe import __version__, hosting
from turboframe import process as children
from turboframe.i18n import _
from turboframe.lsp import line_starts, to_offset, to_position

__all__ = ["ServerSpec", "find_command", "section_of", "ServerDiagnostic", "Location", "uri_of", "locations",
           "LspSession", "LspNoAnswer", "LspTimeout", "LspRequestFailed", "diagnostics_in", "temp_root",
           "server_temp_dir"]


class LspNoAnswer(Exception):
    """A request got no answer to use: ``LspTimeout`` or ``LspRequestFailed``. Not an empty answer."""


class LspTimeout(LspNoAnswer):
    """The server did not answer in time; the request was cancelled in the server (``$/cancelRequest``)."""


class LspRequestFailed(LspNoAnswer):
    """The server answered with an error, or the request could not be sent."""

logging.getLogger("pygls").setLevel(logging.CRITICAL)  # the servers' quirks are not the application's errors


# ------------------------------------------------------------------ servers
@dataclass(frozen=True)
class ServerSpec:
    """A language server an application knows: its name, its command (the program is looked for), and what
    the application says about it."""

    name: str
    command: tuple[str, ...]
    language: str = ""  # the application's name for the language it serves
    section: str = ""  # the server's own settings section (workspace/configuration)
    url: str = ""
    project_bins: tuple[str, ...] = ()  # where a project may carry it, relative to its root
    init_options: dict = field(default_factory=dict, hash=False)  # initializationOptions


def _executable(folder: Path, name: str) -> Path | None:
    for candidate in (folder / name, folder / f"{name}.exe", folder / f"{name}.cmd"):
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return candidate
    return None


def find_command(server: ServerSpec, root: Path, override: list[str] | None = None, *,
                 folders: Iterable[Path] = ()) -> list[str] | None:
    """The command line of ``server``: the user's (``override``), else the project's copy
    (``project_bins``), else one in ``folders`` (an environment's ``bin``), else the PATH's. None when
    there is none, and in a hosted session (as if none were installed: a language server works on the
    computer's paths, and a hosted session's editors on the workspace's)."""
    if hosting.current_or_refused() is not None:
        return None
    if override:
        program, rest = override[0], list(override[1:]) or list(server.command[1:])
        found = program if Path(program).is_file() else shutil.which(program)
        return [found, *rest] if found else None
    for rel in server.project_bins:
        candidate = root / rel
        if candidate.is_file():
            return [str(candidate), *server.command[1:]]
    for folder in folders:
        candidate = _executable(Path(folder), server.command[0])
        if candidate is not None:
            return [str(candidate), *server.command[1:]]
    found = shutil.which(server.command[0])
    return [found, *server.command[1:]] if found else None


def section_of(settings: dict, section: str | None):
    """The part of ``settings`` a ``workspace/configuration`` item asks for (``"python.analysis"``); None
    when there is none."""
    value = settings
    for part in (section or "").split("."):
        if not part:
            continue
        value = value.get(part) if isinstance(value, dict) else None
        if value is None:
            return None
    return value


# ------------------------------------------------------------------ answers
@dataclass
class ServerDiagnostic:
    """A diagnostic as text offsets: ``start``, ``end``, ``severity`` ("error" or "warning") and its message,
    with the 0-based line and column where it starts."""

    start: int
    end: int
    severity: str
    message: str
    line: int = 0
    column: int = 0


@dataclass
class Location:
    """A place the server points to; columns in UTF-16, as the protocol counts them (``to_offset`` converts
    them once the file is read)."""

    path: Path
    line: int
    character: int
    end_line: int = -1
    end_character: int = 0


def uri_of(path: Path) -> str:
    return from_fs_path(str(path)) or path.as_uri()


def _real(path: Path) -> Path:
    """A place behind a link is the file it links to."""
    try:
        return path.resolve()
    except OSError:
        return path


def locations(result) -> list[Location]:
    """A definition's or references' answer (a location, a list, or location links) as ``Location``s."""
    if result is None:
        return []
    items = result if isinstance(result, (list, tuple)) else [result]
    found: list[Location] = []
    for item in items:
        uri = getattr(item, "uri", None) or getattr(item, "target_uri", None)
        rng = getattr(item, "target_selection_range", None) or getattr(item, "range", None)
        fs = to_fs_path(uri) if uri else None
        if fs and rng is not None:
            found.append(Location(_real(Path(fs)), rng.start.line, rng.start.character, rng.end.line,
                                  rng.end.character))
    return found


class LspSession:
    """A running language server (``start``), its documents and its answers.

    ``on_diagnostics(path, diagnostics)``, ``on_message(text)`` (the server's errors and warnings) and
    ``on_progress(token, title, percentage)`` (title None when the work ends) run on the event loop."""

    CLIENT_NAME = "turboframe"  # what the server is told the client is
    CLIENT_VERSION = __version__
    APP_NAME = "turboframe"  # the folder of the servers' temporary directories, under the user's cache

    def __init__(self, server: ServerSpec, command: list[str], root: Path,
                 on_diagnostics: Callable[[Path, list[types.Diagnostic]], None] | None = None,
                 on_message: Callable[[str], None] | None = None,
                 on_progress: Callable[[str, str | None, int | None], None] | None = None) -> None:
        self.server = server
        self.command = command
        self.root = root
        self.on_diagnostics = on_diagnostics
        self.on_message = on_message
        self.on_progress = on_progress
        self.working: dict[str, str] = {}  # progress token -> title, while the server works
        self.client = BaseLanguageClient(self.CLIENT_NAME, self.CLIENT_VERSION)
        self.capabilities: types.ServerCapabilities | None = None
        self.versions: dict[Path, int] = {}
        self.texts: dict[Path, str] = {}
        self.ready = False
        self.stopped = False  # stop() was called: a start still under way ends the server it made
        self.failed: str | None = None
        self.temp: Path | None = None
        self.stderr: list[str] = []
        self._register()

    # ------------------------------------------------------------ hooks
    def settings(self) -> dict:
        """The settings the server asks for (``workspace/configuration``), by section; none by default."""
        return {}

    def prepare(self, temp: Path) -> None:
        """Called before the server starts, with its temporary directory (files it should find there)."""

    # ------------------------------------------------------------ lifecycle
    def _register(self) -> None:
        client = self.client

        @client.feature(types.TEXT_DOCUMENT_PUBLISH_DIAGNOSTICS)
        def _diagnostics(params: types.PublishDiagnosticsParams) -> None:
            path = to_fs_path(params.uri)
            if path and self.on_diagnostics is not None:
                self.on_diagnostics(Path(path), list(params.diagnostics))

        @client.feature(types.WINDOW_SHOW_MESSAGE)
        def _show(params: types.ShowMessageParams) -> None:
            if self.on_message is not None and params.type in (types.MessageType.Error, types.MessageType.Warning):
                self.on_message(params.message)

        @client.feature(types.WINDOW_LOG_MESSAGE)
        def _log(params: types.LogMessageParams) -> None:
            pass

        @client.feature(types.WORKSPACE_CONFIGURATION)
        def _configuration(params: types.ConfigurationParams):
            settings = self.settings()
            return [section_of(settings, item.section) for item in params.items]

        @client.feature(types.WINDOW_WORK_DONE_PROGRESS_CREATE)
        def _progress_create(params: types.WorkDoneProgressCreateParams) -> None:
            return None

        @client.feature(types.PROGRESS)
        def _progress(params: types.ProgressParams) -> None:
            token, value = str(params.token), params.value
            kind = value.get("kind") if isinstance(value, dict) else getattr(value, "kind", None)
            title = value.get("title") if isinstance(value, dict) else getattr(value, "title", None)
            percentage = value.get("percentage") if isinstance(value, dict) else getattr(value, "percentage", None)
            percentage = int(percentage) if isinstance(percentage, (int, float)) else None
            if kind == "begin":
                self.working[token] = title or self.server.name
                if self.on_progress is not None:
                    self.on_progress(token, self.working[token], percentage)
            elif kind == "report" and token in self.working:
                if self.on_progress is not None:
                    self.on_progress(token, self.working[token], percentage)
            elif kind == "end" and self.working.pop(token, None) is not None:
                if self.on_progress is not None:
                    self.on_progress(token, None, None)

        @client.feature(types.CLIENT_REGISTER_CAPABILITY)
        def _register_capability(params: types.RegistrationParams) -> None:
            return None

        @client.feature(types.CLIENT_UNREGISTER_CAPABILITY)
        def _unregister_capability(params: types.UnregistrationParams) -> None:
            return None

        @client.feature(types.WORKSPACE_WORKSPACE_FOLDERS)
        def _folders(params: None):
            return [types.WorkspaceFolder(uri=uri_of(self.root), name=self.root.name or str(self.root))]

        @client.feature(types.WINDOW_SHOW_MESSAGE_REQUEST)
        def _ask(params: types.ShowMessageRequestParams) -> None:
            return None  # the server's questions are not answered: as if dismissed

    async def start(self, timeout: float = 60.0) -> bool:
        """Start the server and initialize it; False (and ``failed``) when it does not answer. Cancelled (the
        worker that started it ends with the application), the server it made is ended, its own children
        too."""
        try:
            return await self._start(timeout)
        except asyncio.CancelledError:
            process = self.client._server
            if process is not None:
                children.kill(process)
                children.kill_group(process)
            raise

    async def _start(self, timeout: float) -> bool:
        self.temp = server_temp_dir(self.APP_NAME)
        self.prepare(self.temp)
        env = {**os.environ, "TMPDIR": str(self.temp), "TEMP": str(self.temp), "TMP": str(self.temp)}
        try:
            hosting.check_programs()  # pygls starts the server itself, not through turboframe.process
            await self.client.start_io(*self.command, cwd=str(self.root), env=env, **children.options(group=True))
            children.track(self.client._server)
        except OSError as exc:
            self.failed = _('cannot start {command}: {exc}').format(command=self.command[0], exc=exc.strerror or exc)
            return False
        if self.stopped:  # stop() came while the process was being created: it found nothing to stop then
            await self.stop()
            return False
        process = self.client._server
        if process is not None and process.stderr is not None:
            self.client._async_tasks.append(asyncio.create_task(self._drain(process.stderr)))
        params = types.InitializeParams(
            process_id=os.getpid(),
            root_uri=uri_of(self.root),
            root_path=str(self.root),
            workspace_folders=[types.WorkspaceFolder(uri=uri_of(self.root), name=self.root.name or str(self.root))],
            client_info=types.ClientInfo(name=self.CLIENT_NAME, version=self.CLIENT_VERSION),
            initialization_options=self.server.init_options or None,
            capabilities=types.ClientCapabilities(
                general=types.GeneralClientCapabilities(position_encodings=[types.PositionEncodingKind.Utf16]),
                workspace=types.WorkspaceClientCapabilities(workspace_folders=True, configuration=True),
                window=types.WindowClientCapabilities(work_done_progress=True),
                text_document=types.TextDocumentClientCapabilities(
                    synchronization=types.TextDocumentSyncClientCapabilities(did_save=True),
                    completion=types.CompletionClientCapabilities(
                        completion_item=types.ClientCompletionItemOptions(
                            snippet_support=True,
                            documentation_format=[types.MarkupKind.PlainText, types.MarkupKind.Markdown],
                        ),
                    ),
                    hover=types.HoverClientCapabilities(content_format=[types.MarkupKind.PlainText,
                                                                        types.MarkupKind.Markdown]),
                    signature_help=types.SignatureHelpClientCapabilities(
                        signature_information=types.ClientSignatureInformationOptions(
                            documentation_format=[types.MarkupKind.PlainText, types.MarkupKind.Markdown],
                            parameter_information=types.ClientSignatureParameterInformationOptions(
                                label_offset_support=True),
                        ),
                    ),
                    definition=types.DefinitionClientCapabilities(link_support=False),
                    references=types.ReferenceClientCapabilities(),
                    publish_diagnostics=types.PublishDiagnosticsClientCapabilities(),
                ),
            ),
        )
        try:
            result = await asyncio.wait_for(self.client.initialize_async(params), timeout)
        except Exception as exc:  # noqa: BLE001 - timeout, the server died, a protocol error
            self.failed = self._why(exc)
            await self.stop()
            return False
        self.capabilities = result.capabilities
        self.client.initialized(types.InitializedParams())
        self.client.workspace_did_change_configuration(types.DidChangeConfigurationParams(settings=None))
        self.ready = True
        return True

    def _why(self, exc: Exception) -> str:
        detail = self.stderr[-1].strip() if self.stderr else ""
        if isinstance(exc, asyncio.TimeoutError):
            return _('{name} did not answer').format(name=self.server.name) + (f": {detail}" if detail else "")
        return f"{self.server.name}: {detail or exc}"

    async def _drain(self, stream: asyncio.StreamReader) -> None:
        """Read the server's stderr (a full pipe would stop it); keep the last lines."""
        while True:
            line = await stream.readline()
            if not line:
                return
            self.stderr.append(line.decode("utf-8", "replace"))
            del self.stderr[:-20]

    @property
    def running(self) -> bool:
        process = self.client._server
        return self.ready and process is not None and process.returncode is None

    async def stop(self) -> None:
        """Shut the server down politely, then make sure it is gone. Called while ``start`` runs, it also makes
        ``start`` end the server as soon as its process exists."""
        self.stopped = True
        process = self.client._server
        if self.ready and process is not None and process.returncode is None:
            try:
                await asyncio.wait_for(self.client.shutdown_async(None), 3)
                self.client.exit(None)
            except Exception:  # noqa: BLE001 - it is going away anyway
                pass
        self.ready = False
        if process is not None and process.returncode is None:
            try:
                await asyncio.wait_for(process.wait(), 2)
            except asyncio.TimeoutError:
                children.kill(process)
        if process is not None:
            children.kill_group(process)  # the server's own children (node), if they outlived it
        try:
            await asyncio.wait_for(self.client.stop(), 2)
        except Exception:  # noqa: BLE001
            pass
        if self.temp is not None:
            shutil.rmtree(self.temp, ignore_errors=True)
            self.temp = None

    # ------------------------------------------------------------ documents
    def open(self, path: Path, text: str, language: str = "") -> None:
        """The editor opened ``path``; ``language`` is the protocol's language id (the server's language by
        default)."""
        if not self.running:
            return
        if path in self.versions:
            self.change(path, text)
            return
        self.versions[path] = 1
        self.texts[path] = text
        self.client.text_document_did_open(types.DidOpenTextDocumentParams(
            text_document=types.TextDocumentItem(uri=uri_of(path), language_id=language or self.server.language,
                                                 version=1, text=text)))

    def change(self, path: Path, text: str) -> None:
        if not self.running or path not in self.versions or self.texts.get(path) == text:
            return
        self.versions[path] += 1
        self.texts[path] = text
        self.client.text_document_did_change(types.DidChangeTextDocumentParams(
            text_document=types.VersionedTextDocumentIdentifier(uri=uri_of(path), version=self.versions[path]),
            content_changes=[types.TextDocumentContentChangeWholeDocument(text=text)]))

    def save(self, path: Path) -> None:
        if self.running and path in self.versions:
            self.client.text_document_did_save(types.DidSaveTextDocumentParams(
                text_document=types.TextDocumentIdentifier(uri=uri_of(path)), text=self.texts.get(path)))

    def close(self, path: Path) -> None:
        if self.running and self.versions.pop(path, None) is not None:
            self.texts.pop(path, None)
            self.client.text_document_did_close(types.DidCloseTextDocumentParams(
                text_document=types.TextDocumentIdentifier(uri=uri_of(path))))

    # ------------------------------------------------------------ questions
    def _where(self, path: Path, offset: int) -> types.TextDocumentPositionParams:
        line, character = to_position(self.texts.get(path, ""), offset)
        return types.TextDocumentPositionParams(
            text_document=types.TextDocumentIdentifier(uri=uri_of(path)),
            position=types.Position(line=line, character=character))

    async def request(self, method: str, params, timeout: float):
        """Send the request ``method`` and await its answer at most ``timeout`` seconds. When the time runs out, or
        the awaiting task is cancelled (a newer request superseded it), the server is told to drop it
        (``$/cancelRequest``): pygls does not, so a slow server would still compute every request nobody waits for.
        Raises ``LspTimeout`` and ``LspRequestFailed``; a cancel goes on."""
        if not self.running:
            raise LspRequestFailed(f"{self.server.name} is not running")
        msg_id = str(uuid.uuid4())
        try:
            answer = self.client.protocol.send_request_async(method, params, msg_id=msg_id)
        except Exception as exc:  # noqa: BLE001 - the pipe closed under it
            raise LspRequestFailed(str(exc)) from exc
        try:
            return await asyncio.wait_for(answer, timeout)
        except asyncio.TimeoutError:
            self._cancel_request(msg_id)
            raise LspTimeout(f"{self.server.name} did not answer {method} in {timeout:g} s") from None
        except asyncio.CancelledError:
            self._cancel_request(msg_id)
            raise
        except Exception as exc:  # noqa: BLE001 - an error answer
            raise LspRequestFailed(str(exc)) from exc

    def _cancel_request(self, msg_id: str) -> None:
        if not self.running:
            return
        try:
            self.client.protocol.notify(types.CANCEL_REQUEST, types.CancelParams(id=msg_id))
        except Exception:  # noqa: BLE001 - the server is going away: nothing to cancel there
            pass

    def _completion_params(self, path: Path, offset: int, trigger: str | None) -> types.CompletionParams:
        where = self._where(path, offset)
        context = (types.CompletionContext(trigger_kind=types.CompletionTriggerKind.TriggerCharacter,
                                           trigger_character=trigger)
                   if trigger else types.CompletionContext(trigger_kind=types.CompletionTriggerKind.Invoked))
        return types.CompletionParams(text_document=where.text_document, position=where.position, context=context)

    async def complete(self, path: Path, offset: int, trigger: str | None = None,
                       timeout: float = 10.0) -> tuple[list[types.CompletionItem], bool]:
        """``(items, incomplete)`` at ``offset`` of the document as last sent; ``([], False)`` is the server's empty
        answer, never a missing one: ``LspTimeout`` (the request cancelled in the server) or ``LspRequestFailed``.
        A cancel of the awaiting task cancels the request in the server too."""
        if not self.running or path not in self.versions:
            raise LspRequestFailed(f"{path.name} is not open in {self.server.name}")
        result = await self.request(types.TEXT_DOCUMENT_COMPLETION, self._completion_params(path, offset, trigger),
                                    timeout)
        if result is None:
            return [], False
        if isinstance(result, types.CompletionList):
            return list(result.items), bool(result.is_incomplete)
        return list(result), False

    async def completion(self, path: Path, offset: int, trigger: str | None = None,
                         timeout: float = 10.0) -> tuple[list[types.CompletionItem], bool]:
        """``(items, incomplete)`` at ``offset`` of the document as last sent; no answer (out of time, an error) is
        ``([], False)`` too, as in v0.2. ``complete`` tells them apart. Either way a request that runs out of time,
        or whose task is cancelled, is cancelled in the server."""
        try:
            return await self.complete(path, offset, trigger, timeout)
        except LspNoAnswer:
            return [], False

    async def hover(self, path: Path, offset: int, timeout: float = 10.0) -> types.Hover | None:
        if not self.running or path not in self.versions:
            return None
        where = self._where(path, offset)
        try:
            return await asyncio.wait_for(self.client.text_document_hover_async(
                types.HoverParams(text_document=where.text_document, position=where.position)), timeout)
        except Exception:  # noqa: BLE001
            return None

    async def definition(self, path: Path, offset: int, timeout: float = 15.0) -> list[Location]:
        if not self.running or path not in self.versions:
            return []
        where = self._where(path, offset)
        try:
            result = await asyncio.wait_for(self.client.text_document_definition_async(
                types.DefinitionParams(text_document=where.text_document, position=where.position)), timeout)
        except Exception:  # noqa: BLE001
            return []
        return locations(result)

    async def references(self, path: Path, offset: int, timeout: float = 60.0) -> list[Location] | None:
        """Every use of the symbol at ``offset``, its declaration included; None when the server did not
        answer in time."""
        if not self.running or path not in self.versions:
            return []
        where = self._where(path, offset)
        try:
            result = await asyncio.wait_for(self.client.text_document_references_async(
                types.ReferenceParams(text_document=where.text_document, position=where.position,
                                      context=types.ReferenceContext(include_declaration=True))), timeout)
        except asyncio.TimeoutError:
            return None
        except Exception:  # noqa: BLE001
            return []
        return locations(result)

    async def signature(self, path: Path, offset: int, timeout: float = 5.0) -> types.SignatureHelp | None:
        """The signature of the call the cursor is in (None: not in a call)."""
        if not self.running or path not in self.versions or not (
                self.capabilities and self.capabilities.signature_help_provider):
            return None
        where = self._where(path, offset)
        try:
            return await asyncio.wait_for(self.client.text_document_signature_help_async(
                types.SignatureHelpParams(text_document=where.text_document, position=where.position)), timeout)
        except Exception:  # noqa: BLE001
            return None

    async def resolve(self, item: types.CompletionItem, timeout: float = 5.0) -> types.CompletionItem:
        """The item with its documentation (servers send it only when asked)."""
        provider = self.capabilities.completion_provider if self.capabilities else None
        if not self.running or item.documentation or not (provider and provider.resolve_provider):
            return item
        try:
            return await asyncio.wait_for(self.client.completion_item_resolve_async(item), timeout) or item
        except Exception:  # noqa: BLE001
            return item

    @property
    def signature_characters(self) -> list[str]:
        provider = self.capabilities.signature_help_provider if self.capabilities else None
        if not provider:
            return []
        return list(provider.trigger_characters or []) + list(provider.retrigger_characters or [])

    @property
    def trigger_characters(self) -> list[str]:
        provider = self.capabilities.completion_provider if self.capabilities else None
        return list(provider.trigger_characters or []) if provider else []


def diagnostics_in(text: str, items: list[types.Diagnostic], source: str, *,
                   keep: Callable[[str, list[types.Diagnostic]], list[types.Diagnostic]] | None = None,
                   ) -> list[ServerDiagnostic]:
    """The server's diagnostics as text ranges, labelled with their source (or ``source``); hints and
    information are left out, and so is what ``keep(text, items)`` drops (an application's idioms a static
    analyser misreads)."""
    starts = line_starts(text)
    out: list[ServerDiagnostic] = []
    for d in (keep(text, items) if keep is not None else items):
        severity = d.severity or types.DiagnosticSeverity.Error
        if severity > types.DiagnosticSeverity.Warning:
            continue
        start = to_offset(text, d.range.start.line, d.range.start.character, starts)
        end = to_offset(text, d.range.end.line, d.range.end.character, starts)
        if end <= start:
            end = min(len(text), start + 1)
        label = d.source or source
        out.append(ServerDiagnostic(start, end, "error" if severity == types.DiagnosticSeverity.Error else "warning",
                                    f"{d.message} ({label})", d.range.start.line,
                                    start - starts[min(d.range.start.line, len(starts) - 1)]))
    return out


# ------------------------------------------------------------ temp files
# A server may unpack itself into the temp directory (a PHAR server: about 14 MB) and leave it there when it is
# killed; in /tmp (often a tmpfs, in RAM) those copies add up. So each server gets a temp directory of its own,
# on disk, removed when it stops; those of applications no longer running are removed when the next one starts.
def temp_root(app: str = "turboframe") -> Path:
    """Where ``app``'s servers get their temporary directories: ``<cache>/<app>/tmp``. The cache is
    ``$XDG_CACHE_HOME`` when it is set; else ``%LOCALAPPDATA%`` on Windows, ``~/.cache`` elsewhere."""
    base = os.environ.get("XDG_CACHE_HOME")
    if not base and sys.platform == "win32":
        base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    return Path(base or Path.home() / ".cache") / app / "tmp"


def _alive(pid: int) -> bool:
    if sys.platform == "win32":  # there os.kill(pid, 0) is no test: signal 0 is CTRL_C_EVENT, sent to the process
        return _alive_windows(pid)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _alive_windows(pid: int) -> bool:
    import ctypes

    kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
    kernel32.OpenProcess.restype = ctypes.c_void_p
    handle = kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not handle:
        return ctypes.GetLastError() == 5  # access denied: it is there, someone else's
    try:
        code = ctypes.c_ulong()
        kernel32.GetExitCodeProcess(ctypes.c_void_p(handle), ctypes.byref(code))
        return code.value == 259  # STILL_ACTIVE
    finally:
        kernel32.CloseHandle(ctypes.c_void_p(handle))


def server_temp_dir(app: str = "turboframe") -> Path:
    """A new temporary directory for a server, named after this process; those of processes gone are
    removed."""
    root = temp_root(app)
    root.mkdir(parents=True, exist_ok=True)
    for old in root.iterdir():
        pid = old.name.split("-", 1)[0]
        if pid.isdigit() and int(pid) != os.getpid() and not _alive(int(pid)):
            shutil.rmtree(old, ignore_errors=True)
    return Path(tempfile.mkdtemp(prefix=f"{os.getpid()}-", dir=root))
