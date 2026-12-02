# Comparative study: divide and turbodoo

Status: historical. This is the research that started the project, at the
commits below; it is kept as the evidence for the
[extraction matrix](extraction-matrix.md) and is not updated. What was
extracted, and the final names, are in the matrix's section 0 and in
[architecture.md](architecture.md).

Both repositories were inspected read-only at:

- divide [`1d59adf`](https://github.com/divengine/divide/tree/1d59adf359eea5a8aab8542fba4eed00bb93542b)
  (version 0.11.0);
- turbodoo [`a7c65ca`](https://github.com/divengine/turbodoo/tree/a7c65ca882a3fd627f12d880a5ef6a85d03e054e)
  (version 0.1.0).

Short links below use `divide:` and `turbodoo:` for `src/divide/` and
`src/turbodoo/` at those commits. Line counts come from `wc -l`. Similarity
figures come from a line-based `difflib` comparison (leading whitespace
ignored) and give the share of the turbodoo file that also appears in the
divide file.

## 1. The two applications

| | divide | turbodoo |
|---|---|---|
| Purpose | IDE for Divengine generators (Div, PHP) | Workbench for Odoo development and operations |
| Version | 0.11.0, 254 commits | 0.1.0, 64 commits |
| Python source | about 41,400 lines in `src/` | about 22,300 lines in `src/` |
| Python | `>=3.11`; CI on 3.11, 3.12 (Linux), Windows; macOS optional | `>=3.11`; CI on 3.11, 3.12 on Linux, macOS, Windows |
| Textual | `textual>=8.2,<9` | `textual[syntax]>=8.2,<9` |
| textual-vision | `==0.0.1` | `==0.0.1` |
| Other runtime deps | watchdog, pygls, ten tree-sitter grammars | pygls; extras: basedpyright, debugpy, keyring |
| Layering | presentation (`app`, `ui`), editor, languages, services (`run`, `lsp`, `manual`, `mcpserver`) | `core` (pure), `services`, `cli`, `tui`, with an import-layer test |
| App composition | about 30 feature mixins on one `Application` subclass; `app.py` is 2,841 lines | about 19 mixins; `tui/app.py` is 1,143 lines |
| Licence | GPL-3.0-or-later (pyproject), no SPDX headers | GPL-3.0-or-later, SPDX headers and a [provenance list](https://github.com/divengine/turbodoo/blob/a7c65ca882a3fd627f12d880a5ef6a85d03e054e/docs/third-party.md) |
| Tests | 79 entries in `tests/`, plus `acceptance/` with journeys and a real terminal | 33 entries in `tests/`, plus `acceptance/` copied from divide |
| Distribution | GitHub Releases, binaries, packages; no PyPI | GitHub Releases, binaries, packages; no PyPI |

Neither application publishes to PyPI. Both pin textual-vision exactly
because it is at 0.0.1, with a single release (2026-10-11).

## 2. How the code is shared today

turbodoo's [architecture study](https://github.com/divengine/turbodoo/blob/a7c65ca882a3fd627f12d880a5ef6a85d03e054e/docs/architecture/reuse-study.md)
first decided against a shared package and in favour of porting selected
pieces with attribution. In practice, turbodoo then ported much more than the
study listed. Its provenance list names about 25 source modules taken from
divide at commit `ecad7e0`, plus the CI, acceptance and packaging
infrastructure from commit `dd1d008`.

| Copied module (divide -> turbodoo) | divide lines | turbodoo lines | Shared |
|---|---:|---:|---:|
| `ui/filter.py` -> `tui/filter.py` | 291 | 294 | 98% |
| `ui/shadow.py` -> `tui/shadow.py` | 181 | 184 | 98% |
| `ui/diffview.py` -> `tui/diffview.py` | 472 | 475 | 97% |
| `run/git.py` -> `services/git.py` | 901 | 777 | 96% |
| `ui/windows.py` (generic parts) -> `tui/windows.py` | 1,674 | 491 | 95% |
| `themes.py` -> `tui/themes.py` | 631 | 600 | 92% |
| `ui/history.py` -> `tui/history.py` | 181 | 183 | 91% |
| `ui/completion.py` -> `tui/completion.py` | 265 | 289 | 91% |
| `ui/dialogs.py` -> `tui/dialogs.py` | 652 | 653 | 90% |
| `ui/git.py` -> `tui/git.py` | 1,569 | 1,103 | 89% |
| `editor/search.py` -> `core/search.py` | 85 | 95 | 84% |
| `ui/colors.py` -> `tui/colors.py` | 128 | 135 | 83% |
| `ui/explorer.py` -> `tui/explorer_ops.py` | 474 | 487 | 82% |
| `ui/findfiles.py` -> `tui/findfiles.py` | 220 | 271 | 72% |
| `run/children.py` -> `services/children.py` | 112 | 82 | 62% |
| `ui/icons.py` -> `tui/icons.py` | 60 | 65 | 55% |
| `ui/outline.py` -> `tui/outline.py` | 304 | 233 | 54% |
| `lsp/client.py` -> `services/lsp.py` | 418 | 740 | 48% |
| `config.py` -> `services/preferences.py` | 33 | 64 | 34% |
| `ui/lsp.py` -> `tui/lsp.py` | 520 | 746 | 30% |

About 6,500 lines are near-identical between the two repositories.

### 2.1 The copies have already diverged

- **Child processes.** divide later added `children.start()`, `closing()`
  and `settle()`. With them, no process can start while the app closes, a
  CPython 3.11/3.12 problem (gh-103847, divide issue #30, commit `0505ed5`).
  turbodoo added `options(group=True)` and `kill_group`. With them, a
  language server wrapper's own children die too. Each fix is missing from
  the other repository.
- **Dialogs.** divide commit `1bbaf6b` changed which button `MessageBox`
  takes by default. turbodoo instead sized `MessageBox` from cell widths.
- **Explorer.** divide commit `5223e68` changed how a re-read folder is
  compared with the tree. turbodoo's copy does not have it.
- **Test waits.** Waiting helpers exist in at least ten copies across the
  two test suites: `until`, `wait_for` and `wait_for_dialog`. Their
  signatures differ (tries or seconds, with or without a message).

This is the cost TurboFrame is meant to remove.

## 3. Findings per area

Each area lists what exists, how the two differ, and the layer it belongs
to. "Framework" means TurboFrame. "Upstream" means textual-vision or
Textual. "App" means it stays in the consumer.

### 3.1 Application lifecycle

- Both subclass `textual_vision.app.Application` and build the desktop in
  `compose`. They set the theme and colour depth at start-up (ANSI 16-colour
  snapping, monochrome themes).
- divide applies its Alt+letter fix when `app.py` is imported. turbodoo
  applies the same fix explicitly when the TUI starts, and the fix is
  idempotent (`turbodoo:tui/compat.py`).
- Exit: divide settles workers and child processes on unmount
  (`test_exit_settles_workers.py`). turbodoo kills tracked children.
- **Layer:** framework, for a small `DesktopApp` base that does start-up
  (compat, theme, colour depth) and exit (settle, kill children). Features
  stay in the apps.

### 3.2 Desktop and window management

- Both use textual-vision `Window` and `Frame`. They have the same chrome
  additions from divide's `ui/windows.py`: `RuleFrame`, `IndicatorFrame`,
  `WheelList`, `PassiveScrollBar`, `FrameScrollBar` and `_TVWindow`.
- Window numbering (`_free_number`), cycling (`_cycle`) and Alt+digit
  selection (`action_window`) are the same code in both `app.py` files.
- divide's `ui/windows.py` also contains the Div editor window. That is why
  turbodoo's study first ruled it out as a library: importing a dialog loaded
  the Div editor.
- **Layer:** framework for the chrome and the window list. Upstream for
  anything that is a missing textual-vision feature, such as public scroll
  bar hooks.

### 3.3 Commands and keyboard shortcuts

- Both use textual-vision's `Command` (an `IntEnum`, `USER = 256`) and
  `CommandMessage`. Application commands are hand-allocated integers:
  `Command.USER + n`. divide has 176 such constants. turbodoo has about 40,
  in ranges picked per module (`+333`, `+400`).
- Both dispatch from one `run_command` worker with a large `match`. Both
  mark many bindings `priority=True` so that `TextArea` does not take them
  first, and both ignore commands while a dialog is on top.
- Lessons (from divide's history): no command needs Ctrl+Shift; there is
  always an F-key or Alt alternative; one place decides which screen owns
  the keyboard.
- **Layer:** framework for two small pieces. The first is a reserved command
  range: framework commands must never collide with application commands.
  The second is the rule "commands are ignored under a modal". Dispatch
  itself stays in the apps. No registry is built before a consumer needs
  one.

### 3.4 Focus management

- Both inherit textual-vision's key routing: pre-process views (menu bar),
  focus, post-process views (status line), then Alt+letter hotkeys.
- Both work around F10. textual-vision highlights the menu bar but leaves
  the focus in the editor, so both apps open the first menu themselves. They
  do this through the private `_menu_box` and `_open_menu_box`
  (`turbodoo:tui/shell.py`, `DropMenuBar`).
- **Layer:** upstream (F10 behaviour, a public "open menu" API). The
  framework keeps a shim until the upstream release exists.

### 3.5 Menus and status bars

- `DropMenuBar`, `HintStatusLine` (status hints per help context) and the
  `SPINNER` are the same code in both.
- **Layer:** framework for `HintStatusLine` and the spinner, and upstream
  for the menu behaviour.

### 3.6 Dialogs and file pickers

- Both have the same `DialogScreen(ModalScreen)` and `_Dialog` (Enter
  presses the default button, histories are saved on OK, shadows), and the
  same `MessageBox`, `InputDialog`, `confirm`, `information`,
  `GotoLineDialog`, `FileDialog`, `FileList` and `SearchDialog`.
- turbodoo's copy sizes `MessageBox` by cell width. divide's later commit
  changed default-button handling.
- `SearchDialog` depends on a `SearchOptions` value object. It is the same
  in both apps (`divide:editor/search.py`, `turbodoo:core/search.py`).
- **Layer:** framework. These are the clearest Turbo Vision conventions the
  two share.

### 3.7 Themes and palettes

- divide's `themes.py` defines colour roles on top of textual-vision's
  `turbo-pascal` and `turbo-c` themes, as CSS variables, plus syntax token
  colours for its own lexers. turbodoo's copy uses `$turbodoo-<role>`
  variables and Textual tree-sitter capture names.
- A Colors dialog (`ui/colors.py`) exists in both, with a different sample.
- **Layer:** framework for the role mechanism, the base roles and the colour
  depth policy. Apps add their own roles (the `$turbodoo-` and Div token
  colours). The Colors dialog belongs to the framework, with the sample
  supplied by the app.

### 3.8 Project and file explorers

- turbodoo ported divide's `ProjectTree` (with git marks) and
  `ProjectWindow`, and the explorer operations (new, rename, delete).
  divide watches folders with watchdog (`run/fswatch.py`). turbodoo does not
  watch: it refreshes manually.
- Both reach into Textual private modules here:
  `textual.widgets._directory_tree.DirEntry` and
  `textual.widgets._tree.TOGGLE_STYLE`.
- **Layer:** framework, but later. The tree has app-specific unfolding (PHP
  members, Odoo models). The framework part is the tree and its operations,
  with a hook for children per file. File watching is an optional extra.

### 3.9 Text editors

- divide's editor is built on `TextArea` with its own Div and PHP lexers and
  a private `TextAreaTheme`. turbodoo's editor uses Textual's tree-sitter
  grammars. turbodoo took the margin marks, the diagnostics, the completion
  popup and the cursor reveal from divide.
- **Layer:** split. The margin marks, the diagnostic highlights, the
  completion, signature and info popups, and goto-line belong to the
  framework, later. Languages and highlighting stay in the apps. This is
  high complexity, so it does not come early.

### 3.10 Search and replace

- `SearchOptions`, `find`, and the replace prompt are shared. turbodoo
  adds `find_wrapping`.
- **Layer:** framework. The pure search core has no UI dependency.

### 3.11 Output and Messages windows

- `MessageItem`, `MessageList` and `LocationsWindow` are the same code in
  both. They show a list of (file, line, text) entries that open an
  editor. divide also has a runner output window.
- **Layer:** framework for the locations list. The output window follows it.

### 3.12 Asynchronous process management

- See 2.1: `children` in both, each with fixes the other lacks.
- divide's `run/git.py` (lines 76 to 110) sets up a subprocess that never
  prompts: `GIT_TERMINAL_PROMPT=0`, pagers off, and `start_new_session` on
  POSIX. turbodoo copied this.
- **Layer:** framework, with no Textual dependency. This is the safest first
  extraction (see the [roadmap](roadmap.md#4-history-the-original-plan)).

### 3.13 Progress dialogs

- divide has `run_with_progress(app, dialog, job, verdict)`. It runs a
  coroutine under a modal box: Esc cancels the task, and the box shows the
  verdict and closes itself. It has 24 call sites. turbodoo has not ported
  it yet and uses its own busy indicator.
- **Layer:** framework. turbodoo is a ready second consumer.

### 3.14 Git integration and diff viewers

- `run/git.py` and its UI (`ui/git.py`, `ui/diffview.py`) were ported with
  deliberate cuts. turbodoo left out branches, pull, push, stash, merge and
  amend.
- **Layer:** framework, in two parts: a stdlib-only git service, and the
  diff viewer widget, which is 97% shared. The git windows (commit,
  history, changes) come later, because they use the explorer and the
  editor.

### 3.15 LSP infrastructure

- divide has a pygls client with a table of PHP servers. turbodoo has a
  client for basedpyright and pyright, with references. They share the
  position helpers (`line_starts`, `to_position`, `to_offset`,
  `from_snippet`) and `LspSession`'s core.
- **Layer:** framework for the position helpers (pure), and later for a
  session as an optional extra (`turboframe[lsp]`). The server tables and
  language setup stay in the apps.

### 3.16 Internationalization

- divide has full gettext with Babel tooling, Spanish catalogues, language
  selection (environment, `--language`, config, system), and a test that
  checks hotkey marks and placeholders. turbodoo marks texts with `_()` but
  ships no catalogue yet.
- Ported framework code must not use an app's gettext domain, as the copies
  do now.
- **Layer:** framework, with its own `turboframe` domain and catalogues.
  Language selection stays a small helper the app calls.

### 3.17 Help systems

- divide has a Markdown help engine with SQLite FTS5 search, built for
  Divengine books (`manual/`, `ui/help.py`, `ui/helpsearch.py`). turbodoo
  has only help contexts for status hints.
- **Layer:** app for now. A generic Markdown help viewer may come later, if
  a second consumer needs one.

### 3.18 Testing infrastructure

- Both: `pytest` with `asyncio_mode = "auto"`, `App.run_test()` and
  `Pilot`. Configuration is isolated (`XDG_CONFIG_HOME`), the progress box
  closes at once, and the language is fixed to English.
- Both have an `acceptance/` suite (journeys plus a real terminal), copied
  from divide, with checkpoints that can be published to
  [divengine/qa-evidence](https://github.com/divengine/qa-evidence).
- divide fakes external programs (`fake_lsp_server.py`, `gh`, `tea`).
- **Layer:** framework, as `turboframe.testing`: the waiting helper,
  configuration isolation, and later the terminal driver and checkpoints.

### 3.19 Application-specific areas

These stay in the applications:

- divide: Div language, dialector, forge, flow, function simulation and
  tests, data providers, PHP runner and DBGp debugger, web server, MCP
  server, help books.
- turbodoo: Odoo instances, routes, credentials, capabilities, JSON-2
  client, models, RAD, scaffolding, debugpy and DAP, web references.

## 4. Private API use

| Private API | divide | turbodoo | Proposed owner |
|---|---|---|---|
| `textual._compositor.Compositor` (shadows) | yes | yes | framework module `turboframe.ui.shadow`, optional and switchable; upstream feature request |
| `textual._ansi_sequences`, `textual._xterm_parser` (Alt keys) | at import | explicit | framework compat shim; upstream fix |
| `textual.widgets._tree`, `_directory_tree` | yes | yes | framework; upstream request for public names |
| `textual._text_area_theme` | yes | no | app |
| `textual._tree_sitter` | no | yes | app |
| textual-vision `_menu_box`, `_open_menu_box` | yes | yes | framework shim; upstream public API |

TurboFrame concentrates these in one place per API. Each has a test that
fails loudly when an upgrade breaks it.

## 5. Common architectural problems

1. **Copying in place of depending.** The copies diverge, and each needs
   twice the fixes (2.1).
2. **Generic code mixed with features.** divide's `ui/windows.py` holds the
   window chrome together with the Div editor. Ported code keeps the app's
   names, config module and gettext domain.
3. **Hand-allocated integer commands.** The apps pick `Command.USER + n`
   ranges by hand, and nothing detects collisions.
4. **Very large app classes made of mixins.** Feature state is shared and
   hard to test alone.
5. **Private API patches scattered across modules.**
6. **Duplicated test helpers**, with time-based waits in some copies.

## 6. Improvements that belong upstream

They go upstream only when the problem is reproduced on its own, with a
test, outside both apps:

- textual-vision: F10 opens the first menu and moves the focus there; a
  public API to open a menu box; Alt+letter handling in input lines.
- Textual: Alt+letter arriving as `ESC` plus a letter, which Textual maps to
  word moves; public names for the tree toggle style and the directory
  entry; a supported hook for drop shadows.

## 7. Reusable tests

Tests that can move with their component:

- divide: `test_children.py`, `test_exit_settles_workers.py`,
  `test_shadow.py`, `test_history.py`, `test_progress.py`,
  `test_messagebox.py`, `test_diffview.py`, `test_alt_keys.py`,
  `test_glyphs.py`, `test_search.py` (the search core part), `test_themes.py`,
  `test_scrollbars.py`, `test_git.py`, `test_i18n.py` (the rules).
- turbodoo: `test_alt_keys.py` (idempotence), `test_glyphs.py`,
  `test_layers.py` (import rules), `test_licensing.py` (SPDX headers),
  `tests/helpers.py` (`wait_for` with seconds and a message).

`ui/filter.py` has no direct unit test in either repository.
