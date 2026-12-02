# Component extraction matrix

Status: **final for stage 1** (v0.2.0). Every row of the matrix is extracted
or has a reason to stay in the applications, and so is everything generic the
second survey found beyond the matrix. No further extraction is planned
before stage 2 ([roadmap.md](roadmap.md)).

## 0. Where each row landed

| Row | Component | Result | Release |
|---|---|---|---|
| 1, 2 | Process lifecycle, non-prompting runner | `turboframe.process` | v0.1.0 |
| 3 | Test waiting helper and isolation | `turboframe.testing` | v0.1.0 |
| 4 | Glyph policy | `turboframe.text` | v0.1.0 |
| 5 | Alt+letter fix | `turboframe.ui.compat.fix_alt_keys` | v0.1.0 |
| 6 | List and tree filter | `turboframe.ui.filter` | v0.1.0 |
| 7 | Search core | `turboframe.search` | v0.1.0 |
| 8 | Themes and colour roles | `turboframe.ui.themes` (`treesitter_tokens` in v0.2.0) | v0.1.0 |
| 9 | Drop shadows | `turboframe.ui.shadow` | v0.1.0 |
| 10, 18 | Window chrome; locations window | `turboframe.ui.windows` | v0.1.0 |
| 11 | Input histories | `turboframe.ui.history` | v0.1.0 |
| 12 | Dialogs | `turboframe.ui.dialogs` | v0.1.0 |
| 13 | Progress box | `turboframe.ui.progress` | v0.1.0 |
| 14 | Menu bar and status line | `turboframe.ui.desktop` | v0.1.0 |
| 15 | Desktop app base | `turboframe.ui.app.DesktopApp` | v0.1.0 |
| 16 | Diff viewer | `turboframe.ui.diffview` | v0.1.0 |
| 17 | Git service | `turboframe.git` | v0.1.0 |
| 19 | i18n | domain: `turboframe.i18n` (v0.1.0); tooling: `Domain`, `choose_language`, `turboframe.i18n_tools` (extra `i18n`), `turboframe.testing.i18n` (v0.2.0) | v0.1.0, v0.2.0 |
| 20 | Find files | `turboframe.ui.findfiles` | v0.2.0 |
| 21 | Colors dialog | `turboframe.ui.colors` | v0.1.0 |
| 22 | LSP position helpers | `turboframe.lsp` | v0.1.0 |
| 23 | LSP session | `turboframe.lsp.session` (extra `lsp`), and the UI side `turboframe.ui.lsp` | v0.2.0 |
| 24 | Completion popups | `turboframe.ui.completion` | v0.2.0 |
| 25 | File explorer | `turboframe.ui.explorer`, `turboframe.ui.localmenu` | v0.2.0 |
| 26 | File watching | `turboframe.watch` (extra `watch`) | v0.2.0 |
| 27 | Editor chrome | `turboframe.ui.editor` | v0.2.0 |
| 28 | Git windows | `turboframe.ui.git` | v0.2.0 |
| 29 | Acceptance and terminal harness | `turboframe.testing.terminal` | v0.1.0 |
| 30 to 34 | Help engine, debuggers, MCP server, application domains, CI and release recipes | stay in the applications (section 4); the debuggers' shared windows are `turboframe.ui.debugwindows` (v0.2.0) | |
| | File marks (not a row) | `turboframe.ui.icons` | v0.1.0 |

Found by the second survey, beyond the rows, all in v0.2.0: a project's files
opened, saved and listed (`turboframe.files`), the settings' JSON store
(`turboframe.config`), the recent files (`turboframe.recent`),
`process.communicate`, `command_line` and `split_arguments`, the log window
(`ui.editor.LogWindow`), the debugger's list windows (`ui.debugwindows`), the
application flows as mixins (`ui.editing`, `ui.searching`, `ui.lsp`), the
command palette (`ui.palette`), Options > Language (`ui.language`) and
whole-cell scroll bars (`ui.compat.install_cell_scrollbars`).

## Original proposal

Sections 1 to 3 are the proposal as it was accepted, kept as the record of
why each row was taken and in what order. Its "Public API proposal" column
was a proposal: the final names are in section 0 and in
[architecture.md](architecture.md). Where they differ: `compat.apply()` is
`fix_alt_keys()`; `themes.register_roles()` is `token()` and
`add_css_alias()`; `turboframe.ui.locations` is
`turboframe.ui.windows.LocationsWindow`; the `HistoryStore` key-based protocol
is the `load()`/`save(dict)` store; `turboframe.lsp.positions` is
`turboframe.lsp`, and `LspSession` is in `turboframe.lsp.session`;
`DesktopApp` is in `turboframe.ui.app`, not `turboframe.ui.desktop`;
`DesktopWindow` is `TVWindow` and `Dialog` is `TVDialog`; the text helpers
are `check_glyphs` and `screen_text`.

