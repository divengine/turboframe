# TurboFrame

[![tests](https://github.com/divengine/turboframe/actions/workflows/tests.yml/badge.svg?branch=main)](https://github.com/divengine/turboframe/actions/workflows/tests.yml)
[![License: GPL-3.0-or-later](https://img.shields.io/badge/license-GPL--3.0--or--later-blue)](LICENSE)
[![Python 3.11 | 3.12](https://img.shields.io/badge/python-3.11%20%7C%203.12-blue)](https://github.com/divengine/turboframe/wiki/Installation)
[![Platforms: Linux | Windows](https://img.shields.io/badge/platforms-Linux%20%7C%20Windows-informational)](https://github.com/divengine/turboframe/wiki/Platforms)
[![Built on Textual](https://img.shields.io/badge/built%20on-Textual-5a4fcf)](https://github.com/Textualize/textual)
[![Release](https://img.shields.io/github/v/release/divengine/turboframe)](https://github.com/divengine/turboframe/releases)
[![Wiki](https://img.shields.io/badge/docs-wiki-success)](https://github.com/divengine/turboframe/wiki)

**Desktop applications for the terminal, the Turbo Vision way, in Python.**

TurboFrame is a Python framework for desktop-style terminal applications: overlapping numbered windows,
drop-down menus, dialogs with shadows, a status line that always shows the next key, themes from Turbo
Pascal's blue to green phosphor, and a progress box for long jobs. It is built on
[Textual](https://github.com/Textualize/textual) and [textual-vision](https://github.com/karellen/textual-vision),
and it runs anywhere there is a terminal: locally, over SSH, inside tmux, and in a web browser on the same
machine (`--web`). Its windows can hold a terminal of their own: a shell, `vim` or `htop` in a console.

![A TurboFrame desktop: windows, menus and a status line](https://raw.githubusercontent.com/wiki/divengine/turboframe/images/desktop.png)

## What it gives you

- **A desktop application base** (`DesktopApp`): themes, shadows, menus, a status line with hints and a
  spinner, numbered windows (Alt+1..9, F6), modal dialogs, and child processes that never outlive the app.
- **Dialogs**: message boxes, File Open with folders and wildcards, Find and Replace, Go to line, input lines
  with histories, Options > Colors.
- **Windows and lists**: framed windows with Turbo Vision's scroll bars, lists and trees you filter by typing,
  a locations window, a diff viewer (unified or side by side).
- **Themes**: nine palettes, from Turbo Pascal and Turbo C to modern dark and the phosphor screens, with
  colour roles your CSS and your code share, and a colour depth from 16 colours to true colour.
- **Tasks**: a progress box with Esc to stop, a command runner that streams output and never waits on a
  prompt, and a git service.
- **An editor and its tools**: a code editor with completion, signatures and diagnostics from a language server,
  a project explorer that follows changes on disk, git windows (changes, history, branches, blame), find in
  files, a command palette.
- **A console**: a terminal in a window (`ConsoleWindow`) for the user's shell or any interactive program, on a
  PTY on Linux and ConPTY on Windows, or fed by a channel the application gives (an SSH session); with its
  history, selection and copy, pastes, and the keys left to the program.
- **Tests**: Pilot helpers, catalogue checks, and a pytest plugin that drives your application in a real terminal.

![The workbench example: the explorer, an editor, Go to file, find in files and a run](https://raw.githubusercontent.com/wiki/divengine/turboframe/images/workbench.gif)

## Install

TurboFrame is installed from GitHub (it is not on PyPI). Python 3.11 or later, Linux or Windows.

```bash
pip install "turboframe @ git+https://github.com/divengine/turboframe@v0.8.0"
pip install "turboframe[watch,lsp,web,console,hosted,charts,images] @ git+https://github.com/divengine/turboframe@v0.8.0"   # with extras
```

| Extra | Installs | For |
|---|---|---|
| `watch` | watchdog | folders watched for changes (`turboframe.watch`, the explorer) |
| `lsp` | pygls | language servers (`turboframe.lsp.session`, `turboframe.ui.lsp`) |
| `i18n` | Babel | the catalogue tool, `python -m turboframe.i18n_tools` (development) |
| `terminal` | tui-test, psutil | the real-terminal test plugin (`turboframe.testing.terminal`) |
| `web` | aiohttp | the web mode's server: `app --web 127.0.0.1:9090 --res 120x60` (`turboframe.web`) |
| `hosted` | argon2-cffi, ruamel.yaml (and `web`) | the hosted web mode: `app --web-config FILE`, accounts, workspaces, the `turboframe web` tool ([docs/hosted-web.md](docs/hosted-web.md)) |
| `charts` | textual-plotext, plotext | plots on axes (`turboframe.ui.charts.Chart`; `BarChart` needs nothing) |
| `images` | textual-image (Python 3.12 or later) | image previews in pixels or cells (`turboframe.ui.images`) |
| `console` | pyavt; pywinpty on Windows | the console: its emulator and, on Windows, ConPTY (`turboframe.console`, `turboframe.ui.console`) |

The wheel, the sdist and their `SHA256SUMS` are on the
[Releases](https://github.com/divengine/turboframe/releases) page. More in
[Installation](https://github.com/divengine/turboframe/wiki/Installation).

## Hello, desktop

```python
from textual_vision.constants import Command
from textual_vision.menus import Menu, MenuItem, SubMenu
from textual_vision.status_line import StatusDef, StatusItem

from turboframe.ui.app import DesktopApp


class Hello(DesktopApp):
    def init_menu_bar(self):
        return Menu([SubMenu("~F~ile", MenuItem("E~x~it", Command.QUIT, "Alt+X"))])

    def init_status_line(self):
        return [StatusDef(0, 0xFFFF, [StatusItem("~Alt+X~ Exit", "alt+x", Command.QUIT)])]


Hello().run()
```

Then follow the tutorial, from this to a desktop with windows, dialogs, themes and tasks:
[Your First Application](https://github.com/divengine/turboframe/wiki/Your-First-Application). Its five steps
are in [examples/tutorial](examples/tutorial), and every one is tested.

Whole applications made of TurboFrame's components are in [examples/](examples/README.md): a workbench with an
editor, an explorer, search, a command palette and kept settings; a language server in the editor; the Git
windows; folders watched for changes; a post-mortem debugger; and consoles in a desktop. Each is tested too.

## Documentation

- [The wiki](https://github.com/divengine/turboframe/wiki): installation, the tutorial, a guide to each
  component, the API reference, testing, packaging, platforms and troubleshooting.
- [docs/](docs/README.md): the design: architecture, layer rules, licensing, the extraction matrix.

## Develop TurboFrame

```bash
git clone https://github.com/divengine/turboframe
cd turboframe
python -m venv .venv
.venv/bin/pip install -e ".[dev,terminal,watch,lsp,i18n,console]"
.venv/bin/pytest                      # unit and component tests
.venv/bin/pytest acceptance/terminal  # in a real terminal
```

TurboFrame's components come from two applications that use it,
[divide](https://github.com/divengine/divide) and [turbodoo](https://github.com/divengine/turbodoo). It is
alpha: before 1.0, a minor release may change the API, and its notes say how to migrate.

## License

GPL-3.0-or-later. See [LICENSE](LICENSE) and [docs/licensing.md](docs/licensing.md).
