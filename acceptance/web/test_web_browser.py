# SPDX-License-Identifier: GPL-3.0-or-later
"""The web mode in a real browser (#67): ``app --web 127.0.0.1:PORT --res 120x60`` and ``--res auto``, opened in
Chromium through Playwright, with the URL the launcher printed.

Not collected by the unit suite: ``pytest acceptance/web``. Needs ``pip install -e ".[dev,web,terminal]"``,
``pip install playwright`` and ``python -m playwright install chromium``; skipped otherwise, and failed instead with
``TURBOFRAME_ACCEPTANCE_STRICT=1`` (CI). Evidence (screenshots) goes to ``TURBOFRAME_ACCEPTANCE_ARTIFACTS`` when it
is set."""

from __future__ import annotations

import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import pytest

STRICT = os.environ.get("TURBOFRAME_ACCEPTANCE_STRICT") == "1"


def need(module: str):
    """The module, or a skip (a failure in strict mode: a CI run without its tools must not pass)."""
    try:
        return __import__(module, fromlist=["_"])
    except ImportError as exc:
        if STRICT:
            raise
        pytest.skip(f"{module} is not installed: {exc}", allow_module_level=True)


playwright = need("playwright.sync_api")
psutil = need("psutil")
need("aiohttp")

ROOT = Path(__file__).resolve().parents[2]
APP = ROOT / "tests" / "web_app.py"
WORKBENCH = ROOT / "examples" / "workbench" / "workbench.py"
WAIT = 60.0 if sys.platform == "win32" else 30.0
EVIDENCE = Path(os.environ["TURBOFRAME_ACCEPTANCE_ARTIFACTS"]) / "web" if os.environ.get(
    "TURBOFRAME_ACCEPTANCE_ARTIFACTS") else None


def free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


class Served:
    """``argv --web 127.0.0.1:PORT [--res RES]`` running; ``url`` is what it printed to open."""

    def __init__(self, argv: list[str], res: str | None, cwd: Path) -> None:
        self.port = free_port()
        command = [*argv, "--web", f"127.0.0.1:{self.port}"] + (["--res", res] if res else [])
        self.trace = cwd / f"web-trace-{self.port}.txt" if os.access(cwd, os.W_OK) else None
        env = dict(os.environ, PYTHONUNBUFFERED="1", TURBOFRAME_LANGUAGE="en", WORKBENCH_LANGUAGE="en")
        if self.trace is not None:
            env["TURBOFRAME_WEB_TRACE"] = str(self.trace)
            TRACES.append(self.trace)
        flags = subprocess.CREATE_NEW_PROCESS_GROUP if sys.platform == "win32" else 0
        self.proc = subprocess.Popen(command, cwd=cwd, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                     text=True, creationflags=flags)
        self.url = ""
        end = time.monotonic() + WAIT
        while time.monotonic() < end and not self.url:
            line = self.proc.stdout.readline()
            if not line:
                break
            found = re.search(r"(http://127\.0\.0\.1:\d+/\?token=\S+)", line)
            self.url = found.group(1) if found else ""
        assert self.url, "the launcher did not print its address"

    def descendants(self) -> list[int]:
        try:
            return [p.pid for p in psutil.Process(self.proc.pid).children(recursive=True)]
        except psutil.NoSuchProcess:
            return []

    def stop(self) -> None:
        if self.proc.poll() is None:
            if sys.platform == "win32":
                self.proc.send_signal(__import__("signal").CTRL_BREAK_EVENT)
            else:
                self.proc.send_signal(__import__("signal").SIGINT)
            try:
                self.proc.wait(WAIT)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait()


PAGES: list = []  # the pages open, for the evidence of a failed wait
TRACES: list = []  # the servers' traces of what the pages sent, for the same


