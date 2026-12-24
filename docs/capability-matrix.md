# Capability matrix (issue #10)

Status: first version, checked on 21 December 2026. It maps what
[Terminal.Gui](https://github.com/tui-cs/Terminal.Gui) v2 offers an application to what TurboFrame's
stack already gives, says for each gap where it belongs, and records why TurboFrame stays on Textual. It
is a decision document, not a plan to port Terminal.Gui: issue #9 asks for its functional coverage, not
its classes.

Versions compared:

| Project | Version | Licence |
|---|---|---|
| Terminal.Gui (C#) | v2.6.0, 21 Nov 2026 | MIT |
| Textual | 8.2.8 (TurboFrame requires `>=8.2,<9`) | MIT |
| textual-vision | 0.0.1 (pinned) | Apache-2.0 |
| TurboFrame | v0.6.0 | GPL-3.0-or-later |

## 1. How to read it

Each capability gets one class, the one that decides where its code goes:

| Class | Meaning | Where the work goes |
|---|---|---|
| **native** | Textual or textual-vision already has it; an application uses it as it is | an example in the catalog (#11), no wrapper |
| **compose** | made from existing widgets, with TurboFrame's conventions (dialog frame, hotkeys, histories, themes) | a TurboFrame module |
| **extend** | needs a new widget or behaviour that no dependency has | a TurboFrame module, with tests and an example |
| **upstream** | a gap or defect in textual-vision or Textual | an issue or pull request there ([architecture.md, 6](architecture.md#6-upstream-first)) |
| **integration** | a maintained third-party package does it; TurboFrame may offer it behind an extra | an optional extra, never required |
| **defer** | no consumer needs it, or the cost is out of proportion | nothing now |

"TurboFrame" in the tables means v0.6.0. The family column names the stage 2 issue that would carry
the work.

## 2. Views

### 2.1 Input and selection

| Terminal.Gui v2 | Textual 8.2 / textual-vision | TurboFrame | Class | Family |
|---|---|---|---|---|
| Button | `Button`; textual-vision `Button` (Turbo Vision look, commands, default button) | used by every dialog | native | |
| CheckBox (two or three states) | `Checkbox`, `Switch`; textual-vision `CheckBoxes` (a cluster, bitmask) | used in Find, Find in files | native; three states: defer | |
| OptionSelector (radio group) | `RadioSet`; textual-vision `RadioButtons` | used in dialogs | native | |
| FlagSelector | `SelectionList`; textual-vision `CheckBoxes` | | native | |
| DropDownList (combo box) | `Select`; textual-vision `ComboBox` | `HistoryInput` (a line with its history) | native | |
| TextField | `Input` (validators, suggester, restrict, password, max length); textual-vision `InputLine` | `HistoryInput` | native | |
| TextValidateField (masked) | `MaskedInput`, `Input(validators=...)` | | native | |
| NumericUpDown | `Input(type="integer")` without buttons | `ui.fields.NumberField`: a whole number or a `Decimal`, a range, Up and Down, Page Up and Page Down, the wheel | composed | #14 |
| DateEditor, TimeEditor | `MaskedInput` with a template | `ui.fields.DateField` (ISO 8601, spins by day and month), `TimeField` (HH:MM or HH:MM:SS, round the clock) | composed | #14 |
| DatePicker (calendar) | none | `ui.fields.Calendar`, `CalendarDialog`, `pick_date`; Ctrl+Down or Alt+Down in a `DateField` | extended | #14 |
| ColorPicker, ColorPicker16, AttributePicker | none | `ColorGrid`, `ColorDialog`, `pick_colour`, `pick_attribute`, `Attribute` (`ui.colorpicker`): the theme's 16 colours or a `#RRGGBB`, a background, bold, italic, underline and reverse; the theme editor's Pick... | extend (see 5.2) | #19 |
| LinearSelector, LinearRange (slider-like) | none | | defer (see 5.2) | #14 |
| Link | `Link` | | native | |

### 2.2 Lists, tables and trees

| Terminal.Gui v2 | Textual 8.2 / textual-vision | TurboFrame | Class | Family |
|---|---|---|---|---|
| ListView | `ListView`, `OptionList`; textual-vision `ListBox`, `ListViewer` | `FilteredList` (filter by typing), `WheelList`, `LocationsWindow` | native, composed | |
| TableView (infinite scrolling, table source) | `DataTable` (rows held in memory, sorting, cursor kinds) | `RecordTable` (`ui.data`): a `DataTable` fed by a `DataSource` a page at a time, typed `Column`s, a record's key kept across sorts and filters, stale loads dropped, marks, editable cells, a local menu of actions | native, extended | #16 |
| TreeView | `Tree`, `DirectoryTree` | `FilteredTree`, `ExplorerTree` (follows the disk), `RecordTree` (`ui.data`: children asked for when a node is first opened) | native, composed, extended | #16 |

### 2.3 Text

| Terminal.Gui v2 | Textual 8.2 / textual-vision | TurboFrame | Class | Family |
|---|---|---|---|---|
| Label | `Label`, `Static`; textual-vision `Label` (hotkey that focuses its link) | | native | |
| TextView (multi-line editor) | `TextArea` (undo, selection, syntax highlighting, line numbers) | `CodeEditor`, `EditorWindow` (atomic saves, newlines, language servers) | native, composed | |
| Code (read-only highlighted code) | `TextArea(read_only=True, language=...)` | `CodeEditor` read-only | native | |
| (a text file of any size, read only) | none: `TextArea` and `Log` hold every line | `TextFileView`, `TextFileWindow` (`ui.textview`): lines indexed in the background, read when drawn, Find, Go to line | extend | #18 |
| Markdown, MarkdownCodeBlock, MarkdownTable | `Markdown`, `MarkdownViewer` | shown in `examples/viewers` | native | #18 |
| HexView | none | `HexView`, `HexWindow` (`ui.hexview`): read a page at a time, changes only in Editing mode, undo, an atomic save | extend | #18 |
| CharMap | none | | defer | #18 |

### 2.4 Dialogs and wizards

| Terminal.Gui v2 | Textual 8.2 / textual-vision | TurboFrame | Class | Family |
|---|---|---|---|---|
| Dialog | `ModalScreen`; textual-vision `Dialog` | `TVDialog`, `DialogScreen`, `MessageBox`, `confirm`, `information`, `InputDialog`, `GotoLineDialog`, `SearchDialog` | composed | |
| Prompt&lt;T&gt; (any view in an OK/Cancel dialog, typed result) | `push_screen_wait` | `run_dialog`, `InputDialog`; `ui.forms.prompt(app, Model, title)`: a form made from a dataclass, returns an instance or None | composed | #14 |
| Typed forms (fields bound to a model, validation, an error summary) | `Input(validators=...)` checks one line | `ui.forms.Form`: a control for each field of a dataclass, chosen by its type; each field's validators, a check of the whole instance, the summary under the fields, the focus on the first wrong control | composed | #14 |
| Wizard, WizardStep | `ContentSwitcher` | `ui.forms.Wizard`, `WizardStep`, `FormStep`, `run_wizard`: Back, Next, Finish and Cancel, each step checked, what was typed kept, steps skipped | composed | #14 |
| FileDialog, OpenDialog, SaveDialog | `DirectoryTree` only | `FileDialog` (folders, wildcards, extra buttons, a name line; file types, sorting, hidden files, breadcrumbs, several files, Save's checks and question, a file that must exist, unreadable folders and links), `open_files`, `open_file`, `save_file`, `choose_folder`, `browse_into`; on the hosted workspace's VFS | composed | #15 |

### 2.5 Menus and bars

| Terminal.Gui v2 | Textual 8.2 / textual-vision | TurboFrame | Class | Family |
|---|---|---|---|---|
| MenuBar, Menu, MenuItem (cascading) | textual-vision `MenuBar`, `Menu`, `SubMenu`, `MenuItem` | `DropMenuBar`; from `COMMAND_DEFS`, greyed when the command cannot run, checked items (√), the item's hint in the status line | native, composed, extended | #12 |
| PopoverMenu (context menu) | none in Textual | `LocalMenu`, `pop_local_menu` (Alt+F10, right click); `command_menu()` builds one from commands | composed | #12 |
| StatusBar, Shortcut | `Footer`; textual-vision `StatusLine`, `StatusDef`, `StatusItem` | `HintStatusLine` (keys and a hint); `status_item()` from a command, its key the one in force, it runs only what can run | native, composed | #12 |
| Bar (a row of shortcuts) | `Footer` | | native | |

### 2.6 Windows, containers and layout

| Terminal.Gui v2 | Textual 8.2 / textual-vision | TurboFrame | Class | Family |
|---|---|---|---|---|
| Window (overlapped, movable, resizable) | textual-vision `Window` (`WindowFlag`: move, grow, close, zoom), `DeskTop` (`tile`, `cascade`) | `TVWindow`, numbered windows, shadows; Tile and Cascade beside the docked windows, Cascade in stacking order; every window kept inside a smaller desktop (`fit_windows`); the window list (`choose_window`, Alt+0); the layout kept between runs (`ui.layout`); the focus given back to the window brought up; windows docked at the left, right or bottom (`DeskTop.dock`) | native, composed, extended | #13 |
| FrameView (tiled, bordered) | containers with a `border` style | `RuleFrame` | native | |
| Tabs | `Tabs`, `TabbedContent`, `ContentSwitcher` | tabbed documents in a window (`ui.tabs`: `DocumentTabs`, `TabbedWindow`): a strip in the window's colours over Textual's `ContentSwitcher`, Ctrl+PgDn and Ctrl+PgUp | native, composed | #13 |
| Split panes | Textual's horizontal and vertical layouts | `ui.panes.Split`: two panes and a divider the mouse drags, `move_divider` for a command; nested splits | composed | #13 |
| Line | `Rule` | | native | |
| ScrollBar | Textual's scroll bars; textual-vision `ScrollBar` | `PassiveScrollBar`, scroll bars on a window's border | native | |
| Collapsible sections | `Collapsible` | | native | |

### 2.7 Data visualization

| Terminal.Gui v2 | Textual 8.2 / textual-vision | TurboFrame | Class | Family |
|---|---|---|---|---|
| ProgressBar | `ProgressBar` | the progress box, `run_with_progress` (Esc stops) | native, composed | |
| SpinnerView | `LoadingIndicator` | `SPINNER` in the status line, `busy()` | native, composed | |
| (a task to wait for, sent to the background) | workers | `run_task`, `TaskDialog` (`ui.tasks`): what the job says, a bar, the time, Background and Cancel | composed | #20 |
| (background tasks) | workers (`run_worker`, `WorkerManager`) | `start_task`, `Task` (progress, state, result, error), `TaskListWindow` (Del cancels, Enter on a failure shows it), cancelled and waited for when the app closes | composed | #20 |
| (errors reported) | the traceback screen when the app dies | `report_error`, `ErrorDialog` (`ui.tasks`): the message, the traceback in a box that scrolls, Copy | composed | #20 |
| (notifications) | `notify` and its toasts | `NoticesMixin`, `NoticesWindow` (`ui.notices`): the notifications already gone, listed | native, composed | #20 |
| GraphView, LegendAnnotation | `Sparkline` only | `BarChart` (`ui.charts`, no dependency): bars with a legend in the theme's colours, a fill per series for monochrome terminals, ASCII fills; `Chart`: lines, scatter and bars on axes through textual-plotext (extra `charts`) | extend, integration (see 5.2) | #19 |
| ImageView (cells, Sixel, Kitty) | none | `ImagePreview` (`ui.images`) through textual-image (extra `images`): Kitty or Sixel where the terminal answers `prepare()`, half cells in the web modes, the file's name, format and size otherwise | integration (see 5.2) | #19 |

## 3. Capabilities across views

| Terminal.Gui v2 | Textual 8.2 / textual-vision | TurboFrame | Class | Family |
|---|---|---|---|---|
| Layout: Pos and Dim, computed again on resize | CSS layout (grid, dock, layers, `fr`, `auto`, percentages), done again on resize | | native | |
| Scrolling and virtual content | scrollable containers, `ScrollView`, the line API | | native | |
| Inline output (scrolling with the terminal) | `App.run(inline=True)` (none on Windows: the app takes the screen) | `run_inline`, `run_task_inline`, `TaskApp` (`ui.inline`): a task under a bar, its output left in the terminal; the desktop stays full screen | native, composed | #20 |
| Adornments: margin, border, padding | CSS box model | | native | |
| Shadows | none in Textual | `ui.shadow` (Turbo Vision drop shadows) | composed | |
| Line drawing with joined intersections | box borders; textual-vision frames | `RuleFrame` | native | |
| Themes, schemes, switched at run time | Textual themes, CSS variables | nine palettes, colour roles (`$tf-*`), window palettes, colour depth, Options > Colors; themes of the user's (`themes.derive`, `theme_data`) and the theme editor (`ui.themeeditor`) | composed | #17 |
| Layered configuration (JSON files, environment) | none | `JsonStore`, `config_home`, `Recent`; the hosted mode's YAML; `turboframe.settings` (typed, in layers, versioned, corrupt files kept aside); the keys editor (`ui.keymap`) | composed | #17 |
| Commands and key bindings | `BINDINGS`, actions, `check_action`, keymaps (`set_keymap`); textual-vision `Command`, `CommandSet` | `FRAMEWORK_COMMANDS`, `check_commands`; Alt keys fixed (`fix_alt_keys`); `ui.commands`: each command defined once (`CommandDef`: menu, key, status line, hint, palette, local menu), enabled and checked state, scopes (one key, several windows), modal scope, keys changed by name with clashes refused | native, composed, extended | #12 |
| Hotkeys (`~F~ile`, Alt+letter) | textual-vision menus, labels and buttons | used everywhere | native | |
| Kitty keyboard protocol, key release | not checked for this version | | upstream, if missing | |
| Mouse: clicks, wheel, double click, grab | Textual mouse events, `capture_mouse` | windows and lists by mouse; the console passes the mouse to its program | native | |
| Arrangement: move and resize by keyboard (Ctrl+F5) | textual-vision windows by mouse only (`Command.RESIZE` comes from a drag) | Window > Tile, Zoom, F6, Alt+number | upstream: Turbo Vision's Size/Move belongs in textual-vision | #13 |
| Drag and drop of data | none | | defer | |
| Focus and navigation (Tab, groups, F6) | Textual focus chain; textual-vision `StateFlag`, `Group` | F6 between windows, Alt+number, a dialog's Tab order; the window brought up (or left on top when one closes) gets its focus back where it was; `contract.focus_problems`, `hotkey_problems`, `mouse_problems` ([interaction-contract.md](interaction-contract.md)) | native, composed | #12, #22 |
| Clipboard | `copy_to_clipboard` (OSC 52), `clipboard` | the editor and the console; the system's clipboard (`ui.clipboard`); in the web mode through the browser; `clipboard_route()` says which (system, terminal, browser) | native, composed | #18, #22 |
| Unicode widths and graphemes | Rich's cell widths and graphemes | `text`: the glyph policy (`CP437`, `screen_text`, `check_glyphs`); `cell_width`, `graphemes`, `fit_cells` (cut between graphemes, padded by cells), used by the file dialog and the blame | native, composed | #22 |
| True colour, fallback to 16 colours, no colour | Textual's colour system and depth detection; `NO_COLOR` drawn in greys | colour depth chosen in Options > Colors; under `NO_COLOR` the theme for greys; `themes.legibility_problems` (16 colours, greys, selections) and the theme editor's warning | native, composed, extended | #22 |
| Localization | none | `i18n` (gettext domain, `es` catalogue), `i18n_tools`, `testing.i18n`; the hotkeys of every TurboFrame dialog checked in each language | composed | #22 |
| Accessibility (keyboard first) | keyboard first; no screen reader support documented | every command reachable by keys (`contract.keyboard_problems`); the mouse's keys ([interaction-contract.md](interaction-contract.md), 2) | native, composed | #22 |
| Background work and timers | workers, `set_timer`, `set_interval`, async | `process` (children never outlive the app), `run_with_progress`, `ui.tasks` | native, composed | #20 |
| Cancellable value-changing events | messages, `prevent()` | | native | |
| Logging and frame metrics | `textual console`, `log` | | native | |
| Testing: input injection, virtual time, test driver | Pilot (`run_test`, `press`, `click`), headless driver; snapshot tests with pytest-textual-snapshot | `wait_for`, `dialog_ready`, `isolated_config`, the real-terminal plugin (`testing.terminal`), `testing.i18n`, the contract's checks (`ui.contract`) | native, composed | #22 |
| A terminal inside a view | none | the console (`ui.console`): a local program or a channel of the application | composed | |
| Serving to a browser | `textual serve`, textual-web | the web mode (`--web`) and the hosted web mode (accounts, workspaces, sandbox) | composed | |
| Samples catalog (UICatalog) | `textual demo`, the widget gallery | `examples/` (desktop, workbench, tutorial) | extend: a catalog | #11 |
| Project templates (`dotnet new`) | none | the tutorial | extend: starters | #11 |
| Visual designer (TerminalGuiDesigner) | none | `ui.designer`: forms field by field, tried at once, written out as Python ([designer.md](designer.md)); a layout drawn by hand: defer | compose; layout: defer | #21 |
| A view of the running application's widgets | `textual console` shows logs, not the widget tree | `ui.inspector` | compose | #21 |

## 4. What the matrix says

1. **Most of Terminal.Gui v2 is already there.** Of about sixty views and features, most are marked
   native or composed above: an import away in Textual or textual-vision, or a TurboFrame module that
   divide, turbodoo or Turbops already use. What an application misses most is not a widget but a way
   to find them: the catalog (#11).
2. **The real gaps are few and fall into the planned families:**
   - forms (#14), done: a numeric field, date and time fields, a calendar, typed forms, a form dialog and a
     wizard (`ui.fields`, `ui.forms`, `examples/forms`);
   - large tables (#16), done: a table fed by a data source a page at a time and a tree whose children come
     when opened (`ui.data`, `examples/data`);
   - viewers (#18), done: a hex viewer and editor, a viewer of text files of any size and the system's
     clipboard (`ui.hexview`, `ui.textview`, `ui.clipboard`, `examples/viewers`);
   - charts, colours and images (#19), done: a colour and attribute picker of TurboFrame's own, bars with a
     legend of TurboFrame's own, plots and images through textual-plotext and textual-image behind the extras
     `charts` and `images` (section 5.2; `ui.colorpicker`, `ui.charts`, `ui.images`, `examples/charts`);
   - tasks, notifications and inline applications (#20), done: background tasks with a dialog, a list and
     error reports, the notifications' history, a task under a bar inline (`ui.tasks`, `ui.notices`,
     `ui.inline`, `examples/tasks`);
   - the interaction and quality contract (#22), done: its rules, the checks an application runs on itself,
     widths in cells by grapheme, the clipboard's route, themes readable with 16 colours and in greys
     ([interaction-contract.md](interaction-contract.md); `ui.contract`, `examples/quality`);
3. **Upstream, not here:** moving and resizing a window with the keyboard (Turbo Vision's Size/Move)
   belongs in textual-vision; key release events, if an application ever needs them, belong to Textual.
4. **Deferred:** three-state check boxes, a character map, drag and drop of data, inline (non full
   screen) applications, and the visual designer, until an application asks for one.

## 5. Alternatives and extensions

Checked on 21 December 2026 from PyPI, the projects' repositories and their documentation; nothing
was installed or run. "Unconfirmed" means no primary source said it.

### 5.1 Other Python TUI libraries

| Library | Latest release | Licence | Maintenance | Windows | Model | What it has that matters here | What rules it out as a base |
|---|---|---|---|---|---|---|---|
| **Textual** (the base) | 8.2.8, 30 Jun 2026 | MIT | active; one main maintainer plus contributors; 23 commits in six months | native console (Win32 input, VT output) | retained widget tree, asyncio, CSS | DataTable, Tree, TextArea, Markdown, modal screens, command palette, `textual serve`, Pilot and snapshot tests | (no menus, overlapping windows or file dialogs: textual-vision and TurboFrame add them) |
| pyTermTk | 0.51.0a0, 29 Oct 2026; every release is an alpha | MIT | one author, active | claimed; how, unconfirmed | retained tree, Qt-like (layouts, signals and slots) | the widest widget set: windows, menus, file and colour dialogs, tables, trees, graphs, a terminal, date and time widgets, a designer; runs in a browser through Pyodide | alpha only, one maintainer, its own API: moving to it means rewriting TurboFrame and its three applications |
| PyTermGUI | 7.8.1, 10 Sep 2026 | MIT | **archived** on 10 Sep 2026 | through the terminal's ANSI support | retained tree, window manager | windows and modals | no longer developed |
| prompt_toolkit | 3.0.53, 26 Jul 2026 | BSD-3-Clause | maintained, slow (6 commits in six months) | VT100, or the Win32 console API | layout containers, asyncio | the best line editor; floats for overlap; tests without a terminal | made for prompts and REPLs: no tables, trees, file dialogs or desktop |
| Urwid | 5.4.0, 17 Dec 2026 | LGPL-2.1-only | very active, four maintainers | partial: Windows 10 or later, some event loops missing | retained tree, pluggable loops (asyncio, trio, others) | overlays, menus, a file chooser, tables, trees, a terminal widget, graphs, true colour, a web display | partial Windows support, which TurboFrame requires; no CSS; a rewrite |
| asciimatics | 1.15.0, 25 Oct 2023 | Apache-2.0 | commits in 2026, no release since 2023 | pywin32 (native console) | an animation loop of frames and effects | frames, pop-up dialogs and menus, a file browser, date and time pickers | a render loop for effects rather than a widget tree; no release in three years |
| RunTUI (`runtui` on PyPI) | 0.1.5, 3 Oct 2026; first release Feb 2026 | MIT | unconfirmed | claimed, through pywinpty | unconfirmed | a window manager with a taskbar, calendar, colour picker, images, a terminal, a designer | ten months old, little known beyond its own claims; the name is shared with an unrelated Go tool |

All six licences can be used by a GPL-3.0-or-later project.

### 5.2 Textual extensions for the gaps

| Gap | Candidate | Licence | Latest | Textual it declares | Verdict |
|---|---|---|---|---|---|
| graphs | textual-plotext (Textualize) | MIT | 1.0.1, Nov 2024 | `>=0.86.2` | integrated (#19): the extra `charts`, `ui.charts.Chart`; tested on Textual 8.2 in CI |
| graphs | textual-plot | MIT | 0.10.1, Feb 2026 | `>=1.0.0`; needs numpy | not chosen (#19): numpy for every application that wants a chart; one that needs it can add it |
| images | textual-image (Sixel, Kitty, half cells, fallback) | LGPL-3.0-or-later | 0.14.4, Nov 2026 | `>=0.68.0` | integrated (#19): the extra `images`, `ui.images.ImagePreview`; tested on Textual 8.2 in CI |
| images | rich-pixels | no licence in its metadata | 3.0.1, Mar 2024 | Rich only | not usable until its licence is clear |
| large tables | textual-fastdatatable (Arrow or Polars back end) | MIT | 0.19.5, Oct 2026 | `>=7.3.0` | integration candidate, for data applications only (pyarrow is heavy) |
| file dialogs | textual-fspicker | MIT | 1.1.0, Dec 2026 | `>=1.0.0` | not needed: TurboFrame's `FileDialog` has the Turbo Vision look and works on a hosted workspace |
| completion in a line | textual-autocomplete | MIT | 4.0.6, Sep 2025 | `>=2.0.0` | possible later; the editor already has its own completion |
| date picker | textual-datepicker | MIT | 0.2.4, Apr 2023; needs pendulum | `>=0.14.0` | too old: extend instead |
| colour picker | textual-colorpicker | GPL-3.0 | 0.1.0, Jun 2025, a learning exercise by its own account | `>=3.3.0` | not a base: extend instead |
| slider | textual-slider | GPL-3.0 | 0.2.0, Jan 2025 | `>=1.0.0` | defer with the slider |
| hex viewer | none (texxd is an application and excludes Textual 8) | | | | extend |
| terminal | textual-terminal (pyte) | LGPL-3.0-or-later | 0.3.0, Jan 2023 | `>=0.8.0` | superseded by TurboFrame's console |
| windows | textual-window | MIT | 0.8.1, Aug 2025 | `<6.0.0`, excludes 8 | not usable; textual-vision has windows |
| serving, snapshots | textual-serve, pytest-textual-snapshot (Textualize) | MIT | 1.1.3; 1.1.0 | | TurboFrame has its own server (web.md says why); snapshots not adopted (#22): the tests assert what is drawn where it matters (interaction-contract.md, 7) |

None of these packages says it supports Textual 8: an integration starts with a test of the package on
the pinned Textual, in CI, and becomes an optional extra only if it passes.

### 5.3 Decision

TurboFrame stays on Textual and textual-vision.

- Nothing else offers, together, what TurboFrame relies on: a maintained retained widget tree on
  asyncio, native Windows support (required in CI), serving to a browser, and headless tests with Pilot.
- The library with the most widgets, pyTermTk, has never had a non-alpha release and has one author;
  Urwid, the most active, supports Windows only partly. Either would mean rewriting TurboFrame and the
  three applications built on it, for widgets that section 4 shows are few and can be added here.
- The gaps are filled in this order of preference: an example of what Textual or textual-vision already
  has (#11); a change upstream; a TurboFrame module built from existing widgets; a maintained extension
  behind an extra; and, last, a new widget of TurboFrame's own.

## 6. Not done yet

Issue #10 also asks for small comparable prototypes of the alternative libraries. They were not built for
this version: this document compares them from their documentation and releases. Prototypes, if the
decision in 5.3 is ever in doubt, would run in CI or on a lab machine, not on a developer's.
