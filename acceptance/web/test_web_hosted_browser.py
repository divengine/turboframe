# SPDX-License-Identifier: GPL-3.0-or-later
"""The hosted web mode in a real browser (#90): the workbench served with ``--web-config``, its login desktop, a
session per tab, a reload that takes the session back, the files of the workspace only, and Logout.

Not collected by the unit suite: ``pytest acceptance/web``. Needs ``pip install -e ".[dev,web,hosted]"``,
``pip install playwright`` and ``python -m playwright install chromium``; skipped otherwise (failed with
``TURBOFRAME_ACCEPTANCE_STRICT=1``)."""

from __future__ import annotations

import os
import re
import subprocess
import sys
import textwrap
import time
from pathlib import Path

import pytest
from test_web_browser import PAGES, STRICT, WAIT, browser, free_port, need, screen, shot, until  # noqa: F401

need("ruamel.yaml")
argon2 = need("argon2")
psutil = need("psutil")

ROOT = Path(__file__).resolve().parents[2]
WORKBENCH = ROOT / "examples" / "workbench" / "workbench.py"
PASSWORD = "correct horse battery"


class Hosted:
    """The workbench served by ``--web-config`` to one account, ``ana``, whose workspace is ``root``."""

    def __init__(self, tmp_path: Path) -> None:
        self.root = tmp_path / "notes"
        self.root.mkdir()
        (self.root / "plan.md").write_bytes(b"# Plan\n")
        (tmp_path / "outside.md").write_bytes(b"# Outside\n")
        self.port = free_port()
        self.url = f"http://127.0.0.1:{self.port}"
        hashed = argon2.PasswordHasher().hash(PASSWORD)
        config = tmp_path / "web.yaml"
        config.write_text(textwrap.dedent(f"""\
            version: 1
            server:
              listen: "127.0.0.1:{self.port}"
              public_url: "{self.url}"
              res: 120x40
              state: "{(tmp_path / 'state').as_posix()}"
              title: Workbench
            workspaces:
              - id: notes
                root: "{self.root.as_posix()}"
                title: Notes
            accounts:
              - id: ana
                name: Ana
                password: "{hashed}"
                workspaces: [notes]
            """), encoding="utf-8")
        if os.name == "posix":
            config.chmod(0o600)
        env = dict(os.environ, PYTHONUNBUFFERED="1", TURBOFRAME_LANGUAGE="en", WORKBENCH_LANGUAGE="en")
        flags = subprocess.CREATE_NEW_PROCESS_GROUP if sys.platform == "win32" else 0
        self.proc = subprocess.Popen([sys.executable, str(WORKBENCH), "--web-config", str(config)], cwd=tmp_path,
                                     env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                                     creationflags=flags)
        said = []
        end = time.monotonic() + WAIT
        while time.monotonic() < end:
            line = self.proc.stdout.readline()
            if not line:
                break
            said.append(line)
            if line.startswith("Serving Workbench at "):
                break
        assert said and said[-1].startswith("Serving Workbench at "), "".join(said)

    def applications(self) -> list[int]:
        """The workbench sessions running (not the login contexts)."""
        out = []
        try:
            children = psutil.Process(self.proc.pid).children(recursive=True)
        except psutil.NoSuchProcess:
            return []
        for child in children:
            try:
                if any(part.endswith("workbench.py") for part in child.cmdline()):
                    out.append(child.pid)
            except psutil.Error:
                continue
        return out

    def stop(self) -> None:
        if self.proc.poll() is None:
            self.proc.send_signal(__import__("signal").CTRL_BREAK_EVENT if sys.platform == "win32"
                                  else __import__("signal").SIGINT)
            try:
                self.proc.wait(WAIT)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait()


def text(page) -> str:
    return "\n".join(screen(page))


def sign_in(page, password: str) -> None:
    until(lambda: "Username" in text(page) and "Password" in text(page), "the login desktop")
    page.click("#terminal", position={"x": 5, "y": 5})  # the desktop's corner: the page's centre is near Login
    page.keyboard.type("ana")
    until(lambda: "  ana " in text(page), "the user name typed")
    page.keyboard.press("Tab")
    page.keyboard.type(password)
    until(lambda: "*" * len(password) in text(page), "the password typed")
    page.keyboard.press("Enter")


def test_rt_web_10_the_hosted_mode(browser, tmp_path):
    hosted = Hosted(tmp_path)
    try:
        context = browser.new_context(viewport={"width": 1200, "height": 900})
        page = context.new_page()
        PAGES.append(page)
        page.goto(hosted.url)
        until(lambda: "Username" in text(page), "the login desktop")
        assert hosted.applications() == []  # nothing of the application before a sign-in
        shot(page, "hosted-login")

        sign_in(page, "wrong password")
        until(lambda: "Wrong user name or password." in text(page), "the refusal")
        assert hosted.applications() == []
        page.keyboard.type(PASSWORD)  # the user name was kept, the password cleared and focused
        until(lambda: "*" * len(PASSWORD) in text(page), "the password typed again")
        page.keyboard.press("Enter")
        until(lambda: "plan.md" in text(page) and "User" in screen(page)[0], "the workbench, with its User menu")
        assert "outside.md" not in text(page)
        assert len(hosted.applications()) == 1
        shot(page, "hosted-workbench")

        # a file of the workspace, edited and saved
        page.keyboard.press("Control+p")
        until(lambda: "Go to File" in text(page), "Go to file")
        page.keyboard.type("plan")
        page.keyboard.press("Enter")
        until(lambda: "# Plan" in text(page), "plan.md in an editor")
        page.keyboard.press("Control+Home")
        page.keyboard.type("Edited ")
        until(lambda: "Edited # Plan" in text(page), "the typed text")  # (as a user sees it before saving)
        page.keyboard.press("F2")
        until(lambda: (hosted.root / "plan.md").read_bytes() == b"Edited # Plan\n", "the save")

        # a reload takes the same session back
        first = hosted.applications()
        page.reload()
        until(lambda: "Edited # Plan" in text(page), "the same session after a reload")
        assert hosted.applications() == first

        # another tab of the same browser: a session of its own, signed in already
        other = context.new_page()
        PAGES.append(other)
        other.goto(hosted.url)
        until(lambda: "plan.md" in text(other) and "User" in screen(other)[0], "the second tab's workbench")
        until(lambda: len(hosted.applications()) == 2, "two sessions")

        # Profile, then Logout from the first tab: both tabs go back to the login desktop, and say why
        page.bring_to_front()
        page.click("#terminal")
        page.keyboard.press("Alt+u")
        until(lambda: any("Profile" in r for r in screen(page)[1:6]), "the User menu")
        page.keyboard.press("p")
        until(lambda: "Workspace: Notes (notes)" in text(page), "the profile")
        shot(page, "hosted-profile")
        page.keyboard.press("Enter")
        until(lambda: "Workspace: Notes" not in text(page), "the profile closed")
        page.keyboard.press("Alt+u")
        until(lambda: any("Logout" in r for r in screen(page)[1:6]), "the User menu again")
        page.keyboard.press("l")
        until(lambda: "You logged out." in text(page), "the login desktop, after Logout")
        until(lambda: "Logged out in another tab." in text(other), "the other tab's login desktop")
        until(lambda: hosted.applications() == [], "every session to end")
        shot(page, "hosted-logged-out")
        context.close()
    finally:
        hosted.stop()
    assert hosted.proc.returncode is not None
