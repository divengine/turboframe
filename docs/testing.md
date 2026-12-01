# Testing strategy

Status: proposal, for review.

## 1. Levels

| Level | What | Tools | When |
|---|---|---|---|
| Unit | Pure modules: process, search, text, git parsing, shadow geometry, diff parsing, LSP positions | pytest | every component |
| Component | One widget or screen in a minimal Textual app: dialogs, filter, history, progress, diff view | pytest, `App.run_test()`, `Pilot` | every UI component |
| Import layers and licensing | The rules of [architecture.md 2.1](architecture.md#21-layer-rules) and SPDX headers | pytest (AST of imports) | always |
| Examples | Each program in `examples/` starts, does its scripted interaction, and exits | pytest, `Pilot` | each public component |
| Real terminal (Linux) | Escape sequences that Pilot cannot send: Alt+letter, F10, resize, colour depth | a PTY driver adapted from the consumers' `acceptance/` | from the desktop app base (#15) on |

Most behaviour is tested at the unit level, because a UI test starts a whole
app and costs memory and time (a lesson from divide).

## 2. Rules against timing-dependent tests

- No bare `pause()` or `sleep()` to wait for a result. Always use
  `turboframe.testing.wait_for(pilot, predicate, timeout=..., what=...)`.
  It polls the state and fails with `what` and the last observed value.
- The timeout is an upper bound for a hung test, never a duration the test
  relies on.
- Debounce timers and progress delays are injectable, and tests set them to
  zero, as divide's conftest does for the progress box.
- Process tests wait for process state (exit code, `/proc` status), not for
  time.

## 3. Reusable fixtures (`turboframe.testing`)

- `wait_for`: the waiting helper.
- `isolated_config`: points `XDG_CONFIG_HOME` (and `APPDATA` on Windows) at
  a temporary folder.
- `english`: fixes the framework's language to English.
- Later: `fake_program(tmp_path, name, script)`, which writes a fake
  executable that records its arguments (the pattern divide uses for `gh`,
  `tea` and the fake LSP server), and the terminal driver with checkpoints.

Consumers may use these fixtures in their own suites. That is how they
replace their own copies of `until`.

## 4. GitHub Actions

One workflow, `tests.yml`, kept small:

- `test` job: Linux with Python 3.11 and 3.12 (required), and Windows with
  Python 3.12 (secondary, `continue-on-error`). It installs `-e .[dev]` and
  runs `pytest`.
- `package` job: builds the sdist and the wheel, installs the wheel in a
  clean virtual environment, imports `turboframe`, and checks the version
  against `VERSION`.
- `macos.yml` runs only by hand (`workflow_dispatch`).

Platform policy for the first stage: Linux is the only supported platform. A
pull request that passes on Linux can be merged; a Windows or macOS failure
never blocks it. The cross-platform code stays.
- The real-terminal job (Linux only) is added with the desktop app base.
- A `release.yml` is added with the first release (see
  [packaging-and-releases.md](packaging-and-releases.md)).

No retries. A flaky test is a bug. The only `continue-on-error` is Windows'.

## 5. QA evidence

Evidence follows the policy of
[divengine/qa-evidence](https://github.com/divengine/qa-evidence):

- Each release's CI run uploads its pytest report (JUnit XML) and, once the
  terminal job exists, its checkpoint screens as artifacts.
- A set for `projects/turboframe/sets/<set-id>/` is cut from a public run of
  `main`. Its manifest lists every file with a SHA-256 and a size, and it is
  validated with qa-evidence's `tools/validate.py`. It is published by a PR
  to qa-evidence, after the owner approves.
- Only synthetic data: example apps and fixtures. No local paths, personal
  data or private systems.
- English, with no em dashes.

The first set is planned for the first release, not before.
