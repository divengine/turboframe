# SPDX-License-Identifier: GPL-3.0-or-later
"""Sign-ins, sessions, their limits and their ends, for the hosted web mode (docs/multiuser-web.md, 6.3, 6.4, 7.1).

No HTTP, no processes, no aiohttp: the server (``web.server``) asks this module what to do and does it. The clock is
given, so every rule is tested with a fake one.

- **Login contexts** (7.1): ``open_login()`` within ``max_login`` (``Refused("busy")`` beyond it), ended by
  ``close_login()``, by a sign-in, or after ``LOGIN_IDLE`` without input.
- **Tickets** (6.3): ``issue_ticket(login, identity, workspace)`` gives the page a single-use value, valid for
  ``TICKET_LIFE`` seconds; ``redeem(ticket)`` turns it into a ``SignIn`` whose id goes in the cookie. A sign-in id
  is new at every sign-in.
- **Sessions** (6.4): ``attach(sign_in, session_id)`` takes back that tab's session only if it belongs to that
  sign-in and is detached; otherwise it starts a new one within ``max_per_user`` and ``max_total``. An attached
  session is never taken over. ``detach()`` starts its ``reconnect_grace``.
- **Ends**: ``tick()`` returns what happened since the last call: sessions ended (``idle``, ``lifetime``,
  ``grace``), notices due five minutes before the lifetime ends, login contexts ended. ``logout()`` and
  ``revoke()`` end a sign-in (or an account's) and return the sessions to end.

Ids and tickets are random (``secrets``), and the server keeps only their SHA-256: a value read from memory or a
log cannot be replayed, and looking one up does not compare it byte by byte.
"""

from __future__ import annotations

__all__ = ["LOGIN_IDLE", "NOTICE_BEFORE", "TICKET_LIFE", "Ended", "LoginEnded", "Notice", "Refused", "Session",
           "SessionManager", "SignIn"]

import hashlib
import hmac
import secrets
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from turboframe.hosting import Identity
from turboframe.i18n import N_, _
from turboframe.web.config import SessionPolicy

TICKET_LIFE = 30.0  # seconds a sign-in ticket can be exchanged for the cookie
LOGIN_IDLE = 120.0  # seconds a login context lives without input
NOTICE_BEFORE = 300.0  # seconds before the lifetime ends that each session is told

BUSY = N_("The server is busy; try again in a moment.")
TOO_MANY = N_("You have too many sessions open; close one and try again.")
ENDING = N_("A closed tab's session is still ending; try again in {seconds} seconds.")
FULL = N_("The server has no room for another session; try again later.")


def _digest(value: str) -> bytes:
    return hashlib.sha256(value.encode("utf-8")).digest()


