# SPDX-License-Identifier: GPL-3.0-or-later
"""Accounts and sign-in for the hosted web mode (docs/multiuser-web.md, 5).

- ``hash_password`` and ``needs_rehash``: Argon2id with RFC 9106's second recommended parameters (3 passes,
  64 MiB, 4 lanes), the only hashes the configuration accepts.
- ``YamlAccounts``: the authenticator of v0.5.0, over the configuration's accounts. An unknown, disabled or
  workspace-less account is verified against a dummy hash, so it costs what a wrong password costs, and every
  failure is the same ``None`` (shown as ``WRONG``). ``authenticate_async`` runs at most two verifications at
  once in worker threads (64 MiB each), so sign-ins cannot exhaust the server's memory.
- ``LoginThrottle``: failures per account and per client address in ``login.window``; past ``login.attempts``
  either one is refused for ``login.lockout``, and every failure waits a little longer.
- ``client_address``: the peer, or ``X-Forwarded-For``'s last entry only behind a proxy on loopback.
- ``sign_in``: the four together, and the one log line a sign-in leaves (account id, address, time, result).

Needs the ``hosted`` extra (argon2-cffi).
"""

from __future__ import annotations

__all__ = ["WRONG", "Authenticator", "Identity", "LoginThrottle", "YamlAccounts", "client_address", "hash_password",
           "needs_rehash", "sign_in"]

import asyncio
import ipaddress
import logging
import secrets
import time
from collections import OrderedDict
from collections.abc import Callable, Mapping
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import Protocol

from argon2 import PasswordHasher
from argon2.exceptions import Argon2Error, InvalidHashError
from argon2.profiles import RFC_9106_LOW_MEMORY

from turboframe.i18n import N_
from turboframe.web import is_loopback
from turboframe.web.config import Account, HostedConfig, LoginPolicy

WRONG = N_("Wrong user name or password.")  # the one answer to every failed sign-in, whatever the reason
MAX_PASSWORD = 1024  # characters: a longer one is refused (after the same work), not hashed
MAX_USERNAME = 64
LOG = logging.getLogger("turboframe.web.auth")


def hasher() -> PasswordHasher:
    """Argon2id, RFC 9106's second recommended option: 3 passes, 64 MiB, 4 lanes, a random 16-byte salt."""
    return PasswordHasher.from_parameters(RFC_9106_LOW_MEMORY)


def hash_password(password: str, *, using: PasswordHasher | None = None) -> str:
    """The Argon2id hash of ``password``, as the accounts file keeps it. The password itself is never kept."""
    if not password or len(password) > MAX_PASSWORD:
        raise ValueError("a password of 1 to 1024 characters")
    return (using or hasher()).hash(password)


def needs_rehash(hashed: str) -> bool:
    """True when ``hashed`` was made with other parameters than today's (``config check`` reports it; the
    server never rewrites the file)."""
    try:
        return hasher().check_needs_rehash(hashed)
    except (Argon2Error, InvalidHashError):  # InvalidHashError is a ValueError
        return True


@dataclass(frozen=True)
class Identity:
    """Who signed in: never the password or its hash."""

    id: str
    name: str
    workspaces: tuple[str, ...]


class Authenticator(Protocol):
    def authenticate(self, username: str, password: str) -> Identity | None: ...


def _normal(username: str) -> str:
    return username.strip().lower()


class YamlAccounts:
    """The configuration's accounts as an ``Authenticator``. ``authenticate`` blocks for an Argon2id
    verification (a tenth of a second or more, on purpose); a server calls ``authenticate_async``."""

    WORKERS = 2

    def __init__(self, accounts: Mapping[str, Account], *, using: PasswordHasher | None = None) -> None:
        self._accounts = dict(accounts)
        self._hasher = using or hasher()
        # an unknown account is checked against this, with the same parameters, so it takes the same time
        self._dummy = self._hasher.hash(secrets.token_urlsafe(24))
        self._pool: ThreadPoolExecutor | None = None

    @classmethod
    def from_config(cls, config: HostedConfig) -> YamlAccounts:
        return cls(config.accounts)

    def knows(self, username: str) -> bool:
        """Whether an account of that id exists (for the log line only; never shown to the user)."""
        return _normal(username) in self._accounts

    def authenticate(self, username: str, password: str) -> Identity | None:
        account = self._accounts.get(_normal(username)) if len(username) <= MAX_USERNAME else None
        usable = account is not None and account.can_sign_in and account.password.startswith("$argon2id$")
        acceptable = 0 < len(password) <= MAX_PASSWORD
        try:
            self._hasher.verify(account.password if usable else self._dummy,  # type: ignore[union-attr]
                                password[:MAX_PASSWORD] if password else " ")
            matched = True
        except (Argon2Error, InvalidHashError):  # InvalidHashError is a ValueError
            matched = False
        if not (usable and acceptable and matched):
            return None
        return Identity(account.id, account.name, account.workspaces)  # type: ignore[union-attr]

    async def authenticate_async(self, username: str, password: str) -> Identity | None:
        """``authenticate`` in one of ``WORKERS`` threads: more sign-ins at once wait their turn."""
        if self._pool is None:
            self._pool = ThreadPoolExecutor(self.WORKERS, thread_name_prefix="turboframe-auth")
        return await asyncio.get_running_loop().run_in_executor(self._pool, self.authenticate, username, password)

    def close(self) -> None:
        if self._pool is not None:
            self._pool.shutdown(wait=False, cancel_futures=True)
            self._pool = None


