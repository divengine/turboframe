# SPDX-License-Identifier: GPL-3.0-or-later
# Adapted from divengine/divide, acceptance/conftest.py and acceptance/support/ (isolation.py, processes.py,
# checkpoints.py, pilot.py's screen, terminal.py), 44f714b131395d3528155268cfb4ebc6fb877e01; and divengine/turbodoo,
# acceptance/ (the same, with APPDATA), 1b0171c4e7b3bf3cba7124116f01ccca42d3d9b1;
# changes: one pytest plugin for both; the variables' prefix is the application's (the ini option
# turboframe_acceptance_prefix); the command a terminal test starts is the test's.
"""Acceptance tests in a real terminal: a pytest plugin.

An application's ``acceptance/conftest.py`` says::

    pytest_plugins = ["turboframe.testing.terminal"]

and its ``pyproject.toml`` names its variables' prefix (``MYAPP`` gives
``MYAPP_ACCEPTANCE_RUN``, ``MYAPP_ACCEPTANCE_ARTIFACTS``...)::

    [tool.pytest.ini_options]
    turboframe_acceptance_prefix = "MYAPP"

It needs ``tui-test`` and ``psutil`` (``pip install "turboframe[terminal]"``).

Fixtures, in the order a test asks for them:

- ``evidence``: a folder for what explains a failure, copied to
  ``$<PREFIX>_ACCEPTANCE_ARTIFACTS/<test>/`` only when the test failed;
- ``checkpoint``: the scenario's screens at its meaningful moments
  (:class:`Checkpoints`), kept in ``$<PREFIX>_ACCEPTANCE_CHECKPOINTS/<test>/``;
- ``box``: a :class:`Sandbox`, the project folder and settings of this test
  only, whose ``run_id`` marks every process the test starts;
- ``no_process_left``: fails the test when a marked process outlives it (and
  kills it); ask for it before ``terminal``;
- ``terminal``: a tui-test terminal; on a failure its trace and screen go to
  the evidence.

``need(ok, reason)`` skips a test whose tool is missing, and fails it in CI
(``$<PREFIX>_ACCEPTANCE_STRICT=1``). ``start``, ``alt`` and ``exit_code`` drive
the terminal; ``marked``, ``left_behind``, ``describe`` and ``kill`` find a
test's processes; ``screen(app)`` is a Pilot-driven app's screen as text.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path

import pytest

__all__ = ["COLS", "ROWS", "Checkpoints", "Sandbox", "alt", "describe", "details", "exit_code", "kill",
           "left_behind", "marked", "need", "sandbox", "screen", "start", "wait_none_left"]

COLS, ROWS = 120, 34


def pytest_addoption(parser) -> None:
    parser.addini("turboframe_acceptance_prefix", "the prefix of the acceptance tests' variables (MYAPP gives MYAPP_ACCEPTANCE_RUN...)",
                  default="TURBOFRAME")


def _var(config, name: str) -> str:
    return f"{config.getini('turboframe_acceptance_prefix')}_ACCEPTANCE_{name}"


# ------------------------------------------------------------------ isolation
@dataclass
class Sandbox:
    """The project a test opens and the settings of this test only. ``mark``, set to ``run_id``, is inherited
    by every process the test starts, and every process those start."""

    root: Path
    home: Path
    run_id: str
    mark: str
    extra: dict = field(default_factory=dict)  # more variables (an application's own settings folder)

    def env(self, base: dict | None = None) -> dict:
        env = dict(os.environ if base is None else base)
        env.update({"XDG_CONFIG_HOME": str(self.home / "config"), "APPDATA": str(self.home / "config"),
                    "XDG_CACHE_HOME": str(self.home / "cache"), "LOCALAPPDATA": str(self.home / "cache"),
                    self.mark: self.run_id, **self.extra})
        return env

    def apply(self, monkeypatch) -> None:
        """The same, for an application that runs in the test's own process (Pilot)."""
        for key, value in self.env({}).items():
            monkeypatch.setenv(key, value)


def sandbox(tmp_path: Path, mark: str, name: str = "project") -> Sandbox:
    home = tmp_path / "home"
    for sub in ("config", "cache"):
        (home / sub).mkdir(parents=True)
    root = tmp_path / name
    root.mkdir()
    return Sandbox(root.resolve(), home.resolve(), uuid.uuid4().hex, mark)


# ------------------------------------------------------------------ processes
def marked(mark: str, run_id: str) -> list:
    """The processes whose environment has ``mark=run_id``, except this one (a Pilot journey runs the
    application in the test's process)."""
    import psutil

    found = []
    own = os.getpid()
    for proc in psutil.process_iter(["pid"]):
        try:
            if proc.pid != own and proc.environ().get(mark) == run_id:
                found.append(proc)
        except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess, OSError):
            continue
    return found


