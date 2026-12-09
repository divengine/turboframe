# SPDX-License-Identifier: GPL-3.0-or-later
"""turboframe.web.auth: Argon2id accounts, the same answer for every failure, the throttle, the client address
and the log line (docs/multiuser-web.md, 5)."""

from __future__ import annotations

import asyncio
import logging
import threading
import time

import pytest

pytest.importorskip("argon2")

from argon2 import PasswordHasher  # noqa: E402

from turboframe.web import auth  # noqa: E402
from turboframe.web.auth import (  # noqa: E402
    Identity, LoginThrottle, YamlAccounts, client_address, hash_password, needs_rehash, sign_in,
)
from turboframe.web.config import Account, LoginPolicy  # noqa: E402

CHEAP = PasswordHasher(time_cost=1, memory_cost=8, parallelism=1)  # the tests' hashes: fast, still Argon2id


class Counting(PasswordHasher):
    def __init__(self) -> None:
        super().__init__(time_cost=1, memory_cost=8, parallelism=1)
        self.verified = 0

    def verify(self, hash, password):  # noqa: A002
        self.verified += 1
        return super().verify(hash, password)


def accounts(using=CHEAP) -> dict[str, Account]:
    return {
        "ana": Account("ana", "Ana", CHEAP.hash("correct horse"), True, ("docs",)),
        "off": Account("off", "Off", CHEAP.hash("correct horse"), False, ("docs",)),
        "lost": Account("lost", "Lost", CHEAP.hash("correct horse"), True, ()),
        "torn": Account("torn", "Torn", "$argon2id$v=19$m=8,t=1,p=1$broken", True, ("docs",)),
    }


def test_the_real_hash_is_argon2id_with_rfc_9106_parameters():
    hashed = hash_password("correct horse")
    assert hashed.startswith("$argon2id$v=19$m=65536,t=3,p=4$")
    assert "correct horse" not in hashed and hashed != hash_password("correct horse")  # salted
    assert PasswordHasher().verify(hashed, "correct horse")
    assert not needs_rehash(hashed)
    assert needs_rehash(CHEAP.hash("x")) and needs_rehash("not a hash")
    for bad in ("", "x" * 1025):
        with pytest.raises(ValueError):
            hash_password(bad)


def test_only_a_usable_account_with_its_password_signs_in():
    yaml = YamlAccounts(accounts(), using=CHEAP)
    assert yaml.authenticate("ana", "correct horse") == Identity("ana", "Ana", ("docs",))
    assert yaml.authenticate("  ANA ", "correct horse") == Identity("ana", "Ana", ("docs",))
    for username, password in (("ana", "wrong"), ("ana", ""), ("ana", "correct horse" + "x" * 1024),
                               ("nobody", "correct horse"), ("off", "correct horse"), ("lost", "correct horse"),
                               ("torn", "correct horse"), ("a" * 65, "correct horse")):
        assert yaml.authenticate(username, password) is None, username


def test_every_failure_costs_one_verification():
    """An unknown or disabled account is verified against the dummy hash: no shortcut tells it apart."""
    counting = Counting()
    yaml = YamlAccounts(accounts(), using=counting)
    for username, password in (("ana", "wrong"), ("nobody", "x"), ("off", "correct horse"), ("lost", "x"),
                               ("ana", ""), ("a" * 100, "x")):
        before = counting.verified
        assert yaml.authenticate(username, password) is None
        assert counting.verified == before + 1, username


def test_the_identity_and_the_accounts_never_show_a_hash():
    yaml = YamlAccounts(accounts(), using=CHEAP)
    identity = yaml.authenticate("ana", "correct horse")
    assert "$argon2" not in repr(identity) and "$argon2" not in repr(accounts()["ana"])


async def test_at_most_two_verifications_run_at_once():
    yaml = YamlAccounts(accounts(), using=CHEAP)
    running, peak, lock = 0, 0, threading.Lock()

    def slow(username, password):
        nonlocal running, peak
        with lock:
            running += 1
            peak = max(peak, running)
        time.sleep(0.05)
        with lock:
            running -= 1
        return None

    yaml.authenticate = slow  # type: ignore[method-assign]
    await asyncio.gather(*(yaml.authenticate_async("ana", "x") for _ in range(6)))
    yaml.close()
    assert peak == YamlAccounts.WORKERS == 2


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def test_the_throttle_locks_an_account_and_lets_it_go():
    clock = Clock()
    throttle = LoginThrottle(LoginPolicy(attempts=3, window=60.0, lockout=300.0), clock=clock)
    delays = [throttle.failed("ana", f"10.0.0.{n}") for n in range(3)]  # three addresses, one account
    assert delays == sorted(delays) and delays[-1] <= LoginThrottle.DELAY_MAX
    assert not throttle.allowed("ana", "10.0.0.99") and not throttle.allowed(" ANA", "10.0.0.98")
    assert throttle.allowed("bob", "10.0.0.97")
    clock.now += 301
    assert throttle.allowed("ana", "10.0.0.99")