def until(predicate, what: str, timeout: float = WAIT) -> None:
    end = time.monotonic() + timeout
    while not predicate():
        if time.monotonic() >= end:
            for n, page in enumerate(p for p in PAGES if not p.is_closed()):
                try:
                    print(f"\n--- page {n} when the wait for {what} ran out ---\n" + "\n".join(screen(page)))
                    shot(page, "failed-" + re.sub(r"\W+", "-", what)[:40] + f"-{n}")
                except Exception as exc:  # noqa: BLE001 - evidence only
                    print("no evidence:", exc)
            for trace in TRACES:
                if trace.exists():
                    print(f"--- what the pages sent ({trace.name}) ---\n" + trace.read_text(encoding="utf-8")[-2500:])
            raise AssertionError(f"timed out waiting for {what}")
        time.sleep(0.1)


def row(page, n: int) -> str:
    return page.evaluate(f"window.__turboframe.term.buffer.active.getLine({n}).translateToString(true)")


def screen(page) -> list[str]:
    return page.evaluate("""(() => { const t = window.__turboframe.term, b = t.buffer.active, rows = [];
        for (let i = 0; i < t.rows; i++) rows.push(b.getLine(i).translateToString(true)); return rows; })()""")


def size(page) -> tuple[int, int]:
    return tuple(page.evaluate("[window.__turboframe.term.cols, window.__turboframe.term.rows]"))


def shot(page, name: str) -> None:
    if EVIDENCE is not None:
        EVIDENCE.mkdir(parents=True, exist_ok=True)
        page.screenshot(path=str(EVIDENCE / f"{name}.png"))


def fits(page) -> bool:
    """The terminal inside the window and filling one of its sides (fixed mode: the font fitted)."""
    w, h, vw, vh = page.evaluate("""(() => { const s = document.querySelector('.xterm-screen');
        return [s.offsetWidth, s.offsetHeight, innerWidth, innerHeight]; })()""")
    return w <= vw and h <= vh and (w >= 0.85 * vw or h >= 0.85 * vh)


def gone(pid: int) -> bool:
    try:
        return psutil.Process(pid).status() == psutil.STATUS_ZOMBIE
    except psutil.NoSuchProcess:
        return True


@pytest.fixture(scope="module")
def browser():
    with playwright.sync_playwright() as p:
        try:
            chromium = p.chromium.launch()
        except Exception as exc:  # noqa: BLE001 - no browser installed here
            if STRICT:
                raise
            pytest.skip(f"Chromium is not installed for Playwright: {exc}")
        yield chromium
        chromium.close()