The evidence is in the [comparative study](comparative-study.md). The source
paths are relative to `src/divide/` (D) and `src/turbodoo/` (T), at the
commits named there.

Legend:

- **Baseline**: the copy that extraction starts from. Fixes from the other
  copy are merged into it, and each merge is named in the extraction pull
  request.
- **Complexity**: S (under a day, pure or nearly), M (a few days, UI with
  tests), L (a week or more, several modules or an API to design), XL (a
  subsystem).
- **Priority**: P1 extract first, P2 next, P3 when a consumer asks, No
  stays in the apps.
- **Licensing**: every source file is GPL-3.0-or-later. Every file listed was
  authored, per git history, by the same single author, who is the
  maintainer of all three repositories. The licence rules are in
  [licensing.md](licensing.md).

## 1. Matrix

| # | Component | Sources (D / T) | Differences | Baseline | Dependencies | Public API proposal | Tests today | Complexity | Priority |
|---|---|---|---|---|---|---|---|---|---|
| 1 | Child process lifecycle | D `run/children.py` / T `services/children.py` | D: `start`, `closing`, `opening`, `settle` (gh-103847). T: `options(group=True)`, `kill_group` | D, plus T's group kill | stdlib | `turboframe.process`: `start()`, `track()`, `kill_all()`, `closing()`, `settle()`, `options(group=)` | D `test_children.py`, `test_exit_settles_workers.py` | S | **P1** |
| 2 | Non-prompting subprocess runner | D `run/git.py` L76-110 / T `services/git.py` | Same code, embedded in git | D | stdlib, #1 | `turboframe.process.quiet_env()`, `run()` (capture, streaming lines, cancel kills) | indirect, through git tests | S | **P1** |
| 3 | Test waiting helper and isolation | D `tests/*` (about 8 `until` copies), `tests/conftest.py` / T `tests/helpers.py`, `tests/conftest.py` | Tries vs seconds; optional message | T `wait_for` | pytest, Textual | `turboframe.testing`: `wait_for(pilot, predicate, timeout=, what=)`, `isolated_config` fixture | used everywhere | S | **P1** |
| 4 | Glyph policy | D `glyphs.py`, `tests/test_glyphs.py` / T `tests/test_glyphs.py` | T keeps only the test, not `screen_text` | D (set), T (scope) | Rich (`cell_len`) | `turboframe.text`: `CP437`, `is_safe_glyph()`, `check_glyphs()` helper for app tests | both | S | **P1** |
| 5 | Alt+letter terminal fix | D `app.py` L14-35 / T `tui/compat.py` | T: explicit and idempotent | T | Textual private parser | `turboframe.ui.compat.apply()` | both `test_alt_keys.py` | S | **P1** |
| 6 | List and tree filter | D `ui/filter.py` / T `tui/filter.py` | 98% shared; only the i18n import | D | Textual, Rich | `turboframe.ui.filter`: `Filtered`, `FilteredList`, `PROMPT` | none direct | S | **P2** |
| 7 | Search core | D `editor/search.py` / T `core/search.py` | T adds `find_wrapping` | T | stdlib | `turboframe.search`: `SearchOptions`, `find()`, `find_wrapping()` | D `test_search.py` (part) | S | **P2** |
| 8 | Themes and colour roles | D `themes.py` / T `tui/themes.py` | Variable prefix; token kinds (Div lexers vs tree-sitter) | D for mechanism, T for token names | Textual, textual-vision themes | `turboframe.ui.themes`: `register_roles()`, `current()`, colour depth policy; base roles `$tf-*` | D `test_themes.py` | M | **P2** |
| 9 | Drop shadows | D `ui/shadow.py` / T `tui/shadow.py` | 98% shared | D | Textual private compositor, #8 | `turboframe.ui.shadow.install_shadows(screen)`, `enabled` switch; pure `compute_shadow_spans()` | D `test_shadow.py` | M | **P2** |
| 10 | Window chrome | D `ui/windows.py` (generic part) / T `tui/windows.py` | T is the generic subset | T | textual-vision, #6 | `turboframe.ui.windows`: `RuleFrame`, `WheelList`, `FrameScrollBar`, `DesktopWindow` | D `test_scrollbars.py` | M | **P2** |
| 11 | Input histories | D `ui/history.py` / T `tui/history.py` | Storage: D `config`, T `preferences` | D | #6, #10, a storage protocol | `turboframe.ui.history.HistoryInput`, `HistoryStore` protocol (app supplies) | D `test_history.py` | M | **P2** |
| 12 | Dialogs | D `ui/dialogs.py` / T `tui/dialogs.py` | D default-button change (`1bbaf6b`); T cell-width sizing, extra prompts | D, plus T sizing | #6, #7, #9, #10, #11 | `turboframe.ui.dialogs`: `DialogScreen`, `Dialog`, `MessageBox`, `confirm`, `information`, `InputDialog`, `GotoLineDialog`, `FileDialog`, `SearchDialog` | D `test_messagebox.py`; T `test_tui.py` | L | **P2** |
| 13 | Progress box | D `ui/progress.py` / not in T | T has its own busy state | D | #12, #9 | `turboframe.ui.progress.run_with_progress(app, title, job, verdict)` | D `test_progress.py` | M | **P2** |
| 14 | Menu bar and status line helpers | D `app.py` (`DropMenuBar`, `HintStatusLine`, `SPINNER`) / T `tui/shell.py` | Same code | T | textual-vision private `_menu_box` | `turboframe.ui.desktop`: `DropMenuBar`, `HintStatusLine`, `SPINNER` | indirect | S | **P2** |
| 15 | Desktop app base | D `app.py` / T `tui/app.py` (theme start-up, `_cycle`, `_free_number`, `action_window`, `busy`) | Same code, different features around it | T | #5, #8, #14, #1 | `turboframe.ui.desktop.DesktopApp(Application)`, command range constants | indirect | L | **P2** |
| 16 | Diff viewer | D `ui/diffview.py` / T `tui/diffview.py` | 97% shared; config, git and editor imports | D | #8, a git diff model | `turboframe.ui.diffview.DiffView`; pure `parse_diff()` | D `test_diffview.py` | M | **P2** |
| 17 | Git service | D `run/git.py` / T `services/git.py` | T is a subset (no branches, push, pull, stash, merge) | D | #1, #2 | `turboframe.git`: status, diff, log, stage, commit, branch, remote operations; plain dataclasses | D `test_git.py`; T `test_git.py` | M | **P2** |
| 18 | Locations and Messages window | D `ui/windows.py` (`MessageItem`, `MessageList`, `LocationsWindow`) / T `tui/windows.py` | Same code | T | #10 | `turboframe.ui.locations`: `Location`, `LocationsWindow` (open callback) | indirect | S | **P3** |
| 19 | i18n | D `i18n.py`, `tools/i18n.py` / T `i18n.py` | D full catalogues and language choice; T stub | D | stdlib gettext; Babel (dev) | `turboframe.i18n`: framework domain; `choose_language()` helper | D `test_i18n.py` | M | **P2** (domain), **P3** (tooling) |
| 20 | Find files | D `ui/findfiles.py`, `ui/palette.py` (`project_files`) / T `tui/findfiles.py` | T adds a time budget and skips `.pyc` | T | #12 | `turboframe.ui.findfiles` with an ignore hook | D `test_findfiles.py` | M | **P3** |
| 21 | Colors dialog | D `ui/colors.py` / T `tui/colors.py` | Sample text | D | #8, #12 | `ColorsDialog(sample=...)` | D `test_palette.py` (part) | S | **P3** |
| 22 | LSP position helpers | D `lsp/__init__.py` / T `core/lsp.py` | Same pure functions | T | stdlib | `turboframe.lsp.positions` | D `test_lsp.py` (part) | S | **P3** |
| 23 | LSP session | D `lsp/client.py` / T `services/lsp.py` | Different servers; T adds references | T | pygls (extra) | `turboframe.lsp.LspSession` (`turboframe[lsp]`) | D `test_lsp.py` with fake server | L | **P3** |
| 24 | Completion popups | D `ui/completion.py` / T `tui/completion.py` | T holds the data classes | T | #8 | `turboframe.ui.completion` | D `test_completion_ui.py` | M | **P3** |
| 25 | File explorer | D `ui/windows.py` (`ProjectTree`), `ui/explorer.py` / T `tui/explorer.py`, `tui/explorer_ops.py` | D watches; T unfolds Python symbols; D `5223e68` | D | #12, #17, Textual private tree | `turboframe.ui.explorer` with a children hook | D `test_explorer.py` | L | **P3** |
| 26 | File watching | D `run/fswatch.py` / not in T | T refreshes manually | D | watchdog (extra) | `turboframe.watch` (`turboframe[watch]`) | D `test_fswatch.py` | M | **P3** |
| 27 | Editor chrome | D `editor/div_editor.py`, `ui/windows.py` (`EditorView`) / T `tui/editor.py` | Lexers vs tree-sitter | none yet | Textual `TextArea` | to be designed | partial | XL | **P3** |
| 28 | Git windows | D `ui/git.py` / T `tui/git.py` | T cuts features | D | #12, #16, #17, #25 | to be designed | D `test_git_ui.py` | XL | **P3** |
| 29 | Acceptance and terminal harness | D `acceptance/support/*` / T copy | Names and variables | D | pytest, a terminal driver | `turboframe.testing.terminal`, checkpoints | both | L | **P3** |
| 30 | Help engine | D `manual/`, `ui/help.py` / none | divide only | n/a | SQLite FTS5 | none for now | D | L | **No** (for now) |
| 31 | Debuggers | D `run/dbgp.py`, `ui/runner.py` / T `services/debug.py`, `tui/debug.py` | DBGp vs DAP | n/a | per protocol | none; call-stack and variables windows may follow later | both | XL | **No** |
| 32 | MCP server | D `mcpserver/` | divide only | n/a | | none | D | n/a | **No** |
| 33 | Language, Odoo and target logic | D `lang/`, `run/*` features / T `core/`, `services/*` features | app domain | n/a | | none | | n/a | **No** |
| 34 | CI, release and packaging recipes | D `.github/`, `packaging/` / T copy | binaries per app | n/a | | none; TurboFrame keeps its own small workflow | | n/a | **No** |

