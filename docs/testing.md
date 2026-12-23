# Testing strategy

Status: in use since v0.1.0; describes v0.4.0.

## 1. Levels

| Level | What | Where | Tools |
|---|---|---|---|
| Unit | Pure modules and pure helpers: process, search, text, git parsing, diff parsing, shadow geometry, LSP positions, palette matching, watcher batching, catalogue checks; the console's VT adapter, emulator, session (on a fake channel) and local programs (a real PTY or ConPTY) | `tests/` | pytest |
| Component | One widget, screen or mixin in a small `DesktopApp` (or a bare Textual app): dialogs, filter, history, progress, diff view, editor, explorer, git windows, LSP, palette, language, the console's view, window and mixin | `tests/` | pytest, `App.run_test()`, Pilot |
| Package rules | Version, licence, SPDX headers, the layer rules, `__all__`, the provenance table, release notes | `tests/test_package.py` | pytest, `ast` |
| Catalogue | TurboFrame's Spanish catalogue is complete and compiled | `tests/test_catalogue.py` | `turboframe.testing.i18n` |
| Examples | The example desktop, the five tutorial steps and the example applications (workbench, language server, Git, watching, debugger, consoles) run and do what the wiki says; the workbench's catalogue passes the checks | `tests/test_example.py`, `tests/test_tutorial.py`, `tests/test_examples_apps.py` | Pilot |
| Web (browser) | The web mode in Chromium through Playwright: fixed and automatic sizes, keys, the mouse and the menu bar, sessions and their end, the workbench, the clipboard (RT-WEB-1 to 6); the console example: a command, a paste, a full-screen program, a copied selection, a closed tab ending its shell (RT-WEB-8); one-file PyInstaller executables, the second with pyavt (RT-WEB-7, RT-WEB-9); the hosted mode: the workbench with `--web-config`, sign-in, the workspace, reload, two tabs, Profile, Logout (RT-WEB-10) | `acceptance/web/` (CI jobs `web` and `frozen`, Linux and Windows) | Playwright, psutil |
| Real terminal | Escape sequences Pilot cannot send, the screen a terminal shows, the processes left at exit: the example desktop and a child process (RT-TF-1, 2), the workbench and the language server example with its server (RT-TF-3, 4); the console example: a shell command, a full-screen program, a resize, Ctrl+] and F10 to the menu, nothing left (RT-TF-5); bars inline (RT-TF-5, #20); the interaction contract: the rules after a resize, the keyboard alone, `NO_COLOR` (RT-TF-6, #22) | `acceptance/terminal/` | `turboframe.testing.terminal` (tui-test, psutil) |
| Interaction contract | Keyboard only, hotkeys, mouse parity, focus, resize, widths in cells, the clipboard's route, few colours or none, every TurboFrame dialog in English and Spanish ([interaction-contract.md](interaction-contract.md)) | `tests/test_contract.py`, `tests/test_quality_example.py` | `turboframe.ui.contract`, Pilot |

Most behaviour is tested at the unit level, because a UI test starts a whole
application and costs memory and time.

Language servers are tested against `tests/fake_lsp_server.py`, a pygls
server that answers what the tests ask (completion and its resolve,
signatures, hovers, definitions, references) and reports the settings it
gets through `workspace/configuration` in a hover. Watching is tested with a
stand-in observer (`observer_factory`) where watchdog itself is not the
subject, and with watchdog where it is. Tests that need an extra are skipped
when it is not installed; CI installs every extra.

## 2. Rules against timing-dependent tests

- No bare `pause()` or `sleep()` to wait for a result. Use
  `turboframe.testing.wait_for(pilot, predicate, timeout=, what=)`: it lets
  the app run until the predicate holds and fails with `what` after the
  timeout.
- The timeout is a bound for a hung test, never a duration the test relies
  on. Bounds are longer where a platform is slow (git and language servers
  on Windows).
- A dialog takes keys only once `turboframe.testing.dialog_ready(app)` is
  True (its screen pushed, the dialog mounted and `ready`, the focused
  widget mounted).
- Debounce timers and progress delays are class attributes or parameters,
  and tests set them small.
- Process tests wait for process state (exit code, the process table), not
  for time.
- No retries and no `continue-on-error`. A flaky test is a bug: it is fixed
  or its cause documented, never retried.

## 3. Fixtures and helpers (`turboframe.testing`)

- `wait_for` and `dialog_ready`, as above.
- `isolated_config`: points `XDG_CONFIG_HOME`, `XDG_CACHE_HOME`, `APPDATA`
  and `LOCALAPPDATA` at temporary folders and returns the configuration
  folder. A `conftest.py` gets it with
  `pytest_plugins = ["turboframe.testing"]`, as TurboFrame's own does.
- `turboframe.testing.i18n`: catalogue checks ([i18n.md](i18n.md)).
- `turboframe.ui.contract`: the interaction contract as checks an application's test asserts empty
  (`contract_problems`, `resize_problems` and the others; [interaction-contract.md](interaction-contract.md),
  5). It is in `ui`, not in `testing`, because a running application may show them too, and it needs no
  pytest.
- `turboframe.testing.terminal`: the real-terminal plugin. Fixtures `box`
  (a sandbox whose `run_id` marks the test's processes), `evidence` (kept
  only when a test fails), `checkpoint` (screens at meaningful moments),
  `no_process_left` and `terminal`; `need(ok, reason)` skips a test whose
  tool is missing and fails it when `<PREFIX>_ACCEPTANCE_STRICT=1`. The
  prefix comes from the `turboframe_acceptance_prefix` ini option
  (TurboFrame's own tests use `TURBOFRAME`). `start()` runs the program with
  `COLUMNS` and `LINES` empty: tui-test hands it `COLUMNS=80`, which Python's
  `shutil.get_terminal_size` (Textual's) prefers to the terminal's size, so
  before v0.4.0 the applications under test drew 80 columns in the
  120-column terminal and did not follow a resize.
- `turboframe.console.channel.FakeChannel`: a channel for the console's
  tests, which records what is sent and feeds what the test gives
  (`take`, `fail`).

Fixtures that only TurboFrame's tests need stay in the test files (for
example the `english` fixtures that reset the framework's language after a
test). Consumers use the public fixtures to replace their own copies of the
waiting helper and the settings isolation.

## 4. Package rules (`tests/test_package.py`)

| Test | Rule |
|---|---|
| `test_version_matches_version_file` | `turboframe.__version__` is `VERSION` |
| `test_version_is_pep440_release_or_dev` | `X.Y.Z` or `X.Y.Z.devN` |
| `test_licence_is_declared` | `GPL-3.0-or-later`, `license-files = ["LICENSE"]` |
| `test_typed_marker_is_shipped` | `py.typed` exists |
| `test_every_python_file_has_an_spdx_header` | every `.py` in `src/` and `tests/` starts with the SPDX line |
| `test_no_consumer_is_imported` | no `divide` or `turbodoo` import in `src/` |
| `test_non_ui_modules_import_no_ui_library` | the core layer rule ([architecture.md, 2.4](architecture.md#24-layer-rules)) |
| `test_every_module_declares_its_public_names_and_has_them` | `__all__` present, complete, without repeats |
| `test_every_adapted_file_is_in_the_provenance_table` | a file in `src/`, `tests/` or `examples/` whose header says "Adapted from" has its row in [third-party.md](third-party.md), and every row names a file that exists |
| `test_a_release_version_has_its_notes` | a version without `.dev` has `releases/<VERSION>.md` |

## 5. GitHub Actions

`tests.yml` (every push to `main` and every pull request):

- `test`: Ubuntu with Python 3.11 and 3.12, and Windows with Python 3.12,
  `fail-fast: false`. It installs `-e ".[dev,terminal,watch,lsp,i18n,web,console]"` and
  runs `pytest -q` (the `tests/` folder).
- `terminal`: `acceptance/terminal` in a real terminal on Ubuntu and
  Windows (Python 3.12), with `TURBOFRAME_ACCEPTANCE_STRICT=1`. On a failure
  it uploads the evidence (screen, trace, processes left) as an artifact.
- `web`: `acceptance/web` in Chromium (Playwright) on Ubuntu and Windows
  (Python 3.12), with `TURBOFRAME_ACCEPTANCE_STRICT=1` (no Playwright or no
  Chromium fails it instead of skipping): the application served with
  `--web` from the launcher's own printed URL. Its screenshots are uploaded
  as evidence on every run.
- `frozen`: on Ubuntu and Windows, builds `tests/web_app.py` as one
  PyInstaller file with `--collect-all turboframe --collect-all textual
  --collect-all textual_vision` (divide's recipe) and runs RT-WEB-7 against
  it (`TURBOFRAME_WEB_FROZEN` names the executable; without it the test is
  skipped); then `examples/console` the same way, with `--collect-all avt`
  (and `winpty` on Windows), and runs RT-WEB-9 against it
  (`TURBOFRAME_CONSOLE_FROZEN`).
- `console-uv`: on Ubuntu, the console's tests and its real-terminal test on
  the Pythons 3.11 and 3.12 that uv installs, whose `os.posix_spawn` has no
  `setsid` ([console.md](console.md), 4.1.1). It fails if the interpreter is
  not uv's.
- `console-performance`: on Ubuntu and Windows, the console's measures
  ([console.md](console.md), 10.5) with `TURBOFRAME_PERF=1`: key to echo
  with eight consoles printing, the longest stall while one receives 20 MB,
  no redraw when idle, memory with a full history. Each is written to the
  job's evidence with the machine's description; a measure fails only above
  twice its target, since the runners' speed varies.
- `package`: builds the sdist and the wheel, checks that both carry the web
  mode's static files, installs the wheel in a clean virtual environment,
  imports `turboframe` and checks its version against `VERSION`.

`release.yml` runs the unit, real-terminal and browser suites against the built wheel before a release
([packaging-and-releases.md](packaging-and-releases.md)).

`macos.yml` runs only by hand (`workflow_dispatch`): macOS 3.11 and 3.12,
with `-e ".[dev]"` only, so the extras' tests are skipped there.

Platform policy: Linux and Windows are supported and required; a pull
request merges when both pass. macOS is deferred: it is not tested in CI,
but the code keeps its macOS paths (FSEvents in `watch`, Option+digit in
`ui.compat`).

## 6. QA evidence

Evidence follows the policy of
[divengine/qa-evidence](https://github.com/divengine/qa-evidence): a set
under `projects/turboframe/sets/<set-id>/` is cut from a public CI run, its
manifest lists every file with a SHA-256 and a size, it is validated with
that repository's `tools/validate.py`, and it is published by a pull request
there. Only synthetic data (examples and fixtures), English, no em dashes.

The workflows upload only the real-terminal evidence of a failed run. They do
not upload a JUnit report or the checkpoint screens of a passing run, which a
set would need.
