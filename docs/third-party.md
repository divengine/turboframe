# Third-party provenance

Code adapted from other projects, file by file. Each file listed here also
carries the same provenance in its header, next to its
`SPDX-License-Identifier`. This list repeats those headers and does not
replace them. The policy is in [licensing.md](licensing.md).

Neither repository names a copyright holder, so none is stated here.

| TurboFrame file | Adapted from | Commit | Changes |
|---|---|---|---|
| `src/turboframe/lsp.py` | turbodoo `src/turbodoo/core/lsp.py`; divide `src/divide/lsp/__init__.py` (the same functions), `src/divide/ui/lsp.py` (`clean_hover`) | `1b0171c4e7b3bf3cba7124116f01ccca42d3d9b1`; `44f714b131395d3528155268cfb4ebc6fb877e01` | None to the code. |
| `src/turboframe/process.py` | divide `src/divide/run/children.py`; divide `src/divide/run/git.py` (`Result`, `run`) | `1d59adf359eea5a8aab8542fba4eed00bb93542b` | One module; the app's names left out; `run()` takes any argv, kills the group of a `group=True` process, and keeps a `\r\n` split between two reads as one line. `quiet_env()` is both git runners' `_env()` without git's repository variables. |
| | turbodoo `src/turbodoo/services/children.py` (`options(group=)`, `kill_group`); turbodoo `src/turbodoo/services/git.py` (the gather's error read on cancel) | `a7c65ca882a3fd627f12d880a5ef6a85d03e054e` | Merged into the above. |
| `tests/test_lsp.py` | divide and turbodoo `tests/test_lsp.py` (the pure helpers) | `44f714b131395d3528155268cfb4ebc6fb877e01`; `1b0171c4e7b3bf3cba7124116f01ccca42d3d9b1` | No language server. |
| `tests/test_process.py` | divide `tests/test_children.py`, `tests/test_exit_settles_workers.py` | `1d59adf359eea5a8aab8542fba4eed00bb93542b` | A bare Textual App closes instead of divide; adds the group kill, the exit kill and `run()`'s tests. |
| `src/turboframe/i18n.py` | divide `src/divide/i18n.py` (`system_language`, `use`, `_`, `ngettext`) | `1d59adf359eea5a8aab8542fba4eed00bb93542b` | The `turboframe` domain; the app passes its language to `use()`. |
| `src/turboframe/locale/es/LC_MESSAGES/turboframe.po` | divide `src/divide/locale/es/LC_MESSAGES/divide.po` (the framework's texts) | `1d59adf359eea5a8aab8542fba4eed00bb93542b` | Only TurboFrame's texts. |
| `src/turboframe/ui/compat.py` | turbodoo `src/turbodoo/tui/compat.py` (from divide `src/divide/app.py` lines 14-35) | `a7c65ca882a3fd627f12d880a5ef6a85d03e054e` | The app's names left out. |
| `src/turboframe/ui/filter.py` | divide `src/divide/ui/filter.py`; turbodoo `src/turbodoo/tui/filter.py` | `1d59adf359eea5a8aab8542fba4eed00bb93542b`; `a7c65ca882a3fd627f12d880a5ef6a85d03e054e` | TurboFrame's i18n. |
| `src/turboframe/ui/windows.py` | turbodoo `src/turbodoo/tui/windows.py` (from divide `src/divide/ui/windows.py`: `_overlay`, `RuleFrame`, `IndicatorFrame`, `Rule`, `VRule`, `HRule`, `WheelList`, `PassiveScrollBar`, `FrameScrollBar`, `_TVWindow`, `MessageItem`, `MessageList`, `LocationsWindow`) | `a7c65ca882a3fd627f12d880a5ef6a85d03e054e`; `1d59adf359eea5a8aab8542fba4eed00bb93542b` | `_TVWindow` is `TVWindow`, the old name kept. |
| `src/turboframe/ui/desktop.py` | turbodoo `src/turbodoo/tui/shell.py` (from divide `src/divide/app.py`: `DropMenuBar`, `SPINNER`, `HintStatusLine`) | `a7c65ca882a3fd627f12d880a5ef6a85d03e054e`; `1d59adf359eea5a8aab8542fba4eed00bb93542b` | Adds `FRAMEWORK_COMMANDS` and `check_commands`. |
| `tests/test_compat.py` | turbodoo `tests/test_alt_keys.py` (from divide `tests/test_alt_keys.py`) | `a7c65ca882a3fd627f12d880a5ef6a85d03e054e` | TurboFrame's module. |
| `src/turboframe/search.py` | divide `src/divide/editor/search.py`; turbodoo `src/turbodoo/core/search.py` (`find_wrapping`) | `1d59adf359eea5a8aab8542fba4eed00bb93542b`; `a7c65ca882a3fd627f12d880a5ef6a85d03e054e` | The messages in TurboFrame's i18n. |
| `src/turboframe/git.py` | divide `src/divide/run/git.py` (turbodoo `src/turbodoo/services/git.py` is a slice of it) | `44f714b131395d3528155268cfb4ebc6fb877e01`; `1b0171c4e7b3bf3cba7124116f01ccca42d3d9b1` | The application's name left out of its texts; `process.quiet_env()`; TurboFrame's i18n. |
| `src/turboframe/testing/terminal.py` | divide `acceptance/conftest.py`, `acceptance/support/` (isolation, processes, checkpoints, pilot's `screen`, terminal); turbodoo `acceptance/` (the same) | `44f714b131395d3528155268cfb4ebc6fb877e01`; `1b0171c4e7b3bf3cba7124116f01ccca42d3d9b1` | One pytest plugin; the variables' prefix is the application's (`turboframe_acceptance_prefix`); the command is the test's. |
| `src/turboframe/text.py` | divide `src/divide/glyphs.py` and `tests/test_glyphs.py`; turbodoo `tests/test_glyphs.py` | `44f714b131395d3528155268cfb4ebc6fb877e01`; `1b0171c4e7b3bf3cba7124116f01ccca42d3d9b1` | The check is `check_glyphs()`, which an application's test calls on its sources. |
| `src/turboframe/testing/__init__.py` | turbodoo `tests/helpers.py`, `tests/conftest.py`; divide `tests/conftest.py` | `1b0171c4e7b3bf3cba7124116f01ccca42d3d9b1`; `44f714b131395d3528155268cfb4ebc6fb877e01` | One module; `isolated_config` covers Windows' `APPDATA` too. |
| `tests/test_search.py` | divide `tests/test_search.py` (the search core's tests) | `1d59adf359eea5a8aab8542fba4eed00bb93542b` | Adds `find_wrapping` and the messages in Spanish. |
| `tests/test_git.py` | divide `tests/test_git.py` | `44f714b131395d3528155268cfb4ebc6fb877e01` | `turboframe.git`. |
| `tests/test_text.py` | divide `tests/test_glyphs.py` | `44f714b131395d3528155268cfb4ebc6fb877e01` | TurboFrame's sources through `check_glyphs`; a planted file. |
| `src/turboframe/ui/themes.py` | divide `src/divide/themes.py`; turbodoo `src/turbodoo/tui/themes.py` | `1d59adf359eea5a8aab8542fba4eed00bb93542b`; `a7c65ca882a3fd627f12d880a5ef6a85d03e054e` | The palettes, roles and colour logic shared; each application registers its own token kinds (`token()`) and phosphor attributes; `$tf-<role>` variables with `add_css_alias()` for an application's old prefix; labels are msgids (`N_`). |
| `src/turboframe/ui/shadow.py` | divide `src/divide/ui/shadow.py`; turbodoo `src/turbodoo/tui/shadow.py` (the same code) | `1d59adf359eea5a8aab8542fba4eed00bb93542b`; `a7c65ca882a3fd627f12d880a5ef6a85d03e054e` | TurboFrame's themes; the `enabled` switch. |
| `src/turboframe/ui/history.py` | divide `src/divide/ui/history.py`; turbodoo `src/turbodoo/tui/history.py` | `44f714b131395d3528155268cfb4ebc6fb877e01`; `1b0171c4e7b3bf3cba7124116f01ccca42d3d9b1` | The application gives the store (`set_store`), in memory until then; `$tf-history-*` roles. |
| `src/turboframe/ui/dialogs.py` | divide `src/divide/ui/dialogs.py`; turbodoo `src/turbodoo/tui/dialogs.py` | `44f714b131395d3528155268cfb4ebc6fb877e01`; `1b0171c4e7b3bf3cba7124116f01ccca42d3d9b1` | One module for both (Enter on the focused control, cell widths, the default button, extra FileDialog buttons, `select_name`); `_Dialog` is `TVDialog`; the applications' own boxes left out; `CM_CHANGE_ALL` and `CM_BROWSE` in TurboFrame's command range; `$tf-*` roles; the Spanish texts from divide's catalogue. |
| `src/turboframe/ui/progress.py` | divide `src/divide/ui/progress.py` | `44f714b131395d3528155268cfb4ebc6fb877e01` | The texts translated when the box is made (`TIME` is a msgid), "Working..." and "Stopping..." translated; `_bar()` safe once the box closed. |
| `src/turboframe/ui/app.py` | divide `src/divide/app.py` (`Divide`: theme start-up, CSS, `watch_theme`, `get_default_screen`, `compose`, `on_mount`, `on_unmount`, the windows, `busy`, `run_dialog`); turbodoo `src/turbodoo/tui/app.py` (the same, `dialog_open`) | `44f714b131395d3528155268cfb4ebc6fb877e01`; `1b0171c4e7b3bf3cba7124116f01ccca42d3d9b1` | One base class for both; the store gives the palette and the colour depth; `$tf-*` roles. |
| `src/turboframe/ui/colors.py` | divide `src/divide/ui/colors.py`; turbodoo `src/turbodoo/tui/colors.py` | `44f714b131395d3528155268cfb4ebc6fb877e01`; `1b0171c4e7b3bf3cba7124116f01ccca42d3d9b1` | The sample and the store are the application's (`colors_sample()`, `colors_store`); a store that cannot keep the choice is told, as in turbodoo; labels and depth names translated where shown. |
| `src/turboframe/ui/diffview.py` | divide `src/divide/ui/diffview.py`; turbodoo `src/turbodoo/tui/diffview.py` (the same code) | `44f714b131395d3528155268cfb4ebc6fb877e01`; `1b0171c4e7b3bf3cba7124116f01ccca42d3d9b1` | The application gives the setting's store (`DiffView.store`) and its editor's colours (`DiffView.syntax`, `highlight_spans`); a failed save holds for the session, as in turbodoo. |
| `src/turboframe/ui/icons.py` | divide `src/divide/ui/icons.py`; turbodoo `src/turbodoo/tui/icons.py` | `44f714b131395d3528155268cfb4ebc6fb877e01`; `1b0171c4e7b3bf3cba7124116f01ccca42d3d9b1` | The marks both applications give the same file kind; each adds its own; no template-language lookup. |
| `tests/test_themes.py` | divide `tests/test_themes.py` (the palette tests) | `1d59adf359eea5a8aab8542fba4eed00bb93542b` | `$tf-*`; Div's token kinds left out; adds token registration, the alias and the translated labels. |
| `tests/test_shadow.py` | divide `tests/test_shadow.py` | `1d59adf359eea5a8aab8542fba4eed00bb93542b` | The menu's shadow on the example desktop; the switch. |
| `tests/test_history.py` | divide `tests/test_history.py` | `44f714b131395d3528155268cfb4ebc6fb877e01` | A given store; the line in a bare screen instead of File > Open; the offer. |
| `tests/test_dialogs.py` | divide `tests/test_history.py` and `tests/test_search.py` | `44f714b131395d3528155268cfb4ebc6fb877e01` | The dialogs run on a bare desktop instead of through divide's editor. |
| `tests/test_diffview.py` | divide `tests/test_diffview.py` | `44f714b131395d3528155268cfb4ebc6fb877e01` | The store and the colours given; `highlight_spans` on a stand-in editor. |
| `tests/test_progress.py` | divide `tests/test_progress.py` | `44f714b131395d3528155268cfb4ebc6fb877e01` | A bare desktop; Esc, an error, a success closing by itself, Spanish. |
| `tools/wiki_media.py` | divide `tools/wiki_shots.py` (rasterise, the SVG fixes) and `tools/screencast.py` (the recorder, the captions, the GIF palette) | `44f714b131395d3528155268cfb4ebc6fb877e01` | One tool for both; it drives the tutorial and the example. |
| `src/turboframe/ui/completion.py` | turbodoo `src/turbodoo/tui/completion.py`; divide `src/divide/ui/completion.py` (the same popups), `src/divide/lang/div/complete.py` (`CARET`, `Completion`, `CompletionResult`) | `b3e76eefd5bb3ad8bb5f9ffd9badf6716f170e75`; `558aef3f231a4ab1f61406e89fffae36e2416d6b` | None to the code. |
| `src/turboframe/files.py` | turbodoo `src/turbodoo/services/files.py`, `src/turbodoo/tui/findfiles.py` (`project_files`, `read_text`), `src/turbodoo/tui/explorer.py` (`HIDDEN_NAMES`); divide `src/divide/ui/palette.py` (`project_files`) | `d3e92f8d8683ce493726d0947dcc60ef7f07119b`; `303f798bc2e6ffb1e021edcbf8c885ab80777eb7` | The messages in TurboFrame's i18n; TurboFrame's temporary suffix; `project_files` takes what it hides. |
| `tests/test_files.py` | turbodoo `tests/test_ide.py` (the files' tests); divide `tests/test_palette.py` (`test_project_files`) | `55f26beb9ed62dc09ceb0715ad6faf8c921b6cbd`; `303f798bc2e6ffb1e021edcbf8c885ab80777eb7` | Adds new files, overwrite, Spanish messages, git's list and `read_text`. |
| `src/turboframe/ui/findfiles.py` | turbodoo `src/turbodoo/tui/findfiles.py`; divide `src/divide/ui/findfiles.py` (the same code without the time budget) | `d3e92f8d8683ce493726d0947dcc60ef7f07119b`; `303f798bc2e6ffb1e021edcbf8c885ab80777eb7` | `turboframe.files`; `MASK_HINT`; the application's parts are hooks of the mixin with defaults; divide's untitled-editor guard; TurboFrame's i18n. |
| `tests/test_findfiles.py` | divide `tests/test_findfiles.py` | `303f798bc2e6ffb1e021edcbf8c885ab80777eb7` | A small DesktopApp instead of divide; adds the bounds, the hooks, an untitled editor, no folder, Spanish. |
| `src/turboframe/watch.py` | divide `src/divide/run/fswatch.py` | `568f7901ea9329b5f1e4e8fdd991842926719ba9` | TurboFrame's i18n; the application's name out of the docstring; watchdog in the `watch` extra. |
| `tests/test_watch.py` | divide `tests/test_fswatch.py` (the watcher's tests) | `568f7901ea9329b5f1e4e8fdd991842926719ba9` | `turboframe.watch`; skipped without watchdog. |

## Dependencies (not copied)

- [Textual](https://github.com/Textualize/textual): MIT.
- [textual-vision](https://github.com/karellen/textual-vision) 0.0.1:
  Apache-2.0, pinned exactly.
- [watchdog](https://github.com/gorakhargosh/watchdog) 6 or 7: Apache-2.0, only in the optional `watch` extra
  (`turboframe.watch`).
- [tui-test](https://github.com/microsoft/tui-test) 0.1.1 and [psutil](https://github.com/giampaolo/psutil):
  MIT and BSD-3-Clause, only in the optional `terminal` extra (real-terminal tests).