## 2. Dependency order

```mermaid
flowchart LR
    P1["1 process"] --> P2["2 runner"]
    P2 --> G17["17 git"]
    F6["6 filter"] --> W10["10 windows"]
    W10 --> H11["11 history"]
    T8["8 themes"] --> S9["9 shadows"]
    S9 --> D12["12 dialogs"]
    H11 --> D12
    W10 --> D12
    SE7["7 search"] --> D12
    D12 --> PR13["13 progress"]
    T8 --> DV16["16 diff view"]
    C5["5 compat"] --> A15["15 desktop app"]
    M14["14 menus"] --> A15
    T8 --> A15
    P1 --> A15
```

## 3. Rules for each extraction

1. One component (or one tightly coupled group) per pull request in
   TurboFrame.
2. The baseline and every fix merged from the other copy are listed in the
   pull request, with commit SHAs.
3. App names, config modules and gettext domains are replaced by framework
   ones or by an injected protocol.
4. Its tests move with it and run without either app.
5. The provenance header and `docs/third-party.md` entry are added (see
   [licensing.md](licensing.md)).
6. Nothing is removed from divide or turbodoo by TurboFrame. Each app
   replaces its copy in its own integration PR, after a TurboFrame release.

## 4. What stays in the applications, and why

The second survey (stage 1's completion) read both applications again in full. What it found generic was
extracted (section 0). These stay, each for a technical reason. The list is final for stage 1: a part
moves only through an `extraction` issue ([coordination.md](coordination.md)), once a second application needs it.

| Part | Application | Why it stays |
|---|---|---|
| Help engine (manual, full-text search) | divide | One consumer; a content system (books, their sync tool, SQLite FTS5, which some SQLite builds lack) whose model is divide's. Extract when a second application has a manual. |
| MCP server (protocol, HTTP, stdio) | divide | One consumer, security-sensitive (loopback binding, origin checks, tokens), and its transport is bound to divide's tool registry and token storage. Row 32. |
| DAP debugger session | turbodoo | One consumer: divide's debugger speaks DBGp (PHP, Xdebug). The shared windows are extracted (`ui.debugwindows`); the session moves when a second application speaks DAP. Row 31. |
| DBGp, web server, runner, tracer | divide | PHP and Xdebug specific. Row 31. |
| JSON tree viewer | divide | Bound to divide's span-preserving JSON parser and its references. |
| Language, Odoo and generator logic | both | The applications' domains: dialects, lexers, includes, outlines, Odoo models, addons, RAD, sessions, scaffolding. Row 33. |
| Server tables and setup dialogs | both | Which language servers an application offers and how they are configured (divide's PHP servers, turbodoo's Python setup) are its own; they plug into `ui.lsp`'s hooks. |
| Credentials and trust | both | turbodoo keeps instance credentials, divide per-file digests: different semantics, one consumer each. |
| CI policy script (`ci_policy.py`) | both | It gates CI and runs before anything is installed, so it cannot be imported from TurboFrame; sharing it would need a submodule or a copy kept in sync, which the coordination rules exclude. Revisit as a reusable workflow. |
| Screenshot and screencast tools | both, and TurboFrame | Development tools around external programs (rsvg-convert, ffmpeg), whose scenes are each application's; TurboFrame's `tools/wiki_media.py` is the reference copy. Not part of the library. |
| Packaging recipes and release workflows | both | Binaries, installers and store submissions per application. Row 34. |
| About box, welcome window | both | Each application's own content. |
