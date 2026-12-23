# SPDX-License-Identifier: GPL-3.0-or-later
"""The package installs, imports and declares its version and licence."""

from __future__ import annotations

import ast
import re
import sys
import tomllib
from pathlib import Path

import turboframe

ROOT = Path(__file__).resolve().parents[1]
SPDX = "# SPDX-License-Identifier: GPL-3.0-or-later"


def test_version_matches_version_file():
    assert turboframe.__version__ == (ROOT / "VERSION").read_text(encoding="utf-8").strip()


def test_version_is_pep440_release_or_dev():
    assert re.fullmatch(r"\d+\.\d+\.\d+(\.dev\d+)?", turboframe.__version__)


def test_licence_is_declared():
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    assert project["license"] == "GPL-3.0-or-later"
    assert project["license-files"] == ["LICENSE"]


def test_typed_marker_is_shipped():
    assert (ROOT / "src" / "turboframe" / "py.typed").is_file()


def test_every_python_file_has_an_spdx_header():
    missing = [
        str(path.relative_to(ROOT))
        for folder in ("src", "tests")
        for path in (ROOT / folder).rglob("*.py")
        if not path.read_text(encoding="utf-8").startswith(SPDX)
    ]
    assert missing == []


def test_no_consumer_is_imported():
    """TurboFrame never depends on its consumers (docs/architecture.md, 2.1)."""
    found = []
    for path in (ROOT / "src").rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            names = []
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module:
                names = [node.module]
            found += [f"{path.name}: {n}" for n in names if n.split(".")[0] in {"divide", "turbodoo"}]
    assert found == []


def test_non_ui_modules_import_no_ui_library():
    """The core (process, i18n, search, git, lsp, files, watch) serves a CLI or a service too: no Textual,
    textual-vision, Rich or turboframe.ui (architecture 2.1). text (Rich's cell widths) and testing (Pilot) are for screens and
    tests."""
    ui = {"textual", "textual_vision", "rich"}
    found = []
    core = ("process", "i18n", "i18n_tools", "search", "git", "lsp/__init__", "lsp/session", "files", "watch",
            "config", "recent", "web/__init__", "web/server", "console/__init__", "console/channel",
            "console/emulator", "console/vt", "console/session", "console/local")
    for path in [ROOT / "src" / "turboframe" / f"{name}.py" for name in core]:
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            names = []
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module:
                names = [node.module]
            found += [f"{path.name}: {n}" for n in names if n.split(".")[0] in ui or n.startswith("turboframe.ui")]
    assert found == []


SSH = {"asyncssh", "paramiko", "ssh2", "fabric", "pexpect"}  # pexpect's pxssh included: SSH is Turbops's


