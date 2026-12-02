# SPDX-License-Identifier: GPL-3.0-or-later
"""A toy language server for Python files, made with pygls (the ``lsp`` extra), so that the example needs
nothing else. It reads the text with regular expressions, not a parser; a real server (pyright, pylsp) plugs
in the same way: only its command changes.

- completion: the names the file defines (``def``, ``class``, assignments) and Python's keywords; a
  function's documentation when it is selected;
- signature help: the parameters of a function the file defines, while its call is typed;
- hover and go to definition: where a name is defined;
- references: every use of a name;
- diagnostics: a warning on each ``TODO``, and a note on lines longer than 79 characters.

    python examples/lsp/toy_server.py      (speaks LSP on its standard input and output)
"""

from __future__ import annotations

import keyword
import re

from lsprotocol import types
from pygls.lsp.server import LanguageServer

server = LanguageServer("toy-python", "1.0")
DEFINITION = re.compile(r"^[ \t]*(?:def|class)[ \t]+(\w+)|^(\w+)[ \t]*=", re.M)
FUNCTION = re.compile(r"^[ \t]*def[ \t]+(\w+)[ \t]*\(([^)]*)\)", re.M)
WORD = re.compile(r"\w+")


def definitions(text: str) -> dict[str, tuple[int, int, str]]:
    """Each defined name: its line, column, and the line itself."""
    found: dict[str, tuple[int, int, str]] = {}
    lines = text.split("\n")
    for match in DEFINITION.finditer(text):
        name = match.group(1) or match.group(2)
        line = text.count("\n", 0, match.start())
        column = lines[line].find(name)
        found.setdefault(name, (line, column, lines[line].strip()))
    return found


def word_at(text: str, position: types.Position) -> str:
    line = text.split("\n")[position.line]
    for match in WORD.finditer(line):
        if match.start() <= position.character <= match.end():
            return match.group()
    return ""


def publish(uri: str, text: str) -> None:
    diagnostics = []
    for n, line in enumerate(text.split("\n")):
        for match in re.finditer("TODO", line):
            diagnostics.append(types.Diagnostic(
                range=types.Range(start=types.Position(line=n, character=match.start()),
                                  end=types.Position(line=n, character=match.end())),
                message="Something is still to do here", severity=types.DiagnosticSeverity.Warning, source="toy"))
        if len(line) > 79:
            diagnostics.append(types.Diagnostic(
                range=types.Range(start=types.Position(line=n, character=79), end=types.Position(line=n, character=len(line))),
                message="Line longer than 79 characters", severity=types.DiagnosticSeverity.Information, source="toy"))
    server.text_document_publish_diagnostics(types.PublishDiagnosticsParams(uri=uri, diagnostics=diagnostics))


@server.feature(types.TEXT_DOCUMENT_DID_OPEN)
def did_open(params: types.DidOpenTextDocumentParams) -> None:
    publish(params.text_document.uri, params.text_document.text)


@server.feature(types.TEXT_DOCUMENT_DID_CHANGE)
def did_change(params: types.DidChangeTextDocumentParams) -> None:
    document = server.workspace.get_text_document(params.text_document.uri)
    publish(document.uri, document.source)


@server.feature(types.TEXT_DOCUMENT_COMPLETION, types.CompletionOptions(trigger_characters=["."], resolve_provider=True))
def completion(params: types.CompletionParams) -> types.CompletionList:
    text = server.workspace.get_text_document(params.text_document.uri).source
    items = []
    for name, (_line, _column, source) in sorted(definitions(text).items()):
        kind = (types.CompletionItemKind.Function if source.startswith("def") else
                types.CompletionItemKind.Class if source.startswith("class") else types.CompletionItemKind.Variable)
        items.append(types.CompletionItem(label=name, kind=kind, sort_text=f"1{name}",
                                          data={"source": source, "line": _line + 1}))
    items += [types.CompletionItem(label=word, kind=types.CompletionItemKind.Keyword, sort_text=f"2{word}")
              for word in keyword.kwlist]
    return types.CompletionList(is_incomplete=False, items=items)


@server.feature(types.COMPLETION_ITEM_RESOLVE)
def resolve(item: types.CompletionItem) -> types.CompletionItem:
    if isinstance(item.data, dict) and "source" in item.data:
        item.documentation = types.MarkupContent(
            kind=types.MarkupKind.Markdown,
            value=f"```python\n{item.data['source']}\n```\nDefined in this file, line {item.data['line']}.")
    return item


@server.feature(types.TEXT_DOCUMENT_SIGNATURE_HELP, types.SignatureHelpOptions(trigger_characters=["(", ","]))
def signature(params: types.SignatureHelpParams) -> types.SignatureHelp | None:
    document = server.workspace.get_text_document(params.text_document.uri)
    before = document.lines[params.position.line][: params.position.character]
    functions = {m.group(1): m.group(2) for m in FUNCTION.finditer(document.source)}
    call = re.search(r"(\w+)\(([^()]*)$", before)
    if call is None or call.group(1) not in functions:
        return None
    parameters = [p.strip() for p in functions[call.group(1)].split(",") if p.strip()]
    return types.SignatureHelp(
        signatures=[types.SignatureInformation(
            label=f"{call.group(1)}({', '.join(parameters)})",
            parameters=[types.ParameterInformation(label=p) for p in parameters])],
        active_signature=0, active_parameter=call.group(2).count(","))


@server.feature(types.TEXT_DOCUMENT_HOVER)
def hover(params: types.HoverParams) -> types.Hover | None:
    text = server.workspace.get_text_document(params.text_document.uri).source
    found = definitions(text).get(word_at(text, params.position))
    if found is None:
        return None
    return types.Hover(contents=types.MarkupContent(
        kind=types.MarkupKind.Markdown, value=f"```python\n{found[2]}\n```\nLine {found[0] + 1} of this file."))


@server.feature(types.TEXT_DOCUMENT_DEFINITION)
def definition(params: types.DefinitionParams) -> types.Location | None:
    text = server.workspace.get_text_document(params.text_document.uri).source
    name = word_at(text, params.position)
    found = definitions(text).get(name)
    if found is None:
        return None
    line, column, _source = found
    return types.Location(uri=params.text_document.uri, range=types.Range(
        start=types.Position(line=line, character=column), end=types.Position(line=line, character=column + len(name))))


@server.feature(types.TEXT_DOCUMENT_REFERENCES)
def references(params: types.ReferenceParams) -> list[types.Location]:
    text = server.workspace.get_text_document(params.text_document.uri).source
    name = word_at(text, params.position)
    if not name:
        return []
    found = []
    for n, line in enumerate(text.split("\n")):
        for match in re.finditer(rf"\b{re.escape(name)}\b", line):
            found.append(types.Location(uri=params.text_document.uri, range=types.Range(
                start=types.Position(line=n, character=match.start()), end=types.Position(line=n, character=match.end()))))
    return found


if __name__ == "__main__":
    server.start_io()
