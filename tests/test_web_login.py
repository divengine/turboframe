# SPDX-License-Identifier: GPL-3.0-or-later
"""The login desktop, the User menu and the frozen executable's hook (docs/multiuser-web.md, 7 and 8.2), with
Textual's Pilot, a fake context and the driver's ``send`` replaced: no server, no browser."""

from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path

import pytest
from textual_vision.constants import Command
from textual_vision.menus import Menu, MenuItem, SubMenu

from turboframe import hosting
from turboframe.hosting import HostedWorkspace, HostingContext, Identity
from turboframe.ui import themes, user
from turboframe.ui.app import DesktopApp
from turboframe.ui.login import LoginApp, LoginDialog, WorkspaceDialog, reason_text
from turboframe.web import driver
from turboframe.web.driver import HostedMeta


@pytest.fixture(autouse=True)
def plain(monkeypatch):
    themes.set_ansi16(False)
    hosting.use()
    sent: list[dict] = []
    monkeypatch.setattr(driver, "send", lambda app, meta: sent.append(meta) or True)
    yield sent
    hosting.use()


async def wait_for(pilot, predicate, timeout: float = 10.0) -> None:
    end = time.monotonic() + timeout
    while not predicate():
        assert time.monotonic() < end, "timed out"
        await pilot.pause(0.02)


def dialog(app, kind):
    found = list(app.screen.query(kind))
    return found[0] if found else None


async def type_text(pilot, text: str) -> None:
    for character in text:
        await pilot.press(character if character != " " else "space")


async def test_the_login_dialog_sends_the_sign_in_and_keeps_the_user_name_on_a_failure(plain):
    app = LoginApp()
    async with app.run_test(size=(100, 30)) as pilot:
        await wait_for(pilot, lambda: dialog(app, LoginDialog) is not None)
        assert app.menu_bar is None and app.status_line is None  # no menu bar, no status line
        login = dialog(app, LoginDialog)
        await wait_for(pilot, lambda: app.screen.focused is login.user_line)
        await type_text(pilot, "ana")
        await pilot.press("tab")
        await type_text(pilot, "secret")
        await pilot.press("enter")
        await wait_for(pilot, lambda: plain)
        assert plain == [{"type": "turboframe-login", "username": "ana", "password": "secret", "workspace": None}]
        app.post_message(HostedMeta("turboframe-login-result", {"type": "turboframe-login-result", "ok": False,
                                                                "message": "Wrong user name or password."}))
        await wait_for(pilot, lambda: dialog(app, LoginDialog) is not None and dialog(app, LoginDialog) is not login)
        again = dialog(app, LoginDialog)
        assert again.user_line.data == "ana" and again.password_line.data == ""
        assert again.message == "Wrong user name or password."
        await wait_for(pilot, lambda: app.screen.focused is again.password_line)
        await type_text(pilot, "x")
        await pilot.press("escape")  # clears, does not close
        assert again.user_line.data == "" and again.password_line.data == "" and dialog(app, LoginDialog) is again


async def test_login_with_a_field_empty_puts_the_cursor_there(plain):
    """A click on Login before typing leaves the typing to the empty field, not to the button."""
    app = LoginApp()
    async with app.run_test(size=(100, 30)) as pilot:
        await wait_for(pilot, lambda: dialog(app, LoginDialog) is not None)
        login = dialog(app, LoginDialog)
        await wait_for(pilot, lambda: app.screen.focused is login.user_line)
        button = app.screen.query_one("#login")
        await pilot.click(button)
        assert dialog(app, LoginDialog) is login
        await wait_for(pilot, lambda: app.screen.focused is login.user_line)
        await type_text(pilot, "ana")
        await pilot.click(button)
        await wait_for(pilot, lambda: app.screen.focused is login.password_line)
        await type_text(pilot, "secret")
        await pilot.press("enter")
        await wait_for(pilot, lambda: plain)
        assert plain == [{"type": "turboframe-login", "username": "ana", "password": "secret", "workspace": None}]


