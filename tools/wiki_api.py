# SPDX-License-Identifier: GPL-3.0-or-later
"""The wiki's API reference, generated from the code: one page per public module.

    python tools/wiki_api.py --out ../turboframe.wiki

Each page lists what the module exports (its ``__all__``), with each function's and method's signature and
docstring, so the reference never says something the code does not. A module's docstring opens its page.
Pages: ``API-<module>.md`` (``API-turboframe.ui.dialogs.md``) and ``API-Reference.md``, the index.
"""

from __future__ import annotations

import argparse
import importlib
import inspect
import re
from pathlib import Path

MODULES = [
    "turboframe.process", "turboframe.config", "turboframe.settings", "turboframe.recent", "turboframe.files", "turboframe.watch",
    "turboframe.git", "turboframe.search", "turboframe.lsp", "turboframe.lsp.session", "turboframe.text",
    "turboframe.i18n", "turboframe.i18n_tools", "turboframe.ui.app", "turboframe.ui.commands", "turboframe.ui.desktop", "turboframe.ui.windows",
    "turboframe.ui.filter", "turboframe.ui.findfiles", "turboframe.ui.palette", "turboframe.ui.dialogs",
    "turboframe.ui.history", "turboframe.ui.progress", "turboframe.ui.themes", "turboframe.ui.colors",
    "turboframe.ui.language", "turboframe.ui.shadow", "turboframe.ui.icons", "turboframe.ui.diffview",
    "turboframe.ui.completion", "turboframe.ui.editor", "turboframe.ui.localmenu", "turboframe.ui.layout", "turboframe.ui.windowlist", "turboframe.ui.panes",
    "turboframe.ui.tabs", "turboframe.ui.fields", "turboframe.ui.forms", "turboframe.ui.data", "turboframe.ui.keymap", "turboframe.ui.themeeditor",
    "turboframe.ui.hexview", "turboframe.ui.textview", "turboframe.ui.clipboard",
    "turboframe.ui.colorpicker", "turboframe.ui.charts", "turboframe.ui.images",
    "turboframe.ui.tasks", "turboframe.ui.notices", "turboframe.ui.inline", "turboframe.ui.contract",
    "turboframe.ui.inspector", "turboframe.ui.designer",
    "turboframe.ui.explorer",
    "turboframe.ui.git", "turboframe.ui.debugwindows", "turboframe.ui.editing", "turboframe.ui.searching",
    "turboframe.ui.lsp", "turboframe.ui.compat", "turboframe.testing", "turboframe.testing.i18n",
    "turboframe.testing.terminal", "turboframe.web", "turboframe.web.server", "turboframe.console",
    "turboframe.console.channel", "turboframe.console.vt", "turboframe.console.emulator", "turboframe.console.avt",
    "turboframe.console.session", "turboframe.console.local", "turboframe.ui.console",
    "turboframe.hosting", "turboframe.isolation", "turboframe.vfs", "turboframe.workspace", "turboframe.web.config",
    "turboframe.web.auth", "turboframe.web.sessions", "turboframe.web.hosted", "turboframe.web.admin",
    "turboframe.ui.login", "turboframe.ui.user",
]
from turboframe import __version__  # noqa: E402

# the sources of the release documented: its tag, so a link shows the code the page was made from
REPO = f"https://github.com/divengine/turboframe/blob/{'main' if '.dev' in __version__ else 'v' + __version__}/src/"  # a .dev0: no tag yet


def text(doc: str | None) -> str:
    """A docstring as Markdown: its reST double backquotes as code, its lines unwrapped into paragraphs."""
    if not doc:
        return ""
    doc = inspect.cleandoc(doc)
    doc = re.sub(r"``([^`]+)``", r"`\1`", doc)
    doc = re.sub(r":(?:func|class|mod|meth):`([^`]+)`", r"`\1`", doc)
    blocks, out = re.split(r"\n\s*\n", doc), []
    for block in blocks:
        lines = block.split("\n")
        if any(line.startswith(("    ", "- ", "* ")) for line in lines) or block.rstrip().endswith("::"):
            if block.rstrip().endswith("::"):
                out.append(block.rstrip()[:-1])
            elif all(line.startswith("    ") for line in lines):
                out.append("```python\n" + "\n".join(line[4:] for line in lines) + "\n```")
            else:
                out.append(block)
        else:
            out.append(" ".join(line.strip() for line in lines))
    joined = "\n\n".join(out)
    # an indented block after "::" in the same paragraph group
    return re.sub(r"\n\n((?:    .*\n?)+)", lambda m: "\n\n```python\n" + "\n".join(
        line[4:] for line in m.group(1).rstrip("\n").split("\n")) + "\n```", joined)