def test_the_throttle_locks_an_address_guessing_accounts():
    clock = Clock()
    throttle = LoginThrottle(LoginPolicy(attempts=3, window=60.0, lockout=300.0), clock=clock)
    for name in ("a", "b", "c"):
        throttle.failed(name, "192.0.2.7")
    assert not throttle.allowed("zed", "192.0.2.7") and throttle.allowed("zed", "192.0.2.8")
    throttle.succeeded("zed", "192.0.2.7")  # an own sign-in does not unlock the address
    assert not throttle.allowed("zed", "192.0.2.7")


def test_old_failures_leave_the_window_and_success_clears_the_account():
    clock = Clock()
    throttle = LoginThrottle(LoginPolicy(attempts=3, window=60.0, lockout=300.0), clock=clock)
    throttle.failed("ana", "10.0.0.1")
    throttle.failed("ana", "10.0.0.2")
    clock.now += 61
    throttle.failed("ana", "10.0.0.3")
    assert throttle.allowed("ana", "10.0.0.4")
    throttle.failed("ana", "10.0.0.5")
    throttle.succeeded("ana", "10.0.0.5")
    throttle.failed("ana", "10.0.0.6")
    assert throttle.allowed("ana", "10.0.0.7")


def test_made_up_names_cannot_fill_memory(monkeypatch):
    monkeypatch.setattr(LoginThrottle, "MAX_KEYS", 50)
    throttle = LoginThrottle(LoginPolicy(attempts=100, window=60.0, lockout=60.0), clock=Clock())
    for n in range(500):
        throttle.failed(f"user{n}", "10.0.0.1")
    assert len(throttle._failures) <= 50


def test_the_client_address():
    assert client_address("203.0.113.5") == "203.0.113.5"
    assert client_address("203.0.113.5", "198.51.100.1", behind_proxy=True) == "203.0.113.5"  # not from loopback
    assert client_address("127.0.0.1", "198.51.100.9, 198.51.100.1", behind_proxy=True) == "198.51.100.1"
    assert client_address("127.0.0.1", "198.51.100.1", behind_proxy=False) == "127.0.0.1"
    assert client_address("127.0.0.1", "account:ana", behind_proxy=True) == "127.0.0.1"  # not an address
    assert client_address("::1", "2001:db8::1", behind_proxy=True) == "2001:db8::1"


async def test_a_sign_in_logs_one_line_without_secrets(caplog, monkeypatch):
    monkeypatch.setattr(LoginThrottle, "DELAY_MAX", 0.0)
    monkeypatch.setattr(LoginThrottle, "DELAY_STEP", 0.0)
    yaml = YamlAccounts(accounts(), using=CHEAP)
    throttle = LoginThrottle(LoginPolicy(attempts=2, window=60.0, lockout=60.0), clock=Clock())
    caplog.set_level(logging.INFO, logger="turboframe.web.auth")
    assert await sign_in(yaml, throttle, "ana", "correct horse", "10.0.0.1") == Identity("ana", "Ana", ("docs",))
    assert await sign_in(yaml, throttle, "my secret password", "oops", "10.0.0.1") is None
    assert await sign_in(yaml, throttle, "ana", "wrong", "10.0.0.2") is None
    assert await sign_in(yaml, throttle, "ana", "wrong", "10.0.0.2") is None
    assert await sign_in(yaml, throttle, "ana", "correct horse", "10.0.0.3") is None  # locked: same answer
    yaml.close()
    lines = [r.getMessage() for r in caplog.records]
    assert lines[0] == "sign-in account=ana address=10.0.0.1 result=ok"
    assert lines[1] == "sign-in account=- address=10.0.0.1 result=refused"
    assert lines[-1] == "sign-in account=ana address=10.0.0.3 result=locked"
    text = "\n".join(lines)
    assert "secret" not in text and "horse" not in text and "wrong" not in text and "$argon2" not in text


def test_the_answer_is_one_message():
    assert auth.WRONG == "Wrong user name or password."