async def test_several_workspaces_are_chosen(plain):
    app = LoginApp()
    async with app.run_test(size=(100, 30)) as pilot:
        await wait_for(pilot, lambda: dialog(app, LoginDialog) is not None)
        login = dialog(app, LoginDialog)
        await wait_for(pilot, lambda: app.screen.focused is login.user_line)
        await type_text(pilot, "bea")
        await pilot.press("tab")
        await type_text(pilot, "secret")
        await pilot.press("enter")
        await wait_for(pilot, lambda: plain)
        app.post_message(HostedMeta("turboframe-login-result", {"ok": False, "choose": [
            {"id": "docs", "title": "Documentation"}, {"id": "notes", "title": "Notes"}]}))
        await wait_for(pilot, lambda: dialog(app, WorkspaceDialog) is not None)
        choose = dialog(app, WorkspaceDialog)
        await wait_for(pilot, lambda: app.screen.focused is choose.radio)
        await pilot.press("down")
        await pilot.press("enter")
        await wait_for(pilot, lambda: len(plain) == 2)
        assert plain[1] == {"type": "turboframe-login", "username": "bea", "password": "secret", "workspace": "notes"}


async def test_the_server_gives_the_title_the_theme_and_why_the_last_session_ended(plain):
    app = LoginApp()
    async with app.run_test(size=(100, 30)) as pilot:
        other = next(n for n in themes.THEMES if n != app.theme)
        app.post_message(HostedMeta("turboframe-login-setup", {"title": "Notes server", "theme": other,
                                                               "reason": "logout-elsewhere"}))
        await wait_for(pilot, lambda: app.title == "Notes server")
        assert app.theme == other and app.reason == "Logged out in another tab."
        await wait_for(pilot, lambda: dialog(app, LoginDialog) is not None)
        assert dialog(app, LoginDialog).message == "Logged out in another tab."  # shown though it came late
        app.post_message(HostedMeta("turboframe-login-setup", {"title": "x", "theme": "no such theme"}))
        await wait_for(pilot, lambda: app.title == "x")
        assert app.theme == other
    assert reason_text("made up") == ""


# ------------------------------------------------------------------ the User menu


def context(tmp_path: Path, **more) -> HostingContext:
    return HostingContext(user=Identity("ana", "Ana Pérez", ("docs",)),
                          workspace=HostedWorkspace("docs", "Documentation", tmp_path), home=tmp_path,
                          started=time.time(), ends=time.time() + 3600, **more)


class Desk(DesktopApp):
    def init_menu_bar(self):
        return Menu([SubMenu("~F~ile", MenuItem("E~x~it", Command.QUIT)), SubMenu("~H~elp", MenuItem("~A~bout", 999))])


def names(app) -> list[str]:
    return [item.plain_name for item in app.menu_bar.menu.items]


async def test_the_user_menu_is_there_only_in_a_hosted_session(tmp_path):
    app = Desk()
    async with app.run_test(size=(100, 30)):
        assert names(app) == ["File", "Help"]
    hosting.use(context(tmp_path))
    app = Desk()
    async with app.run_test(size=(100, 30)):
        assert names(app) == ["File", "User", "Help"]
    menu = user.add_user_menu(Menu([SubMenu("~F~ile", MenuItem("E~x~it", Command.QUIT))]))
    assert [i.plain_name for i in menu.items] == ["File", "User"]


def test_the_profile_says_who_where_and_until_when(tmp_path):
    ctx = context(tmp_path)
    text = user.profile_text(ctx)
    assert "Ana Pérez" in text and "ana" in text and "Documentation (docs)" in text
    assert "Programs and consoles are disabled on this server" in text
    allowed = context(tmp_path, programs="allow", isolation="bubblewrap", guarantees=("files", "network"))
    assert "bubblewrap (files, network)" in user.profile_text(allowed)


def test_the_logout_question():
    one = [{"answered": True, "count": 2, "titles": ["notes.md", "plan.md"]}]
    assert user.logout_text(one) == ("Another tab has unsaved changes: notes.md, plan.md. Logging out ends them and "
                                     "those changes are lost.")
    two = one + [{"answered": True, "count": 1, "titles": ["a.md"]}, {"answered": False}]
    text = user.logout_text(two)
    assert text.startswith("2 other tabs have unsaved changes: notes.md, plan.md, a.md.") and "A tab did not answer." in text


