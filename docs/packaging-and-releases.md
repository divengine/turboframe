# Packaging and releases (GitHub only)

Status: in use since v0.1.0. Current release: v0.8.2. Releases:
https://github.com/divengine/turboframe/releases

## 1. Principles

- GitHub is the only distribution platform: the repository, its tags and
  its Releases.
- Nothing is published to PyPI. There are no PyPI credentials, tokens,
  trusted publishers or upload workflows.
- One standard `pyproject.toml` (setuptools, PEP 621 and PEP 639). The
  distribution is `turboframe`, and the import package is `turboframe`.
- No binaries, installers or package manager manifests for the library.

## 2. Package metadata

- `src/` layout; the version comes from the `VERSION` file
  (`[tool.setuptools.dynamic]`), and `turboframe.__version__` reads the
  installed distribution's metadata (`0+unknown` from a source tree that is
  not installed).
- `requires-python = ">=3.11"`.
- Required dependencies: `textual>=8.2,<9`, `textual-vision==0.0.1`, `rich>=14.2`.
- Extras:

  | Extra | Dependencies | For |
  |---|---|---|
  | `dev` | `pytest>=8`, `pytest-asyncio>=0.23` | the test suites, `turboframe.testing` |
  | `terminal` | `tui-test==0.1.1`, `psutil>=7` | `turboframe.testing.terminal` |
  | `watch` | `watchdog>=6,<8` | `turboframe.watch` (and the explorer's folder watching) |
  | `lsp` | `pygls>=2.1,<3` | `turboframe.lsp.session`, `turboframe.ui.lsp` |
  | `i18n` | `babel>=2.12` | `turboframe.i18n_tools`, a development tool |
  | `web` | `aiohttp>=3.9.5,<4` | `turboframe.web.server`: the application in a browser (`--web`, [web.md](web.md)) |
  | `hosted` | `turboframe[web]`, `argon2-cffi>=23.1,<26`, `ruamel.yaml>=0.18.6,<0.20` | `turboframe.web.config`: the hosted web mode's configuration; accounts' hashes later in v0.5.0 ([multiuser-web.md](multiuser-web.md)) |
  | `console` | `pyavt==0.1.2`; `pywinpty>=3.1,<4` on Windows only | `turboframe.console.avt` (the emulator), `turboframe.console.local` on Windows (ConPTY): the console ([console.md](console.md)) |
  | `charts` | `textual-plotext>=1.0.1,<2`, `plotext>=5.2.8,<6` | `turboframe.ui.charts.Chart`: plots on axes (`BarChart` needs nothing) (from 0.7.0) |
  | `images` | `textual-image>=0.14.4,<0.15` on Python 3.12 or later, which it requires (LGPL-3.0-or-later; Pillow with it); nothing on 3.11, where the preview is the file's name and size | `turboframe.ui.images.ImagePreview`: Kitty, Sixel, half cells (from 0.7.0) |

  An extra is added only when a module needs it.
- Package data: `py.typed`, the compiled catalogues
  (`locale/*/LC_MESSAGES/*.mo`) and the web mode's page and terminal
  (`web/static/*`: xterm.js and its licence, the client, its CSS), so `--web`
  serves offline. The `package` CI job checks that the wheel and the sdist
  carry them.
- The sdist is the complete source (`MANIFEST.in`): `VERSION`, the `.po`
  and `.pot` next to the `.mo`, `tests/`, `acceptance/`, `examples/`,
  `tools/`, `docs/` and `releases/`, without caches.

## 3. How a consumer installs TurboFrame

| Need | Requirement |
|---|---|
| A released version (recommended) | `turboframe @ git+https://github.com/divengine/turboframe@v0.8.2` |
| With extras | `turboframe[watch,lsp,console,hosted,charts,images] @ git+https://github.com/divengine/turboframe@v0.8.2` |
| A specific commit (testing a fix before a release) | `turboframe @ git+https://github.com/divengine/turboframe@<full-sha>` |
| The latest `main` (never in a consumer's committed dependencies) | `turboframe @ git+https://github.com/divengine/turboframe` |
| A release wheel | `turboframe @ https://github.com/divengine/turboframe/releases/download/v0.4.0/turboframe-0.4.0-py3-none-any.whl` |
| Local development against a checkout | `pip install -e ../turboframe` |

Notes:

- Direct references (`name @ url`) are allowed in a consumer's
  `pyproject.toml` as long as the consumer is not uploaded to PyPI. That is
  true of both consumers. If a consumer ever moves to PyPI, TurboFrame must
  move first; that is a separate decision.
- Only a tag or a full SHA is reproducible. Branch references are for local
  experiments.
- A wheel downloaded from a Release is checked against that Release's
  `SHA256SUMS`.
- An application frozen into a binary must collect `turboframe` with its
  `locale/` data, or the framework's texts stay in English.
- Build locally with `python -m build`; `pip wheel . --no-deps` also works.

## 4. Versioning

- Semantic versioning. `0.1.0` was the first release with components.
- Before `1.0`, a minor release may change the public API; a patch release
  never does. Every change to the public API is listed in the release notes
  with a migration note.
- Tags are `vX.Y.Z` and annotated. They are never moved or deleted after
  they are pushed. A mistake in a release is fixed by a new release.
- Between releases, `main` carries the next version with `.dev0` (after
  v0.1.0, `main` was `0.2.0.dev0` until the 0.2.0 release commit).

### 4.1 The current state: 0.8.2

After v0.2.0 (`5a9e869`) the framework was frozen while divide and turbodoo
adopted it. It reopened only for the patch release 0.2.1, which fixed the
defects they found: the first fix merged bumped `VERSION` to `0.2.1.dev0`,
and the release commit set it to `0.2.1`. Since v0.2.1 (`75dbdee`) it is
frozen again: `main` is the tag's code, `VERSION` is `0.2.1`, and the step
that bumps it to the next `.dev0` (section 5, step 5) is deferred, because no
functional change lands on `main`. A defect found by a consumer reopens it as
the next patch release, and the first fix bumps `VERSION` to its `.dev0` in
the same pull request. Changes to documentation only do not need a bump.

Stage 2 reopened `main` after v0.2.1: the first pull request (the
intermittent failures #65 and #68) bumped `VERSION` to `0.3.0.dev0`. 0.3.0
is the minor release with the web mode (#67) and the fixes that came before
and with it; its release pull request set `VERSION` to `0.3.0`. The console
(#21) was built on top of it in pull requests #80 to #88 without the `.dev0`
step: `VERSION` stayed `0.3.0` until the release pull request of 0.4.0 set it
to `0.4.0`, since nothing was released in between. After v0.4.0 `main`
carried `0.5.0.dev0` while the hosted web mode (#90) and the window palettes
were built; the release pull request of 0.5.0 set it to `0.5.0`. The first
fix after v0.5.0 (#106: the Login dialog's focus when a field is empty) made
`main` `0.5.1.dev0`; with #109 (a save on Windows tries again a busy file)
it became the patch release 0.5.1, whose release pull request set `VERSION`
to `0.5.1`. The first fix after v0.5.1 (#112: the console on the Pythons uv
installs) made `main` `0.5.2.dev0`, with the notes of 0.5.2 begun in the same
pull request; the release pull request set `VERSION` to `0.5.2`. The
first fix after v0.5.2 (#115: the signals a console's programs inherit) made
`main` `0.5.3.dev0`, and the release pull request set `VERSION` to `0.5.3`. The
first fix after v0.5.3 (#119: keys typed while a dialog opens) made `main`
`0.5.4.dev0`. The catalog and starters (#11), commands (#12) and the
desktop's windows (#13) followed, new components, so the release is the minor
0.6.0: its release pull request set `VERSION` to `0.6.0`. Forms (#14) are the
first new component after it: `main` is `0.7.0.dev0` (set just after #14's two
pull requests, which forgot the step). With #14 to #17 on `main`, the patch
release 0.6.1 (#135: a deferred focus restore took the keys from an open
menu) was made on a branch from the tag v0.6.0, `release-0.6`: its pull
request carried the fix and set `VERSION` to `0.6.1`, and the same fix went
to `main` in a pull request of its own. The branch is deleted after the tag;
a later 0.6.x would start again from the last tag. #14 to #20 and #22 followed
on `main`, which stayed `0.7.0.dev0`; the release pull request of 0.7.0 set
`VERSION` to `0.7.0`. The next functional change, the inspector and the
form designer (#21), bumped it to `0.8.0.dev0`, and the release pull request
of 0.8.0 set `VERSION` to `0.8.0`. The maintenance releases 0.8.1 (#146) and
0.8.2 (the focused console first) were made on `main`, which had no other
change since; the next functional change bumps it to `0.9.0.dev0`.

## 5. Release procedure

1. Set `VERSION` to the release (drop `.dev0`) and write
   `releases/X.Y.Z.md`: install lines, requirements, the modules added or
   changed, the changes that affect an import or a behaviour with their
   migration notes, the fixes, how it was verified, and the integration
   instructions for each consumer ([coordination.md, 5](coordination.md#5-integration-instructions-template-for-every-release)).
2. Merge to `main` through a pull request with green CI.
3. Create the annotated tag `vX.Y.Z` on that commit and push it.
4. The `release` workflow (`.github/workflows/release.yml`) does the rest:
   - `build` (Ubuntu, Python 3.11): fails unless the tag is `v` plus
     `VERSION` and `releases/<VERSION>.md` exists; builds the sdist and the
     wheel (from the sdist) once; writes `SHA256SUMS`;
   - `verify` (Ubuntu and Windows, Python 3.12): checks the sums, installs
     the wheel with `[dev,terminal,watch,lsp,i18n,web,console,hosted]` and Playwright (not
     editable), checks that the imported package is the installed one with
     the right version, and runs the unit, real-terminal and browser suites
     against it (`TURBOFRAME_ACCEPTANCE_STRICT=1`: a missing tool fails
     them), so the web mode's page is served from the installed package;
   - `publish`: creates the GitHub Release with `gh release create
     --verify-tag`, the title `TurboFrame X.Y.Z`, the sdist, the wheel and
     `SHA256SUMS` attached, and `releases/X.Y.Z.md` as the notes.
5. Bump `VERSION` on `main` to the next `.dev0` (deferred during a freeze,
   section 4.1).

`tests/test_package.py` checks that a non-dev `VERSION` has its
`releases/<VERSION>.md`.

## 6. pipx

pipx (or `uv tool`) installs applications, not libraries, so TurboFrame does
not use it as a dependency mechanism. There is no demonstration entry point:
`examples/desktop.py`, the tutorial steps in `examples/tutorial/` and the
example applications (`examples/workbench/`, `lsp/`, `git/`, `watch/`,
`debugger/`) run from a checkout with `python`. A `demo` extra and a `turboframe-demo` script would
be added only if a demonstration application were worth installing that way.

## 7. History

- v0.1.0 (`c0ec9d4`): the first release; it introduced the `release`
  workflow and the complete sdist.
- v0.2.0 (`5a9e869`): stage 1 complete; added the `watch`, `lsp` and `i18n`
  extras, and the release workflow started installing every extra in its
  verification.
- v0.2.1 (`75dbdee`): the maintenance release after the consumers' adoption: the
  defects #50 to #56 and #58 to #60, and the opt-in `\n` text with the
  file's newlines kept; `rich` and `lsprotocol` declared.
- v0.3.0: the web mode and its `web` extra (aiohttp); the page's assets
  (xterm.js) as package data, checked in the sdist and the wheel; the
  release workflow started running the browser suite against the wheel.
- v0.4.0: the console (#21) and its `console` extra (pyavt, and pywinpty on
  Windows); the release workflow started installing it, so the console's
  tests and RT-TF-5 run against the wheel; the licence texts a frozen binary
  with the console must carry are in [third-party.md](third-party.md).
- v0.5.0: the hosted web mode (#90) and its `hosted` extra (argon2-cffi,
  ruamel.yaml), installed by the release workflow too.
- v0.5.1, v0.5.2 and v0.5.3: maintenance releases, no packaging change
  (#106 and #109; #112; #115).
- v0.6.0: the catalog and starters, commands and the desktop's windows (#11
  to #13); no packaging change.
- v0.6.1: a maintenance release from the `release-0.6` branch, no packaging
  change (#135).
- v0.7.0: forms, file dialogs, large data, settings, viewers, charts and
  images, tasks and the interaction contract (#14 to #20, #22); the extras
  `charts` and `images` (the release workflow installs both), and Rich's
  floor at 14.3.
- v0.8.0: the UI inspector and the form designer (#21); no packaging
  change, no new dependency or extra.
- v0.8.1: a maintenance release (#146), no packaging change.
- v0.8.2: a maintenance release (the focused console first, 256 KiB read-ahead), no packaging change.
