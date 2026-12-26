# Architecture

Status: describes v0.2.0 (tag `v0.2.0`). The internals of each subsystem are in
[internals.md](internals.md), and translation in [i18n.md](i18n.md).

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

TurboFrame does not re-implement what textual-vision or Textual provide. When
a needed behaviour is missing upstream, TurboFrame holds a small, tested
adaptation (section 6) until an upstream release has it.

## 2. Package layout

One distribution, `turboframe`, one import namespace, `turboframe`. Every
module below exists in v0.2.0. "Extra" names the optional dependency group a
module needs (section 2.2); a module without one needs only the required
dependencies.

### 2.1 Core: no UI library

| Module | Responsibility | Extra |
|---|---|---|
| `process` | child process lifecycle (`start`, `track`, `kill`, `kill_group`, `kill_all`, `opening`, `closing`, `settle`), `quiet_env`, `run` (streamed lines, cancel kills), `communicate`, `command_line`, `split_arguments` | |
| `config` | `JsonStore`: an application's settings in a JSON file; `config_home` | |
| `settings` | typed settings in layers: `Settings`, `Layer` (defaults, the application's files, runtime overrides), versions and migrations, corrupt files kept aside; `check` | |
| `recent` | `Recent`: recently opened folders and files over any store | |
| `files` | `read_source`, `write_source` (atomic, refuses a file changed on disk; `lf=` and `newline=` since v0.2.1), `Stamp`, `SourceFile`, `newline_of`, `lf_text`, `project_files`, `read_text` | |
| `hosting` | the hosted session's context (`current`, `HostingContext`, `Identity`, `HostedWorkspace`), the execution policy (`programs_allowed`, `check_programs`, `ProgramsNotAllowed`), the account's `Folders` and `session_env` ([multiuser-web.md](multiuser-web.md), 8.1, 8.3, 9) | |
| `isolation` | one interface (`Sandbox`, `backend()`, `check()`, `start()`) and a backend per platform: bubblewrap on Linux, AppContainer on Windows (`appcontainer`), none on macOS, where it refuses with the reason. Never starts anything unconfined ([multiuser-web.md](multiuser-web.md), 11) | `bwrap` on Linux |
| `appcontainer` | Windows' backend: an AppContainer profile and SID per account, ACL grants (`icacls`), `CreateProcessW` with the security capabilities, a job object that ends the tree and bounds memory, `SandboxedProcess` with `asyncio.subprocess.Process`'s interface ([multiuser-web.md](multiuser-web.md), 11.5) | |
| `vfs` | `RootedFS`: a workspace's files under one root, by virtual paths; links never followed, hard links refused by default, every operation from a held descriptor or handle ([multiuser-web.md](multiuser-web.md), 10) | |
| `watch` | `FolderWatcher`: folders watched through the system's notifications, coalesced into `Batch`es | `watch` (imported only once a folder is watched) |
| `web` | the web mode's launcher: `launch`, `split_web_args`, `parse_address`, `parse_res`, `child_argv`, `WebOptions` ([web.md](web.md)) | |
| `web.config` | `load`, `HostedConfig`: the hosted web mode's YAML file, read and checked whole ([multiuser-web.md](multiuser-web.md), 4) | `hosted` |
| `web.auth` | `YamlAccounts` (Argon2id, the same cost and answer for every failure, two verifications at once), `LoginThrottle` (per account and per address), `client_address`, `sign_in` and its one log line, `hash_password`, `needs_rehash` ([multiuser-web.md](multiuser-web.md), 5) | `hosted` |
| `web.admin` | the `turboframe web` tool: `configure`, `config check`, `user`, `workspace`; files written atomically and private ([multiuser-web.md](multiuser-web.md), 4.3-4.4) | `hosted` |
| `cli` | the `turboframe` console script; imports `web.admin` only for `turboframe web`, and names the extra when it is missing | |
| `web.sessions` | `SessionManager`: login contexts within `max_login`, single-use sign-in tickets, sign-ins (only digests kept), sessions within the limits, a tab's own session taken back, idle, lifetime, its notice, the reconnection grace, logout, revocation; no HTTP, no processes, a given clock ([multiuser-web.md](multiuser-web.md), 6.3, 6.4) | `hosted` |
| `workspace` | the paths TurboFrame's file components use: `Path` natively, `WorkspacePath` (virtual, through the session's VFS, never a real path) in a hosted session ([multiuser-web.md](multiuser-web.md), 10) | |
| `ui.login` | `LoginApp`: the hosted mode's login desktop (no menu bar, no status line, the Login dialog, the workspace choice); runs none of the application's code ([multiuser-web.md](multiuser-web.md), 7) | |
| `ui.user` | the User menu of a hosted session (Profile, Logout and its question about other tabs), the lifetime notice, the answer about unsaved documents ([multiuser-web.md](multiuser-web.md), 8.2) | |
| `web.pyinstaller` | the frozen executable's login hook and its path (`python -m turboframe.web.pyinstaller`) ([multiuser-web.md](multiuser-web.md), 7.1) | |
| `web.driver` | `TurboFrameWebDriver`: Textual's web driver with `send(meta)`, `turboframe-redraw`, and the hosted mode's meta packets as `HostedMeta` messages to the App ([multiuser-web.md](multiuser-web.md), 8.4) | |
| `web.hosted` | `HostedServer`: the hosted mode's routes, login contexts, tickets, the cookie, sessions in the sandbox with their folders, environment and context, detach and take back, the timer that ends them; TLS or a proxy ([multiuser-web.md](multiuser-web.md), 6, 7.1, 7.3) | `hosted` |
| `web.server` | `WebServer`, `Session`: the page, the WebSocket, one application process per tab, the security checks | `web` |
| `console.channel` | the console's `Channel` protocol and `FakeChannel` for tests ([console.md](console.md), #21, toward v0.4.0) | |
| `console.emulator` | the `Emulator` protocol and its `Cell`, `Style`, `Cursor`; no engine | |
| `console.vt` | `VtAdapter`: answers programs, follows the mouse and paste modes, encodes keys, mouse and paste; `Answers` | |
| `console.session` | `ConsoleSession`: the pump between a channel, the adapter and an emulator (bounded pieces, a bounded drawing rate, backpressure, input, close) | |
| `console.local` | `open_local`, `LocalChannel`, `default_shell`: a local program on a PTY (Linux: `posix_spawn` with `setsid`, or `subprocess` and `/bin/sh` on a Python without it, a controlling terminal, the session swept on close) or ConPTY (Windows: pywinpty, a job object) | `console` on Windows (pywinpty) |
| `console.avt` | `AvtEmulator`: the `Emulator` on pyavt (incremental UTF-8, composed form, the alternate screen, the history read only when asked for) | `console` |
| `git` | git through its machine formats: status, log, details, blame, diffs, branches, remotes, stage, commit, discard, switch, fetch, pull, push, merge, stashes | |
| `search` | `SearchOptions`, `find`, `find_wrapping`, `replace_all` over plain text | |
| `lsp` | LSP positions in UTF-16, snippets, hovers (pure functions) | |
| `lsp.session` | `LspSession` (`request`, `complete`, `completion`), `LspNoAnswer`, `LspTimeout`, `LspRequestFailed`, `ServerSpec`, `find_command`, `diagnostics_in`, the servers' temporary directories | `lsp` |
| `text` | the glyph policy: `CP437`, `screen_text`, `check_glyphs`; widths in cells by grapheme: `cell_width`, `graphemes`, `fit_cells` | (uses Rich's cell widths and graphemes) |
| `i18n` | the `turboframe` gettext domain, `Domain`, `choose_language`, `N_` | |
| `i18n_tools` | `python -m turboframe.i18n_tools`: extract, update, init, compile, check catalogues | `i18n` (Babel, run as a subprocess) |

### 2.2 Test support

| Module | Responsibility | Extra |
|---|---|---|
| `testing` | `wait_for`, `dialog_ready`, the `isolated_config` fixture (a pytest plugin) | `dev` (pytest) |
| `testing.i18n` | catalogue checks that return the problems: `catalogue_problems`, `local_underscore_problems`, `read_po`, `marked_msgids` | |
| `testing.terminal` | the real-terminal pytest plugin: `box`, `evidence`, `checkpoint`, `no_process_left`, `terminal` | `terminal` |

### 2.3 UI: Textual and textual-vision

| Module | Responsibility |
|---|---|
| `ui.compat` | terminal compatibility: `fix_alt_keys`, `install_cell_scrollbars` |
| `ui.themes` | nine palettes, colour roles (`$tf-*`), the six window palettes, token kinds, colour depth |
| `ui.shadow` | Turbo Vision drop shadows (`ShadowScreen`, `install_shadows`, the `enabled` switch) |
| `ui.filter` | lists and trees filtered by typing (`FilteredList`, `FilteredTree`, `Filtered`; `Filterable`, their base, for a filter of its own) |
| `ui.windows` | `TVWindow`, frames, rules, scroll bars on the border, `WheelList`, `LocationsWindow` |
| `ui.desktop` | `DropMenuBar`, `HintStatusLine`, `SPINNER`, `FRAMEWORK_COMMANDS`, `check_commands` |
| `ui.app` | `DesktopApp`, the base of an application |
| `ui.dialogs` | `DialogScreen`, `TVDialog`, `MessageBox`, `FileDialog` (and `open_files`, `open_file`, `save_file`, `choose_folder`, `name_problem`), `SearchDialog`, `GotoLineDialog`, `InputDialog`, prompts |
| `ui.history` | `HistoryInput` and the histories in the application's store |
| `ui.progress` | the progress box and `run_with_progress` |
| `ui.colors` | Options > Colors: `ColorsDialog`, `ColorsMixin` |
| `ui.language` | Options > Language: `LanguageDialog`, `LanguageMixin` |
| `ui.icons` | file marks |
| `ui.diffview` | `DiffView`, unified or side by side |
| `ui.completion` | the completion list and the signature or documentation box |
| `ui.editor` | `CodeEditor`, `EditorWindow`, `OutputWindow`, `LogWindow`, editor themes |
| `ui.localmenu` | `LocalMenu`, `pop_local_menu`: Alt+F10 or right-click menus |
| `ui.explorer` | `ExplorerTree`, `ExplorerWindow`, `ExplorerMixin` |
| `ui.git` | the Git windows and `GitMixin` |
| `ui.findfiles` | find in files: `FindInFilesMixin`, its dialog and results window |
| `ui.palette` | Go to file and the command palette: `PaletteMixin` |
| `ui.console` | the console: `ConsoleView`, `ConsoleWindow`, `ConsoleMixin` (New console, `CONSOLE_IN_WEB`), `local_session` (needs the `console` extra to open one) |
| `ui.debugwindows` | a debugger's `ListWindow` and `CallStackWindow` |
| `ui.editing` | `EditorMixin`: new, open, save, save as, save all, close, go to line |
| `ui.searching` | `SearchMixin`: Find, Replace, Search again |
| `ui.lsp` | `LspMixin`: language servers in the editors (needs the `lsp` extra) |
| `ui.commands` | commands defined once: `CommandDef`, `CommandsMixin`, menus, keys and the status line from them |
| `ui.layout` | the desktop's layout between runs |
| `ui.windowlist` | Window > List: `WindowListDialog`, `choose_window` |
| `ui.panes` | `Split`: two panes and a divider |
| `ui.tabs` | `DocumentTabs`, `TabbedWindow` |
| `ui.fields` | typed input lines (`NumberField`, `DateField`, `TimeField`) and the calendar (`Calendar`, `CalendarDialog`, `pick_date`) |
| `ui.themeeditor` | Options > Edit theme: `ThemeEditorDialog`, `edit_theme` |
| `ui.keymap` | Options > Keys: `KeymapDialog`, `KeyCaptureDialog`, `edit_keys`, `key_overrides` |
| `ui.hexview` | a file's bytes: `HexDocument` (read a page at a time; changes that overwrite bytes, undo, an atomic save), `HexView`, `HexWindow` |
| `ui.textview` | a text file of any size, read only: `LineIndex` (line starts found a megabyte at a time), `TextFileView`, `TextFileWindow` (Find, Go to line) |
| `ui.clipboard` | the system's clipboard: `system_copy`, `system_paste`, `ClipboardMixin` (not in the web modes) |
| `ui.colorpicker` | a colour and attributes: `Attribute`, `ColorGrid`, `ColorDialog`, `pick_colour`, `pick_attribute` |
| `ui.charts` | `BarChart` (bars with a legend, no dependency), `Chart` (plots on axes; the extra `charts`), `monochrome`, `charts_available` |
| `ui.tasks` | background tasks: `Task`, `TaskManager`, `tasks_of`, `start_task`, `run_task`, `TaskDialog`, `TaskListWindow`; errors: `ErrorDialog`, `report_error` |
| `ui.notices` | the notifications' history: `NoticesMixin`, `NoticesWindow`, `Notice` |
| `ui.inline` | small applications inline: `run_inline`, `run_task_inline`, `TaskApp` |
| `ui.contract` | the interaction contract as checks: `keyboard_problems`, `menu_problems`, `hotkey_problems`, `mouse_problems`, `focus_problems`, `resize_problems`, `contract_problems` |
| `ui.inspector` | the UI inspector: `widget_tree`, `Node`, `widget_details`, `inspect_text`, `InspectorWindow`, `open_inspector` (Ctrl+F12 under `TURBOFRAME_INSPECTOR=1`) |
| `ui.designer` | the form designer: `FieldDraft`, `Kind`, `design_problems`, `build_model`, `dataclass_source`, `drafts_from_model`, `FormDesigner`, `SourceWindow` |
| `ui.images` | an image's preview: `ImagePreview`, `prepare`, `capability`, `image_info` (the extra `images` for pixels) |
| `ui.data` | records from a data source a page at a time: `DataSource`, `ListSource`, `Query`, `Column`, `RecordTable` (a `DataTable`; `fetching` while a page comes, never Textual's `loading`), `TreeSource`, `RecordTree` (a `Tree`) |
| `ui.forms` | typed forms over dataclasses (`Form`, `form_field`), `FormDialog` and `prompt`, wizards (`Wizard`, `WizardStep`, `FormStep`, `run_wizard`) |

`src/turboframe/locale/` holds the framework's catalogue (`turboframe.pot`,
`es/LC_MESSAGES/turboframe.po` and its compiled `.mo`). `py.typed` is shipped.

### 2.4 Layer rules

What `tests/test_package.py` enforces:

1. **Core imports no UI library** (`test_non_ui_modules_import_no_ui_library`).
   The modules `process`, `config`, `recent`, `files`, `watch`, `git`,
   `search`, `lsp`, `lsp.session`, `i18n` and `i18n_tools` never import
   `textual`, `textual_vision`, `rich` or `turboframe.ui`, at any level of
   the module (the test walks the whole syntax tree, so an import inside a
   function counts). An application's core and its command line can use them
   without loading a UI. `text` (Rich's cell widths) and `testing` (pytest,
   Pilot) are left out of the rule on purpose: they serve screens and tests.
2. **No consumer is imported** (`test_no_consumer_is_imported`). Nothing in
   `src/` imports `divide` or `turbodoo`.
3. **Every module declares its public names** (`__all__`), each exists, and
   none is listed twice. A module may fail to import only because `pygls` or
   `lsprotocol` (the `lsp` extra) is missing.

Rules kept by review, not by a test:

4. `turboframe.ui` may import the core. The reverse never happens (rule 1
   checks it).
5. An optional extra is imported only by the modules that need it:
   `watchdog` by `watch` (inside `FolderWatcher`, once a folder is watched;
   `ui.explorer` imports `watch` only when watchdog is installed), `pygls`
   and `lsprotocol` by `lsp.session` and `ui.lsp`, `tui_test` and `psutil`
   by `testing.terminal`, `avt` (pyavt) by `console.avt` only (a test checks it). Babel is never imported: `i18n_tools` runs it in a
   subprocess.
6. `turboframe.testing` is for tests. The one exception is
   `i18n_tools`'s `check` command, which imports `testing.i18n` inside the
   function (and with it Rich's cell widths). It is a development tool, so
   this is accepted.

### 2.5 Dependencies

| Dependency | Kind | Used by |
|---|---|---|
| `textual>=8.2,<9` | required | `ui.*` |
| `rich>=14.3` | required | `text`, `testing.i18n`, `ui.*`; declared since v0.2.1; 14.3 since #22, the first with `split_graphemes` (Textual 8.2 asks for 14.2) |
| `textual-vision==0.0.1` | required, exact | `ui.*`; pre-1.0 with one release, and TurboFrame uses parts of it that may change |
| `watchdog>=6,<8` | extra `watch` | `watch` |
| `aiohttp>=3.9.5,<4` | extra `web` | `web.server` |
| `ruamel.yaml>=0.18.6,<0.20`, `argon2-cffi>=23.1,<26` | extra `hosted` | `web.config`, `web.admin` (ruamel.yaml); `web.auth`, `web.admin` (argon2-cffi) |
| `pyavt==0.1.2`; `pywinpty>=3.1,<4` on Windows | extra `console` | `console.avt` (pyavt); `console.local` (pywinpty, on Windows) |
| `pygls>=2.1,<3`, `lsprotocol>=2025.0.0` | extra `lsp` | `lsp.session`, `ui.lsp` (pygls pins the exact `lsprotocol`) |
| `babel>=2.12` | extra `i18n` | `i18n_tools` (a development tool) |
| `tui-test==0.1.1`, `psutil>=7` | extra `terminal` | `testing.terminal` |
| `pytest>=8`, `pytest-asyncio>=0.23` | extra `dev` | the test suites; `testing` imports pytest |

The ranges of `textual` and `textual-vision` are the ones both consumers use.
Widening a range is a minor release; narrowing one is a `compatibility` issue
first ([coordination.md](coordination.md)). Python: `>=3.11`, the consumers'
floor. CI runs 3.11 and 3.12.

Every package `src/` imports is declared, as a dependency or in an extra;
`tests/test_package.py` checks it. Until v0.2.0 Rich and `lsprotocol` were
imported directly but arrived only through Textual and pygls
([#52](https://github.com/divengine/turboframe/issues/52)).

## 3. Key design decisions

Each decision states what the code does and why. Earlier versions of a
decision are in section 8.

### 3.1 Settings are the application's: the store protocol

TurboFrame owns no settings file. A component that keeps state takes a
*store*: any object with `load() -> dict` and `save(dict)`. The component
reads the whole dict, changes its own key, and saves the whole dict.

| Component | Where the store is given | Key(s) |
|---|---|---|
| `ui.history` | `history.set_store(store)` (a `MemoryStore` until then) | `"history"` |
| `ui.colors.ColorsMixin` (and so `DesktopApp`) | `colors_store` class attribute | `"palette"`, `"colors"` |
| `ui.language.LanguageMixin` | `language_store` (a `MemoryStore` when None) | `"language"` |
| `ui.diffview.DiffView` | `DiffView.store` class attribute | `"git_diff_side_by_side"` |
| `ui.lsp.LspMixin` | `lsp_store` | `"lsp"`, `"lsp_commands"` |
| `recent.Recent` | `Recent(store, key="recent")` | `"recent"` |

`config.JsonStore` is the stock implementation: `<config home>/<app>/config.json`,
written atomically, read as `{}` when missing or malformed. Why one dict and
not a key-value protocol: both consumers already kept their settings as one
JSON document read and written whole (divide's `config`, turbodoo's
`preferences`, from which `JsonStore` is adapted), so the protocol is the
shape their settings already had.

A store whose `save` raises `OSError` (a read-only home) does not stop the
application: `Recent`, `DiffView` and `JsonStore.set_value` keep quiet (the
choice holds for the session), `ColorsMixin` and `LanguageMixin` say so in a
notification. `ui.history.add` does not catch it (see [internals.md, 11](internals.md#11-known-limits)).

### 3.2 Commands: a reserved range, not a registry

textual-vision commands are integers (`Command.USER = 256`, no upper bound).
The consumers number their own from `Command.USER + n`; at the survey divide
used offsets 1 to 247 and turbodoo 40 to 440. TurboFrame reserves a range far
above both: `FRAMEWORK_COMMANDS = range(Command.USER + 10000, Command.USER + 11000)`
in `ui.desktop`. No consumer renumbers anything.
`check_commands(values)` raises `ValueError` when an application command falls
in the range or two are equal; the example desktop calls it.

The range is allocated by index (v0.2.0 used `FRAMEWORK_COMMANDS[0]` to `[50]`; 67 onward are free):

| Indexes | Module | Commands |
|---|---|---|
| 0, 1 | `ui.dialogs` | `CM_CHANGE_ALL`, `CM_BROWSE` |
| 2 to 11 | `ui.explorer` | `CM_TREE_OPEN`, `NEW_FILE`, `NEW_FOLDER`, `RENAME`, `DELETE`, `REFRESH`, `CUT`, `COPY`, `PASTE`, `MOVE` |
| 12 to 37 | `ui.git` | `CM_GIT_CHANGES` (12) to `CM_GIT_APPLY_STASH` (37): menu commands 12 to 21, window and local-menu commands 22 to 37 |
| 38 | `ui.editing` | `CM_GOTO_LINE` |
| 39 to 41 | `ui.searching` | `CM_FIND`, `CM_REPLACE`, `CM_SEARCH_AGAIN` |
| 42 to 47 | `ui.lsp` | `CM_LSP_DEFINITION`, `REFERENCES`, `HOVER`, `BACK`, `PROBLEMS`, `RESTART` |
| 48, 49 | `ui.palette` | `CM_GOTO_FILE`, `CM_COMMANDS` |
| 50 | `ui.language` | `CM_LANGUAGE` |
| 51 | `ui.console` | `CM_NEW_CONSOLE` |
| 52 | `ui.windowlist` | `CM_WINDOW_LIST` |
| 53, 54 | `ui.forms` | `CM_WIZARD_BACK`, `CM_WIZARD_NEXT` |
| 55 to 59 | `ui.dialogs` | the file dialog's local menu: `CM_SORT_NAME`, `CM_SORT_EXTENSION`, `CM_SORT_SIZE`, `CM_SORT_DATE`, `CM_SHOW_HIDDEN` |
| 60 to 62 | `ui.user` | `CM_PROFILE`, `CM_LOGOUT`, `CM_LOGOUT_ANYWAY` |
| 63 to 65 | `ui.keymap` | `CM_KEY_CHANGE`, `CM_KEY_REMOVE`, `CM_KEY_DEFAULT` |
| 66 | `ui.themeeditor` | `CM_THEME_APPLY` |

A new framework command takes the next free index (67 onward); an index is
never reused for another meaning, since applications bind keys to these
values. The tests of `ui.dialogs`, `ui.explorer`, `ui.palette` and
`ui.language` check that their commands are inside the range, and those of
`ui.git` and `ui.lsp` that theirs are inside their slice. The commands of
`ui.editing` and `ui.searching` have no such test, and no test checks all
modules together for overlaps: the table above is the reference.

The File commands (`Command.NEW`, `OPEN`, `SAVE`, `SAVE_AS`, `SAVE_ALL`,
`CLOSE`) are textual-vision's own and are reused, not renumbered.

The numbers stay the contract. On top of them, an application may define each
of its commands once (`ui.commands`, #12): a `CommandDef` gives the command's
name, title, key, hint and scope, and `DesktopApp` (`CommandsMixin`) builds the
menu item, the status line item, a local menu and the palette's line from it,
binds the key (a Textual `Binding` whose action posts the `CommandMessage`, as
the menu does) and keeps whether it can run and whether it is checked. It is
not a second dispatcher: the commands still arrive in `on_command_message`
(4.3); the state is asked where the commands start (Textual's `check_action`
for keys, the menu bar before a menu opens, the status line, the palette). An
application that binds its values by hand, as before, keeps working.

### 3.3 Mixins with cooperative hooks and defaults

The applications' flows (open, save, explorer operations, git, language
servers, find in files, palette, language, colours) are mixins on the
application, because that is how both consumers built them and how their
features call each other. The rules every mixin follows:

- **A hook is a method with a working default.** An application overrides
  only what differs. Defaults suit an application built from TurboFrame's
  own pieces (`EditorWindow`, `ExplorerWindow`, a `folder` attribute).
- **Events are cooperative.** `after_open`, `after_save`, `after_close`,
  `editor_changed` and `cursor_moved` call
  `getattr(super(), name, None)` first, then do their own work, so every
  mixin hears them whatever the order of the bases.
- **Shared operations defer.** `ExplorerMixin` and `GitMixin` define
  `editors()`, `open_file(path)` and (explorer) `discard_editor(window)` with
  a fallback, but call the next base's version when there is one. With
  `EditorMixin` present, its flows (atomic save, the overwrite question) are
  the ones used.
- **No `__init__` in a mixin.** State lives in class attributes with
  defaults, or in the instance `__dict__` created on first use (`LspMixin._ls`,
  `GitMixin._git_bases`).
- **Plain handler names.** Textual does not collect `@on()` handlers of a
  class that is not a widget, so mixins handle messages as
  `on_<widget>_<message>` methods (`on_explorer_tree_request`,
  `on_diff_view_line_chosen`).
- **One dispatcher per mixin.** `editor_command`, `search_command`,
  `lsp_command`, `palette_command`, `language_command` and `git_command`
  return True when the command was theirs, False otherwise, so that an
  application chains them with `or` (section 4.3). `git_command` returned
  None until v0.2.1 ([#53](https://github.com/divengine/turboframe/issues/53)).

### 3.4 Application specifics are class attributes

What varies between applications but not during a run is a class attribute
on the subclass, not a constructor argument, so a subclass states it once
and tests can override it on a test subclass:

| Attribute | On | Meaning |
|---|---|---|
| `CELL_SCROLLBARS` | `DesktopApp` | whole-cell scroll bar thumbs (default True) |
| `colors_store` | `DesktopApp` (`ColorsMixin`) | where the palette and depth are kept |
| `EDITOR_WINDOW` | `EditorMixin` | the editor window class |
| `EDITOR` | `EditorWindow` | the `CodeEditor` subclass |
| `LANGUAGES`, `SMART_LANGUAGES`, `NAVIGABLE`, `BREAKPOINT_LANGUAGES`, `INDENT_AFTER` | `CodeEditor` | suffix to language; languages with a server; Ctrl+click elsewhere; breakpoints; indentation |
| `TREE` | `ExplorerWindow` | the `ExplorerTree` subclass |
| `EXPLORER`, `NEW_FILE_EXAMPLE` | `ExplorerMixin` | the explorer window class; the New file example |
| `HIDDEN_NAMES`, `HIDDEN_SUFFIXES`, `GIT_COLOURS`, `watcher_factory` | `ExplorerTree` | what the tree hides; git mark colours; what watches folders |
| `GIT_FEATURES`, `GIT_REFRESH` | `GitMixin` | the features offered (default all of `FEATURES`); seconds between status reads |
| `LSP_SERVERS`, `lsp_session_class`, `LSP_NAME`, `LSP_SIGILS`, `LSP_TRIGGERS`, `SYNC_AFTER`, `BACK_DEPTH` | `LspMixin` | servers; session class; completion's name pattern and sigils; trigger characters; debounce; Go back depth |
| `CLIENT_NAME`, `CLIENT_VERSION`, `APP_NAME` | `LspSession` | what the server is told; the temp folder's application name |
| `LANGUAGES`, `language_domain` | `LanguageMixin` | language names; the application's `Domain` |
| `store`, `syntax` | `DiffView` | the side-by-side setting's store; the editor's colours |

### 3.5 Optional extras stay optional

Importing any module that has no extra never requires one (section 2.4,
rule 5). `ExplorerTree.watcher_factory` defaults to
`default_watcher_factory()`, which returns `FolderWatcher` only when
`importlib.util.find_spec("watchdog")` finds it, else None (the tree is then
refreshed with Ctrl+R). `ui.lsp` is the one UI module that needs an extra;
an application without the `lsp` extra does not import it.

### 3.6 Colour roles: `$tf-*`

`ui.themes.Palette.textual_theme()` exports every UI role as the CSS variable
`$tf-<role>` (`CSS_PREFIX = "tf"`), and the code asks `palette.colour(role)`
for what it paints itself (shadows, lists, diffs). An application whose CSS
already says `$myapp-<role>` calls `add_css_alias("myapp")` once and keeps
its stylesheets. Token kinds (syntax colours) are registered by whoever draws
them: TurboFrame registers only diagnostics and diffs; an application calls
`token()` for its lexer or `treesitter_tokens(prefix)` for Textual's
tree-sitter captures. Why: both consumers had the same roles under different
prefixes, and a single prefix with aliases lets each migrate without
rewriting CSS.

Window palettes (`TVWindow(palette=...)`, docs/window-palettes.md) are roles
too: `$tf-window-<palette>-<role>` for six fixed names, given by every theme
or derived for one that does not. An application names a palette, and each
theme decides its colours, so a window keeps its meaning in every theme.

`DesktopApp.watch_theme` refreshes every widget on a theme change, because
what the code paints does not follow the CSS by itself.

### 3.7 Saves never lose data

`files.write_source` writes a temporary file next to the target
(`.<name>.<random>.turboframe-save`), flushes and `fsync`s it, copies the
target's permissions, and replaces the target with `os.replace`. An
interrupted save leaves the old file whole. Before writing it compares the
file's `Stamp` (modification time in nanoseconds and size) with the one taken
when the file was read; if they differ it raises `ChangedOnDisk`, and
`EditorMixin` asks before overwriting (`overwrite_changed`).
`files.read_source` refuses binary and non-UTF-8 files instead of decoding
them with replacements, because saving such a text would rewrite bytes the
user never changed, and it keeps `\r\n`. `config.JsonStore` saves the same
way (without the stamp).

Newlines (v0.2.1). By default the text is the file's, `\r\n` included, and a
save writes it back byte for byte: the v0.2.0 contract, unchanged. Both
consumers count offsets in `\n` text (lexers, outlines, member text), and
each worked around the `\r\n` differently: divide converted the text on
load and so saved its files with `\n`; turbodoo kept `\r\n` and normalized
where it counted. TurboFrame gives one way, asked for, not imposed:
`read_source(path, lf=True)` returns `\n` text and the file's newline in
`SourceFile.newline` (the most frequent one: a mixed file is saved with it;
`\n` for a file without any), and `write_source(..., newline=)` writes every
newline as that one. `EditorWindow.LF = True` uses both: the editor holds
`\n` text, `EditorWindow.read` and Git's reload read with `lf`, the window
keeps `newline` (updated by `saved()`), and `EditorMixin.save` writes it
back, Save as included. The explorer's member text follows the
application's `EDITOR_WINDOW.LF`. An untitled window has no newline and is
written as typed. The default stays `False`, so no application changes
behaviour by upgrading.

### 3.8 Text and glyphs

The framework's own decorative characters (frames, marks, bars, spinners)
are ASCII or CP437. `text.check_glyphs` lets an application apply the same
rule to its sources; `tests/test_text.py` applies it to TurboFrame's.
Text is measured in cells, by grapheme (`text.cell_width`, `graphemes`), and
cut with `fit_cells`, never by `len()` or a slice: a slice can split an
accent from its letter, and a wide character overflows the column
([interaction-contract.md](interaction-contract.md), 4).
`ui.compat.install_cell_scrollbars` exists for the same reason: Textual's
scroll bar thumbs use eighth-cell blocks that are not CP437. Data the user
owns (file names, records) is never rewritten.

### 3.9 Small fixes with a reason worth keeping

- **`TVDialog.ready`.** A dialog selects its input line's text when it is
  mounted, so keys typed while it opens replace the text, and again after its
  first refresh, when the line knows its width, unless typing has begun
  (`_select_for_typing`). Up to v0.5.3 it selected only after the refresh: a
  key typed before joined the text and was replaced by the next one (Go to
  line got 2 for 42 in RT-TF-1 on Windows, #119). `ready` becomes True through
  `call_after_refresh` in `TVDialog.on_mount`, which runs after a subclass's
  own queued start-up, and `turboframe.testing.dialog_ready` waits for it.
- **TextArea's line cache.** Textual's `TextArea` caches rendered lines by
  what it knows (text, selection, highlights). `CodeEditor.set_diagnostics`
  and `set_marks` clear `_line_cache` after changing their spans; without it
  new diagnostics or marks showed only after the next edit.
- **The explorer's watch race.** A folder opened in the tree is marked loaded
  when Textual queues it for loading. `ExplorerTree._add_to_load_queue` calls
  `watch_update()` right after that, because the update the expansion asked
  for may run first on a slow machine, and an empty folder is never
  populated, so nothing else would add it to the watched set.

## 4. Public API and contracts

### 4.1 Principles

1. **Explicit exports.** Each module declares `__all__` (tested). A name that
   is not exported, or that starts with `_`, is private.
2. **Names describe the Turbo Vision concept**, not the application that first
   had it (`MessageBox`, `run_with_progress`, `HistoryInput`). Old names the
   consumers use are kept as aliases where cheap (`windows._TVWindow`,
   `dialogs._Dialog`, `explorer.ProjectTree`).
3. **Plain data across the core's boundary.** Core services return
   dataclasses or plain values (`git.Status`, `process.Result`,
   `files.SourceFile`, `watch.Batch`), never widgets.
4. **Inject, do not reach.** Components receive a store, an app, a callback
   or a class attribute. They never import an application's config module.
5. **Subclass where the upstream class is the extension point.** `DesktopApp`
   over `Application`, `CodeEditor` over `TextArea`, `ExplorerTree` over
   `DirectoryTree`, `LspSession` over pygls's client; application flows are
   mixins (3.3).
6. **Async where Textual is async.** Dialogs, progress and the flows are
   awaited from workers. Pure helpers are synchronous.
7. **No patches at import.** Patches apply when called
   (`fix_alt_keys()`, `install_cell_scrollbars()`, both idempotent;
   `DesktopApp.__init__` calls them). Import-time work is limited to a
   module's own tables (palettes, token kinds), `process` registering
   `kill_all` with `atexit`, and `ui.explorer` probing for watchdog.
8. **Typed.** Public signatures have type hints; `py.typed` ships.
9. **Versioned contract.** Before 1.0 a minor version may change the public
   API, and the release notes list each change with a migration note. Patch
   versions never change it.

### 4.2 What an application supplies

| To | It supplies |
|---|---|
| `DesktopApp` | `init_menu_bar()`, `init_status_line()`, bindings, its windows; `colors_store`; optionally `palette=` and `colors=` |
| `EditorMixin` | a `folder` (or `editor_root()`), `place_editor`, the `after_*` hooks it needs, `EDITOR_WINDOW` |
| `SearchMixin` | `search_target()` if the searched window is not the active editor |
| `FindInFilesMixin` | `find_files_root()`, `find_files_edited()`, `find_files_selection()`, `find_files_no_root()`, `show_find_results(window)` |
| `ExplorerMixin` | `folder`; `go_to_member`, `paths_moved`, `extra_local_items`, `extra_local_action`, `after_tree_action`, `explorer_cursor_moved`; an `ExplorerTree` subclass with `unfolds`, `members`, `member_label`, `folder_mark` |
| `GitMixin` | `GIT_FEATURES`; `git_folder()`, `git_border_window()`, `explorer_tree()`, `place_git_window`, `place_git_log`, `show_git_status(state)`; `DiffView.store` and `DiffView.syntax` |
| `LspMixin` | `LSP_SERVERS` (`ServerSpec`s), `lsp_store`, `lsp_session_class`; `lsp_root`, `lsp_wants`, `lsp_trigger`, `lsp_in_call`, `lsp_quiet_here`, `lsp_no_server_message`, `lsp_diagnostics_filter`, `lsp_clean`, `lsp_normalize`, `place_lsp_window` |
| `PaletteMixin` | `palette_root()`, `palette_items(commands=)`, `palette_recent_files()`, `palette_open(path)`, `palette_run(item)` |
| `LanguageMixin` | `language_store`, `language_domain`, `LANGUAGES`; `language_choices`, `language_label`, `language_saved` |
| `ColorsMixin` | `colors_sample()` (a widget painted with the themes) |
| `LspSession` | `settings()`, `prepare(temp)`, the client names |
| `CodeEditor` | the language attributes (3.4); the application methods it looks for: `lsp_complete`, `lsp_document`, `lsp_signature_changed`, `lsp_go_to_definition`, `toggle_breakpoint_at` |
| `i18n` | its `Domain` and the language: `Domain.use(choose_language(...))` |

Every hook is documented in its module's docstring and the API reference the
wiki generates from them (`tools/wiki_api.py`).

### 4.3 Command dispatch

textual-vision posts a `CommandMessage` for a menu item, a status line item
or a key bound to a command. The application handles it in
`on_command_message`, stops it, and runs a worker that asks each mixin's
dispatcher in turn:

```python
@work(group="command")
async def run_command(self, command, info=None):
    if command == Command.QUIT:
        if await self.close_all():
            self.exit(0)
    elif not await self.editor_command(command, info):
        await self.search_command(command)
```

(from `tests/test_editing.py`). The dispatchers run from a worker because
they await dialogs. `git_command` returns True for every value of
`ui.git.GIT_COMMANDS` and runs those `git_commands()` offers (the features);
a Git command that is not offered does nothing. The explorer's commands come from its own tree and
local menu, not from the application's dispatcher.

With `COMMAND_DEFS` (3.2) a command reaches `on_command_message` only when it
can run: `command_enabled(n)` says no when it was disabled
(`disable_commands`), when its `scope` (window or widget classes) does not hold
the focus, when a dialog, local menu or palette is open (unless `modal`), or
when the application's `command_available(n)` hook says so. A key whose command
cannot run goes on to the focused widget, or to the command with the same key
in another scope (Textual tries a key's bindings in turn). While a menu is
open, its keys are the menu's. `set_command_keys({name: key})` changes keys
through Textual's keymap after refusing what clashes: a key the menu bar or
the window numbers keep, an Alt+letter of a menu, a key another command has.
Textual's keymap drops all of a key's bindings when it moves one, so the whole
map is given each time.

## 5. Integration with Textual and textual-vision

### 5.1 What is used

- **textual-vision**: `Application` (the base of `DesktopApp`), `Window`,
  `Frame`, `MenuBar`, `MenuBox`, `Menu`, `MenuItem`, `SubMenu`, `Separator`,
  `StatusLine`, `StatusDef`, `Dialog`, `Button`, `InputLine`, `ListBox`,
  `ListViewer`, `ScrollBar`, `Cluster`, `RadioButtons`, `Label`, `Command`,
  `CommandMessage`, `TVViewMixin`, and its themes (the Borland themes are its
  own).
- **Textual**: `App` workers and `push_screen_wait`, `Screen`,
  `ModalScreen`, `Widget`, `ScrollView`, `TextArea` (editor and output),
  `Tree` and `DirectoryTree` (explorer, git windows), `Theme`, `Binding`,
  `Strip`, the theme signal, `ScrollBar.renderer`.
- **Rich**: cell widths, segments, styles, text.

### 5.2 Private internals relied upon

Each use below is an accepted risk: it is covered by the module's tests, so
an upgrade that breaks it fails CI; the ranges in 2.5 bound which upstream
versions run; and the use is in the module that needs it, named in its
docstring or comment.

| Module | Upstream | Internal | Why |
|---|---|---|---|
| `ui.compat` | Textual | `textual._xterm_parser.XTermParser._sequence_to_key_events`, `textual._ansi_sequences.ANSI_SEQUENCES_KEYS` | Alt+letter and Alt+digit arrive as Alt keys with no character (`fix_alt_keys`) |
| `ui.shadow` | Textual | `textual._compositor.Compositor`, `_render_chops`, `Screen._compositor` | drop shadows post-process the composited lines |
| `ui.app` | textual-vision | the desktop's `_z_order`, `_rebuild_layers()` | window list, cycling (F6, Shift+F6) |
| `ui.desktop` | textual-vision | `MenuBar._menu_box`, `_open_menu_box()`; `StatusLine._hint_text`; `DeskTop.tile(region)` | F10 opens the first menu; the hint and spinner; Tile beside the docked windows |
| `ui.desktop`, `ui.app` | Textual | `textual._time.get_time` (the events' clock) | when the menu bar was activated, to tell a click from before it (#73) |
| `ui.app` | textual-vision | `StatusLine._defs` | `HintStatusLine` takes the definitions textual-vision's `compose` read (one `init_status_line()` call) |
| `ui.commands` | textual-vision | `StatusLine._defs`, `MenuBar._menu_box` | the status line's items take the keys in force; an open menu shows a change |
| `ui.desktop` | textual-vision | `DeskTop._z_order`; the `Group.current` setter (`TVDeskTop.current.fset`) | the window left on top when one closes; the window brought up gets its focus back (#12); Cascade in stacking order, `fit_windows` (#13) |
| `ui.layout` | textual-vision | `Window._pre_zoom_offset`, `_pre_zoom_width`, `_pre_zoom_height` | a zoomed window's layout keeps the place it goes back to (#13) |
| `ui.windows`, `ui.dialogs` | textual-vision | `Window._title`, `_window_flags`; `InputLine._cursor_pos`, `_sel_start`, `_sel_end` | frames with the number and indicator; selecting a line's text |
| `ui.dialogs` | textual-vision | `ComboBox._select_by_offset()`, `_open_popup()`, `_close_popup()`, `_popup`, `_selected_index` | the file dialog's File type list answers the keys Turbo Vision's dispatch brings, and its list opens where the box is in a dialog (#15) |
| `ui.fields` | textual-vision | `InputLine._insert_char()`, `_cursor_pos`, `_sel_start`, `_sel_end`, `_first_pos` | a typed line refuses the characters its type cannot hold; a value written in puts the cursor at its end (#14) |
| `ui.localmenu` | textual-vision | `MenuBox._box_width`, `_item_count` | place the box on the screen |
| `ui.filter`, `ui.git` | Textual | `Tree._build`, `Tree._invalidate`, `textual.widgets._tree._TreeLine` | filtered trees; repaint on a theme change |
| `ui.explorer` | Textual | `textual.widgets._directory_tree.DirEntry`, `DirectoryTree._populate_node`, `_add_to_load_queue`, `Tree._tree_nodes`, `Tree._invalidate`, `TreeNode._line`, `_allow_expand` | members under files, the watch race fix (3.9), reloads that keep the bar |
| `ui.editor` | Textual | `TextArea._line_cache`, `_render_line`, `_highlights`, `wrapped_document._offset_to_line_info` | selection over syntax, diagnostics and marks, gutter clicks |
| `ui.diffview` | Textual | `TextArea._highlights`, `_build_highlight_map()` | `highlight_spans`: syntax colours in diffs |
| `lsp.session` | pygls | `BaseLanguageClient._server`, `_async_tasks` | track and kill the server's process group; drain its stderr |

Runtime switches exist where turning a feature off is a sensible fallback:
`ui.shadow.enabled = False` (no shadows) and `DesktopApp.CELL_SCROLLBARS =
False` (Textual's own thumbs).

### 5.3 `ui.compat`

- `fix_alt_keys()` removes `ESC f`, `ESC b` (iTerm word moves) and
  `ESC 0` to `ESC 9` (macOS Option+digit characters) from Textual's sequence
  table, and wraps the parser so an `alt+<letter>` key carries no character.
  Without it Alt+F and Alt+B never open menus, Alt+1..9 never select a
  window, and an input line types the letter before the menus see it.
- `install_cell_scrollbars()` sets `ScrollBar.renderer` to
  `CellScrollBarRender` (whole-cell thumbs), the way Textual documents. It
  changes the class for the whole process.

Both are idempotent and return True only when they applied the change now.
`DesktopApp.__init__` calls both (the second unless `CELL_SCROLLBARS` is
False). Nothing is patched at import.

## 6. Upstream first

A problem that belongs to textual-vision or Textual goes upstream when it is
reproduced on its own, outside TurboFrame and the consumers, with a test or a
minimal script, following the upstream project's process (issue first, then
PR). Until an upstream release has the fix, TurboFrame keeps its adaptation
(section 5.2) and links the upstream issue next to it. The adaptation is
removed in the first TurboFrame release that can require the fixed version.
The candidates found by the survey are in the
[comparative study, section 6](comparative-study.md#6-improvements-that-belong-upstream).

## 7. Example and tutorial programs

`examples/desktop.py` and `examples/tutorial/step1_hello.py` to
`step5_tasks.py` are minimal programs over the public API. The examples of
v0.2.0's components are whole applications, each in its own folder:
`examples/workbench/` (editor, explorer, search, palette, settings, its own
catalogue), `examples/lsp/` (with a toy language server on pygls),
`examples/git/`, `examples/watch/` and `examples/debugger/`. They import
nothing from divide or turbodoo.

They are the practical test of the API: `tests/test_example.py`,
`tests/test_tutorial.py`, `tests/test_examples_apps.py` and the
real-terminal tests drive them, and `tools/wiki_media.py` takes the wiki's
screenshots and screencasts from them. An example that needs an extra
(`lsp`, `watch`) or a program (git) is skipped by the tests without it.

## 8. Decision log

| When | Decision | Then | Now |
|---|---|---|---|
| Proposal | Store protocol | `HistoryStore` with `load(key)` and `save(key, items)` | `load() -> dict`, `save(dict)` for every component (3.1), the form both consumers' config objects already had |
| Proposal | Mixins | "an application choice": components as plain widgets and functions taking the app | the application flows are mixins with cooperative hooks (3.3), because the consumers' flows call each other through the app; the widgets and services stay usable alone |
| Proposal | Private APIs | in three modules (`ui/compat.py`, `ui/shadow.py`, `ui/desktop.py`), each raising a clear error on an unsupported version | spread over the modules that need them, guarded by tests and the dependency ranges (5.2); no runtime version check |
| Proposal | Alt keys | `compat.apply()` | `fix_alt_keys()`, plus `install_cell_scrollbars()` (v0.2.0) |
| Proposal | Locations window | `turboframe.ui.locations` | `ui.windows.LocationsWindow` |
| Proposal | Extras | "`watch` imports watchdog only once a folder is watched" | unchanged; `ui.explorer` checks with `find_spec` (3.5) |
| v0.1.0 | Command range | `Command.USER + 10000` to `+ 10999` | unchanged; allocation in 3.2 |
| v0.2.0 | `turboframe.lsp` | a module | a package: the pure helpers in `lsp/__init__.py`, the session in `lsp.session` (no import changed) |
| v0.2.0 | Scroll bars | Textual's eighth-cell thumbs | whole cells by default (`CELL_SCROLLBARS`) |
| v0.2.0 | Explorer and git with the editor | each had its own `open_file` | they defer to `EditorMixin` when present |
| v0.2.1 | `split_arguments` on Windows | `shlex.split(posix=False)`, quotes kept in the arguments | the C runtime's rules, `command_line`'s inverse; `strict=` and `windows=` added (#56) |
| v0.2.1 | `communicate` on a timeout | empty output | what the process wrote until then (#51) |
| v0.2.1 | `git_command` | returned None | returns a bool like the other dispatchers (#53) |
| v0.2.1 | Rich, `lsprotocol` | imported, not declared | declared (#52) |
| v0.2.1 | `ListWindow.EMPTY` | translated in TurboFrame's catalogue only | through `empty_text()`, which an application overrides with its domain (#55) |
| v0.2.1 | Window > Tile | textual-vision's `tile()` over the whole desktop, the explorer covered | `ui.desktop.DeskTop.tile()` leaves the docked windows out (#59) |
| v0.2.1 | Go to file's list | read on the event loop before the dialog showed | read in a thread while the dialog shows; an early Enter waits for the list (#54, #58) |
| v0.2.1 | An opened editor's focus | given after the next refresh whatever happened meanwhile | only while its window is still the active one (#60) |
| v0.2.1 | Newlines | the editor's text was the file's, `\r\n` included; each consumer normalized on its own | the same by default; `EditorWindow.LF = True` (with `read_source(lf=)`, `write_source(newline=)`) gives `\n` text and keeps the file's newlines on save (3.7) |
| v0.3.0 | A reveal before a resize | centred on the size it had then | revealed again when the editor is resized before the user moves (#68) |
| v0.3.0 | A completion with no answer | `([], False)`, as an empty one; superseded requests left in the server | `complete()` raises `LspTimeout`/`LspRequestFailed`; a superseded or timed-out request is cancelled in the server; one completion in flight per editor; an explicit one retried once, then the user told (#69) |
| v0.3.0 | The web mode | (none) | `turboframe.web`: Textual's web protocol, TurboFrame's own server (textual-serve's has no security checks and uses a shell) and its own client on xterm.js (textual-serve's cannot fix the size), assets in the package, loopback only ([web.md](web.md), #67) |
| v0.3.0 | A menu opened right after a click on the desktop | closed at once: textual-vision's `Application.on_mouse_down` gets a click as it bubbles back up, and the desktop's click came back after the next one had opened the menu | `DesktopApp.on_mouse_down` stops it for a click older than the menu's activation (`DropMenuBar.activated_at`); found by the web mode's browser tests, reproduced without a browser (`tests/test_menu_clicks.py`). Reported upstream: karellen/textual-vision#2 (#73) |
| #12 | Commands | numbers bound by hand to menus, keys and the status line; "no registry" (3.2) | `ui.commands`: each command defined once, its state asked where commands start; the numbers, the reserved range and `on_command_message` unchanged (3.2, 4.3) |
| #12 | A window brought up | textual-vision gave the focus back only to its own views: a Textual widget's window got it itself (Alt+number, a window closed over it) | the widget that had it in that window, else its first (`ui.desktop.restore_focus`) |
| #14 | A window brought up, the widget it remembers hidden | the focus went to it (a document whose tab is no longer shown): Textual's `focusable` does not look at `display` | the widget is taken only if it is in the screen's focus chain, else the window's first there (`ui.desktop.focus_target`) |
| #13 | Window > Cascade | textual-vision's `cascade()`: every window, the docked ones too, in mount order | `ui.desktop.DeskTop.cascade()`: the tileable windows beside the docked ones, in stacking order |
| #13 | A smaller terminal | windows were left where they were, some out of reach | `DeskTop.fit_windows()` on each resize: every window inside the desktop |
| #13 | Docking | an application placed its window at an edge and kept it out of tiling itself; a resize left it where it was | `DeskTop.dock(window, side, size)`: kept at the left, right or bottom on each resize, a size the user gives kept; Tile and Cascade use the room left |
| #13 | Tabbed documents | Textual's `TabbedContent` (its own look, underline and animation) | `ui.tabs.DocumentTabs`: Textual's `ContentSwitcher` under a one-row strip in the window's colours |
| #13 | Split panes | none in Textual nor textual-vision | `ui.panes.Split`: Textual's horizontal or vertical layout, the first pane sized in cells from a ratio kept when the window changes size |
| #14 | Numbers, dates and times in a dialog | Textual's `Input(type=...)` and `MaskedInput`: Textual's look, not an `InputLine` | `ui.fields`: `InputLine`s that accept only their type's characters, read it (`value`), say what is wrong (`error`) and spin with Up and Down; dates written ISO 8601 in every language |
| #14 | A calendar | none in Textual nor textual-vision; textual-datepicker last released in 2023 | `ui.fields.Calendar`: a month drawn by TurboFrame from Python's `calendar`, in a dialog (`pick_date`) or opened from a `DateField` |
| #14 | Forms | an application wrote a `TVDialog` for each record, its lines read and checked by hand (`examples/starters/crud.py`) | `ui.forms.Form`: a dataclass is the form; its fields' types choose textual-vision's controls (an `InputLine`, clusters) or `ui.fields`'; `read()` gives the instance or the errors, field by field, with the dataclass's own `__post_init__` and the form's `validate`. Textual's `Input`, `Select` and `SelectionList` stay native: an application uses them as they are; a form uses the Turbo Vision controls, which the dialogs' Tab, Enter and hotkeys know |
| #14 | Prompt&lt;T&gt; | `run_dialog` with a dialog of the application's | `ui.forms.prompt(app, Model, title, value)`: a `FormDialog`, sized to its fields, the instance or None |
| #14 | Wizards | none | `ui.forms.Wizard`: the steps in a `ContentSwitcher`, all mounted (Back finds what was typed), the hidden ones left out of Tab and the hotkeys; Next checks the step; `WizardStep.active` skips a step |
| #14 | Three-state check boxes, sliders and ranges | none in Textual nor textual-vision | deferred, as the matrix decided (capability-matrix.md, 4): until an application asks for one |
| #15 | File dialogs | `FileDialog`: a wildcard, folders first by name, hidden files never shown, a folder that cannot be read shown empty, Save's checks left to each application | the same dialog, its old calls unchanged, with options: file types (several wildcards with `;`), sorting and hidden files (Alt+F10, Ctrl+H), the folder as breadcrumbs (`PathBar`), Backspace up, several files marked with Ins, Save's name checked (`name_problem`, Windows' rules on Windows) and a question before replacing, Open's file that must exist, a folder that cannot be read not entered, links shown as links; `open_files`, `open_file`, `save_file`, `choose_folder`. Textual's `DirectoryTree` stays native (the explorer uses it); textual-fspicker is not needed (capability-matrix.md, 5.2) |
| #16 | Large data | `DataTable` and `Tree` hold every row and node in memory; each application loads them all | `ui.data`: `RecordTable` is a `DataTable` (not a new control) fed by an async `DataSource` (`count`, `fetch`, `key`, `update`) a page at a time; a new query drops a load still running (a generation number, and exclusive workers); the cursor stays on its record within the rows loaded before; marks by key; editable cells through `InputDialog` and `Column.parse`; a local menu of the application's actions (`RecordTable.Action`). `RecordTree` is a `Tree` whose children are asked for when a node is first opened. No textual-vision or Textual private names used. With a million records only the first page is read into the table (tests/test_data.py) |
| #17 | Settings, themes and keys | `JsonStore` (one file, untyped, `{}` when broken), `set_command_keys`, Options > Colors among the built-in themes | `turboframe.settings`: a dataclass schema the application gives, layers it names (defaults, then its files, lowest first, then runtime overrides), each value checked against its type (a wrong one falls to the layer below and is reported), `settings_version` with migrations (a newer file is read, never written), atomic writes that keep other components' keys, a broken file renamed `.corrupt`; no global object. `themes.derive`, `register`, `theme_data`, `load_user_themes`: themes of the user's, kept as the colours that differ from a built-in one (the chrome and the window palettes stay the base's). `ui.themeeditor` and `ui.keymap` edit them; the application keeps what they return |
| #18 | Find and replace, code read only, Markdown | `ui.searching` (Find, Replace, Search again over a `CodeEditor`), `CodeEditor(read_only=True)`, Textual's `MarkdownViewer` | nothing new: `examples/viewers` shows them with the new viewers |
| #18 | A text file of any size | `CodeEditor` and `TextArea` hold the whole text (and its syntax tree) | `ui.textview`: `LineIndex` finds where lines start a megabyte at a time in the background and decodes a line when it is drawn; `TextFileView` scrolls over the lines known while the rest are counted; widths in cells (tabs, CJK, combining marks) as the terminal draws them; Find goes through the file a line at a time and waits for the lines still being counted |
| #18 | A hex viewer and editor | none in Textual nor textual-vision | `ui.hexview`: `HexDocument` reads a page at a time (64 pages kept) and keeps changes apart until saved; they only overwrite bytes (no insert or delete: offsets never move); undo and redo; the save writes a new file beside the old one and replaces it, refused when the file changed on disk. `HexView` changes nothing until `editing` (Ctrl+E) |
| #18 | Clipboard | `App.copy_to_clipboard` (OSC 52, ignored by many terminals) and a paste that only knows what Textual copied | `ui.clipboard`: the system's clipboard through what the system has (the Windows API by `ctypes`, `pbcopy`, `wl-copy`, `xclip`, `xsel`), no new dependency; `ClipboardMixin` makes every copy reach it and a `TextArea`'s paste read it; never in the web modes, where the computer's clipboard is not the user's |
| #18 | A character map | none | deferred, as the matrix decided (capability-matrix.md, 4): until an application asks for one |
| #19 | Colours and attributes | Options > Colors chooses a theme and a colour depth; the theme editor takes a typed slot name or `#RRGGBB` | `ui.colorpicker`: `ColorGrid` draws the theme's 16 colours as the theme shows them, with the name of the one under the marker below (readable on a monochrome terminal); `ColorDialog` adds a line for any `#RRGGBB`, a background, bold, italic, underline, reverse and a sample; `Attribute` is the result, with its Rich style and a string form that `Attribute.parse` reads back. The theme editor's Pick... (`CM_THEME_PICK`) opens it |
| #19 | Charts | Textual's `Sparkline` (one series, no axes, no legend) | `ui.charts.BarChart`, TurboFrame's own with no dependency: a row per label and series, the value at its end, a legend; a theme colour and a fill of its own per series (CP437's), so `NO_COLOR` or a phosphor theme still tells them apart; ASCII fills. `ui.charts.Chart` is textual-plotext's `PlotextPlot` (extra `charts`) in the theme's colours, drawn again after a change of theme, without colour and with a marker per series on a monochrome terminal. textual-plot was not chosen: it needs numpy. Plotext draws its lines with its own block characters, outside CP437 |
| #19 | Images | none | `ui.images.ImagePreview` through textual-image (extra `images`, LGPL-3.0-or-later, used unmodified as a library). The terminal is asked what it can draw by `prepare()` before `App.run()`, the only time an answer can be read; then Kitty or Sixel, else half cells. The web modes and tests ask nothing and use half cells (textual-image's cached answer is set to "no graphics" so nothing is written to a terminal Textual owns). Without the extra, on a monochrome terminal, before `prepare()` in a real terminal, or for a file that is not an image: the file's name, format and size in pixels, read from its first bytes by `image_info` (PNG, GIF, JPEG, BMP, WebP) |
| #20 | Background tasks | Textual's workers; the progress box (`run_with_progress`) for one job the user waits for | `ui.tasks`: a `Task` runs `job(task)` in a worker (group `turboframe-tasks`, `exit_on_error=False`: a failure is kept, never closes the app), says how far it is and what it does, ends `done`, `failed` (the exception and its traceback) or `cancelled`; a notification says so. `run_task` waits under a `TaskDialog` whose Background button leaves the task running; `TaskListWindow` lists them all. A cancel lands in the job as `CancelledError`, so `process.run` kills its child. When a DesktopApp closes, `TaskManager.shutdown` cancels the tasks still running and waits (3 s at most) for their `finally` blocks, before the processes are killed |
| #20 | Errors and notifications | Textual's traceback when the app dies; `notify` toasts that vanish | `ErrorDialog`, `report_error`: the message, the traceback, Copy. `NoticesMixin` keeps what `notify` showed (the last 200) and `NoticesWindow` lists it, so a failure in the background is not lost when its toast goes |
| #20 | Inline applications | `App.run(inline=True)`, not for the desktop | `ui.inline`: `run_inline` runs an app inline and leaves what it drew; `TaskApp` and `run_task_inline` put a task under a bar (Esc or Ctrl+C cancels) and return the task, for a command-line tool that prints its results after it. Textual has no inline mode on Windows: the app takes the screen and the terminal is as it was afterwards (the printed output stays). The real-terminal test RT-TF-5 runs it, and checks the exit codes and that nothing is left |
| #22 | The interaction contract | rules kept by each piece and their own tests; no list of what an application can rely on | interaction-contract.md: each rule, what gives it, its class and its check. The checks are `ui.contract` (in `ui`, not `testing`: a running application may show them, and they need no pytest), so an application's test asserts the same; TurboFrame's own dialogs are checked in English and Spanish. The first sweep found Alt+K twice in the colour dialog (#19): Background is now B~a~ckground |
| #22 | Widths | `len()` and slices cut the file dialog's names and the blame's authors: a wide name overflowed, an accent could lose its letter | `text.fit_cells`, by grapheme and padded by cells, on Rich's `split_graphemes` (Rich 14.3) |
| #22 | Few colours or none | the 16-colour slots and the monochrome themes; `NO_COLOR` left to Textual's greys over a colour theme | `themes.legibility_problems` (16 colours, greys at a contrast of 3, selections); under `NO_COLOR` the desktop starts in `phosphor-white` unless a theme was chosen (argument, then the store, then `NO_COLOR`); the theme editor warns, it does not refuse. Two selections of colour themes are known not to hold in greys and are listed in the test |
| #22 | The clipboard's route | which way a copy went was not known to the application | `ClipboardMixin.clipboard_route()`: system, terminal or browser |
| #22 | Snapshot tests | (not used) | not adopted: whole-screen SVGs change with themes, fonts and Textual; the tests assert what is drawn where it matters |
| #21 | A UI inspector | Textual's `textual console` (logs and messages); no view of a running application's widgets | `ui.inspector`: the widget tree of the screen in front, read from Textual (regions, focus, styles, CSS path) and textual-vision (state and options); a window that tints the widget under its bar; `inspect_text` for logs and tests. It only reads, and is off unless the application opens it or `TURBOFRAME_INSPECTOR=1` binds Ctrl+F12 ([designer.md](designer.md)) |
| #21 | A form designer | forms written by hand as dataclasses (`ui.forms`) | `ui.designer`: a list of `FieldDraft` checked as a form, previewed with `make_dataclass` (nothing executed) and written out as the dataclass a person would write, read back by `drafts_from_model`. A layout drawn by hand is deferred: TurboFrame's forms size themselves from their fields and their translated text ([designer.md](designer.md), 3.2). `ui.forms` now passes labels and `Enum` texts through TurboFrame's catalogue (an application's own stay as written) |
