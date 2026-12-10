# SPDX-License-Identifier: GPL-3.0-or-later
"""The login desktop of the hosted web mode (docs/multiuser-web.md, 7).

``python -I -m turboframe.ui.login`` (or a frozen executable's login hook): a TurboFrame desktop with no menu bar
and no status line, in the application's theme, and centred on it the Login dialog: Username, Password (masked)
and Login. It runs **none of the application's code**: this module imports TurboFrame, Textual and
textual-vision only, and the title and theme come from the server as data (``turboframe-login-setup``).

- Tab and Shift+Tab move, Enter signs in from either field, Escape clears.
- The user name and password go to the server as one meta packet (``turboframe-login``) through TurboFrame's web
  driver; the password is kept in memory only until the answer comes, and never written anywhere.
- A failure (or a lockout) says "Wrong user name or password." under the fields, clears the password and keeps
  the user name. An account with several workspaces then gets a second dialog to choose one.
- It keeps no settings: no colour store, nothing in a home folder.
"""

from __future__ import annotations

__all__ = ["LoginApp", "LoginDialog", "WorkspaceDialog", "main", "reason_text"]

import asyncio
import sys

from textual.app import ComposeResult
from textual.containers import Horizontal
from textual.widgets import Static
from textual_vision.button import Button
from textual_vision.cluster import RadioButtons
from textual_vision.constants import Command
from textual_vision.input_line import InputLine
from textual_vision.label import Label

from turboframe.i18n import _
from turboframe.ui import themes
from turboframe.ui.app import DesktopApp
from turboframe.ui.dialogs import TVDialog
from turboframe.web import driver

ANSWER_WAIT = 30.0  # seconds the dialog waits for the server's answer (Argon2id and the throttle's delay)


def reason_text(reason: str) -> str:
    """Why the previous session ended, shown above the fields (``["turboframe-signed-out", reason]``)."""
    return {"logout": _("You logged out."), "logout-elsewhere": _("Logged out in another tab."),
            "idle": _("The session ended after a time without use."),
            "lifetime": _("The session reached its time limit."),
            "revoked": _("The session was ended by the server."),
            "ended": _("The application ended.")}.get(reason, "")


class LoginDialog(TVDialog):
    """Username, Password and Login; ``username`` and ``password`` hold them after Login."""

    DEFAULT_CSS = """
    LoginDialog { width: 50; height: 13; }
    LoginDialog InputLine { width: 1fr; }
    LoginDialog .login-message { color: $text; background: $surface; height: 2; }
    """

    def __init__(self, *, username: str = "", message: str = "") -> None:
        super().__init__(title=_("Login"))
        self.user_line = InputLine(max_len=64)
        self.user_line.data = username
        self.password_line = InputLine(max_len=1024, password=True)
        self.message = message
        self.username = ""
        self.password = ""

    def compose_content(self) -> ComposeResult:
        yield Label(_("~U~sername"), link=self.user_line)
        yield self.user_line
        yield Label(_("~P~assword"), link=self.password_line)
        yield self.password_line
        self.message_line = Static(self.message, classes="login-message", markup=False)
        yield self.message_line
        with Horizontal(classes="dlg-buttons"):
            yield Button(_("~L~ogin"), Command.OK, is_default=True, id="login")

    def on_mount(self) -> None:
        super().on_mount()
        line = self.password_line if self.user_line.data else self.user_line
        self.call_after_refresh(line.tv_select_self)

    def end_modal(self, command: Command) -> None:
        if command == Command.CANCEL:  # Escape clears instead of closing: there is nothing behind this dialog
            self.clear()
            return
        super().end_modal(command)

    def clear(self) -> None:
        for line in (self.user_line, self.password_line):
            line.data = ""
            line._cursor_pos = line._first_pos = 0
            line._sel_start = line._sel_end = -1
            line.refresh()
        self.user_line.tv_select_self()

    def show_message(self, text: str) -> None:
        """The line under the fields (a failure, or why the last session ended)."""
        self.message = text
        line = getattr(self, "message_line", None)
        if line is not None:
            line.update(text)

    def valid(self, command: Command) -> bool:
        if command != Command.OK:
            return True
        self.username = self.user_line.data.strip()
        self.password = self.password_line.data
        empty = self.user_line if not self.username else self.password_line if not self.password else None
        if empty is not None:  # Login pressed (a click) with a field empty: the cursor goes there, not to the button
            empty.tv_select_self()
            return False
        return True