def test_rt_web_1_fixed_size_sessions_and_their_end(browser, tmp_path):
    """--res 120x60: the application has 120x60 cells whatever the window; each tab is its own application, and
    closing a tab or the server ends what it started."""
    record = tmp_path / "record"
    record.mkdir()
    served = Served([sys.executable, str(APP), str(record)], "120x60", tmp_path)
    try:
        page = browser.new_context(viewport={"width": 1280, "height": 900}).new_page()  # a browser: its tabs share it
        PAGES.append(page)
        page.goto(served.url)
        assert "token=" not in page.url  # the token left the address: a cookie holds the session
        stranger = browser.new_page()  # another browser with the same address: it opened once already
        assert stranger.goto(served.url).status == 403
        stranger.close()
        until(lambda: any("Hello web" in r for r in screen(page)), "the application's window")
        assert size(page) == (120, 60) and (record / "size").read_text(encoding="utf-8") == "120x60"
        assert "Alt+X Exit" in row(page, 59)  # the status line on the last of the 60 rows
        until(lambda: fits(page), "the 120x60 cells fitted to the window")
        shot(page, "fixed-1280x900")
        for width, height in ((800, 600), (1700, 1000)):
            page.set_viewport_size({"width": width, "height": height})
            until(lambda: fits(page), f"the cells fitted to {width}x{height}")
            assert size(page) == (120, 60) and (record / "size").read_text(encoding="utf-8") == "120x60"
            shot(page, f"fixed-{width}x{height}")
        # F10 opens the menu: the keys reach the application
        page.keyboard.press("F10")
        until(lambda: any("Exit" in r and "Alt+X" in r for r in screen(page)[1:6]), "the File menu")
        page.keyboard.press("Escape")
        # a second tab of the same browser is a second application (the address opens once: its cookie lets it in)
        other = page.context.new_page()
        other.set_viewport_size({"width": 900, "height": 700})
        assert other.goto(served.url.split("?")[0]).status == 200
        until(lambda: len(list(record.glob("pid-*"))) == 2, "two applications")
        pids = {int(p.name.split("-")[1]) for p in record.glob("pid-*")}
        other.close()  # its application ends with it
        until(lambda: sum(gone(pid) for pid in pids) == 1, "the closed tab's application to end")
        # back to the first tab (its terminal takes the keys again): Alt+X exits it, and the page says so
        page.bring_to_front()
        until(lambda: page.evaluate("document.activeElement === window.__turboframe.term.textarea"),
              "the terminal focused again")
        page.keyboard.press("Alt+x")
        try:
            until(lambda: page.locator("#ended").is_visible(), "the page to say the session ended")
        finally:
            keys = record / "keys"
            print("\nkeys the application got:", keys.read_text(encoding="utf-8").split() if keys.exists() else [])
            if served.trace is not None and served.trace.exists():
                print("what the pages sent:\n" + served.trace.read_text(encoding="utf-8")[-3000:])
        shot(page, "fixed-ended")
        until(lambda: all(gone(pid) for pid in pids), "every application to end")
        page.close()
    finally:
        served.stop()
    assert served.proc.returncode is not None and served.descendants() == []


def test_rt_web_2_auto_size_follows_the_window(browser, tmp_path):
    record = tmp_path / "record"
    record.mkdir()
    served = Served([sys.executable, str(APP), str(record)], None, tmp_path)
    try:
        page = browser.new_page(viewport={"width": 1000, "height": 700})
        page.goto(served.url)
        until(lambda: any("Hello web" in r for r in screen(page)), "the application's window")
        first = size(page)
        until(lambda: (record / "size").read_text(encoding="utf-8") == f"{first[0]}x{first[1]}", "the window's size")
        page.set_viewport_size({"width": 1400, "height": 900})
        until(lambda: size(page) != first, "the terminal to follow the window")
        second = size(page)
        until(lambda: (record / "size").read_text(encoding="utf-8") == f"{second[0]}x{second[1]}",
              "the application to get the new size")
        assert second[0] > first[0] and second[1] > first[1]
        until(lambda: "Alt+X Exit" in row(page, second[1] - 1), "the status line on the new last row")
        shot(page, "auto-1400x900")
        # a reload ends this session and starts another (the browser asks first: accepted here)
        [pid] = [int(p.name.split("-")[1]) for p in record.glob("pid-*")]
        page.on("dialog", lambda dialog: dialog.accept())
        page.reload()
        until(lambda: gone(pid), "the reloaded tab's application to end")
        until(lambda: any("Hello web" in r for r in screen(page)), "a new application after the reload")
        page.close()
    finally:
        served.stop()


