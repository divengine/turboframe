# Architecture

Status: proposal, for review.

## 1. Position in the stack

```mermaid
flowchart TB
    Apps["Applications<br/>divide, turbodoo, third parties"]
    TF["TurboFrame<br/>conventions, components, services, test utilities"]
    TV["textual-vision<br/>Turbo Vision widgets: Application, Window, MenuBar, StatusLine, Dialog, Command"]
    TX["Textual and Rich<br/>rendering, events, screens, workers"]
    Apps --> TF
    Apps -.may also use directly.-> TV
    TF --> TV --> TX
    TF --> TX
```

TurboFrame never re-implements what textual-vision or Textual provide.
When a needed behaviour is missing upstream, TurboFrame may hold a small,
tested shim until the upstream release exists (section 6).

## 2. Package layout

One distribution, `turboframe`, one import namespace, `turboframe`.
Subpackages grow only when a component is extracted. The layout below is the
target. It is not created in advance.

```
src/turboframe/
  __init__.py        __version__ only
  process.py         child process lifecycle, run(), quiet_env()           stdlib
  i18n.py            the framework's gettext domain, Domain, language choice stdlib
  i18n_tools.py      extract, update, compile, check catalogues (extra: i18n) Babel
  search.py          SearchOptions, find, find_wrapping, replace_all       stdlib
  git.py             git service: status, log, diffs, branches, remotes    stdlib
  files.py           open and save files safely, list a project's files     stdlib
  config.py          an application's settings in a JSON file (JsonStore)   stdlib
  recent.py          the recent folders and files over a store (Recent)    stdlib
  watch.py           folders watched through the system (extra: watch)     watchdog
  lsp/
    __init__.py      LSP positions (UTF-16), snippets, hovers              stdlib
    session.py       a language server's session (extra: lsp)              pygls
  text.py            glyph policy: CP437, screen_text, check_glyphs        Rich
  ui/                everything that needs Textual and textual-vision
    compat.py        terminal compatibility (Alt keys, whole-cell scroll bars)
    themes.py        palettes, colour roles ($tf-*), colour depth
    shadow.py        drop shadows (switchable)
    filter.py        filtered lists and trees
    windows.py       window chrome, scroll bars, wheel lists, locations
    desktop.py       DropMenuBar, HintStatusLine, the command range
    app.py           DesktopApp: start-up, bars, windows, busy, dialogs
    history.py       input histories over the application's store
    dialogs.py       DialogScreen, MessageBox, FileDialog, Find, Go to line
    progress.py      the progress box, run_with_progress
    colors.py        Options > Colors (ColorsDialog, ColorsMixin)
    language.py      Options > Language (LanguageDialog, LanguageMixin)
    icons.py         file marks
    diffview.py      DiffView
    findfiles.py     find in files: dialog, bounded search, results
    palette.py       Go to file and the command palette (PaletteMixin)
    completion.py    the completion list and the signature box
    debugwindows.py  a debugger's list windows and call stack
    editor.py        CodeEditor, EditorWindow, OutputWindow, LogWindow, themes
    localmenu.py     LocalMenu: Alt+F10 / right-click menu at a screen place
    explorer.py      ExplorerTree, ExplorerWindow, ExplorerMixin (file ops)
    git.py           the Git windows: changes, history, branches, blame, GitMixin
    editing.py       EditorMixin: new, open, save, save as, close, go to line
    searching.py     SearchMixin: Find, Replace, Search again in the editor
    lsp.py           LspMixin: language servers in the editors (extra: lsp)
  testing/           pytest helpers (wait_for, isolated_config), catalogue
                     checks (i18n.py), and the real-terminal plugin
                     (terminal.py, extra: terminal)
```

### 2.1 Layer rules

These rules are enforced by an import test, as turbodoo's `test_layers.py`
does:

1. The core modules (`process`, `i18n`, `i18n_tools`, `search`, `git`, `lsp`,
   `files`, `watch`) never import
   Textual, textual-vision, Rich or `turboframe.ui`.
   An application's core and its CLI can use them without loading a UI.
2. `turboframe.ui` may import the non-UI modules. The reverse is never
   allowed.
3. An optional extra (`terminal`, `watch`, `lsp`, `i18n`) is imported only by its own
   module (`watch` imports watchdog only once a folder is watched).
   Importing any other module never requires an extra.
4. `turboframe.testing` is imported only from tests.
5. Nothing in TurboFrame imports `divide`, `turbodoo` or any consumer.

### 2.2 Dependencies

| Dependency | Kind | Reason |
|---|---|---|
| `textual>=8.2,<9` | required | the same range both consumers use |
| `textual-vision==0.0.1` | required, exact | pre-1.0 with one release; both consumers pin it the same way |
| `pygls>=2.1,<3` | extra `lsp` | only the LSP session |
| `watchdog>=6,<8` | extra `watch` | only folder notifications |
| `babel>=2.12` | extra `i18n` | only the catalogue tool, a development tool |
| `pytest`, `pytest-asyncio` | extra `dev` | tests |

