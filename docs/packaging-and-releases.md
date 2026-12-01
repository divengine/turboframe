# Packaging and releases (GitHub only)

Status: in use since v0.1.0. Releases: https://github.com/divengine/turboframe/releases

## 1. Principles

- GitHub is the only distribution platform: the repository, its tags and
  its Releases.
- Nothing is published to PyPI. There are no PyPI credentials, tokens,
  trusted publishers or upload workflows.
- One standard `pyproject.toml` (setuptools, PEP 621 and PEP 639). The
  distribution is `turboframe`, and the import package is `turboframe`.
- The process stays simple: no binaries, installers or package manager
  manifests for the library.

## 2. Package metadata

- `src/` layout, version from a `VERSION` file (as both consumers do).
- `requires-python = ">=3.11"`.
- Required dependencies: `textual>=8.2,<9`, `textual-vision==0.0.1`.
- Extras: `dev` (pytest), `terminal` (tui-test, psutil, for
  `turboframe.testing.terminal`), `watch` (watchdog, for
  `turboframe.watch`), `lsp` (pygls, for `turboframe.lsp.session`) and `i18n` (Babel, for
  `turboframe.i18n_tools`). Others are added when a component needs them.
- `py.typed` is shipped, so consumers get type checking.

## 3. How a consumer installs TurboFrame

| Need | Requirement |
|---|---|
| A released version (recommended) | `turboframe @ git+https://github.com/divengine/turboframe@v0.1.0` |
| A specific commit (testing a fix before a release) | `turboframe @ git+https://github.com/divengine/turboframe@<full-sha>` |
| The latest `main` (never in a consumer's committed dependencies) | `turboframe @ git+https://github.com/divengine/turboframe` |
| A release wheel | `turboframe @ https://github.com/divengine/turboframe/releases/download/v0.1.0/turboframe-0.1.0-py3-none-any.whl` |
| Local development against a checkout | `pip install -e ../turboframe` |

Notes:

- Direct references (`name @ url`) are allowed in a consumer's
  `pyproject.toml` as long as the consumer is not uploaded to PyPI. That is
  true of both consumers today. If a consumer ever moves to PyPI, TurboFrame
  must move first. That is a separate decision.
- Only a tag or a full SHA is reproducible. Branch references are for local
  experiments.
- Build a wheel and an sdist locally with `python -m build`. A plain
  `pip wheel . --no-deps` also works.

## 4. Versioning

- Semantic versioning, starting at `0.1.0` for the first release with a
  component.
- Before `1.0`, a minor release may change the public API. A patch release
  never does. Every change to the public API is listed under "Breaking" in
  the release notes, with a migration note.
- Tags are `vX.Y.Z` and annotated. They are never moved or deleted after
  they are pushed.
- `main` always carries the next version with `.dev0`, for example
  `0.2.0.dev0`.

## 5. Release procedure

1. Update `VERSION` (drop `.dev0`) and write `releases/X.Y.Z.md`. It
   contains the components added or changed, the breaking changes with
   migration notes, the dependency ranges, and the integration instructions
   for each consumer (see [coordination.md](coordination.md)).
2. Merge to `main` through a PR with green CI.
3. Create the annotated tag `vX.Y.Z` on that commit and push it.
4. The `release` workflow (`.github/workflows/release.yml`) builds the sdist
   and the wheel and their `SHA256SUMS`, installs the wheel in a clean
   environment on Linux and on Windows, runs the unit and real-terminal tests
   against it, and creates the GitHub Release with the two files,
   `SHA256SUMS` and `releases/X.Y.Z.md` as notes.
5. Bump `VERSION` on `main` to the next `.dev0`.

A test (`tests/test_package.py`) checks that `releases/<VERSION>.md` exists
for a non-dev version, and the release workflow refuses a tag that does not
match `VERSION`.

## 6. pipx

pipx (or `uv tool`) installs applications, not libraries. TurboFrame does
not use it as a dependency mechanism. It is used only for the demonstration
application, once `examples/` has one with an entry point:

```
pipx install "turboframe[demo] @ git+https://github.com/divengine/turboframe@vX.Y.Z"
```

This happens only after the demo exists, and only if a `turboframe-demo`
script is worth shipping. Until then, examples run with `python -m`.
