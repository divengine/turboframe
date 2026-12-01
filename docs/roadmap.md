# Roadmap

Status: steps 0 to 5 were released together as **v0.1.0**, and the
extractions listed under "Later", with what the second survey found, as
**v0.2.0**: stage 1 is complete (see the extraction matrix). New features
(stage 2) come after the applications adopt it.

Each step is one or a few small PRs. No step starts before the previous one
is merged, and no consumer is migrated by this workstream.

## Step 0: proposal and packaging skeleton (this PR)

- The documents in `docs/`.
- `pyproject.toml`, `VERSION` (`0.1.0.dev0`) and an empty
  `src/turboframe/` that installs, builds and imports.
- The `tests.yml` workflow: tests on Linux (3.11, 3.12) and Windows (3.12),
  and a package build check.
- Exit: the owner reviews the proposal, and decision D-1 (licence) is
  answered or explicitly deferred.

## Step 1: process lifecycle, the first component

**Recommendation: extract child process lifecycle and the never-prompting
runner first** (matrix rows 1 and 2) as `turboframe.process`.

Why this one:

- **It is proven.** Both apps rely on it in every session. Without it,
  language servers and debuggers outlived the IDE.
- **The divergence is real and documented.** divide has the
  closing-time fix (`start`, `closing`, `settle`, CPython gh-103847). turbodoo
  has the process-group kill (`options(group=True)`, `kill_group`). Neither
  has both. The merged component gives each consumer a fix it lacks, so
  adoption has a concrete benefit.
- **It is small and stdlib-only.** It is 112 and 82 lines, with no Textual,
  no private APIs and no app imports. It does not tie TurboFrame to an
  upstream version, and it does not force a UI decision.
- **Its tests exist.** These are divide's `test_children.py` and
  `test_exit_settles_workers.py`. They wait for process state, not for
  time.
- **Adoption is mechanical.** Each consumer replaces one module's imports.

Scope: `start`, `track`, `kill_all`, `kill_group`, `options`, `closing`,
`opening`, `settle`, `quiet_env` and an async `run` that streams lines and
kills on cancel. Windows Job Objects stay out until a consumer needs them.

Release: `v0.1.0`, with integration notes for both consumers.

## Step 2: test utilities and text policy

- `turboframe.testing.wait_for` and `isolated_config` (matrix row 3).
- `turboframe.text` with the glyph policy and its check (row 4).
- `turboframe.ui.compat.apply()` for Alt+letter (row 5), with
  divide's test and turbodoo's idempotence test.
- The upstream reproduction for Alt+letter, filed with textual-vision or
  Textual.

Release: `v0.2.0`.

## Step 3: visual foundation

Themes and colour roles (8), shadows (9), filter (6), window chrome (10),
search core (7). This is the first release with UI components, and it comes
with the first example app.

Release: `v0.3.0`.

## Step 4: dialogs and progress

Histories with `HistoryStore` (11), dialogs (12), progress box (13), menu
bar and status line helpers (14). Example: a minimal editor-less desktop
with File > Open, a message box and a progress job.

Release: `v0.4.0`. From here the terminal E2E job runs.

## Step 5: desktop base, diff and git

`DesktopApp` with the reserved command range (15), the git service (17), the
diff viewer (16), the locations window (18), and the i18n domain with its
first catalogue (19).

Release: `v0.5.0`.

## Later (on request through `extraction` issues)

Find files, the Colors dialog, LSP positions and session, completion popups,
the explorer, file watching, editor chrome, the git windows, and the
acceptance harness (rows 20 to 29). Each is extracted only when a consumer
asks for it and the components it depends on are released.

## Decisions requested from the owner

| ID | Decision | Recommendation |
|---|---|---|
| D-1 | Licence: keep GPL-3.0-or-later, or grant a permissive licence for extracted code | Keep GPL-3.0-or-later now ([licensing.md](licensing.md)) |
| D-2 | First component | `turboframe.process` (step 1) |
| D-3 | Reserved command range `Command.USER + 10000` to `+10999` | Accept ([architecture.md 3.2](architecture.md#32-commands-a-reserved-range-not-a-registry)) |
| D-4 | Whether the TurboFrame workstream may open informational release issues in the consumer repositories | Yes, announcement only ([coordination.md 3](coordination.md#3-release-and-migration-flow)) |
| D-5 | macOS outside the required CI matrix | Yes, as in divide |