def wait_none_left(mark: str, run_id: str, timeout: float) -> list:
    """The marked processes still alive after ``timeout`` seconds (none: an empty list): the condition, polled
    until it holds or the deadline passes."""
    import psutil

    deadline = time.monotonic() + timeout
    while True:
        left = []
        for proc in marked(mark, run_id):
            try:
                if proc.is_running() and proc.status() != psutil.STATUS_ZOMBIE:
                    left.append(proc)
            except psutil.Error:
                continue
        if not left or time.monotonic() >= deadline:
            return left
        time.sleep(0.05)


def left_behind(mark: str, run_id: str, evidence: Path, timeout: float) -> list:
    """The marked processes still alive after ``timeout`` seconds; when there are any, what is known of each
    is written to ``evidence/processes.txt`` before anything kills them."""
    left = wait_none_left(mark, run_id, timeout)
    if left:
        (evidence / "processes.txt").write_text(details(left), encoding="utf-8")
    return left


def details(procs: list) -> str:
    """Each process as the evidence keeps it: pid, parent, state, start, folder and command line."""
    import psutil

    lines = []
    for proc in procs:
        try:
            with proc.oneshot():
                info = {"pid": proc.pid, "ppid": proc.ppid(), "name": proc.name(), "status": proc.status(),
                        "started": time.strftime("%H:%M:%S", time.localtime(proc.create_time()))}
                try:
                    info["cwd"] = proc.cwd()
                except psutil.Error:
                    info["cwd"] = "?"
                info["cmdline"] = " ".join(proc.cmdline())
        except psutil.Error as e:
            info = {"pid": proc.pid, "gone": type(e).__name__}
        lines.append("  ".join(f"{k}={v}" for k, v in info.items()))
    return "\n".join(lines) + "\n"


def describe(procs: list) -> str:
    import psutil

    lines = []
    for proc in procs:
        try:
            lines.append(f"{proc.pid} {' '.join(proc.cmdline())[:200]}")
        except psutil.Error:
            lines.append(f"{proc.pid} (gone)")
    return "\n".join(lines)


def kill(procs: list) -> None:
    """Cleanup after a failed check, so one test's leftovers never reach the next."""
    import psutil

    for proc in procs:
        try:
            proc.kill()
        except psutil.Error:
            pass


# ------------------------------------------------------------------ screens
def screen(app) -> str:
    """The screen of an application driven by Pilot, as text: the lines Textual draws."""
    return "\n".join(strip.text for strip in app.screen._compositor.render_strips())


class Checkpoints:
    """Screens of a scenario at its meaningful moments, kept whether it passes or fails: each as SVG (what a
    terminal shows) and as text, and a line of ``checkpoints.json`` with its order, name and caption. A
    checkpoint never waits or checks anything itself: it records the screen the scenario's own wait reached."""

    def __init__(self, folder: Path, test: str) -> None:
        self.folder = folder
        self.test = test
        self.taken: list[dict] = []

    def _entry(self, name: str, caption: str) -> dict:
        if not re.fullmatch(r"[a-z0-9][a-z0-9-]*", name):
            raise ValueError(f"a checkpoint's name is lower-case words with hyphens: {name!r}")
        stem = f"{len(self.taken) + 1:02d}-{name}"
        return {"order": len(self.taken) + 1, "name": name, "caption": caption, "screen": f"{stem}.svg",
                "text": f"{stem}.txt"}

    def _save(self, entry: dict) -> None:
        self.taken.append(entry)
        (self.folder / "checkpoints.json").write_text(
            json.dumps({"test": self.test, "checkpoints": self.taken}, indent=1) + "\n", encoding="utf-8")

    def pilot(self, app, name: str, caption: str) -> None:
        """The screen of an application driven by Pilot (in the test's process)."""
        entry = self._entry(name, caption)
        (self.folder / entry["screen"]).write_text(app.export_screenshot(title=caption), encoding="utf-8")
        (self.folder / entry["text"]).write_text(screen(app) + "\n", encoding="utf-8")
        self._save(entry)

    async def terminal(self, tt, name: str, caption: str) -> None:
        """The screen of the application in a real terminal (tui-test)."""
        entry = self._entry(name, caption)
        await tt.screenshot(str(self.folder / entry["screen"]))
        (self.folder / entry["text"]).write_text(await tt.text() + "\n", encoding="utf-8")
        self._save(entry)


