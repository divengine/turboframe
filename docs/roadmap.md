# Roadmap

Status: **stage 2, v0.8.2 released.** Stage 1 (the extraction of the
shared infrastructure) is complete and adopted by divide and turbodoo; v0.2.1
fixed what they met. Stage 2 brought the web mode
([#67](https://github.com/divengine/turboframe/issues/67), v0.3.0) and the
embedded terminal, the console
([#21](https://github.com/divengine/turboframe/issues/21), v0.4.0), and the hosted web mode
([#90](https://github.com/divengine/turboframe/issues/90), v0.5.0), with its maintenance releases v0.5.1, v0.5.2 and v0.5.3, then v0.6.0 (#11 to #13) and its maintenance release v0.6.1, v0.7.0 (#14 to #20, #22) and v0.8.0 (the rest of #21), with its maintenance releases v0.8.1 and v0.8.2.

## 1. Implemented

### 1.1 v0.1.0: the foundation

Steps 0 to 5 of the original plan (section 4), released together:

| Area | Modules |
|---|---|
| Core | `process`, `git`, `search`, `lsp` (positions, snippets, hovers), `text`, `i18n` (the framework's domain and its Spanish catalogue) |
| UI | `ui.app` (`DesktopApp`), `ui.desktop` (bars, `FRAMEWORK_COMMANDS`), `ui.windows`, `ui.filter`, `ui.dialogs`, `ui.history`, `ui.progress`, `ui.themes`, `ui.colors`, `ui.shadow`, `ui.icons`, `ui.diffview`, `ui.compat` (Alt keys) |
| Tests | `testing` (`wait_for`, `isolated_config`), `testing.terminal` (the real-terminal plugin) |
| Packaging | GitHub Releases with the wheel, the sdist and `SHA256SUMS`; Linux and Windows CI |

Notes: [releases/0.1.0.md](../releases/0.1.0.md).

### 1.2 v0.2.0: stage 1 complete

Every row of the [extraction matrix](extraction-matrix.md) that was left for
later, and what a second survey of both applications found generic:

| Area | Modules |
|---|---|
| Core | `files`, `config`, `recent`, `watch` (extra `watch`), `lsp.session` (extra `lsp`), `i18n_tools` (extra `i18n`); `i18n.Domain`, `choose_language`; `process.communicate`, `command_line`, `split_arguments` |
| UI | `ui.editor` (`CodeEditor`, `EditorWindow`, `OutputWindow`, `LogWindow`), `ui.completion`, `ui.editing`, `ui.searching`, `ui.lsp`, `ui.findfiles`, `ui.explorer`, `ui.localmenu`, `ui.git`, `ui.debugwindows`, `ui.palette`, `ui.language`; `themes.treesitter_tokens`; `compat.install_cell_scrollbars` |
| Tests | `testing.i18n`, `testing.dialog_ready` |

What stays in the applications, and why, is
[extraction-matrix.md, section 4](extraction-matrix.md#4-what-stays-in-the-applications-and-why).
Notes: [releases/0.2.0.md](../releases/0.2.0.md).

### 1.3 v0.2.1: maintenance after adoption

The defects divide and turbodoo met while adopting v0.2.0 (#50 to #56, #58
to #60), each with a regression test, and one opt-in addition for them:
`EditorWindow.LF` with `files.read_source(lf=)` and `write_source(newline=)`
(`\n` text, the file's newlines kept). No new component. Notes:
[releases/0.2.1.md](../releases/0.2.1.md).

### 1.4 v0.3.0: the web mode

The first release of stage 2, in the order the plan set: the intermittent
failures #65 and #68; the completion defect #69 that turbodoo found with a
slow server; the web mode #67 (`app --web 127.0.0.1:9090 --res 120x60`,
[web.md](web.md)), with divide as its pilot; the menu that closed right after
it opened, #73, found by the web mode's browser tests and reported to
textual-vision; and the cookie two web servers shared, #77. Each in its own
pull request. Notes: [releases/0.3.0.md](../releases/0.3.0.md).

### 1.5 v0.4.0: the console

The embedded terminal of #21, designed first ([console.md](console.md), #80)
and built in the order its section 12 gives, one pull request per part: the
channel and the VT adapter (#81), the emulator on pyavt (#83), the session
(#84), local programs on a PTY or ConPTY (#85), the view, window and mixin
(#86), the example and its real-terminal acceptance (#87), the browser and
frozen acceptance and the performance measures (#88), the guide and the
release (#89). SSH stays in Turbops, which can give a console its own
channel. Notes: [releases/0.4.0.md](../releases/0.4.0.md).

### 1.6 v0.5.0: the hosted web mode

The hosted web mode of #90: accounts in a YAML file, a login desktop, sessions
with limits, expiry and reconnection, a User menu, and workspaces behind a
rooted virtual file system. Designed first ([multiuser-web.md](multiuser-web.md)),
then built in the order of its section 15, one pull request per part. The
local `--web` mode and native mode do not change. Pull requests #91 to #104;
the guide is [hosted-web.md](hosted-web.md). Notes: [releases/0.5.0.md](../releases/0.5.0.md).

Isolation ([multiuser-web.md](multiuser-web.md), 11): one interface with a backend per
platform. Linux has bubblewrap. Windows has AppContainer with a job object, whose
gate of negative tests passed. macOS has no adequate mechanism, so there programs and consoles
stay disabled in the hosted mode, with a message.

Also in v0.5.0, independent of the web mode: six window palettes (#652,
[window-palettes.md](window-palettes.md)), `TVWindow(palette="cyan")` and the
others, drawn by every theme in its own colours.

### 1.7 v0.5.1: two fixes

The hosted sign-in's focus when Login is pressed with a field empty (#106),
and a save on Windows that tries again, a few times, a file another program
holds open (#109). Notes: [releases/0.5.1.md](../releases/0.5.1.md).

### 1.8 v0.5.2: the console on uv's Pythons

A console can start local programs on the Pythons uv installs, whose
`os.posix_spawn` has no `setsid` (#112). Notes:
[releases/0.5.2.md](../releases/0.5.2.md).

### 1.9 v0.5.3: the signals of a console's programs

A console's local programs start with SIGPIPE and SIGXFSZ at their default
action, which Python ignores (#115). Notes:
[releases/0.5.3.md](../releases/0.5.3.md).

### 1.10 v0.6.0: the catalog, commands and the desktop's windows

The example catalog and three starters (#11), commands defined once (#12),
and the desktop's windows: docked windows, split panes, tabbed documents, the
window list and the layout kept between runs (#13). Notes:
[releases/0.6.0.md](../releases/0.6.0.md).

### 1.11 v0.6.1: the keys stay in an open menu

A focus restore queued when a window came up, or a window brought up from
code, no longer takes the keys from an open menu; when the menu closes, the
window on top has the focus where it had it (#135). Notes:
[releases/0.6.1.md](../releases/0.6.1.md).

### 1.12 v0.7.0: forms, data, settings, viewers, charts, tasks and the contract

Forms and wizards (#14), file dialogs' options (#15), large data a page at a
time (#16), settings, themes and keys (#17), viewers and the system's
clipboard (#18), charts, colours and images (#19), tasks, notifications and
inline applications (#20), and the interaction and quality contract (#22).
Notes: [releases/0.7.0.md](../releases/0.7.0.md).

### 1.13 v0.8.0: the UI inspector and the form designer

The rest of #21 after the console: `ui.inspector`, the running application's
widget tree (Ctrl+F12 under `TURBOFRAME_INSPECTOR=1`), and `ui.designer`, a
form put together field by field, tried at once and written out as a
dataclass ([designer.md](designer.md)). Notes:
[releases/0.8.0.md](../releases/0.8.0.md).

### 1.14 v0.8.1: RecordTable and Textual's loading

`RecordTable` no longer overrides Textual's `loading`: a table built inside a
running application no longer raises, and while a page comes it keeps the
focus and scrolls; the state is `RecordTable.fetching`. `ui.filter.Filterable`
is the public name of the filter mixins' base (#146). Notes:
[releases/0.8.1.md](../releases/0.8.1.md).

### 1.15 v0.8.2: a key in a busy console

The focused console's output goes first: it feeds a 10 ms slice before it
yields, and while it has output the others wait 50 ms between two pieces. A
channel reads ahead 256 KiB instead of 1 MiB. A key typed in one of eight
consoles that flood the screen showed in 2 s; it now shows in tens of
milliseconds on Linux. Notes: [releases/0.8.2.md](../releases/0.8.2.md).

## 2. Now

### 2.1 After v0.5.0

- macOS stays without programs in hosted mode (owner's decision, 2026-12-26,
  [multiuser-web.md, 11.6](multiuser-web.md)). Possible later: per-session cgroups on Linux;
  a seccomp profile; per-destination network rules; git and language servers in
  hosted sessions (they need the workspace's real paths).

### 2.2 After v0.4.0

- divide pins v0.3.0 and pilots the web mode; nothing it uses changed since,
  so moving is its choice. turbodoo moved to v0.5.1, then v0.5.3; it opens no
  console yet. Each release's notes end with the steps
  ([coordination.md](coordination.md)).
- Turbops replaced its console prototype with TurboFrame's console (v0.4.0)
  and an SSH channel of its own, and pins v0.5.1; v0.5.2 and v0.5.3 fix the
  console on Linux. TurboFrame does not change Turbops.
- The rest of #21 (UI inspector, form designer) shipped in v0.8.0; a layout
  designer is deferred.
- #75 (native mode slow to react after a long idle period) waits for a
  manual reproduction; it does not block anything.

### 2.3 Before: frozen at v0.2.1

- Both consumers adopted v0.2.0 (divide `0bb7bca`, turbodoo `503048a`), each
  in its own pull requests ([coordination.md](coordination.md)), and move to
  v0.2.1 at their own pace: the integration notes are the last sections of
  [releases/0.2.1.md](../releases/0.2.1.md).
- The defects they met, issues #50 to #56 and #58 to #60, are fixed in
  v0.2.1, each with a regression test that fails on v0.2.0.
- A defect an application meets becomes a `bug` issue here with a test that
  reproduces it, and a patch release (`0.2.x`). Nothing else changes the
  framework before stage 2.

## 3. Next: stage 2

Stage 2 is tracked in issue #9 (the epic). It started after the applications
adopted stage 1, with the web mode (#67). Its scope is decided there, not in
this document.

The epic begins with #10, #11 and #22. #10's first version is
[capability-matrix.md](capability-matrix.md): TurboFrame stays on Textual
and textual-vision, most of Terminal.Gui v2 is already there, and the few
gaps fall into #13, #14, #16, #18 and #19. The catalog (#11) is
`examples/catalog`: each scenario a short function in `scenarios.py`, its
widgets used as they are when they are Textual's or textual-vision's, found
by typing, with its code (F4) and in every theme; each new component adds a
scenario and its test (`tests/test_catalog.py`). The starters are
`examples/starters` (a minimal desktop, a CRUD and an inline picker), with
the code each takes measured by `tools/code_size.py` (examples/README.md).
Commands (#12) are `turboframe.ui.commands`: each defined once, with its
state, scope, keys changed by name, hints and the focus given back to the
window brought up; `examples/commands` shows them. The windows (#13): Cascade
beside the docked windows, every window kept inside a smaller terminal, the
window list (Alt+0), the layout kept between runs (`turboframe.ui.layout`),
windows docked at a side (`DeskTop.dock`), split panes (`turboframe.ui.panes`)
and tabbed documents (`turboframe.ui.tabs`), in `examples/workspace`.
Forms (#14): typed input lines and the calendar (`turboframe.ui.fields`:
numbers, dates and times that spin with Up and Down, a calendar in a
dialog), typed forms over dataclasses with their checks and an error
summary, the form dialog (`prompt`) and wizards (`turboframe.ui.forms`), in
`examples/forms`; the CRUD starter's dialog is now a form.
File dialogs (#15): the file dialog's options (file types, sorting, hidden
files, breadcrumbs, several files, Save's checks, unreadable folders and
links) and `open_files`, `save_file` and `choose_folder`, in
`examples/files`; its old calls are unchanged.
Large data (#16): `ui.data`, a `DataTable` fed by a data source a page at a
time (sorting, filtering, marks, editable cells, actions, stale loads
dropped) and a `Tree` whose children come when opened, in `examples/data`.
Settings, themes and keys (#17): `turboframe.settings` (typed settings
in layers, versions and migrations, corrupt files kept aside), themes of
the user's with a theme editor, and a keys editor, in `examples/settings`.
Viewers (#18): `ui.textview` (a text file of any size, read a screen at a
time, with Find and Go to line), `ui.hexview` (a file's bytes, changed only
in Editing mode, with undo and an atomic save) and `ui.clipboard` (the
system's clipboard), in `examples/viewers` with code read only and
Markdown; the character map stays deferred.
Charts, colours and images (#19): `ui.colorpicker` (the theme's 16
colours or a `#RRGGBB`, a background and attributes; Pick... in the theme
editor), `ui.charts` (`BarChart` with a legend, in colour, monochrome or
ASCII; `Chart`, plots on axes through textual-plotext, the extra
`charts`) and `ui.images` (`ImagePreview` through textual-image, the extra
`images`: Kitty, Sixel or half cells, the file's name and size otherwise),
in `examples/charts`.
Tasks, notifications and inline applications (#20): `ui.tasks`
(background tasks with progress, a dialog to wait for one or send it to
the background, the task list, cancellation that kills their processes,
error reports with the traceback; cancelled and waited for when the app
closes), `ui.notices` (the notifications already gone) and `ui.inline`
(a task under a bar inline, then back to the shell), in `examples/tasks`.
The interaction and quality contract (#22): [interaction-contract.md](interaction-contract.md)
(keyboard only, the mouse's keys, focus, resize, widths in cells, the
clipboard's routes, few colours or none, localization, platforms),
`ui.contract` (the rules as checks an application runs on itself),
`text.fit_cells` (cut by grapheme and padded by cells), themes checked with
16 colours and in greys (`themes.legibility_problems`; the theme for greys
under `NO_COLOR`), in `examples/quality` and the real-terminal test
RT-TF-6.
The UI inspector and the form designer (#21, the rest of the issue after the
console): [designer.md](designer.md), `ui.inspector` (the widget tree of
the running application, Ctrl+F12 under `TURBOFRAME_INSPECTOR=1`) and
`ui.designer` (a form field by field, previewed without executing anything,
written out as a dataclass), in `examples/designer`; released in v0.8.0. A layout designer is deferred.

## 4. History: the original plan

The proposal planned six steps, each with its own release. They were
delivered together as v0.1.0, and the "later" rows as v0.2.0:

| Step | Planned | Delivered |
|---|---|---|
| 0 | Documents, packaging skeleton (`0.1.0.dev0`), `tests.yml` | v0.1.0 |
| 1 | `turboframe.process`, the first component (planned as v0.1.0) | v0.1.0 |
| 2 | Test utilities, glyph policy, Alt keys (planned as v0.2.0) | v0.1.0 |
| 3 | Themes, shadows, filter, window chrome, search core (planned as v0.3.0) | v0.1.0 |
| 4 | Histories, dialogs, progress box, bars (planned as v0.4.0) | v0.1.0 |
| 5 | `DesktopApp`, git service, diff view, locations window, i18n domain (planned as v0.5.0) | v0.1.0 |
| Later | Find files, Colors, LSP, completion, explorer, watching, editor, git windows, harness, catalogue tooling | Colors, LSP positions and the harness in v0.1.0; the rest in v0.2.0 |

Why `turboframe.process` came first: both applications relied on it in every
session; each copy had a fix the other lacked (divide the closing-time fix for
CPython gh-103847, turbodoo the process-group kill), so the merged component
gave each consumer something it did not have; it was small, standard library
only, with no private APIs; its tests already waited for process state.

## 5. Decisions

| ID | Decision | Outcome |
|---|---|---|
| D-1 | Licence: keep GPL-3.0-or-later, or grant a permissive licence for extracted code | GPL-3.0-or-later; no grant has been made, and v0.1.0 and v0.2.0 are GPL-3.0-or-later ([licensing.md](licensing.md)) |
| D-2 | First component | `turboframe.process`, in v0.1.0 |
| D-3 | Reserved command range `Command.USER + 10000` to `+ 10999` | In use ([architecture.md, 3.2](architecture.md#32-commands-a-reserved-range-not-a-registry)) |
| D-4 | Whether the TurboFrame workstream may open informational release issues in the consumer repositories | Announcement only, as described in [coordination.md, 4](coordination.md#4-release-and-migration-flow) |
| D-5 | macOS outside the required CI matrix | In effect: `macos.yml` runs only by hand |