def test_rt_web_3_the_workbench_menus_editor_and_dialogs(browser, tmp_path):
    """The same workbench as in a terminal: a menu by Alt+S, Ctrl+P, the editor (Unicode typed in it), F5 (Find in
    files: the browser does not reload), and the question about unsaved changes on Alt+X."""
    project = tmp_path / "project"
    project.mkdir()
    (project / "notes.md").write_text("# Notes\n", encoding="utf-8")
    served = Served([sys.executable, str(WORKBENCH), str(project)], "120x40", tmp_path)
    try:
        page = browser.new_page(viewport={"width": 1200, "height": 900})
        PAGES.append(page)
        page.goto(served.url)
        until(lambda: "notes.md" in "\n".join(screen(page)), "the workbench's explorer")
        page.click("#terminal")
        # the keyboard opens a menu: Alt+S (Search); a lone Escape closes it
        page.keyboard.press("Alt+s")
        until(lambda: any("Find in files" in r for r in screen(page)[1:10]), "the Search menu, by Alt+S")
        page.keyboard.press("Escape")
        # a lone Escape waits a moment to be told from Alt+key, as in any terminal: the next key after it
        until(lambda: not any("Find in files" in r for r in screen(page)[1:10]), "the menu to close")
        # Ctrl+P (Go to file) reaches the application, as do typing and Enter
        page.keyboard.press("Control+p")
        until(lambda: any("Go to File" in r for r in screen(page)), "Go to file")
        page.keyboard.type("notes")
        page.keyboard.press("Enter")
        until(lambda: any("# Notes" in r for r in screen(page)), "notes.md in an editor")
        page.keyboard.press("Control+Home")
        page.keyboard.type("é ñ → ")
        until(lambda: any("é ñ → # Notes" in r for r in screen(page)), "the typed text")
        shot(page, "workbench-editor")
        # F5 is Find in files here: the page is not reloaded
        page.keyboard.press("F5")
        until(lambda: any("Find in Files" in r or "Find in files" in r for r in screen(page)[5:35]),
              "the Find in files dialog")
        assert any("é ñ → # Notes" in r for r in screen(page))  # the same session: nothing was reloaded
        page.keyboard.press("Escape")
        # Alt+X asks about the unsaved file; No exits
        page.keyboard.press("Alt+x")
        until(lambda: any("Save it?" in r for r in screen(page)), "the unsaved changes question")
        shot(page, "workbench-question")
        page.keyboard.press("n")
        until(lambda: page.locator("#ended").is_visible(), "the session to end")
        assert (project / "notes.md").read_text(encoding="utf-8") == "# Notes\n"  # not saved: No
        page.close()
    finally:
        served.stop()
    assert served.descendants() == []


def test_rt_web_4_a_click_on_the_menu_bar_opens_it(browser, tmp_path):
    """The mouse: a click on "Search" in the workbench's menu bar opens the menu."""
    project = tmp_path / "project"
    project.mkdir()
    (project / "notes.md").write_text("# Notes\n", encoding="utf-8")
    served = Served([sys.executable, str(WORKBENCH), str(project)], "120x40", tmp_path)
    try:
        page = browser.new_page(viewport={"width": 1200, "height": 900})
        PAGES.append(page)
        page.goto(served.url)
        until(lambda: "notes.md" in "\n".join(screen(page)), "the workbench's explorer")
        until(lambda: fits(page), "the 120x40 cells fitted to the window")  # the cells' size changes while it is
        box = page.locator(".xterm-screen").bounding_box()
        cell_w, cell_h = box["width"] / 120, box["height"] / 40
        search_at = row(page, 0).index("Search")
        page.mouse.click(box["x"] + (search_at + 2.5) * cell_w, box["y"] + cell_h / 2)
        until(lambda: any("Find in files" in r for r in screen(page)[1:10]), "the Search menu, by a click")
        page.close()
    finally:
        served.stop()


