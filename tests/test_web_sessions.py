# SPDX-License-Identifier: GPL-3.0-or-later
"""turboframe.web.sessions: sign-ins, sessions, limits, ends and reconnection with a fake clock, without HTTP or
processes (docs/multiuser-web.md, 6.3, 6.4, 7.1 and 14)."""

from __future__ import annotations

import pytest

pytest.importorskip("ruamel.yaml")

from turboframe.hosting import Identity  # noqa: E402
from turboframe.web.config import SessionPolicy  # noqa: E402
from turboframe.web.sessions import (  # noqa: E402
    LOGIN_IDLE, NOTICE_BEFORE, TICKET_LIFE, Ended, LoginEnded, Notice, Refused, SessionManager,
)

ANA = Identity("ana", "Ana", ("docs", "notes"))
BEA = Identity("bea", "Bea", ("docs",))


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


@pytest.fixture
def clock():
    return Clock()


def manager(clock, **policy) -> SessionManager:
    values = {"max_total": 4, "max_per_user": 2, "max_login": 2, "idle": 600.0, "lifetime": 3600.0,
              "reconnect_grace": 60.0, **policy}
    return SessionManager(SessionPolicy(**values), clock=clock, wall=lambda: 1_700_000_000.0 + clock.now)


def signed_in(m: SessionManager, who: Identity = ANA, workspace: str = "docs"):
    login = m.open_login()
    ident, sign_in = m.redeem(m.issue_ticket(login, who, workspace))
    return ident, sign_in


def test_login_contexts_are_bounded_and_end_when_idle(clock):
    m = manager(clock)
    first, second = m.open_login(), m.open_login()
    with pytest.raises(Refused) as refused:
        m.open_login()
    assert refused.value.code == "busy"
    clock.advance(LOGIN_IDLE - 1)
    m.login_input(second)
    clock.advance(1)
    assert m.tick() == [LoginEnded(first, "idle")]
    assert m.logins == 1
    m.close_login(second)
    assert m.logins == 0 and m.open_login()


def test_a_ticket_is_used_once_and_expires(clock):
    m = manager(clock)
    login = m.open_login()
    ticket = m.issue_ticket(login, ANA, "notes")
    assert m.logins == 0  # the login context ended with the sign-in
    ident, sign_in = m.redeem(ticket)
    assert sign_in.identity == ANA and sign_in.workspace == "notes"
    assert m.sign_in(ident) is sign_in
    assert m.redeem(ticket) is None
    late = m.issue_ticket(m.open_login(), ANA, "docs")
    clock.advance(TICKET_LIFE)
    assert m.redeem(late) is None
    assert m.redeem("made up") is None and m.sign_in("made up") is None and m.sign_in(None) is None


def test_a_ticket_needs_an_open_login_context_and_one_of_the_accounts_workspaces(clock):
    m = manager(clock)
    with pytest.raises(KeyError):
        m.issue_ticket("never opened", ANA, "docs")
    with pytest.raises(ValueError):
        m.issue_ticket(m.open_login(), BEA, "notes")


def test_every_sign_in_gets_a_new_id_and_only_digests_are_kept(clock):
    m = manager(clock)
    first, _ = signed_in(m)
    second, _ = signed_in(m)
    assert first != second
    assert all(first.encode() not in key and second.encode() not in key for key in m._sign_ins)


def test_limits_per_account_and_on_the_server(clock):
    m = manager(clock, max_total=3, max_per_user=2)
    _, ana = signed_in(m)
    m.attach(ana)
    m.attach(ana)
    with pytest.raises(Refused) as refused:
        m.attach(ana)
    assert refused.value.code == "user"
    _, other = signed_in(m)  # the same account in another browser shares the account's limit
    with pytest.raises(Refused):
        m.attach(other)
    _, bea = signed_in(m, BEA)
    m.attach(bea)
    _, bea2 = signed_in(m, BEA)
    with pytest.raises(Refused) as refused:
        m.attach(bea2)
    assert refused.value.code == "full"