# ------------------------------------------------------------------ the terminal
async def start(tt, command: str | list[str], box: Sandbox, *args: str, cols: int = COLS, rows: int = ROWS) -> None:
    """Start ``command`` (a program, or a program and its first arguments) and ``args`` in the terminal, in the
    box's project, with its settings and mark.

    ``COLUMNS`` and ``LINES`` are set empty: tui-test hands the program ``COLUMNS=80``, and Python's
    ``shutil.get_terminal_size`` (Textual's) prefers those to the terminal's own size, so the program would
    draw 80 columns in a wider terminal and never follow a resize. Empty, they are ignored."""
    argv = [command] if isinstance(command, str) else list(command)
    env = {**box.env(), "COLUMNS": "", "LINES": ""}
    await tt.run(argv[0], *argv[1:], *args, cols=cols, rows=rows, cwd=str(box.root), env=env)


async def alt(tt, key: str) -> None:
    """Alt+key as one write, as a terminal sends it (tui-test's ``press("Alt+x")`` arrives as Esc, then x)."""
    await tt.write("\x1b" + key)


async def exit_code(tt) -> int | None:
    """The program's own exit code (tui-test's ``get_exit_code`` is a shell command's)."""
    return (await tt.state()).exited


# ------------------------------------------------------------------ the plugin's fixtures
@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    outcome = yield
    report = outcome.get_result()
    setattr(item, f"report_{report.when}", report)


def need(ok: bool, reason: str) -> None:
    """A scenario's precondition on the machine: skipped locally without it, failed in CI
    (``$<PREFIX>_ACCEPTANCE_STRICT=1``), so a missing tool never passes as a skipped test."""
    if ok:
        return
    strict = [k for k in os.environ if k.endswith("_ACCEPTANCE_STRICT") and os.environ[k] == "1"]
    if strict:
        pytest.fail(f"cannot run: {reason}")
    pytest.skip(reason)


def _folder_name(nodeid: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", nodeid)


def _failed(node) -> bool:
    return getattr(node, "acceptance_failed_in_teardown", False) or any(
        getattr(node, f"report_{when}", None) is not None and getattr(node, f"report_{when}").failed
        for when in ("setup", "call"))


@pytest.fixture
def evidence(request, tmp_path) -> Path:
    """A folder for what explains a failure, copied out only when the test failed (in its setup, its body, or
    a fixture's teardown that found a problem). The first acceptance fixture to start, the last to end."""
    folder = tmp_path / "evidence"
    folder.mkdir()
    yield folder
    target = os.environ.get(_var(request.config, "ARTIFACTS"))
    if _failed(request.node) and target and any(folder.iterdir()):
        dest = Path(target) / _folder_name(request.node.nodeid)
        shutil.copytree(folder, dest, dirs_exist_ok=True)
        print(f"\nevidence: {dest}")


@pytest.fixture
def checkpoint(request, evidence) -> Checkpoints:
    """The scenario's screens at its meaningful moments; on a failure part of the evidence too."""
    folder = evidence.parent / "checkpoints"
    folder.mkdir()
    taken = Checkpoints(folder, request.node.nodeid)
    yield taken
    if not taken.taken:
        return
    shutil.copytree(folder, evidence / "checkpoints", dirs_exist_ok=True)
    target = os.environ.get(_var(request.config, "CHECKPOINTS"))
    if target:
        dest = Path(target) / _folder_name(request.node.nodeid)
        shutil.copytree(folder, dest, dirs_exist_ok=True)
        print(f"\ncheckpoints: {dest}")


@pytest.fixture
def box(request, evidence, tmp_path) -> Sandbox:
    return sandbox(tmp_path, _var(request.config, "RUN"))


@pytest.fixture
def no_process_left(request, box, evidence):
    """After the test: no process carrying its mark is alive. Those left are described in the evidence
    (``processes.txt``), the test fails, and they are killed. Ask for it before ``terminal``."""
    yield
    left = left_behind(box.mark, box.run_id, evidence, timeout=10)
    if left:
        text = describe(left)
        request.node.acceptance_failed_in_teardown = True
        kill(left)
        pytest.fail(f"processes left behind after the scenario:\n{text}")


@pytest.fixture
async def terminal(request, evidence):
    """A tui-test terminal for one test. On a failure, its trace and the screen go to the evidence."""
    try:
        import tui_test
    except ImportError:
        need(False, 'needs pip install "turboframe[terminal]" (tui-test)')
    tt = tui_test.TuiTest(trace=tui_test.TraceOptions(mode="on-failure", directory=str(evidence / "trace")))
    try:
        yield tt
    finally:
        report = getattr(request.node, "report_call", None)
        failed = report is None or report.failed
        try:  # always: a later fixture (no_process_left) may still fail the test; copied only then
            (evidence / "screen.txt").write_text(await tt.text(), encoding="utf-8")
            await tt.screenshot(str(evidence / "screen.svg"))
        except Exception:  # the session may be gone: the evidence is best effort
            pass
        await tt.close(failed=failed)