def imports_of(path: Path) -> set[str]:
    found = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            found |= {alias.name for alias in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
            found.add(node.module)
    return found


def test_the_console_keeps_its_parts_apart():
    """docs/console.md, 3.1: the channel, the emulation and the view do not know each other's insides; only
    console.avt knows the engine, only console.local the pseudo-terminal library; no SSH anywhere."""
    console = ROOT / "src" / "turboframe" / "console"
    engines = {"avt", "winpty"}
    rules = {"channel": engines | {"turboframe.console.vt", "turboframe.console.emulator"},
             "emulator": engines | {"turboframe.console.vt", "turboframe.console.channel"},
             "vt": engines | {"turboframe.console.channel"},
             "session": engines | {"turboframe.console.avt", "turboframe.console.local"},
             "local": {"avt", "turboframe.console.avt", "turboframe.console.vt", "turboframe.console.session"},
             "avt": {"winpty", "textual", "textual_vision", "rich", "turboframe.ui", "turboframe.console.channel",
                     "turboframe.console.vt"}}
    found = []
    for name, forbidden in rules.items():
        for module in imports_of(console / f"{name}.py"):
            if module in forbidden or module.split(".")[0] in forbidden:
                found.append(f"{name}: {module}")
    for path in (ROOT / "src").rglob("*.py"):
        found += [f"{path.name}: {m}" for m in imports_of(path) if m.split(".")[0] in SSH]
    assert found == []


def test_only_their_modules_import_the_engine_and_conpty():
    """docs/console.md, 11.1: without the console extra, the rest of TurboFrame does not import pyavt or pywinpty."""
    found = [f"{path.relative_to(ROOT).as_posix()}: {m}" for path in (ROOT / "src").rglob("*.py")
             for m in imports_of(path) if m.split(".")[0] == "avt" and path.name != "avt.py"]
    found += [f"{path.relative_to(ROOT).as_posix()}: {m}" for path in (ROOT / "src").rglob("*.py")
              for m in imports_of(path) if m.split(".")[0] == "winpty" and path.name != "local.py"]
    assert found == []


OPTIONAL = {"pygls", "lsprotocol", "aiohttp", "avt", "ruamel", "argon2"}  # the lsp extra (lsp.session), the web extra (web.server), the console extra (console.avt), the hosted extra (web.config, web.auth, web.admin, web.sessions, web.hosted); watchdog only when used
# __main__ runs when imported, and a PyInstaller runtime hook is run by the frozen executable, never imported
MODULES = sorted(".".join(p.relative_to(ROOT / "src").with_suffix("").parts) for p in (ROOT / "src").rglob("*.py")
                 if p.name not in ("__init__.py", "__main__.py", "login_hook.py"))


def test_every_module_declares_its_public_names_and_has_them():
    import importlib

    for name in MODULES:
        try:
            module = importlib.import_module(name)
        except ModuleNotFoundError as missing:  # a module of an optional extra, without it installed
            assert missing.name.split(".")[0] in OPTIONAL, missing
            continue
        public = getattr(module, "__all__", None)
        assert public, f"{name}: no __all__"
        assert [n for n in public if not hasattr(module, n)] == [], name
        assert len(set(public)) == len(public), name


def test_every_adapted_file_is_in_the_provenance_table():
    """A file adapted from a consumer says so in its header and has its row in docs/third-party.md, and every
    row names a file that exists."""
    table = (ROOT / "docs" / "third-party.md").read_text(encoding="utf-8")
    rows = set(re.findall(r"^\| `((?:src|tests|examples)/[^`]+)` \|", table, re.M))
    adapted = {p.relative_to(ROOT).as_posix() for folder in ("src", "tests", "examples") for p in (ROOT / folder).rglob("*.py")
               if "\n# Adapted from " in p.read_text(encoding="utf-8").split('"""', 1)[0]}
    assert adapted - rows == set(), "adapted, without a row"
    assert [r for r in rows if not (ROOT / r).exists()] == []


def test_a_release_version_has_its_notes():
    """A version without .dev is released with releases/<VERSION>.md as its notes (docs/packaging-and-releases.md)."""
    version = (ROOT / "VERSION").read_text(encoding="utf-8").strip()
    if ".dev" not in version:
        assert (ROOT / "releases" / f"{version}.md").is_file()


# The distribution that brings each package imported from src/ (the others are the standard library's).
DISTRIBUTIONS = {"textual": "textual", "textual_vision": "textual-vision", "rich": "rich", "pygls": "pygls",
                 "lsprotocol": "lsprotocol", "watchdog": "watchdog", "babel": "babel", "tui_test": "tui-test",
                 "psutil": "psutil", "pytest": "pytest", "aiohttp": "aiohttp",
                 "avt": "pyavt", "winpty": "pywinpty", "ruamel": "ruamel.yaml",
                 "argon2": "argon2-cffi", "textual_plotext": "textual-plotext", "plotext": "plotext",
                 "textual_image": "textual-image"}


def test_every_package_imported_is_declared():
    """#52: Rich was imported directly but arrived only through Textual. Whatever src/ imports is declared in
    pyproject.toml, as a dependency or in an extra."""
    import tomllib

    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    requirements = project["dependencies"] + [r for extra in project["optional-dependencies"].values() for r in extra]
    declared = {re.split(r"[\s<>=!~\[;]", r, maxsplit=1)[0].lower() for r in requirements}
    imported = set()
    for path in (ROOT / "src").rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Import):
                imported |= {alias.name.split(".")[0] for alias in node.names}
            elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
                imported.add(node.module.split(".")[0])
    outside = {name for name in imported if name not in sys.stdlib_module_names and name != "turboframe"}
    assert outside - DISTRIBUTIONS.keys() == set(), "a package imported without its distribution here"
    assert {DISTRIBUTIONS[name] for name in outside} - declared == set()


def test_the_package_says_what_it_holds():
    """#52: the package's docstring still said it held no components."""
    import turboframe

    assert "no components" not in turboframe.__doc__ and "DesktopApp" in turboframe.__doc__
