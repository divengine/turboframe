# TurboFrame examples

Every example runs from a checkout of the repository with that checkout installed (the examples follow the
code beside them, which can be newer than the last release), and is driven by the
tests (`tests/test_example.py`, `tests/test_tutorial.py`, `tests/test_examples_apps.py`, `tests/test_catalog.py`). None of them needs
divide or turbodoo. The wiki explains each one step by step.

```bash
pip install -e ".[watch,lsp,web]"   # in the checkout's folder
pip install "textual[syntax]"   # optional: syntax colours in the editors
```

| Example | Run | Shows | Needs |
|---|---|---|---|
| [catalog/](catalog) | `python examples/catalog/catalog.py`, or `... --web 127.0.0.1:9090` | the catalog: every scenario of `catalog/scenarios.py` (Textual's and textual-vision's widgets as they are, TurboFrame's components), found by typing, opened with Enter, its code with F4, in each theme (Options) | |
| [starters/](starters) | `python examples/starters/minimal.py`, `crud.py`, `inline.py` | three starting points to copy: the smallest desktop, records kept in a file, an inline picker (below) | |
| [commands/](commands) | `python examples/commands/commands_desk.py [--keys KEYS.json]` | commands defined once (`COMMAND_DEFS`): menus, keys, status line, hints, a local menu and the palette from them; what can run greyed, Word wrap checked, one key in two windows, keys changed by name | |
| [workspace/](workspace) | `python examples/workspace/workspace_desk.py [--fresh]` | the desktop's windows: docked windows, split panes, tabbed documents, the window list (Alt+0), Tile and Cascade beside the docked windows, windows kept inside a smaller terminal, the layout kept between runs | |
| [forms/](forms) | `python examples/forms/forms_desk.py` | typed forms: bookings made from a dataclass in a form dialog (`prompt`), each field checked and the whole booking too, the summary of what is wrong, the calendar on Ctrl+Down; a wizard that registers a guest, with a step shown only for a company | |
| [files/](files) | `python examples/files/files_desk.py [FOLDER]` (`--demo`: a folder made for it) | file dialogs: open several files of a type, sort, show hidden files, breadcrumbs, Backspace up; Save as with a question before replacing; choose a folder; a folder that cannot be read and links | |
| [data/](data) | `python examples/data/data_desk.py [--rows N]` | large data: a million orders in a table fed a page at a time, sorted by a click on a header, filtered (F7), marked (Space), changed in place (F2), with actions (Alt+F10); a tree of regions whose branches come when opened | |
| [viewers/](viewers) | `python examples/viewers/viewers_desk.py [FILE...] [--demo DIR]` | a log of 200,000 lines read a screen at a time, with Find and Go to line; a file's bytes in hexadecimal, changed only in Editing mode, with undo and an atomic save; code read only; Markdown; copies that reach the system's clipboard | |
| [charts/](charts) | `python examples/charts/charts_desk.py [IMAGE] [--mono] [--ascii]` | bars with a legend in colour, monochrome or ASCII; a plot on axes (lines, scatter, bars) in the theme's colours; an image in Kitty, Sixel or half cells, or its name and size; the colour dialog (F9) | `pip install "turboframe[charts,images]"` (optional) |
| [tasks/](tasks) | `python examples/tasks/tasks_desk.py`; `python examples/tasks/inline_tasks.py [--files N] [--fail] [--fullscreen]` | background tasks: one to wait for (Background or Cancel), a child process killed with its task, a failure and its traceback, the task list, the notifications already gone, Alt+X while tasks run; a command-line tool with bars inline, then back to the shell | |
| [settings/](settings) | `python examples/settings/settings_desk.py [--config DIR] [--project FILE] [--tab-size N]` | settings in layers (defaults, the user's file, a project's, the command line), each one's source; a form for the editor's; a theme of the user's and keys of the user's, kept for the next start; a broken file kept aside, an old one migrated | |
| [designer/](designer) | `python examples/designer/designer_desk.py [--language es]`, or `... --web` | the form designer and the UI inspector (#21): a contact form edited field by field, tried (F9), written out as Python (F8, F2); Window > Inspector (Ctrl+F12) shows the screen's widgets | |
| [desktop.py](desktop.py) | `python examples/desktop.py` | a desktop with windows, menus, dialogs and themes | |
| [palettes.py](palettes.py) | `python examples/palettes.py [theme]`, or `... --web` | the six window palettes side by side (`TVWindow(palette=...)`): change the theme, the active window (F6) and a window's palette | |
| [quality/](quality) | `python examples/quality/quality_desk.py [--language es]`; `NO_COLOR=1 python examples/quality/quality_desk.py` | the interaction contract (#22): the application checks itself (keyboard, hotkeys, mouse, focus, theme) and says its clipboard's route, colours, size and language, again after a resize; text of every width cut to 12 cells | |
| [tutorial/](tutorial) | `python examples/tutorial/step1_hello.py` (to `step5_tasks.py`) | the tutorial, one step per file | |
| [workbench/](workbench) | `python examples/workbench/workbench.py [FOLDER] [--language es]`, or in a browser: `... --web 127.0.0.1:9090 --res 120x60` | a small code editor: explorer, editors, Find and Replace, Find in files, Go to file, the command palette, Run, the Output and log windows, Options > Colors and Language, settings and recent files kept in a `JsonStore`, its own Spanish catalogue | `watch` to follow changes on disk (optional) |
| [lsp/](lsp) | `python examples/lsp/lsp_editor.py [FILE.py]` | a language server in the editor: completion, signatures, hovers, definitions, references, diagnostics and the Problems window; `toy_server.py` is the server | `lsp` |
| [git/](git) | `python examples/git/git_desk.py --demo` (or a repository) | the Git windows: Changes, History, Branches, Blame, commit, pull and push; the explorer's marks | the git program |
| [watch/](watch) | `python examples/watch/watch_folder.py [FOLDER]` | folders watched for changes made outside the application, in the explorer and in a log | `watch` |
| [console/](console) | `python examples/console/console_desk.py [FOLDER] [-- PROGRAM ...]`, or in a browser: `... --web` | local consoles: the user's shell (or PROGRAM) in windows; Ctrl+] gives the keyboard back to the desktop; offered in web mode too (`CONSOLE_IN_WEB`, read docs/console.md 6.1) | `console` (and `web` for `--web`) |
| [debugger/](debugger) | `python examples/debugger/post_mortem.py [PROGRAM.py]` | a post-mortem debugger in the debugger windows: the call stack and each call's variables | |

## Starters

Three files to copy and grow, each with only TurboFrame, Textual and textual-vision:

- `minimal.py`: a menu bar, a status line and one numbered window; the smallest useful desktop.
- `crud.py`: contacts in a list filtered by typing; Ins adds one, Enter edits it, Del deletes it after a
  question; they are kept in a JSON file in the user's configuration folder. Its dialog is a form made from a
  `Contact` dataclass (`turboframe.ui.forms.prompt`, #14).
- `inline.py`: a picker below the prompt, in the terminal's own scroll, like fzf: type to filter, Enter prints
  the line. The desktop needs the whole screen, so it is a Textual `App` run with `inline=True` that takes
  TurboFrame's filtered list and a theme (the desktop's own inline mode is #20).
  `ls | python examples/starters/inline.py -` picks from the lines it reads (on Linux and macOS).

What each takes, measured by `python tools/code_size.py` (code lines leave out blank lines, comments and
docstrings; `tests/test_starters.py` checks this table):

| Starter | Code lines | Of them, imports | Lines |
|---|---|---|---|
| [minimal.py](starters/minimal.py) | 23 | 8 | 40 |
| [crud.py](starters/crud.py) | 87 | 13 | 120 |
| [inline.py](starters/inline.py) | 43 | 9 | 71 |

The workbench's catalogue was made with TurboFrame's tool (the `i18n` extra):

```bash
python -m turboframe.i18n_tools --domain workbench --src examples/workbench --project workbench \
    --bugs https://github.com/divengine/turboframe/issues extract
python -m turboframe.i18n_tools --domain workbench --src examples/workbench update
python -m turboframe.i18n_tools --domain workbench --src examples/workbench compile
python -m turboframe.i18n_tools --domain workbench --src examples/workbench check
```

The workbench also runs in a web browser (the `web` extra, `pip install "turboframe[web]"`):

```bash
python examples/workbench/workbench.py --web 127.0.0.1:9090 --res 120x60   # open the address it prints
```

`--res auto` (the default) follows the browser's window. Each tab is its own workbench; Ctrl+C stops the server.