@pytest.mark.parametrize("first", ["none", "desktop"])
def test_rt_web_5_clicks_on_the_menu_bar_reach_it(browser, tmp_path, first):
    """#73: clicks on "File" in the test application's menu bar, each followed by Escape, alone or each right after
    a click on the desktop (whose bubbled MouseDown closed the menu the second click had opened). The application
    logs every mouse event as it arrives (tests/web_app.py); a failure prints it."""
    record = tmp_path / "record"
    record.mkdir()
    served = Served([sys.executable, str(APP), str(record)], "100x30", tmp_path)
    opened = []
    try:
        page = browser.new_page(viewport={"width": 1000, "height": 700})
        PAGES.append(page)
        page.goto(served.url)
        until(lambda: any("Hello web" in r for r in screen(page)), "the application's window")
        until(lambda: fits(page), "the cells fitted to the window")
        box = page.locator(".xterm-screen").bounding_box()
        cell_w, cell_h = box["width"] / 100, box["height"] / 30
        file_at = row(page, 0).index("File")
        for attempt in range(6):
            if first == "desktop":  # a click on the desktop just before, as the failing runs of test 3 did
                page.mouse.click(box["x"] + 60 * cell_w, box["y"] + 20 * cell_h)
            page.mouse.click(box["x"] + (file_at + 1.5) * cell_w, box["y"] + cell_h / 2)
            end = time.monotonic() + 3
            while time.monotonic() < end and not any("Alt+X" in r for r in screen(page)[1:6]):
                time.sleep(0.05)
            opened.append(any("Alt+X" in r for r in screen(page)[1:6]))
            page.keyboard.press("Escape")
            end = time.monotonic() + 3
            while time.monotonic() < end and any("Alt+X" in r for r in screen(page)[1:6]):
                time.sleep(0.05)
            time.sleep(0.3)
        page.close()
    finally:
        served.stop()
        mouse = record / "mouse"
        print("\nclicks that opened the menu:", opened)
        print("mouse events the application got:\n" + (mouse.read_text(encoding="utf-8") if mouse.exists() else "(none)"))
        if served.trace is not None and served.trace.exists():
            print("what the page sent:\n" + served.trace.read_text(encoding="utf-8")[-4000:])
    assert all(opened), opened


def test_rt_web_6_the_applications_copy_reaches_the_clipboard_and_reads_are_not_answered(browser, tmp_path):
    """Ctrl+C in the workbench's editor copies to the system clipboard (OSC 52 through the browser's clipboard API);
    a request to read the clipboard (OSC 52 "?") is never answered."""
    project = tmp_path / "project"
    project.mkdir()
    (project / "notes.md").write_text("# Notes\n", encoding="utf-8")
    served = Served([sys.executable, str(WORKBENCH), str(project)], "120x40", tmp_path)
    try:
        context = browser.new_context(viewport={"width": 1200, "height": 900},
                                      permissions=["clipboard-read", "clipboard-write"])
        page = context.new_page()
        PAGES.append(page)
        page.goto(served.url)
        until(lambda: "notes.md" in "\n".join(screen(page)), "the workbench's explorer")
        page.click("#terminal")
        page.keyboard.press("Control+p")
        until(lambda: any("Go to File" in r for r in screen(page)), "Go to file")
        page.keyboard.type("notes")
        page.keyboard.press("Enter")
        until(lambda: any("# Notes" in r for r in screen(page)), "notes.md in an editor")
        page.evaluate("navigator.clipboard.writeText('before')")
        page.keyboard.press("Control+Home")
        page.keyboard.press("Shift+End")
        page.keyboard.press("Control+c")
        until(lambda: page.evaluate("navigator.clipboard.readText()") == "# Notes", "the copy on the clipboard")
        # a read request from the application side: never answered (nothing is sent back to the application)
        sent_before = served.trace.read_text(encoding="utf-8") if served.trace.exists() else ""
        page.evaluate("window.__turboframe.term.write('\\x1b]52;c;?\\x07')")
        time.sleep(1.0)
        sent_after = served.trace.read_text(encoding="utf-8") if served.trace.exists() else ""
        assert "52;" not in sent_after[len(sent_before):] and "Notes" not in sent_after[len(sent_before):]
        context.close()
    finally:
        served.stop()


FROZEN = os.environ.get("TURBOFRAME_WEB_FROZEN")