def _stable_repr(value) -> str:
    """``repr`` with a set's items sorted: a set prints in a different order each run, a page should not."""
    if isinstance(value, (set, frozenset)):
        items = ", ".join(sorted(_stable_repr(v) for v in value))
        return f"{type(value).__name__}({{{items}}})" if value else f"{type(value).__name__}()"
    return repr(value)


class _Default:
    """A parameter's default as the page shows it (sets sorted)."""

    def __init__(self, value) -> None:
        self.value = value

    def __repr__(self) -> str:
        return _stable_repr(self.value)


def signature(obj) -> str:
    try:
        sig = inspect.signature(obj)
    except (TypeError, ValueError):
        return "(...)"
    # annotations are strings here (from __future__ import annotations): shown as written, without quotes
    params = [p.replace(annotation=p.annotation if not isinstance(p.annotation, str) else _Raw(p.annotation),
                        default=_Default(p.default) if isinstance(p.default, (set, frozenset)) else p.default)
              for p in sig.parameters.values()]
    ret = sig.return_annotation
    sig = sig.replace(parameters=params,
                      return_annotation=_Raw(ret) if isinstance(ret, str) else ret)
    return re.sub(r" at 0x[0-9a-f]+", "", str(sig))


class _Raw:
    """An annotation written as text, shown without quotes."""

    def __init__(self, text: str) -> None:
        self.text = text

    def __repr__(self) -> str:
        return self.text


def own_methods(cls) -> list[tuple[str, object]]:
    found = []
    for name, value in cls.__dict__.items():
        if name.startswith("_") and name != "__init__":
            continue
        if isinstance(value, (staticmethod, classmethod)):
            value = value.__func__
        if name.startswith(("on_", "watch_", "compose", "get_default_screen", "render")) and not value.__doc__:
            continue
        if inspect.isfunction(value):
            found.append((name, value))
        elif isinstance(value, property) and value.__doc__:
            found.append((name, value))
    return found


def describe(module, name: str) -> list[str]:
    obj = getattr(module, name)
    lines: list[str] = []
    if "fixture" in type(obj).__name__.lower() and hasattr(obj, "__wrapped__"):
        lines += [f"### `{name}`", "", "```python", f"def {name}{signature(obj.__wrapped__)}", "```", ""]
        if obj.__doc__:
            lines += [text(obj.__doc__), ""]
        lines += ["A pytest fixture.", ""]
    elif inspect.isclass(obj):
        bases = ", ".join(b.__name__ for b in obj.__bases__ if b is not object)
        lines += [f"### class `{name}`", ""]
        init = obj.__dict__.get("__init__")
        call = signature(init).replace("(self, ", "(").replace("(self)", "()") if init is not None else ""
        lines += ["```python", f"class {name}" + (f"({bases})" if bases else ""),
                  *([f"{name}{call.replace(' -> None', '')}"] if call else []), "```", ""]
        if obj.__doc__ and obj.__module__ == module.__name__:
            lines += [text(obj.__doc__), ""]
        for meth_name, meth in own_methods(obj):
            if meth_name == "__init__":
                if meth.__doc__:
                    lines += [text(meth.__doc__), ""]
                continue
            if isinstance(meth, property):
                lines += [f"- **`{meth_name}`** (property): {text(meth.__doc__)}"]
            else:
                sig = signature(meth).replace("(self, ", "(").replace("(self)", "()")
                kind = "async " if inspect.iscoroutinefunction(meth) else ""
                lines += [f"- **`{kind}{meth_name}{sig}`**: {text(meth.__doc__) or ''}".rstrip(": ")]
        lines.append("")
    elif inspect.isfunction(obj) or inspect.isbuiltin(obj):
        kind = "async " if inspect.iscoroutinefunction(obj) else ""
        lines += [f"### `{name}`", "", "```python", f"{kind}def {name}{signature(obj)}", "```", ""]
        if obj.__doc__:
            lines += [text(obj.__doc__), ""]
        if getattr(obj, "_pytestfixturefunction", None) or "fixture" in type(obj).__name__.lower():
            lines += ["A pytest fixture.", ""]
    elif isinstance(obj, Path):  # a folder of the package: where it is installed is not part of the API
        package = Path(importlib.import_module("turboframe").__file__).parent
        shown = f"<the turboframe package>/{obj.relative_to(package).as_posix()}" if obj.is_relative_to(package) \
            else str(obj)
        lines += [f"### `{name}`", "", f"`{shown}` (a `Path`)", ""]
    else:
        shown = _stable_repr(obj)
        if len(shown) > 100:
            shown = f"{type(obj).__name__} ({len(obj)} entries)" if hasattr(obj, "__len__") else type(obj).__name__
        lines += [f"### `{name}`", "", f"`{shown}`", ""]
    return lines