class Refused(Exception):
    """A login context or a session cannot start now. ``code``: ``busy`` (login contexts), ``user`` (the
    account's limit), ``ending`` (the account's limit, held by closed tabs still ending), ``full`` (the server's);
    ``str()`` is for the user."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


@dataclass(eq=False)
class SignIn:
    """One sign-in in one browser: who, which workspace, when. The browser holds its id in the cookie; the server
    keeps only its digest."""

    key: bytes  # SHA-256 of the id
    identity: Identity
    workspace: str
    started: float  # the clock's time
    started_wall: float  # seconds since the epoch, for the user and the hosting context
    last_input: float
    sessions: list[Session] = field(default_factory=list)

    @property
    def account(self) -> str:
        return self.identity.id


@dataclass(eq=False)
class Session:
    """One tab's application session. ``id`` is sent to the page (``["turboframe-session", ID]``), which keeps it in
    the tab's ``sessionStorage``; it is not a credential. ``handle`` is the server's (its process)."""

    id: str
    sign_in: SignIn
    attached: bool = True
    detached_at: float | None = None
    handle: Any = None
    notified: bool = False  # told that the sign-in's lifetime is ending


@dataclass(frozen=True)
class Ended:
    """End this session: ``reason`` is ``logout``, ``idle``, ``lifetime``, ``grace`` (a dropped connection
    not taken back) or ``revoked``."""

    session: Session
    reason: str


@dataclass(frozen=True)
class Notice:
    """Tell this session that its sign-in ends at ``ends_wall`` (seconds since the epoch)."""

    session: Session
    ends_wall: float


@dataclass(frozen=True)
class LoginEnded:
    login: str
    reason: str  # "idle"


@dataclass
class _Login:
    last_input: float


@dataclass
class _Ticket:
    login: str
    identity: Identity
    workspace: str
    expires: float


class SessionManager:
    """The server's sign-ins and sessions, under ``policy``. ``clock`` is monotonic (``time.monotonic``);
    ``wall`` gives the time shown to the user (``time.time``)."""

    def __init__(self, policy: SessionPolicy, *, clock: Callable[[], float] = time.monotonic,
                 wall: Callable[[], float] = time.time) -> None:
        self.policy = policy
        self._clock = clock
        self._wall = wall
        self._logins: dict[str, _Login] = {}
        self._tickets: dict[bytes, _Ticket] = {}
        self._sign_ins: dict[bytes, SignIn] = {}

    # -- login contexts ---------------------------------------------------------------------------------------

    def open_login(self) -> str:
        """A new login context's id, or ``Refused("busy")`` past ``max_login``."""
        if len(self._logins) >= self.policy.max_login:
            raise Refused("busy", _(BUSY))
        login = secrets.token_hex(16)
        self._logins[login] = _Login(self._clock())
        return login

    def login_input(self, login: str) -> None:
        if login in self._logins:
            self._logins[login].last_input = self._clock()

    def close_login(self, login: str) -> None:
        self._logins.pop(login, None)

    @property
    def logins(self) -> int:
        return len(self._logins)

    # -- tickets and sign-ins -------------------------------------------------------------------------------

    def issue_ticket(self, login: str, identity: Identity, workspace: str) -> str:
        """After a verified sign-in in ``login``: the ticket the page exchanges for the cookie. The login context
        ends here. ``KeyError`` for a login context that is not open (ended, or never was)."""
        if login not in self._logins:
            raise KeyError("no such login context")
        if workspace not in identity.workspaces:
            raise ValueError("not one of the account's workspaces")
        self.close_login(login)
        ticket = secrets.token_urlsafe(32)
        self._tickets[_digest(ticket)] = _Ticket(login, identity, workspace, self._clock() + TICKET_LIFE)
        return ticket

    def redeem(self, ticket: str) -> tuple[str, SignIn] | None:
        """The ticket, once: a new sign-in and its id (for the cookie), or None (unknown, used, or expired)."""
        self._drop_tickets()
        found = self._tickets.pop(_digest(ticket), None) if isinstance(ticket, str) else None
        if found is None or found.expires <= self._clock():
            return None
        ident = secrets.token_urlsafe(32)
        now = self._clock()
        sign_in = SignIn(_digest(ident), found.identity, found.workspace, now, self._wall(), now)
        self._sign_ins[sign_in.key] = sign_in
        return ident, sign_in

    def sign_in(self, ident: str | None) -> SignIn | None:
        """The live sign-in of the cookie's id, or None."""
        if not ident or not isinstance(ident, str):
            return None
        return self._sign_ins.get(_digest(ident))

    def ends_wall(self, sign_in: SignIn) -> float:
        """When the sign-in's lifetime ends, in seconds since the epoch."""
        return sign_in.started_wall + self.policy.lifetime

    def _drop_tickets(self) -> None:
        now = self._clock()
        for key in [k for k, t in self._tickets.items() if t.expires <= now]:
            del self._tickets[key]

    # -- sessions -------------------------------------------------------------------------------------------

    def attach(self, sign_in: SignIn, session_id: str | None = None) -> tuple[Session, bool]:
        """This tab's session: ``(session, False)`` when ``session_id`` names a detached session of
        ``sign_in`` (taken back), else ``(new session, True)`` within the limits (``Refused`` otherwise). An
        attached session is never taken over: a duplicated tab gets a new one."""
        self._touch(sign_in)
        if session_id and isinstance(session_id, str):
            wanted = session_id.encode("utf-8")
            for session in sign_in.sessions:
                if hmac.compare_digest(session.id.encode("utf-8"), wanted) and not session.attached:
                    session.attached, session.detached_at = True, None
                    return session, False
        self._check_room(sign_in.account)
        session = Session(secrets.token_hex(16), sign_in)
        sign_in.sessions.append(session)
        return session, True

    def _check_room(self, account: str) -> None:
        mine = [s for s in self.sessions() if s.sign_in.account == account]
        if len(mine) >= self.policy.max_per_user:
            waiting = [s.detached_at for s in mine if not s.attached and s.detached_at is not None]
            if waiting:
                seconds = max(1, int(min(waiting) + self.policy.reconnect_grace - self._clock() + 0.999))
                raise Refused("ending", _(ENDING).format(seconds=seconds))
            raise Refused("user", _(TOO_MANY))
        if sum(len(s.sessions) for s in self._sign_ins.values()) >= self.policy.max_total:
            raise Refused("full", _(FULL))

    def detach(self, session: Session) -> None:
        """The tab's connection dropped: the session waits ``reconnect_grace`` to be taken back."""
        if session.attached:
            session.attached, session.detached_at = False, self._clock()

    def input(self, session: Session) -> None:
        """Input from a tab: the sign-in is not idle."""
        self._touch(session.sign_in)

    def _touch(self, sign_in: SignIn) -> None:
        sign_in.last_input = self._clock()

    def end_session(self, session: Session) -> None:
        """The session's process ended by itself (the user quit the application): forget it."""
        if session in session.sign_in.sessions:
            session.sign_in.sessions.remove(session)

    def sessions(self) -> list[Session]:
        return [s for sign_in in self._sign_ins.values() for s in sign_in.sessions]

    # -- ends -----------------------------------------------------------------------------------------------

    def _end(self, sign_in: SignIn, reason: str) -> list[Ended]:
        self._sign_ins.pop(sign_in.key, None)
        ended = [Ended(s, reason) for s in sign_in.sessions]
        sign_in.sessions.clear()
        return ended

    def logout(self, sign_in: SignIn) -> list[Ended]:
        """End the sign-in and every session of it (all its tabs)."""
        return self._end(sign_in, "logout")

    def revoke(self, account: str | None = None) -> list[Ended]:
        """End every sign-in of ``account``, or all of them (the server stopping)."""
        ended: list[Ended] = []
        for sign_in in [s for s in self._sign_ins.values() if account is None or s.account == account]:
            ended += self._end(sign_in, "revoked")
        return ended

    def tick(self) -> list[Ended | Notice | LoginEnded]:
        """What is due now: sign-ins idle for ``idle`` or past their ``lifetime`` end with their sessions;
        detached sessions past ``reconnect_grace`` end; each session gets one notice from ``NOTICE_BEFORE``
        its sign-in's lifetime ends; login contexts idle for ``LOGIN_IDLE`` end."""
        now = self._clock()
        out: list[Ended | Notice | LoginEnded] = []
        for login in [k for k, v in self._logins.items() if now - v.last_input >= LOGIN_IDLE]:
            del self._logins[login]
            out.append(LoginEnded(login, "idle"))
        self._drop_tickets()
        policy = self.policy
        for sign_in in list(self._sign_ins.values()):
            if now - sign_in.started >= policy.lifetime:
                out += self._end(sign_in, "lifetime")
                continue
            if now - sign_in.last_input >= policy.idle:
                out += self._end(sign_in, "idle")
                continue
            for session in [s for s in sign_in.sessions
                            if not s.attached and s.detached_at is not None
                            and now - s.detached_at >= policy.reconnect_grace]:
                sign_in.sessions.remove(session)
                out.append(Ended(session, "grace"))
            if policy.lifetime - (now - sign_in.started) <= NOTICE_BEFORE:
                for session in [s for s in sign_in.sessions if not s.notified]:
                    session.notified = True  # once each, a tab opened late included
                    out.append(Notice(session, self.ends_wall(sign_in)))
        return out