@pytest.mark.skipif(not FROZEN, reason="TURBOFRAME_WEB_FROZEN names no executable (the frozen CI job sets it)")
def test_rt_web_7_a_frozen_executable_serves_itself(browser, tmp_path):
    """tests/web_app.py frozen by PyInstaller (one file, the collect_all recipe divide's spec uses): the executable
    serves the page from its own data, each session is the executable itself, Alt+X ends a session, a reload after
    it is a new one, and stopping the server leaves no process."""
    record = tmp_path / "record"
    record.mkdir()
    served = Served([FROZEN, str(record)], "100x30", tmp_path)
    try:
        page = browser.new_page(viewport={"width": 1000, "height": 700})
        PAGES.append(page)
        page.goto(served.url)
        until(lambda: any("Hello web" in r for r in screen(page)), "the frozen application's window")
        assert size(page) == (100, 30) and (record / "size").read_text(encoding="utf-8") == "100x30"
        shot(page, "frozen")
        until(lambda: page.evaluate("document.activeElement === window.__turboframe.term.textarea"),
              "the terminal focused")
        page.keyboard.press("F10")
        until(lambda: any("Exit" in r and "Alt+X" in r for r in screen(page)[1:6]), "the File menu")
        page.keyboard.press("Escape")
        page.keyboard.press("Alt+x")
        until(lambda: page.locator("#ended").is_visible(), "the page to say the session ended")
        first = {int(p.name.split("-")[1]) for p in record.glob("pid-*")}
        until(lambda: all(gone(pid) for pid in first), "the session's application to end")
        page.reload()
        until(lambda: any("Hello web" in r for r in screen(page)), "a new session after a reload")
        assert len(list(record.glob("pid-*"))) == 2
        page.close()
    finally:
        served.stop()
    assert served.proc.returncode is not None and served.descendants() == []


CONSOLE_DESK = ROOT / "examples" / "console" / "console_desk.py"
FULLSCREEN = ROOT / "acceptance" / "apps" / "fullscreen.py"
# A command whose output differs from what is typed, in the shell the console runs (bash, sh or cmd.exe)
SHELL_COMMAND, SHELL_OUTPUT = ("echo tf-4^2", "tf-42") if sys.platform == "win32" else ("echo tf-4''2", "tf-42")


def console_rows(page) -> str:
    return "\n".join(screen(page))


def drag(page, cols: int, rows: int, start: tuple[int, int], end: tuple[int, int]) -> None:
    """Press at cell ``start`` (column, row), move to cell ``end`` and release, in the page's terminal."""
    box = page.locator(".xterm-screen").bounding_box()
    width, height = box["width"] / cols, box["height"] / rows

    def at(cell):
        return box["x"] + (cell[0] + 0.5) * width, box["y"] + (cell[1] + 0.5) * height

    page.mouse.move(*at(start))
    page.mouse.down()
    for step in range(1, 6):
        x0, y0 = at(start)
        x1, y1 = at(end)
        page.mouse.move(x0 + (x1 - x0) * step / 5, y0 + (y1 - y0) * step / 5)
    page.mouse.up()


def prompt_rows(page) -> str:
    """The console window's rows without the desktop's: a shell's prompt shows its folder (bash, cmd.exe), and a
    shell reading its terminal for the first time may drop what was typed before (it sets the terminal's modes)."""
    return "\n".join(console_rows(page).split("\n")[2:-2])