def test_a_tab_takes_back_only_its_own_detached_session(clock):
    m = manager(clock)
    _, ana = signed_in(m)
    session, new = m.attach(ana)
    assert new
    again, new = m.attach(ana, session.id)  # attached: never taken over (a duplicated tab)
    assert new and again is not session
    m.detach(session)
    back, new = m.attach(ana, session.id)
    assert back is session and not new and session.attached


def test_another_sign_in_cannot_take_a_session(clock):
    m = manager(clock)
    _, ana = signed_in(m)
    _, bea = signed_in(m, BEA)
    session, _ = m.attach(ana)
    m.detach(session)
    stolen, new = m.attach(bea, session.id)
    assert new and stolen is not session and not session.attached


def test_a_closed_tab_ends_after_the_grace_and_says_when_it_holds_the_limit(clock):
    m = manager(clock, max_per_user=1)
    _, ana = signed_in(m)
    session, _ = m.attach(ana)
    m.detach(session)
    clock.advance(20)
    with pytest.raises(Refused) as refused:
        m.attach(ana)  # a new tab, while the closed one waits
    assert refused.value.code == "ending" and "40 seconds" in str(refused.value)
    clock.advance(40)
    assert m.tick() == [Ended(session, "grace")]
    assert m.attach(ana)[1]


def test_idle_ends_the_sign_in_and_input_from_any_tab_keeps_it(clock):
    m = manager(clock)
    ident, ana = signed_in(m)
    one, _ = m.attach(ana)
    two, _ = m.attach(ana)
    clock.advance(500)
    m.input(two)
    clock.advance(500)
    assert m.tick() == []
    clock.advance(100)
    assert {(e.session.id, e.reason) for e in m.tick()} == {(one.id, "idle"), (two.id, "idle")}
    assert m.sign_in(ident) is None


def test_lifetime_ends_it_whatever_the_activity_after_one_notice_per_tab(clock):
    m = manager(clock)
    ident, ana = signed_in(m)
    one, _ = m.attach(ana)
    clock.advance(3600 - NOTICE_BEFORE - 1)
    m.input(one)
    assert m.tick() == []
    clock.advance(1)
    notices = m.tick()
    assert notices == [Notice(one, 1_700_000_000.0 + 1000.0 + 3600)]
    assert m.tick() == []  # once
    late, _ = m.attach(ana)  # a tab opened in the last minutes is told too
    assert m.tick() == [Notice(late, notices[0].ends_wall)]
    for _ in range(3):
        clock.advance(100)
        m.input(one)
    assert {e.reason for e in m.tick()} == {"lifetime"}
    assert m.sign_in(ident) is None


def test_logout_ends_every_tab_of_the_sign_in_only(clock):
    m = manager(clock, max_per_user=3)
    ident, ana = signed_in(m)
    _, elsewhere = signed_in(m)  # the same account, another browser
    tabs = [m.attach(ana)[0], m.attach(ana)[0]]
    m.detach(tabs[1])
    kept, _ = m.attach(elsewhere)
    ended = m.logout(ana)
    assert [e.session for e in ended] == tabs and {e.reason for e in ended} == {"logout"}
    assert m.sign_in(ident) is None and m.sessions() == [kept]


def test_revocation(clock):
    m = manager(clock)
    _, ana = signed_in(m)
    _, bea = signed_in(m, BEA)
    a, _ = m.attach(ana)
    b, _ = m.attach(bea)
    assert m.revoke("ana") == [Ended(a, "revoked")]
    assert m.revoke() == [Ended(b, "revoked")]
    assert m.sessions() == []


def test_a_session_that_ended_by_itself_frees_its_place(clock):
    m = manager(clock, max_per_user=1)
    _, ana = signed_in(m)
    session, _ = m.attach(ana)
    m.end_session(session)
    assert m.attach(ana)[1]
