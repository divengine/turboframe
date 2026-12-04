# Internals

Status: describes v0.2.0. How the larger pieces work inside, for whoever
maintains them. The layering, the design decisions and the public contracts
are in [architecture.md](architecture.md).

## 1. `DesktopApp`: start-up and shutdown

`turboframe.ui.app.DesktopApp` is `class DesktopApp(ColorsMixin, Application)`.

Construction (`__init__`), in this order:

1. `compat.fix_alt_keys()`, and `compat.install_cell_scrollbars()` unless
   `CELL_SCROLLBARS` is False. Both are idempotent and process-wide.
2. The palette and the colour depth: the `palette=` and `colors=` arguments,
   else what `colors_store.load()` keeps (`"palette"`, `"colors"`), else
   `themes.DEFAULT` (`turbo-pascal`) and `auto`. The depth is written to
   `textual.constants.COLOR_SYSTEM` before Textual creates its console.
3. `themes.use(palette)`, then `Application.__init__` with textual-vision's
   default theme (textual-vision only knows its own names at that point).
4. `themes.set_ansi16(...)` when Rich detected a 16-colour terminal, then every
   TurboFrame palette registered as a Textual theme (with the `$tf-*` roles),
   and `self.theme = palette`.

Composition and mounting:

- `get_default_screen()` returns a `ShadowScreen`: windows and menus cast
  shadows. `DialogScreen` and `LocalMenu` install shadows too.
- `compose()` takes textual-vision's widgets and replaces its `StatusLine`
  with `HintStatusLine` (a hint and a spinner) and its `MenuBar` with
  `DropMenuBar` (F10 opens the first menu with the focus in it).
- `on_mount()` calls `process.opening()`: processes may start on this loop
  (again, if another app closed on the same loop, as in tests).
- `watch_theme(name)` calls `themes.use(name)` and refreshes every widget of
  every screen, so what the code paints follows.

While running:

- `windows()`, `active_window()`, `free_number()` (1 to 9, 0 when all are
  taken), `raise_window(window)`, `action_window(n)` (Alt+1..9) and
  `cycle_windows(forward=)` (F6, Shift+F6) work on the desktop's z-order.
