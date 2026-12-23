# Interaction and quality contract (issue #22)

Status: first version, 23 December 2026; describes `main` (0.7.0.dev0).

This document says what a TurboFrame application can rely on when a person uses it: with the keyboard alone
or with the mouse, in a terminal of any size, with text in any script, with a clipboard or without one, in
full colour, in 16 colours or with none, in English or in Spanish, on Linux and on Windows. Each rule names
what gives it (Textual, textual-vision or TurboFrame), its class in the sense of
[capability-matrix.md](capability-matrix.md) (native, composed, extended), and the check or test that holds
it. The checks are functions of `turboframe.ui.contract`, so an application runs the same ones on itself.

## 1. The rules

| Rule | What it says | Given by | Class | Checked by |
|---|---|---|---|---|
| Keyboard only | Every command is reached from the keyboard: its key, a menu item (F10, then the arrows or Alt+letter), or a status line item. Every entry of the menu bar has a hotkey; no menu has the same hotkey twice; no two commands share a key where both can run; F10 and Alt+1 to Alt+9 stay the menu bar's and the windows' | textual-vision's menus, `ui.commands` (#12) | composed; the check is extended | `keyboard_problems`, `menu_problems`, `CommandsMixin.command_problems` |
| Hotkeys in a dialog or a window | No Alt+letter twice among the controls of one dialog or window, and no letter twice among a cluster's items, in every language the application ships | textual-vision's labels, buttons and clusters | native; the check is extended | `hotkey_problems`; every TurboFrame dialog in English and Spanish (`tests/test_contract.py`) |
| Mouse parity | A control that takes clicks is in the Tab order or has a hotkey; what the mouse does has a key (section 2) | textual-vision's views, TurboFrame's windows | native, composed; the check is extended | `mouse_problems`; section 2 lists the exceptions |
| Focus | Something has the focus when something can take it, and it is on a widget that can be seen; a dialog starts on its first control; a window brought up gets back the focus it had (#12, #13) | Textual, textual-vision, `ui.desktop` | native, composed | `focus_problems`; `tests/test_menu_focus.py`, `tests/test_workspace_windows.py` |
| Resize | At any size, from 40 by 12 up, every window stays inside the desktop (`DeskTop.fit_windows`), the menu bar and the status line stay, and the focus is kept; Textual lays out again | Textual's layout, `ui.desktop` (#13) | native, composed | `resize_problems` (40x12, 80x24, 160x50 with Pilot); RT-TF-6 in a real terminal; the console's RT test follows a resize |
| Widths in cells | Text is measured in cells as Textual draws it (Rich's tables), by grapheme: an accent stays on its letter, a CJK character takes two cells, an emoji joined with ZWJ is one. Text cut to a width is cut between graphemes and padded by cells, so the column after it stays in place. The framework's own strings are ASCII or CP437 (3.8 of architecture.md); data the user owns keeps its Unicode | Rich, `turboframe.text` | native, composed | `tests/test_text.py`; the bars of `examples/quality` measured as drawn (`tests/test_quality_example.py`); a wide file name in the file dialog (`tests/test_dialogs.py`) |
| Clipboard | A copy always reaches Textual's own clipboard and is sent to the terminal (OSC 52); where the computer's clipboard can be used it goes there too. A paste reads the computer's clipboard, or else what was last copied in the application. `clipboard_route()` says which way (section 3) | Textual, `ui.clipboard` (#18) | native, composed | `tests/test_contract.py`, `tests/test_viewers_example.py` |
| Few colours or none | The colour depth is automatic or chosen (Options > Colors: true colour, 256, 16). With 16 colours each colour becomes the slot it stands for, and a text never becomes its background's colour. Under `NO_COLOR` Textual draws in greys, the desktop starts in the theme made for greys (`phosphor-white`) unless one was chosen, and its texts keep a contrast of 3 or more. A selection never takes its window's background. A monochrome theme underlines hotkeys | Textual, Rich, `ui.themes` | native, composed, extended | `themes.legibility_problems` on every built-in theme; the theme editor says when a change breaks it; RT-TF-6 under `NO_COLOR` |
| Localization | TurboFrame's own texts go through its gettext domain; the Spanish catalogue is complete and compiled; the hotkeys hold in each language; the language is chosen when the application starts (i18n.md) | `turboframe.i18n` | composed | `tests/test_catalogue.py`, the dialogs in English and Spanish (`tests/test_contract.py`) |
| Platforms | Linux and Windows terminals, and the web modes in a browser; both systems are required in CI. macOS is deferred (testing.md, 5). Textual has no inline mode on Windows: an inline application takes the screen there (#20) | Textual's drivers | native | every CI job on Linux and Windows |

## 2. The mouse and its keys

| With the mouse | With the keyboard |
|---|---|
| A menu of the menu bar, an item | F10 or Alt+letter; the arrows; the item's hotkey or Enter |
| A button | its Alt+letter, or Tab to it and Space or Enter; Enter presses a dialog's default button |
| A check box, a radio button | Tab to the cluster, then its item's letter, the arrows and Space |
| A list's item, a double click | the arrows, Page Up and Page Down, Enter |
| A window, to bring it up | F6 and Shift+F6, Alt+number, Alt+0 (the window list) |
| A window's close icon | the application's Close command (Alt+F3 in the workbench) |
| A window's zoom icon | Window > Zoom, where the application has it |
| Dragging a window's title or its corner | none: Window > Tile and Cascade; moving and sizing a window from the keyboard (Turbo Vision's Ctrl+F5) belongs in textual-vision (capability-matrix.md, 3) |
| Dragging a split pane's divider | a command of the application's that calls `Split.move_divider` |
| The wheel, a scroll bar | the view's own keys (the arrows, Page Up, Page Down, Home, End) |
| A right click on a view | Alt+F10, the local menu |
| An item of the status line | its key, shown on it |
| A selection in the editor | Shift and the arrows |
| A selection in the console | none of the console's own: the keys go to its program (console.md) |

`mouse_problems` checks the first rows: every control of a dialog or a window that takes clicks is in the Tab
order or has a hotkey. Scroll bars are not counted: the view they belong to scrolls with its keys.

## 3. The clipboard's routes

| Route | Where | A copy | A paste |
|---|---|---|---|
| `system` | Windows; macOS with `pbcopy`; Linux with `wl-copy` under Wayland, or `xclip` or `xsel` under X | Textual's clipboard, OSC 52 and the computer's clipboard | the computer's clipboard |
| `terminal` | no clipboard program (a server over SSH, a console without X) | Textual's clipboard and OSC 52; the terminal may ignore OSC 52 | what was last copied in the application |
| `browser` | the web mode and the hosted web mode | Textual's clipboard, sent to the browser | what the browser pastes into the page |

## 4. Widths: what terminals disagree on

Rich's tables decide how many cells Textual gives a character. A terminal that draws a character wider or
narrower shifts the rest of its line, on that terminal only:

- **Flags.** A flag is a pair of regional indicators. Rich counts each one as a cell; most terminals draw the
  pair as one glyph two cells wide, some as two letters.
- **Emoji joined with ZWJ.** Rich counts the sequence as one emoji of two cells; a terminal or font without
  the sequence draws each emoji, wider.
- **Right-to-left text** is drawn left to right, character by character: Textual has no bidirectional
  layout.
- **Ambiguous widths** (some Greek, Cyrillic and box characters in East Asian fonts) are one cell in Rich.

These are the terminal's and the font's choices, not something an application can measure. TurboFrame's own
strings avoid them (ASCII and CP437); `examples/quality` shows each case.

## 5. The checks, in an application's test

```python
from turboframe.testing import wait_for
from turboframe.ui import contract, themes

async def test_my_app_keeps_the_contract():
    app = MyApp()
    async with app.run_test(size=(100, 30)) as pilot:
        await wait_for(pilot, lambda: app.desktop.current is not None, what="the first window")
        assert contract.contract_problems(app) == []           # keyboard, hotkeys, mouse, focus, theme
        assert await contract.resize_problems(pilot) == []     # 40x12, 80x24, 160x50

def test_my_themes_read_in_every_mode():
    for name in MY_THEMES:
        assert themes.legibility_problems(themes.get(name)) == []
```

| Function | Returns the problems of |
|---|---|
| `keyboard_problems(app, elsewhere=())` | commands no key, menu item or status item reaches (`elsewhere`: commands reached another way, such as a local menu); the menu bar; the commands' keys |
| `menu_problems(menu)` | a menu's hotkeys, its submenus' too; an entry of the bar without one |
| `hotkey_problems(root)` | a dialog's or a window's Alt+letters and its clusters' letters |
| `mouse_problems(root)` | a control only the mouse reaches |
| `focus_problems(screen)` | the focus missing, hidden or outside the screen |
| `resize_problems(pilot, sizes=SIZES)` | each size: a window outside the desktop, a bar gone, the focus lost (the size is put back) |
| `contract_problems(app, elsewhere=())` | the screen in front: all of the above but the resize, and the theme in force (its greys under `NO_COLOR`) |
| `themes.legibility_problems(palette, no_colour=True)` | a theme with 16 colours, in greys and its selections |

`examples/quality` runs them on itself and lists the result in a window, again after each resize and theme
change.

## 6. Native, composed, extended

| Native (used as it is) | Composed (TurboFrame from existing parts) | Extended (new in #22) |
|---|---|---|
| Textual's layout on resize, its focus chain, `copy_to_clipboard`, its colour depth and its `NO_COLOR` greys; Rich's cell widths and graphemes; textual-vision's hotkeys and Tab order | commands defined once and their keys (#12), windows kept inside the desktop (#13), the system clipboard (#18), colour roles and the 16-colour slots, the gettext domain | the checks of `ui.contract`; `themes.legibility_problems` and the theme editor's warning; the theme for greys under `NO_COLOR`; `text.cell_width`, `graphemes` and `fit_cells`, and the file dialog's and the blame's columns cut by cells; `ClipboardMixin.clipboard_route` |

## 7. Tests and evidence

- Unit and Pilot: `tests/test_contract.py` (the checks, the themes, `NO_COLOR`, the clipboard's route, the
  theme editor's warning, eighteen TurboFrame dialogs in English and Spanish), `tests/test_text.py` (widths),
  `tests/test_quality_example.py` (the example: every rule at start, the bars as drawn, the keyboard alone,
  a resize, a theme, `NO_COLOR`).
- Real terminal: RT-TF-6 in `acceptance/terminal/test_rt_examples.py`, on Linux and Windows in CI. It waits
  for what the screen shows (no pauses), resizes the terminal, uses the keyboard alone, and checks the exit
  code and that no process is left; under `NO_COLOR`, the theme for greys.
- Screenshots: the real-terminal checkpoints (kept as evidence when a test fails, testing.md 3) and the
  wiki's picture of `examples/quality` (`tools/wiki_media.py quality`).
- Snapshot tests (pytest-textual-snapshot) are not adopted: a whole-screen SVG changes with every theme,
  font and Textual release, and a failure says that something moved, not what broke. The tests assert what
  matters as drawn instead (the bars' columns from the rendered lines, the texts a real terminal shows).
- QA evidence: no set has been published for #22. A set would be cut from a public CI run as
  [testing.md, 6](testing.md#6-qa-evidence) describes.

## 8. Known gaps

- **The blue window's selection in greys.** textual-vision's chrome draws a list's current item light grey
  on green (Turbo Vision's colours): readable in colour and in 16 colours, but only 1.85 to 1 in greys. The
  same for Free Pascal's magenta window when the list has no focus (1.53). Under `NO_COLOR` the desktop
  starts in the theme for greys, so this shows only with a colour theme chosen on purpose. The test lists
  these exceptions by name: a new one fails it. The blue window's colours belong upstream.
- **Moving and sizing a window from the keyboard** belongs in textual-vision (section 2).
- **A translation longer than its English** may not fit a dialog sized for English; no check measures it
  yet.
- **Screen readers.** Neither Textual nor TurboFrame offers them; the keyboard-first rules are what this
  contract can promise.