TurboFrame's pins must stay compatible with its consumers. Widening a range
is a minor release. Narrowing one is announced to both consumers before it
lands (see [coordination.md](coordination.md)).

Python: `>=3.11`, the same floor as both consumers. CI runs 3.11 and 3.12,
and adds a newer Python when the consumers do.

## 3. Key design decisions

### 3.1 Configuration is injected, not owned

The copies read the app's own config module (`divide.config`,
`turbodoo.services.preferences`). TurboFrame owns no configuration file.
A component that persists state takes a small protocol from the app:

```python
class HistoryStore(Protocol):
    def load(self, key: str) -> list[str]: ...
    def save(self, key: str, items: list[str]) -> None: ...
```

TurboFrame may ship a simple JSON implementation under the user
configuration folder, as an opt-in convenience.

### 3.2 Commands: a reserved range, not a registry

textual-vision commands are integers (`Command.USER = 256`, no upper
bound). The consumers hand-allocate `Command.USER + n` today: divide uses
offsets 1 to 247, and turbodoo uses 40 to 440. TurboFrame therefore reserves
a range far above both, `Command.USER + 10000` to `Command.USER + 10999`,
exposed as `turboframe.ui.desktop.FRAMEWORK_COMMANDS` (a `range`). No
consumer has to renumber anything. A test in TurboFrame checks that its
constants stay inside the range. A consumer can add the same check for its
own constants, to catch a collision.

There is no command registry, palette model or keymap DSL. If a consumer
later needs one, it is proposed as an API proposal issue (coordination
plan).

### 3.3 Mixins stay an application choice

Both consumers compose features as mixins. TurboFrame does not require
mixins and does not ban them. Its components are plain widgets, screens and
functions that take the app as an argument when they need it, such as
`run_with_progress(app, ...)`. A component can be tested alone in that form.

### 3.4 Private API shims in one place

Each use of a private Textual or textual-vision API lives in one module
(`ui/compat.py`, `ui/shadow.py`, `ui/desktop.py`). The use has a guard test
that fails when an upgrade breaks it, and a switch to disable it where that
makes sense (shadows). This is how both consumers already control the risk.

### 3.5 Text and glyphs

The framework's own decorative characters (frames, marks, bars, spinners)
are ASCII or CP437, as both consumers require. `turboframe.text` provides
the check, so that apps can apply it to their own strings. External data is
never rewritten by the framework. turbodoo's study explains why.

### 3.6 Internationalization

Framework texts use a `turboframe` gettext domain, with `_()` from the start.
English is the source language. Catalogues ship in the package. An app keeps
its own domain for its own texts.

## 4. Public API design principles

1. **Small surface, explicit exports.** Each module declares `__all__`.
   Anything not exported, and any name starting with `_`, is private.
2. **Names describe the Turbo Vision concept**, not the app that first had
   it (`MessageBox`, `run_with_progress`, `HistoryInput`).
3. **Plain data across boundaries.** Services return frozen dataclasses or
   tuples, never widgets. A CLI can use them as easily as a TUI.
4. **Inject, do not reach.** Components receive what they need (an app, a
   store, a callback). They never import a global application or a config
   module.
5. **Composition over inheritance.** A base class is offered only where
   textual-vision already requires one (`DesktopApp` over `Application`).
6. **Async where Textual is async.** Dialog and progress helpers are
   awaitable and run inside workers. Pure helpers are synchronous.
7. **No hidden side effects at import.** Patches apply when the app calls
   them (`compat.apply()`), and they are idempotent.
8. **Fail loudly on unsupported upstream versions.** A private-API shim
   checks what it patches and raises a clear error. It never misbehaves
   silently.
9. **Typed.** Public signatures have type hints, and the package ships
   `py.typed`.
10. **Versioned contract.** Before 1.0, a minor version may change the
    public API, and the release notes list every such change with a
    migration note. Patch versions never change it.

## 5. Extension and composition

- **Subclass hooks** only where a component is designed for it. Each hook is
  documented, for example `FileDialog.accept(path)` or `ProjectTree`'s
  children-per-file hook.
- **Callbacks and protocols** for app data: what a locations entry opens,
  what a history persists, what a diff view uses for syntax colours.
- **Colour roles**: the app registers its own `$<app>-*` roles next to the
  framework's base `$tf-*` roles.
- **Example applications** under `examples/` show each public component in
  a minimal program. They are the practical test of the public API.

## 6. Upstream first

A problem that belongs to textual-vision or Textual goes upstream when:

1. it is reproduced on its own, outside TurboFrame and both consumers;
2. it comes with a test or a minimal script;
3. the upstream project's process is respected (issue first, then PR).

Until the upstream release exists, TurboFrame keeps the shim (section 3.4)
and links the upstream issue in the shim's docstring. The shim is removed
in the first TurboFrame release that can require the fixed upstream version.

Current candidates are listed in the
[comparative study, section 6](comparative-study.md#6-improvements-that-belong-upstream).