class WorkspaceDialog(TVDialog):
    """The account's workspaces, to choose one; ``chosen`` is its id after OK."""

    DEFAULT_CSS = """
    WorkspaceDialog { width: 50; height: auto; }
    """

    def __init__(self, choices: list[dict]) -> None:
        super().__init__(title=_("Workspace"))
        self.choices = [c for c in choices if isinstance(c, dict) and isinstance(c.get("id"), str)]
        titles = [str(c.get("title") or c["id"]).replace("~", "") for c in self.choices]
        self.radio = RadioButtons(titles)
        self.radio.value = 1  # the first one marked (the value is a bit per item)
        self.styles.height = len(titles) + 8
        self.chosen: str | None = None

    def compose_content(self) -> ComposeResult:
        yield Label(_("~W~orkspace"), link=self.radio)
        yield self.radio
        with Horizontal(classes="dlg-buttons"):
            yield Button(_("O~K~"), Command.OK, is_default=True, id="ok")
            yield Button(_("Cancel"), Command.CANCEL, id="cancel")

    def on_mount(self) -> None:
        super().on_mount()
        self.call_after_refresh(self.radio.tv_select_self)

    def valid(self, command: Command) -> bool:
        if command == Command.OK and self.choices:
            # the item under the cursor, as Turbo Vision's radio buttons follow it; else the marked one
            index = self.radio.sel if 0 <= self.radio.sel < len(self.choices) else self.radio.value.bit_length() - 1
            self.chosen = self.choices[max(0, min(index, len(self.choices) - 1))]["id"]
        return True


class LoginApp(DesktopApp):
    """The login desktop: no menu bar, no status line, the Login dialog until the server signs the user in."""

    TITLE = "TurboFrame"

    def __init__(self, **kwargs) -> None:
        super().__init__(**kwargs)
        self._answer: asyncio.Future | None = None
        self.reason = ""
        self.dialog: LoginDialog | None = None  # the one shown

    def init_menu_bar(self):
        return None

    def init_status_line(self):
        return None

    def on_mount(self) -> None:
        self.run_worker(self.sign_in(), exclusive=True)

    def on_hosted_meta(self, message) -> None:
        if message.kind == "turboframe-login-setup":
            title, theme = message.data.get("title"), message.data.get("theme")
            if isinstance(title, str) and title:
                self.title = title[:200]
            if isinstance(theme, str) and theme in themes.THEMES:
                self.theme = theme
            reason = message.data.get("reason")
            self.reason = reason_text(reason) if isinstance(reason, str) else ""
            if self.reason and self.dialog is not None and not self.dialog.message:
                self.dialog.show_message(self.reason)  # the setup came after the dialog was shown
        elif message.kind == "turboframe-login-result" and self._answer is not None and not self._answer.done():
            self._answer.set_result(dict(message.data))

    async def ask(self, username: str, password: str, workspace: str | None) -> dict:
        """Send the sign-in; the server's answer (``{"ok": False, ...}``), or never on success (it ends us)."""
        self._answer = asyncio.get_running_loop().create_future()
        driver.send(self, {"type": "turboframe-login", "username": username, "password": password,
                           "workspace": workspace})
        try:
            return await asyncio.wait_for(self._answer, ANSWER_WAIT)
        except asyncio.TimeoutError:
            return {"ok": False, "message": _("The server did not answer; try again.")}

    async def sign_in(self) -> None:
        await asyncio.sleep(0)  # the server's setup packet first, if it is there already
        username, message = "", self.reason
        while True:
            dialog = self.dialog = LoginDialog(username=username, message=message or self.reason)
            if await self.run_dialog(dialog) != Command.OK:
                continue
            username, password = dialog.username, dialog.password
            answer = await self.ask(username, password, None)
            if answer.get("choose"):
                choose = WorkspaceDialog(answer["choose"])
                if await self.run_dialog(choose) == Command.OK and choose.chosen:
                    answer = await self.ask(username, password, choose.chosen)
                else:
                    answer = {"ok": False, "message": ""}
            password = ""  # noqa: F841 - the password is not kept past its answer
            message = str(answer.get("message", ""))[:200]


def main() -> None:
    LoginApp().run()
    sys.exit(0)


if __name__ == "__main__":
    main()