def page(name: str) -> str:
    module = importlib.import_module(name)
    path = name.replace(".", "/") + ("/__init__.py" if Path(module.__file__).name == "__init__.py" else ".py")
    lines = [f"# `{name}`", "", f"Source: [{path}]({REPO}{path}). Generated from the code of TurboFrame {__version__} by "
             "`tools/wiki_api.py`.",
             "", text(module.__doc__), "", "## Contents", ""]
    names = list(module.__all__)
    lines += [", ".join(f"[`{n}`](#{anchor(module, n)})" for n in names), ""]
    for n in names:
        lines += describe(module, n)
    return "\n".join(lines).rstrip() + "\n"


def anchor(module, name: str) -> str:
    """GitHub's anchor of the heading describe() writes for ``name``."""
    obj = getattr(module, name)
    heading = f"class {name}" if inspect.isclass(obj) else name
    return re.sub(r"[^\w\- ]", "", heading.lower()).replace(" ", "-")


SUMMARY = {
    "turboframe.process": "child processes that end with the application; run a command",
    "turboframe.config": "an application's settings in a JSON file: the store the components take",
    "turboframe.recent": "the folders and files opened lately, over a store",
    "turboframe.files": "a project's files: open and save them safely, list them, read them to search",
    "turboframe.watch": "folders watched for changes made outside the application",
    "turboframe.git": "git through its machine formats: status, log, diffs, branches, remotes",
    "turboframe.search": "find and replace in plain text",
    "turboframe.lsp": "Language Server Protocol positions, snippets and hovers",
    "turboframe.lsp.session": "a language server's session: start it, speak to it, end it",
    "turboframe.text": "the glyph policy (ASCII and CP437) and widths in cells, by grapheme",
    "turboframe.i18n": "the framework's language, an application's domain, the language chosen",
    "turboframe.i18n_tools": "extract, update, compile and check an application's catalogues",
    "turboframe.ui.app": "DesktopApp, the base of an application",
    "turboframe.ui.commands": "commands defined once: menus, keys, status line, hints, state, scopes, keys by name",
    "turboframe.ui.desktop": "the menu bar, the status line, the command range, the focus a window gets back",
    "turboframe.ui.windows": "windows, scroll bars, lists, the locations window",
    "turboframe.ui.filter": "type-to-filter lists and trees",
    "turboframe.ui.findfiles": "find in files: the dialog, the search, the results window",
    "turboframe.ui.palette": "Go to file and the command palette: fuzzy matching, the dialog, the mixin",
    "turboframe.ui.dialogs": "message boxes, file, find, go to line, input dialogs",
    "turboframe.ui.history": "input lines that remember",
    "turboframe.ui.progress": "the progress box",
    "turboframe.ui.themes": "palettes, colour roles, colour depth",
    "turboframe.ui.colors": "Options > Colors",
    "turboframe.ui.language": "Options > Language: the interface's language, from the next start",
    "turboframe.ui.shadow": "Turbo Vision's drop shadows",
    "turboframe.ui.icons": "file marks",
    "turboframe.ui.diffview": "the diff viewer",
    "turboframe.ui.completion": "the completion list and the signature or documentation box",
    "turboframe.ui.editor": "the editor, its window, the Output and log windows",
    "turboframe.ui.localmenu": "Borland's local menu (Alt+F10, a right click) at a place on the screen",
    "turboframe.ui.layout": "the desktop's layout between runs: places, sizes, zoom, stacking",
    "turboframe.ui.windowlist": "Window > List (Alt+0): every window, the one on top first",
    "turboframe.ui.panes": "split panes: two widgets and a divider the mouse drags",
    "turboframe.ui.tabs": "tabbed documents in a window",
    "turboframe.ui.fields": "typed input lines (numbers, dates, times) and the calendar",
    "turboframe.ui.forms": "typed forms over dataclasses, the form dialog (prompt) and wizards",
    "turboframe.settings": "typed settings in layers (defaults, files, runtime), versions, corrupt files",
    "turboframe.ui.keymap": "Options > Keys: the commands' keys changed by the user",
    "turboframe.ui.themeeditor": "Options > Edit theme: a theme of the user's, made from one of TurboFrame's",
    "turboframe.ui.data": "records from a data source a page at a time: a DataTable and a Tree fed by a source",
    "turboframe.ui.hexview": "a file's bytes in hexadecimal and as text, changed in place only when asked",
    "turboframe.ui.textview": "a text file of any size, read only, a screen at a time, with Find and Go to line",
    "turboframe.ui.clipboard": "the system's clipboard besides the terminal's: copies reach other programs",
    "turboframe.ui.colorpicker": "a colour of the theme's 16 or #RRGGBB, with a background and attributes",
    "turboframe.ui.charts": "bars with a legend in colour, monochrome or ASCII; plots on axes (extra charts)",
    "turboframe.ui.images": "an image's preview: Kitty or Sixel, half cells, or its name and size (extra images)",
    "turboframe.ui.tasks": "background tasks: progress, a dialog to wait for one, the task list, cancel, errors",
    "turboframe.ui.notices": "the notifications already gone: their history and a window that lists it",
    "turboframe.ui.inline": "small applications inline, under the prompt: a task under a bar, then the shell",
    "turboframe.ui.contract": "the interaction contract as checks: keyboard, hotkeys, mouse, focus, resize, theme",
    "turboframe.ui.inspector": "the UI inspector: the running application's widgets as a tree, and what each one is",
    "turboframe.ui.designer": "the form designer: a form field by field, tried at once, written out as Python",
    "turboframe.ui.explorer": "the file explorer: the folder's tree, its file operations, files that unfold",
    "turboframe.ui.git": "the Git windows: changes, history, branches, blame, commit, pull and push",
    "turboframe.ui.debugwindows": "a debugger's list windows and call stack",
    "turboframe.ui.editing": "the editors' flows: new, open, save, save as, close, go to line",
    "turboframe.ui.searching": "Find, Replace and Search again in the editor",
    "turboframe.ui.lsp": "language servers in the editors: completion, diagnostics, definitions, references",
    "turboframe.ui.compat": "terminal compatibility (Alt keys, scroll bars in whole cells)",
    "turboframe.testing": "test helpers and fixtures",
    "turboframe.testing.i18n": "checks of an application's catalogues, for its tests",
    "turboframe.testing.terminal": "the real-terminal test plugin",
    "turboframe.web": "the same application in a web browser: --web and --res, the launcher",
    "turboframe.web.server": "the web mode's server: the page, the WebSocket, the sessions, what protects them",
    "turboframe.console": "the embedded terminal (console): the package and what it exports",
    "turboframe.console.channel": "a console's source of bytes: the Channel protocol and a fake for tests",
    "turboframe.console.vt": "the VT adapter: what the console answers, watches and keeps from the program's output",
    "turboframe.console.emulator": "the Emulator protocol: the screen, the history, the cells a view draws",
    "turboframe.console.avt": "the emulator on pyavt (asciinema's avt), the console extra",
    "turboframe.console.session": "a console's pump: channel to emulator, keys and pastes to the program, the redraws",
    "turboframe.console.local": "a local program on a PTY (Linux) or ConPTY (Windows), and the user's shell",
    "turboframe.ui.console": "the console's view, its window and the mixin with New console",
    "turboframe.hosting": "a hosted session's context: the account, the workspace, its folders, the execution policy",
    "turboframe.isolation": "the sandbox of hosted sessions: bubblewrap on Linux, AppContainer on Windows",
    "turboframe.vfs": "RootedFS: a workspace under one root, reached by virtual paths only",
    "turboframe.workspace": "the paths TurboFrame's file components use: Path natively, the workspace's when hosted",
    "turboframe.web.config": "the hosted mode's YAML file, read and checked whole",
    "turboframe.web.auth": "accounts, Argon2id and the sign-in throttle",
    "turboframe.web.sessions": "sign-ins and sessions: limits, expiry, reconnection",
    "turboframe.web.hosted": "the hosted server (--web-config)",
    "turboframe.web.admin": "the turboframe web tool: configure, config check, user, workspace",
    "turboframe.ui.login": "the login desktop of the hosted mode",
    "turboframe.ui.user": "the User menu: Profile and Logout",
}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    index = ["# API reference", "", f"Every public module of TurboFrame {__version__}, generated from its code "
             "(`tools/wiki_api.py`): what it exports, with signatures and docstrings. The guides explain how the "
             "pieces fit; this is the contract. Each page links to the module's source at the release's tag.",
             "", "| Module | What it is |", "|---|---|"]
    for name in MODULES:
        (args.out / f"API-{name}.md").write_text(page(name), encoding="utf-8")
        # a Markdown link: a wiki link's "|" would split the table's cell
        index.append(f"| [`{name}`](API-{name}) | {SUMMARY[name]} |")
        print("wrote", f"API-{name}.md")
    (args.out / "API-Reference.md").write_text("\n".join(index) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
