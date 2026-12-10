# SPDX-License-Identifier: GPL-3.0-or-later
"""The User menu of a hosted session (docs/multiuser-web.md, 8.2), and what a hosted session answers the server.

``DesktopApp`` adds the menu, last before Help, only when ``turboframe.hosting.current()`` is not None; the
application does nothing for it. Natively and in the local web mode nothing changes.

- **Profile...**: the account's name and id, the workspace, when the sign-in started and when it ends, and what
  the isolation enforces.
- **Logout**: this tab's editors close as quitting does (``close_all``: Cancel stays signed in); the server asks the
  sign-in's other tabs what they have not saved (2 seconds each); if any has something, a dialog lists it, with
  Cancel first; then the server ends the sign-in and every tab of it.
- The server's ``turboframe-notice`` (five minutes before the sign-in's lifetime ends) becomes a notification, and
  its ``turboframe-unsaved?`` is answered from ``unsaved_documents()`` (an application's, or the dirty editors').
"""

from __future__ import annotations

__all__ = ["CM_LOGOUT", "CM_PROFILE", "LOGOUT_WAIT", "add_user_menu", "logout", "logout_text", "on_hosted_meta",
           "profile_text", "show_profile", "unsaved_documents"]

import asyncio
import time
from typing import Any

from textual_vision.constants import Command
from textual_vision.menus import Menu, MenuItem, SubMenu

from turboframe import hosting
from turboframe.hosting import HostingContext
from turboframe.i18n import _
from turboframe.ui.desktop import FRAMEWORK_COMMANDS
from turboframe.ui.dialogs import MessageBox, information
from turboframe.web import driver

CM_PROFILE = FRAMEWORK_COMMANDS[60]
CM_LOGOUT = FRAMEWORK_COMMANDS[61]
CM_LOGOUT_ANYWAY = FRAMEWORK_COMMANDS[62]
LOGOUT_WAIT = 5.0  # seconds this tab waits for the server's answer about the other tabs


def add_user_menu(menu: Menu) -> Menu:
    """``menu`` with the User menu last before Help (or last)."""
    user = SubMenu(_("~U~ser"), MenuItem(_("~P~rofile..."), CM_PROFILE), MenuItem(_("~L~ogout"), CM_LOGOUT))
    items = list(menu.items)
    helps = {_("Help").lower(), "help"}
    at = next((i for i, item in enumerate(items) if getattr(item, "is_submenu", False)
               and item.plain_name.strip().lower() in helps), len(items))
    items.insert(at, user)
    return Menu(items=items, default=menu.default)


def when(seconds: float | None) -> str:
    return time.strftime("%Y-%m-%d %H:%M", time.localtime(seconds)) if seconds is not None else "-"


def profile_text(ctx: HostingContext) -> str:
    lines = [_("Name: {name}").format(name=ctx.user.name), _("User: {id}").format(id=ctx.user.id),
             _("Workspace: {title} ({id})").format(title=ctx.workspace.title or ctx.workspace.id, id=ctx.workspace.id),
             _("Signed in: {time}").format(time=when(ctx.started)), _("Ends: {time}").format(time=when(ctx.ends))]
    if ctx.programs_allowed:
        lines.append(_("Isolation: {name} ({guarantees})").format(name=ctx.isolation,
                                                                    guarantees=", ".join(ctx.guarantees) or "-"))
        lines.append(_("Git and language servers: in the console only."))
    else:
        lines.append(ctx.reason())
    return "\n".join(lines)


def unsaved_documents(app: Any) -> list[str]:
    """The titles of what ``app`` has not saved: its own ``unsaved_documents()``, or its dirty editors."""
    own = getattr(app, "unsaved_documents", None)
    if callable(own):
        return [str(t) for t in own()]
    editors = getattr(app, "editors", None)
    if callable(editors):
        return [w.display_name for w in editors() if getattr(w, "dirty", False)]
    return []


def logout_text(tabs: list[dict], *, stale: bool = False) -> str:
    """The question of 8.2, from the other tabs' answers."""
    titles = [t for tab in tabs if tab.get("answered") for t in tab.get("titles", [])]
    silent = sum(1 for tab in tabs if not tab.get("answered"))
    holding = sum(1 for tab in tabs if tab.get("answered"))
    parts = []
    if holding:
        what = _("changes") if stale else ", ".join(titles) or _("changes")
        parts.append(_("{count} other tabs have unsaved changes: {what}.").format(count=holding, what=what)
                     if holding > 1 else _("Another tab has unsaved changes: {what}.").format(what=what))
    if silent:
        parts.append(_("{count} tabs did not answer.").format(count=silent) if silent > 1
                     else _("A tab did not answer."))
    parts.append(_("Logging out ends them and those changes are lost."))
    return " ".join(parts)


async def show_profile(app: Any) -> None:
    ctx = hosting.current()
    if ctx is not None:
        await app.run_dialog(information(_("Profile"), profile_text(ctx)))


async def logout(app: Any) -> None:
    """The Logout command: this tab's editors, the other tabs' question, then the server ends the sign-in."""
    if hosting.current() is None:
        return
    close_all = getattr(app, "close_all", None)
    if callable(close_all) and not await close_all():
        return  # Cancel: still signed in
    loop = asyncio.get_running_loop()
    app._turboframe_logout_check = future = loop.create_future()
    if not driver.send(app, {"type": "turboframe-logout-check"}):
        return
    try:
        tabs = await asyncio.wait_for(future, LOGOUT_WAIT)
    except asyncio.TimeoutError:
        tabs = [{"answered": False}]
    if tabs:
        box = MessageBox(_("Logout"), logout_text(tabs),
                         [(_("Cancel"), Command.CANCEL, "cancel"), (_("~L~og out anyway"), CM_LOGOUT_ANYWAY,
                                                                      "anyway")], width=60)
        answer = await app.run_dialog(box)
        if answer != CM_LOGOUT_ANYWAY:
            return  # Cancel: everything stays as it was, so the user can go and save
    driver.send(app, {"type": "turboframe-logout"})


def on_hosted_meta(app: Any, kind: str, data: dict) -> None:
    """The server's packets a hosted session answers: the lifetime notice, the question about unsaved documents,
    and the answer to this tab's logout check."""
    if kind == "turboframe-notice":
        ends = data.get("ends")
        if isinstance(ends, int | float):
            app.notify(_("The session ends at {time}; save your work.").format(
                time=time.strftime("%H:%M", time.localtime(ends))), severity="warning", timeout=60)
    elif kind == "turboframe-unsaved?":
        titles = unsaved_documents(app)
        driver.send(app, {"type": "turboframe-unsaved", "id": str(data.get("id", "")), "count": len(titles),
                          "titles": titles})
    elif kind == "turboframe-logout-check-result":
        future = getattr(app, "_turboframe_logout_check", None)
        tabs = data.get("tabs")
        if future is not None and not future.done():
            future.set_result(tabs if isinstance(tabs, list) else [])