class LoginThrottle:
    """Failed sign-ins per account and per client address. ``allowed()`` before checking a password;
    ``failed()`` after a failure (the seconds to wait before answering); ``succeeded()`` after a sign-in. Keeps
    at most ``MAX_KEYS`` keys, the oldest dropped first, so made-up user names cannot fill memory."""

    MAX_KEYS = 10_000
    DELAY_STEP = 0.25
    DELAY_MAX = 2.0

    def __init__(self, policy: LoginPolicy, *, clock: Callable[[], float] = time.monotonic) -> None:
        self.policy = policy
        self._clock = clock
        self._failures: OrderedDict[str, list[float]] = OrderedDict()
        self._locked: dict[str, float] = {}

    @staticmethod
    def _keys(username: str, address: str) -> tuple[str, str]:
        return f"account:{_normal(username)[:MAX_USERNAME]}", f"address:{address}"

    def _recent(self, key: str, now: float) -> list[float]:
        times = [t for t in self._failures.get(key, ()) if now - t < self.policy.window]
        if times:
            self._failures[key] = times
        else:
            self._failures.pop(key, None)
        return times

    def allowed(self, username: str, address: str) -> bool:
        now = self._clock()
        for key in self._keys(username, address):
            until = self._locked.get(key)
            if until is not None:
                if now < until:
                    return False
                del self._locked[key]
        return True

    def failed(self, username: str, address: str) -> float:
        now = self._clock()
        worst = 0
        for key in self._keys(username, address):
            times = self._recent(key, now) + [now]
            self._failures[key] = times
            self._failures.move_to_end(key)
            if len(times) >= self.policy.attempts:
                self._locked[key] = now + self.policy.lockout
            worst = max(worst, len(times))
        while len(self._failures) > self.MAX_KEYS:
            self._failures.popitem(last=False)
        if len(self._locked) > self.MAX_KEYS:
            for key in [k for k, until in self._locked.items() if until <= now]:
                del self._locked[key]
        return min(self.DELAY_STEP * worst, self.DELAY_MAX)

    def succeeded(self, username: str, address: str) -> None:
        """A sign-in clears its account's failures; the address keeps its own (one's own account does not
        reset an address that is guessing others')."""
        self._failures.pop(self._keys(username, address)[0], None)


def client_address(peer: str, forwarded_for: str | None = None, *, behind_proxy: bool = False) -> str:
    """The address the throttle counts: the peer's, or behind a proxy on loopback (``server.behind_proxy``)
    the last entry of ``X-Forwarded-For``, the one the proxy added. Anything that is not an IP address is
    ignored, so a header cannot name a key of its own."""
    if behind_proxy and forwarded_for and is_loopback(peer):
        last = forwarded_for.rsplit(",", 1)[-1].strip()
        try:
            return str(ipaddress.ip_address(last))
        except ValueError:
            pass
    return peer


async def sign_in(accounts: YamlAccounts, throttle: LoginThrottle, username: str, password: str,
                  address: str) -> Identity | None:
    """A sign-in from ``address``: refused while the account or the address is locked, else the password
    checked, a failure delayed and counted. ``None`` means ``WRONG`` to the user, whatever happened. Logs one
    line: the account id (only if it exists, so a password typed as a user name is never logged), the address
    and the result."""
    known = _normal(username) if accounts.knows(username) else "-"
    if not throttle.allowed(username, address):
        await asyncio.sleep(throttle.DELAY_MAX)
        LOG.info("sign-in account=%s address=%s result=locked", known, address)
        return None
    identity = await accounts.authenticate_async(username, password)
    if identity is None:
        await asyncio.sleep(throttle.failed(username, address))
        LOG.info("sign-in account=%s address=%s result=refused", known, address)
        return None
    throttle.succeeded(username, address)
    LOG.info("sign-in account=%s address=%s result=ok", identity.id, address)
    return identity