def test_rt_web_8_a_console_in_the_browser(browser, tmp_path):
    """examples/console --web (docs/console.md, 9.2 and 10.4): a command typed in the browser runs in the console
    and its output appears; a paste reaches the program; a full-screen program takes keys; a selection is copied to
    the system clipboard; closing the tab ends the console's shell, and stopping the server leaves no process."""
    pytest.importorskip("avt", reason="pyavt is not installed (the console extra)")
    # The shell starts in this folder and its prompt shows it: a short path keeps a prompt and a command on one row
    # (pytest's tmp_path grows with its run number and wrapped "echo pasted-ok" across two rows)
    short = Path(tempfile.mkdtemp(prefix="tf-"))
    project = short / "project"
    project.mkdir()
    served = Served([sys.executable, str(CONSOLE_DESK), str(project)], "100x30", tmp_path)
    try:
        context = browser.new_context(viewport={"width": 1200, "height": 800},
                                      permissions=["clipboard-read", "clipboard-write"])
        page = context.new_page()
        PAGES.append(page)
        page.goto(served.url)
        until(lambda: "Ctrl+] Desktop" in console_rows(page), "the example's desktop")
        until(lambda: page.evaluate("document.activeElement === window.__turboframe.term.textarea"),
              "the terminal focused")
        until(lambda: len(served.descendants()) >= 2, "the session's application and its console's shell")
        until(lambda: "project" in prompt_rows(page), "the shell's prompt")  # keys typed before it may be lost
        shot(page, "console-started")
        page.keyboard.type(SHELL_COMMAND)
        page.keyboard.press("Enter")
        until(lambda: SHELL_OUTPUT in console_rows(page), "the command's output")
        page.evaluate("window.__turboframe.term.paste('echo pasted-' + 'ok')")  # one line: no question
        page.keyboard.press("Enter")
        until(lambda: console_rows(page).count("pasted-ok") >= 2, "the pasted command and its output")
        shot(page, "console-command")
        page.keyboard.type(f'"{sys.executable}" "{FULLSCREEN}"')
        page.keyboard.press("Enter")
        until(lambda: "press keys, q quits" in console_rows(page), "the full-screen program")
        page.keyboard.type("ab")
        until(lambda: "typed: ab" in console_rows(page), "the keys in the full-screen program")
        shot(page, "console-fullscreen")
        page.keyboard.type("q")
        until(lambda: "back from full screen" in console_rows(page), "back to the shell")
        rows = screen(page)
        line = next(n for n, r in enumerate(rows) if "back from full screen" in r)
        column = rows[line].index("back from full screen")
        page.evaluate("navigator.clipboard.writeText('before')")
        drag(page, 100, 30, (column, line), (column + 4, line))
        until(lambda: page.evaluate("navigator.clipboard.readText()") == "back", "the selection on the clipboard")
        shells = served.descendants()
        page.close()  # the tab's application ends, and its console's shell with it
        until(lambda: all(gone(pid) for pid in shells), "the session and its shell to end")
        context.close()
    finally:
        served.stop()
        shutil.rmtree(short, ignore_errors=True)
    assert served.proc.returncode is not None and served.descendants() == []


FROZEN_CONSOLE = os.environ.get("TURBOFRAME_CONSOLE_FROZEN")


@pytest.mark.skipif(not FROZEN_CONSOLE, reason="TURBOFRAME_CONSOLE_FROZEN names no executable (the frozen CI job)")
def test_rt_web_9_a_frozen_console_example_serves_a_shell(browser, tmp_path):
    """examples/console frozen by PyInstaller (one file, with pyavt and, on Windows, pywinpty): served to Chromium,
    a command typed in its console runs; stopping the server leaves no process. pyavt's compiled module and the
    ConPTY library travel in the executable."""
    project = tmp_path / "project"
    project.mkdir()
    served = Served([FROZEN_CONSOLE, str(project)], "100x30", tmp_path)
    try:
        page = browser.new_page(viewport={"width": 1100, "height": 750})
        PAGES.append(page)
        page.goto(served.url)
        until(lambda: "Ctrl+] Desktop" in console_rows(page), "the frozen example's desktop")
        until(lambda: page.evaluate("document.activeElement === window.__turboframe.term.textarea"),
              "the terminal focused")
        until(lambda: "project" in prompt_rows(page), "the shell's prompt")  # keys typed before it may be lost
        page.keyboard.type(SHELL_COMMAND)
        page.keyboard.press("Enter")
        until(lambda: SHELL_OUTPUT in console_rows(page), "the command's output")
        shot(page, "frozen-console")
        page.close()
    finally:
        served.stop()
    assert served.proc.returncode is not None and served.descendants() == []
