# TurboFrame

A Python microframework for building desktop-style terminal applications,
inspired by Turbo Vision and built on
[Textual](https://github.com/Textualize/textual) and
[textual-vision](https://github.com/karellen/textual-vision).

**Status: pre-alpha.** Used by [divide](https://github.com/divengine/divide) and [turbodoo](https://github.com/divengine/turbodoo); components are
extracted one at a time from proven applications. See [docs/](docs/README.md).

TurboFrame gathers the infrastructure that terminal workbenches need: dialogs
and their conventions, desktop and window management, progress boxes,
themes, filters, histories, viewers, child process management and test
utilities. It does this as small modules with public APIs that any
application can use. It never depends on a particular application.

**Platforms:** Linux (Python 3.11 and 3.12) is the supported platform in this first stage; Windows is
secondary, macOS untested.

## Installation

TurboFrame is distributed from GitHub only. It is not published on PyPI.

```bash
# a released version (none yet)
pip install "turboframe @ git+https://github.com/divengine/turboframe@vX.Y.Z"

# a specific commit
pip install "turboframe @ git+https://github.com/divengine/turboframe@<commit-sha>"

# local development
git clone https://github.com/divengine/turboframe
cd turboframe
python -m venv .venv
.venv/bin/pip install -e ".[dev]"
.venv/bin/pytest
```

Python 3.11 or later.

A minimal desktop (themes, shadows, menus, a filtered list of places):
`python examples/desktop.py [theme]`.

## License

GPL-3.0-or-later. See [LICENSE](LICENSE) and
[docs/licensing.md](docs/licensing.md).