- Menus and clicks: textual-vision closes an open menu on a click outside it, seeing the click as it bubbles
  back to the application, a moment after it happened. A click on the desktop followed at once by one on the
  menu bar came back after the second had opened the menu and closed it (#73). `DropMenuBar` records when it
  was activated (`activated_at`, on Textual's event clock) and `DesktopApp.on_mouse_down` stops textual-vision's
  handler for a click older than that; a click outside an open menu still closes it.
- The desktop is `ui.desktop.DeskTop` (`init_desktop()`), textual-vision's
  with one change: `tile()` without a region arranges the tileable windows in
  `tile_region()`, the desktop less the columns of the docked windows (shown,
  not tileable, not zoomed, against the left or right edge: the explorer).
  Until v0.2.1 Window > Tile covered the explorer
  ([#59](https://github.com/divengine/turboframe/issues/59)).
- A window that opens focuses its widget after the next refresh only while
  it is still the active window (`_focus_when_active`, used by the editor's,
  explorer's and Git's `open_file`): a window the application raised over it
  in the meantime keeps the focus. Until v0.2.1 the editor took it back
  ([#60](https://github.com/divengine/turboframe/issues/60)).
- `busy(label)` is a context manager: a spinner and the label in the status
  line while the block runs (tokens, so nested and parallel jobs stack).
- `run_dialog(dialog)` runs a dialog modally and returns its end command; it
  must be awaited from a worker. `dialog_open()` says whether one is up.
- `ENABLE_COMMAND_PALETTE = False`: Textual's own Ctrl+P palette is off;
  `ui.palette` is TurboFrame's.

Shutdown (`on_unmount`):

1. `process.closing()`: `process.start()` raises `CancelledError` on this
   loop from now on.
2. `await process.settle()`: wait (at most 5 s) until no process is still
   being created. On Python 3.11 and 3.12 (CPython gh-103847) a task cancelled
   while asyncio starts a process waits for pipes that never connect once the
   loop closes, and the loop never closes.
3. `process.kill_all()`: every tracked process still running is killed.

An application that holds unsaved editors or language servers ends them
before it exits: `EditorMixin.close_all()` asks about each dirty editor, and
`LspMixin.lsp_shutdown()` stops every server.

## 2. Composing an application

An application is a `DesktopApp` subclass with the mixins it wants before it
in the bases. The rules that make the order safe are in
[architecture.md, 3.3](architecture.md#33-mixins-with-cooperative-hooks-and-defaults).
The test hosts use these orders:

| Test | Bases |
|---|---|
| `tests/test_editing.py` | `SearchMixin, EditorMixin, DesktopApp`; with the explorer, `ExplorerMixin` first |
| `tests/test_lsp_ui.py` | `LspMixin, EditorMixin, DesktopApp` |
| `tests/test_git_ui.py` | `GitMixin, ExplorerMixin, DesktopApp` |
| `tests/test_explorer.py`, `test_findfiles.py`, `test_palette.py`, `test_language.py` | the one mixin, then `DesktopApp` |

`LspMixin` needs `EditorMixin` (it uses `editor_for` and the editor events).
`SearchMixin` and `FindInFilesMixin` share `search_text` and
`search_options`, so Find and Find in files start from the same text.

The cooperative events flow as follows: `EditorWindow` calls
`app.editor_changed(window)` and `app.cursor_moved(window)` when they exist;
`EditorMixin` calls `after_open`, `after_save` and `after_close`. `GitMixin`
listens to `editor_changed` (gutter marks once typing pauses); `LspMixin`
to all five (the server learns of opens, changes, saves, closes; the status
line shows the problem under the cursor).

## 3. Process management (`turboframe.process`)

Two guards make every child die with the application:

- `options(group=)` returns the keyword arguments for
  `asyncio.create_subprocess_exec`: on Linux a `preexec_fn` that calls
  `prctl(PR_SET_PDEATHSIG, SIGTERM)`, so the kernel ends the child even if
  the application is killed; with `group=True` on POSIX,
  `start_new_session=True`, so the child has no terminal to prompt on and
  `kill_group` reaches what it started.
- `track(process)` keeps it in a module list; `kill_all()` kills what is
  still running. `kill_all` is also registered with `atexit` at import.

`start(*argv, group=, **kwargs)` does both, refuses to start once the loop is
closing, and registers a future while asyncio creates the process, which
`settle()` waits for. `kill_group(process)` sends `SIGKILL` to the group (on
Windows, or for a process without a group, it kills the process alone).

`quiet_env()` turns off prompts and pagers (`GIT_TERMINAL_PROMPT=0`,
`GCM_INTERACTIVE=never`, `GIT_PAGER=cat`, `PAGER=cat`). `run()` streams a
command's lines to `on_line`, sends lines rewritten in place (`\r`) to
`on_progress`, keeps a `\r\n` split across two reads as one line, applies a
timeout, and kills the process (its group with `group=True`) when cancelled.
`communicate()` runs a command to its end with optional input, kills and
reaps it on timeout or cancellation, and returns an `Output`. It reads both
pipes as the process writes and feeds the input at the same time, so neither
side waits on a full pipe, and a timeout returns what had been written until
then (`timed_out=True`). After the kill the pipes get `PIPE_GRACE` (1 s) to
give what is left: a child outside the process group may hold them open.

`command_line()` shows an argv as the platform's shell would take it
(`list2cmdline` on Windows, `shlex.join` elsewhere), and `split_arguments()`
is its inverse: the arguments a program receives from one typed line. On
POSIX that is `shlex.split`; on Windows it is the Microsoft C runtime's rules
(the ones `list2cmdline` writes for): backslashes are literal except before a
quote, `\"` is a quote, `""` inside quotes is a quote, and the quotes are not
part of the argument. Before v0.2.1 Windows used `shlex.split(posix=False)`,
which keeps the quotes in the arguments
([#56](https://github.com/divengine/turboframe/issues/56)). The line is never
a shell expression: no variables, globs, pipes, redirections, `%VAR%` or `^`;
those characters reach the program as typed. Bad quoting splits on spaces
(the v0.2.0 contract) or, with `strict=True`, raises `ValueError` for a
dialog to show. `windows=` picks the rules regardless of the platform, which
the tests use to check both everywhere; a Windows-only test compares the
result with what a child Python receives.

Who uses it: `git.run` (with `group=True` and git's own environment),
`lsp.session` (the server in its own group, tracked, its group killed on
stop), `DesktopApp` (the lifecycle). `files.project_files` calls
`git ls-files` with `subprocess.run` and a 5 s timeout: it is synchronous,
runs in a thread when the UI calls it, and is not tracked.

## 4. Configuration and persistence

- `config.config_home(appdata=)`: `$XDG_CONFIG_HOME`, else `%APPDATA%` on
  Windows (when `appdata`), else `~/.config`. `JsonStore(app, file,
  appdata=)` computes its `path` on each access, so a test that changes the
  environment is honoured. `appdata=False` lets an application keep its
  users' settings under `~/.config` on Windows, where they already are.
- `recent.Recent(store, key="recent", limit=12, kinds=("folders", "files"))`:
  newest first, resolved paths, paths no longer on disk left out when read.
- `ui.history`: one list per `history_id` under `"history"`, newest first,
  at most `MAX_ENTRIES`; `HistoryInput.remember()` adds the line's text when a
  dialog ends with anything but Cancel.
- `DiffView.store`: the side-by-side choice (`SETTING`). A failed save keeps
  the choice for the session.
- `ColorsMixin.colors_store`: `"palette"` (applies at once) and `"colors"`
  (the depth, from the next start).
- `LanguageMixin.language_store`: `"language"`, from the next start.
- `LspMixin.lsp_store`: `"lsp"` (language to a server's name, `"auto"` or
  `"off"`) and `"lsp_commands"` (server name to an argv).
- Language servers' temporary directories: `<cache>/<APP_NAME>/tmp/<pid>-*`
  (`$XDG_CACHE_HOME` when set, else `%LOCALAPPDATA%` on Windows and
  `~/.cache` elsewhere; before v0.2.1 Windows used `~/.cache` too), removed
  when the server stops; those of processes no longer alive are removed when
  the next one starts.
- `ui.history.add` keeps nothing when the store's `save` raises `OSError` (a
  read-only or full disk) and the dialog goes on, as the other settings do
  (before v0.2.1 the error reached the dialog).

`turboframe.testing.isolated_config` points `XDG_CONFIG_HOME`,
`XDG_CACHE_HOME`, `APPDATA` and `LOCALAPPDATA` at temporary folders.

## 5. The editor

`ui.editor`:

- `CodeEditor(TextArea, TVViewMixin)`: the palette's editor theme
  (`editor_theme`, `output_theme`), Borland's selection drawn over the syntax
  colours (its own `_render_line`), Enter that keeps indentation (more after
  `INDENT_AFTER`), the cursor revealed with its line centred
  (`reveal_cursor`; `go_to` calls it after the next refresh). A reveal
  remembers the selection and `scroll_y` it left; if the editor is resized
  before either changes (a zoom whose layout came after the reveal on a slow
  machine), `on_resize` reveals again with the new height, through
  `call_later` because an idle editor may get no further refresh. Sideways
  scrolling is not compared: TextArea scrolls to its cursor by itself. Until
  v0.3.0 such a reveal stayed centred on the old height
  ([#68](https://github.com/divengine/turboframe/issues/68)). It draws
  `set_diagnostics` spans (`diag.error`, `diag.warning`) and `set_marks`
  spans (registered token kinds) over the syntax, git's changed lines
  (`MARGIN_MARKS`) and breakpoints in the gutter, and hosts the completion
  list, the signature box and the documentation box
  (`ui.completion`). It asks the application for completions and signatures
  through the methods listed in
  [architecture.md, 4.2](architecture.md#42-what-an-application-supplies);
  without them it is a plain editor.
- `EditorWindow(TVWindow)`: one file. `saved_text` and `stamp` are what was
  read or last saved; `dirty` is `editor.text != saved_text`; the bottom
  border shows `* line:column`. Untitled windows are `NONAME00`,
  `NONAME01`... `moved(new)` follows a rename. `LF` (False by default) set
  True makes the editor hold `\n` text and keeps the file's newline in
  `newline`, which a save writes back; `read(path)` reads a file the way the
  class says (`files.read_source(lf=LF)`). See architecture.md, 3.7.
- `OutputWindow`: read-only text in the Output colours. `LogWindow`: an
  Output window that keeps the last `LIMIT` (2000) lines and follows the end;
  the git log window is one.

Tree-sitter grammars colour the languages Textual knows when
`textual[syntax]` is installed; `themes.treesitter_tokens(prefix)` registers
their capture names as token kinds.

`ui.editing.EditorMixin` owns the flows: `new_file`, `open_file` (via
`EDITOR_WINDOW.read`, or raises the window that has the file),
`choose_and_open`, `save` (via `files.write_source` with the window's
`newline`; on `ChangedOnDisk` it
asks `overwrite_changed`; untitled windows go to Save as), `save_as` (asks
before replacing a file, refuses a file open in another window), `save_all`,
`close_editor`, `close_window`, `close_all`, `request_close` (the close icon),
`goto_line`, `goto_location(path, start, end)` (a location from Find in files,
references, problems), `select_in`, `select_in_lf` (offsets counted with
`\n` in a file that has `\r\n`). After a save it refreshes the explorer's
members and git's state when the application has them.

`ui.searching.SearchMixin` runs Find, Replace and Search again over
`search_target()` (the active editor): the initial text is the selection,
the word under the cursor or the last text; a search wraps around
(`search.find_wrapping`) and says so; Change all is one edit that one Undo
restores, or asks per match (`replace_prompt`: Yes, No, All, Cancel).

## 6. The explorer

`ui.explorer`:

- `ExplorerTree(FilteredTree, DirectoryTree, TVViewMixin)`: the open folder.
  Files that `unfolds(path)` says have members get a `FileEntry` and unfold
  into `MemberEntry` nodes from `members(path, text)` (files over
  `MEMBERS_MAX_BYTES` unfold into nothing). Typing filters the whole tree,
  reading unopened folders for matches (`find_in_tree`, bounded). Git's state
  is drawn beside each name (`set_git`). Keys and the local menu post
  `ExplorerTree.Request` messages; a drag posts `Drop`; a member chosen posts
  `MemberSelected`.
- `ExplorerWindow(TVWindow)`: holds the tree (`TREE`), its bottom border
  carries git's branch line.
- `ExplorerMixin`: does what the tree asks. Every operation stays inside the
  open folder (`in_folder`); the open folder itself is never deleted; a
  delete names the windows with unsaved changes; editors follow a rename or a
  move (`paths_moved`); a file with unsaved changes is never replaced or
  closed by an operation. Names are checked (`bad_name`); a paste of a name
  that exists makes a copy name (`copy_name`).

Reloads keep the cursor and the scroll (`_keep_scroll`), and a reload
compares the folder's entries on disk (`disk_entries`, read in a thread) with
the entries shown (`shown_entries`) under the tree's `lock`, so a folder that
a running reload has half rebuilt is not reloaded again (the divide#16 fix).

## 7. File watching

`turboframe.watch.FolderWatcher(on_change, on_error, delay=0.3,
max_watched=64, max_pending=128, observer_factory=None)`:

- **The watched set.** `set_folders(folders)` watches exactly those folders,
  each one alone (not recursively), at most `max_watched` (watchdog runs a
  thread per watch). The explorer gives the root and every folder shown open
  (`watched_folders`, shallow first). A folder the system refuses (a limit,
  permissions, a network filesystem) is reported once through `on_error` and
  left out; nothing polls instead. Too many folders are reported once too.
- **Events.** Created, deleted and moved entries make their folder (both
  folders, for a move) *affected*; a file's contents changing does not. On
  macOS a folder's own "modified" event also counts (`MODIFIED_FOLDERS`),
  because FSEvents may report only that. Paths are mapped back through the
  real path (macOS's `/private/var`).
- **Batches.** The first event starts a `threading.Timer` of `delay`
  seconds; events meanwhile join it; then `on_change(Batch)` is called once
  with the affected folders, without repeats.
- **Generations.** `set_folders` with a different set, and `stop()`, add one
  to `generation`. A `Batch` carries the generation it was gathered in, and
  `is_current(batch)` is False for one gathered before a change of the set,
  so stale batches are dropped. Setting the same folders again changes
  nothing.
- **Storm bound.** Past `max_pending` affected folders the batch says
  `everything=True` (refresh every watched folder) instead of growing.
- **Thread handoff.** `on_change` and `on_error` run on watchdog's or the
  timer's thread. `ExplorerTree._changed_elsewhere` hands the batch to the UI
  thread with `app.call_from_thread`; `_apply_changes` drops stale batches
  and runs `_refresh_folders` in a worker (group `explorer-watch`), which
  reads only folders whose entries differ from what is shown, ancestors
  first.
- **Without watchdog.** `watchdog` is imported in `_ensure_observer`, the
  first time a folder is scheduled. Tests pass an `observer_factory`.
  `ExplorerTree.watcher_factory` is None when watchdog is not installed; the
  tree then refreshes with Ctrl+R only.

The tree calls `watch_update()` after its shape changes (a node expanded or
collapsed, a folder queued for loading: see
[architecture.md, 3.9](architecture.md#39-small-fixes-with-a-reason-worth-keeping)),
once per refresh.

## 8. Language servers

### 8.1 The session (`turboframe.lsp.session`)

`LspSession(server, command, root, on_diagnostics=, on_message=,
on_progress=)` wraps pygls's `BaseLanguageClient`:

- `start()`: a temporary directory (`server_temp_dir`), `prepare(temp)`, the
  process started with `start_io` in its own process group
  (`process.options(group=True)`) with `TMPDIR`, `TEMP` and `TMP` pointing
  at it, tracked by `turboframe.process`. Its stderr is drained into the last
  20 lines (a full pipe would stop the server). `initialize` advertises
  UTF-16 positions, snippets, Markdown, configuration and work-done
  progress, with `ServerSpec.init_options`. A failure sets `failed` with a
  translated reason and returns False.
- Cancelled while starting, or `stop()` called meanwhile: the process that
  exists is killed with its group.
- Documents: `open`, `change` (the whole text, versioned), `save`, `close`.
- Requests: `completion`, `resolve`, `hover`, `signature`, `definition`,
  `references`, each with a timeout. Server requests are answered as
  dismissed (it never prompts); `workspace/configuration` is answered from
  `settings()` by section.
- `stop()`: `shutdown` and `exit` when ready, wait, kill, then kill the group
  (children such as node), stop the client, remove the temp directory.

`ServerSpec` describes a server (name, command, language, settings section,
URL, project-local binaries, initialization options); `find_command(server,
root, override, folders=)` finds its program. `diagnostics_in(text, items,
source, keep=)` turns protocol diagnostics into the editor's offsets.

### 8.2 The UI side (`turboframe.ui.lsp.LspMixin`)

- One session per server name. `lsp_server_for(editor)` picks the server of
  the editor's language from `LSP_SERVERS` and the store's choice (`auto`:
  the first whose command is found; `off`: none).
- `lsp_changed(window)` debounces with a timer (`SYNC_AFTER`, 0.25 s); the
  `lsp_sync` worker calls `lsp_ensure`, which starts the server once (a
  concurrent caller awaits the same future), shows a spinner while it
  starts, remembers a failure so it is not retried until a restart, and
  then tells every editor of that server its text.
- Guards: nothing starts a server once the application is exiting
  (`lsp_shutdown` sets it; an application's own `exiting` attribute counts
  too); a session stopped while it was starting is stopped again when its
  start returns.
- A stop does not cancel the editors' pending syncs: an editor that still
  wants a server gets one again when its sync runs, even one that comes while
  `lsp_ensure` is discarding a start the stop cut short (after `starting`
  is released). To disable a server for good, the store's choice is `"off"`,
  or the application is exiting. A test that drives `lsp_ensure` and
  `lsp_stop` itself keeps the opened file's sync out of its way
  (`SYNC_AFTER`); `tests/test_lsp_ui.py` forces that order to pin the
  behaviour ([#65](https://github.com/divengine/turboframe/issues/65)).
- Completion (v0.3.0, [#69](https://github.com/divengine/turboframe/issues/69)).
  `LspSession.request(method, params, timeout)` sends each request with an
  id of its own and, when the time runs out or the awaiting task is
  cancelled, tells the server to drop it (`$/cancelRequest`): pygls 2.1
  does not, so a slow server computed every request nobody waited for.
  `complete()` raises `LspTimeout` or `LspRequestFailed` (both
  `LspNoAnswer`) instead of answering `([], False)`, which is the server's
  empty answer only; `completion()` keeps the v0.2 contract on top of it.
  `LspMixin` keeps one completion in flight per editor (`completing`): a
  new one, automatic or explicit (Ctrl+Space), cancels the one before, in
  the server too, so the explicit one waits at most for the one already
  being computed. An explicit request out of time (`COMPLETION_TIMEOUT`,
  10 s) is asked once more (`COMPLETION_RETRY`, 10 s) only while nothing
  changed (the same document version, text and offset); then the user is
  told the server did not answer in time. An automatic one shows and says
  nothing. Closing the editor cancels its completion. Tested against
  `tests/slow_lsp_server.py`, a server that computes one completion at a
  time.
- Diagnostics go to the editor (`set_diagnostics`) and to the Problems
  window; progress to a bar in the status line; Go to definition and Find
  references open `goto_location`; Go back returns to the last
  `BACK_DEPTH` places.
- Pure helpers: `completion_result` (server items to the completion list,
  `LSP_NAME`, `LSP_SIGILS`, `lsp_normalize`), `signature_layout`,
  `reference_items`, `lf_offset`.

## 9. Git

### 9.1 The service (`turboframe.git`)

Every operation runs the system's `git` through `process.run` with
`group=True` and `process.quiet_env()` minus `GIT_DIR` and `GIT_WORK_TREE`,
and with `-c core.quotepath=false -c color.ui=false --no-pager`. It reads
machine formats (`status --porcelain=v2`, `for-each-ref`, `log` with
separators, blame's porcelain) into dataclasses (`Status`, `Change`,
`Commit`, `Details`, `BlameLine`, `Branch`, `Stash`, `Diff`). Remote
operations stream their output and progress. Nothing can prompt: there is no
terminal (own session) and git's prompts are off; a remote that needs a
passphrase fails and says so. `GitError` carries git's message.

### 9.2 The windows and the mixin (`turboframe.ui.git`)

- Windows: `GitChangesWindow` (areas: conflicts, staged, changes, untracked;
  the diff of the focused file beside it), `GitHistoryWindow` (commits with
  the branch graph; the commit under the list), `GitBranchesWindow` (local,
  remote, stashes), `DiffWindow` (a `DiffView`), `BlameWindow`,
  `GitLogWindow` (a `LogWindow`), `CommitDialog`.
- `git_command(command)` returns True for every value of `GIT_COMMANDS` and
  False for anything else, as the other dispatchers (a bool since v0.2.1).
- `GitMixin.GIT_FEATURES` is a subset of `FEATURES` = blame, branches,
  discard, amend, stash, merge, remote, new_branch. A command whose feature
  is missing is not in `git_commands()` nor in `git_menu_items()`; an action
  whose feature is missing (`ACTION_FEATURES`) is ignored even when a key or
  a hand-posted command asks for it. `frozenset()` leaves Changes with stage
  and commit, History and the diffs.
- State: `start_git_watch()` reads `git.status` every `GIT_REFRESH` seconds
  (5.0) in an exclusive worker and after every Git action; the explorer's
  marks, its border line and the editors' gutter marks follow. Typing in an
  editor marks its gutter again once the keys pause.
- After git changes files (discard, switch, pull, stash),
  `git_files_changed(paths)` reloads the explorer and re-reads the editors
  that hold those files and have no unsaved changes; the others are named in
  a notification.
- Pull, push and fetch run under the progress box (`ui.progress`), their
  output in the Git log window.

## 10. Smaller pieces

- `ui.findfiles.FindInFilesMixin.find_in_files()`: the dialog, then
  `files.project_files` and `search` in threads (`asyncio.to_thread`) under
  `busy`, bounded by `files.MAX_FILES`, `MAX_MATCHES` (2000) and
  `MAX_SECONDS` (20); open editors are searched as edited. Results go to a
  `FindResultsWindow`, whose Enter calls `goto_location`.
- `ui.palette.PaletteMixin.palette(commands=)`: one dialog, two modes (`>`
  switches to commands); fuzzy `match` and `rank`; the commands come from the
  menu bar (`menu_items`), the recent ones from the `"commands"` history.
  The dialog opens at once with `files=None`; the files
  (`palette_items(commands=False)`, a `git ls-files` or a walk) are read with
  `asyncio.to_thread` and given with `set_files`, so neither the commands nor
  the screen wait on the listing; Go to file says it is reading meanwhile.
  `list_ready` is True once the first `refilter` ran and, in Go to file, the
  files are there: an Enter that comes before is kept (`enter_waiting`) and
  acts on the list when `refilter` fills it, so a name and Enter typed at once
  open the file. Until v0.2.1 the listing ran on the event loop each time the
  dialog opened ([#54](https://github.com/divengine/turboframe/issues/54)) and
  such an Enter was dropped
  ([#58](https://github.com/divengine/turboframe/issues/58)). An override of
  `palette_items` must therefore be safe in a thread for the files.
- `ui.progress.run_with_progress(app, ...)`: runs a coroutine under the box;
  Esc cancels it (and with it any `communicate` or `run` it awaits, which
  kill their process).
- `ui.localmenu.pop_local_menu(app, menu, at)`: a modal `MenuBox` at a
  screen place, kept on screen; it answers only with commands of the menu's
  enabled items.
- `ui.debugwindows`: `ListWindow` and `CallStackWindow` in the debugger's
  colours (`debug-*` roles); what a debugger is stays in the application. An
  empty window shows `empty_text()`: `EMPTY` through TurboFrame's `_()` by
  default, which an application with its own `EMPTY` overrides to use its
  domain (v0.2.1, [#55](https://github.com/divengine/turboframe/issues/55)).

## 11. Known limits

None known. The defects found while divide and turbodoo adopted v0.2.0
(issues #50 to #56 and #58 to #60) are fixed in 0.2.1; each fix is described
with its component above and listed in the decision log of
[architecture.md](architecture.md#8-decision-log). A new one becomes a `bug`
issue with a test that reproduces it, and is listed here until it is fixed.