class FakeApp:
    def __init__(self, *, close=True, answer=Command.CANCEL, dirty=()) -> None:
        self.close = close
        self.answer = answer
        self.dialogs = []
        self.notified = []
        self.dirty = list(dirty)

    async def close_all(self) -> bool:
        return self.close

    async def run_dialog(self, box):
        self.dialogs.append(box)
        return self.answer

    def notify(self, text, **kwargs):
        self.notified.append(text)

    def unsaved_documents(self):
        return self.dirty


async def logged_out(tmp_path, monkeypatch, app: FakeApp, tabs: list) -> list[dict]:
    hosting.use(context(tmp_path))
    sent: list[dict] = []

    def send(target, meta):
        sent.append(meta)
        if meta["type"] == "turboframe-logout-check":  # the server's answer
            user.on_hosted_meta(target, "turboframe-logout-check-result", {"tabs": tabs})
        return True

    monkeypatch.setattr(driver, "send", send)
    await user.logout(app)
    return sent


async def test_logout_with_nothing_unsaved_elsewhere(tmp_path, monkeypatch):
    app = FakeApp()
    sent = await logged_out(tmp_path, monkeypatch, app, [])
    assert [m["type"] for m in sent] == ["turboframe-logout-check", "turboframe-logout"] and app.dialogs == []


async def test_logout_asks_about_other_tabs_and_cancel_keeps_everything(tmp_path, monkeypatch):
    tabs = [{"answered": True, "count": 1, "titles": ["notes.md"]}]
    app = FakeApp()
    sent = await logged_out(tmp_path, monkeypatch, app, tabs)
    assert [m["type"] for m in sent] == ["turboframe-logout-check"] and len(app.dialogs) == 1
    app = FakeApp(answer=user.CM_LOGOUT_ANYWAY)
    sent = await logged_out(tmp_path, monkeypatch, app, tabs)
    assert sent[-1] == {"type": "turboframe-logout"}


async def test_logout_stops_when_this_tab_keeps_an_editor(tmp_path, monkeypatch):
    assert await logged_out(tmp_path, monkeypatch, FakeApp(close=False), []) == []


def test_the_session_answers_the_server(tmp_path, plain):
    app = FakeApp(dirty=["notes.md"])
    user.on_hosted_meta(app, "turboframe-unsaved?", {"id": "q1"})
    assert plain == [{"type": "turboframe-unsaved", "id": "q1", "count": 1, "titles": ["notes.md"]}]
    user.on_hosted_meta(app, "turboframe-notice", {"ends": time.time() + 300})
    assert app.notified and "save your work" in app.notified[0]


# ------------------------------------------------------------------ the login context runs no application code


def test_the_login_module_imports_no_application_code(tmp_path):
    record = tmp_path / "imported"
    (tmp_path / "myapp.py").write_text(f"open({str(record)!r}, 'w').close()\n", encoding="utf-8")
    (tmp_path / "sitecustomize.py").write_text("import myapp\n", encoding="utf-8")
    env = {**os.environ, "PYTHONPATH": str(tmp_path)}
    done = subprocess.run([sys.executable, "-I", "-c", "import turboframe.ui.login"], cwd=tmp_path, env=env,
                          capture_output=True, text=True, timeout=120, check=False)
    assert done.returncode == 0, done.stderr
    assert not record.exists()


def test_the_frozen_executables_hook(tmp_path):
    from turboframe.web import pyinstaller

    shown = subprocess.run([sys.executable, "-m", "turboframe.web.pyinstaller"], capture_output=True, text=True,
                           timeout=60, check=True).stdout.strip()
    assert Path(shown) == pyinstaller.HOOK and pyinstaller.HOOK.is_file()
    env = {k: v for k, v in os.environ.items() if k != "TURBOFRAME_WEB_ROLE"}
    code = (f"import runpy, sys; runpy.run_path({str(pyinstaller.HOOK)!r}); "
            "print(getattr(sys, '_turboframe_login_hook', False))")
    done = subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True, timeout=60,
                          check=True)
    assert done.stdout.strip() == "True"  # marked; without the role, the application goes on
