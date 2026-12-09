# SPDX-License-Identifier: GPL-3.0-or-later
"""turboframe.web.config: the hosted mode's YAML file, read and checked whole (docs/multiuser-web.md, 4.2)."""

from __future__ import annotations

import os
import sys
import textwrap
from pathlib import Path

import pytest

pytest.importorskip("ruamel.yaml")

from turboframe.isolation import Limits  # noqa: E402
from turboframe.web.config import (  # noqa: E402
    ConfigError, HostedConfig, cookie_name, file_problems, load, parse_duration,
)

HASH = "$argon2id$v=19$m=65536,t=3,p=4$c2FsdHNhbHQ$aGFzaGhhc2hoYXNo"
POSIX = os.name == "posix"


def write(path: Path, text: str) -> Path:
    path.write_text(textwrap.dedent(text), encoding="utf-8")
    if POSIX:
        path.chmod(0o600)
    return path


@pytest.fixture
def place(tmp_path):
    """A folder with a workspace root and a state folder; ``make(server=..., extra=...)`` writes a configuration."""
    (tmp_path / "docs").mkdir()
    (tmp_path / "state").mkdir()

    def make(*, server: str | None = None, body: str | None = None, accounts: str | None = None,
             name: str = "web.yaml") -> Path:
        server = server if server is not None else f"""
            server:
              listen: "127.0.0.1:8000"
              public_url: "http://127.0.0.1:8000"
              state: {tmp_path / 'state'}
            """
        body = body if body is not None else f"""
            workspaces:
              - id: docs
                root: {tmp_path / 'docs'}
            """
        accounts = accounts if accounts is not None else f"""
            accounts:
              - id: ana
                name: Ana
                password: "{HASH}"
                workspaces: [docs]
            """
        return write(tmp_path / name, "version: 1\n" + textwrap.dedent(server) + textwrap.dedent(body)
                     + textwrap.dedent(accounts))

    make.root = tmp_path
    return make


def problems(path: Path) -> list[str]:
    with pytest.raises(ConfigError) as caught:
        load(path)
    return [str(p) for p in caught.value.problems]


def test_a_good_file_loads_with_its_defaults(place):
    config = load(place())
    assert isinstance(config, HostedConfig)
    assert (config.server.host, config.server.port, config.server.secure) == ("127.0.0.1", 8000, False)
    assert config.sessions.max_per_user == 3 and config.sessions.idle == 1800.0
    assert config.login.attempts == 5
    assert config.execution.programs_allowed is False
    assert config.workspaces["docs"].hard_links == "refuse"
    ana = config.accounts["ana"]
    assert ana.workspaces == ("docs",) and ana.can_sign_in
    assert HASH not in repr(ana)
    assert config.warnings == ()


def test_unknown_and_twice_given_keys_are_errors(place, tmp_path):
    path = place(body=f"""
        workspaces:
          - id: docs
            root: {tmp_path / 'docs'}
            colour: blue
        sesions: {{}}
        """)
    found = problems(path)
    assert "workspaces[0].colour: unknown key" in found
    assert "sesions: unknown key" in found
    twice = write(tmp_path / "twice.yaml", "version: 1\nversion: 1\n")
    assert "not valid YAML" in problems(twice)[0]


def test_no_python_objects_are_built(tmp_path):
    path = write(tmp_path / "evil.yaml", "version: !!python/object/apply:os.system ['true']\n")
    assert "not valid YAML" in problems(path)[0]


def test_every_problem_is_reported_with_its_key_and_never_a_hash(place, tmp_path):
    path = place(server=f"""
        server:
          listen: "127.0.0.1:99999"
          public_url: "ftp://x"
          state: relative/state
        sessions:
          max_total: 2
          max_per_user: 5
          idle: soon
        """, accounts="""
        accounts:
          - id: Ana
            password: "secret-in-clear"
            workspaces: [nowhere]
        """)
    found = problems(path)
    assert any(p.startswith("server.listen:") for p in found)
    assert any(p.startswith("server.public_url:") for p in found)
    assert "server.state: must be an absolute path" in found
    assert "sessions.max_per_user: more than max_total" in found
    assert any(p.startswith("sessions.idle: must be a duration") for p in found)
    assert any(p.startswith("accounts[0].id:") for p in found)
    assert any(p.startswith("accounts[0].password: not an Argon2id hash") for p in found)
    assert "accounts[0].workspaces: no workspace nowhere" in found
    assert not any("secret-in-clear" in p for p in found)


def test_a_network_address_needs_tls_or_a_proxy(place, tmp_path):
    bare = place(server=f"""
        server:
          listen: "0.0.0.0:8443"
          public_url: "https://apps.example.org"
          state: {tmp_path / 'state'}
        """)
    found = problems(bare)
    assert any(p.startswith("server.listen: a network address needs tls") for p in found)
    proxy = place(server=f"""
        server:
          listen: "0.0.0.0:8000"
          public_url: "http://apps.example.org"
          behind_proxy: true
          state: {tmp_path / 'state'}
        """)
    found = problems(proxy)
    assert any(p.startswith("server.listen: behind a proxy") for p in found)
    assert any(p.startswith("server.public_url: must be https") for p in found)
    good = place(server=f"""
        server:
          listen: "127.0.0.1:8000"
          public_url: "https://Apps.Example.org/"
          behind_proxy: true
          state: {tmp_path / 'state'}
        """)
    config = load(good)
    assert config.server.public_url == "https://apps.example.org" and config.server.secure


def test_tls_files_must_be_readable_and_not_with_a_proxy(place, tmp_path):
    path = place(server=f"""
        server:
          listen: "0.0.0.0:8443"
          public_url: "https://apps.example.org:8443"
          tls: {{certificate: {tmp_path / 'missing.pem'}, key: {tmp_path / 'missing.key'}}}
          behind_proxy: true
          state: {tmp_path / 'state'}
        """)
    found = problems(path)
    assert "server.tls.certificate: not a readable file" in found
    assert "server.tls.key: not a readable file" in found
    assert "server.tls: give tls or behind_proxy, not both" in found


def test_public_url_has_no_path_nor_credentials(place, tmp_path):
    for url in ("http://127.0.0.1:8000/editor", "http://user:pw@127.0.0.1:8000", "http://127.0.0.1:8000/?a=1",
                "http://apps.example.org"):
        path = place(server=f"""
            server:
              public_url: "{url}"
              state: {tmp_path / 'state'}
            """)
        assert any(p.startswith("server.public_url:") for p in problems(path)), url


def test_workspaces_ids_roots_and_nesting(place, tmp_path):
    (tmp_path / "docs" / "inner").mkdir()
    path = place(body=f"""
        workspaces:
          - id: docs
            root: {tmp_path / 'docs'}
          - id: docs
            root: {tmp_path / 'docs'}
          - id: inner
            root: {tmp_path / 'docs' / 'inner'}
          - id: gone
            root: {tmp_path / 'gone'}
          - id: Bad Id
            root: {tmp_path / 'docs'}
        """)
    found = problems(path)
    assert "workspaces[1].id: given twice" in found
    assert "workspaces.inner.root: inside the root of workspace docs" in found
    assert "workspaces[3].root: not an existing folder" in found
    assert any(p.startswith("workspaces[4].id:") for p in found)


def test_the_state_and_the_configuration_stay_out_of_the_roots(place, tmp_path):
    path = place(server=f"""
        server:
          public_url: "http://127.0.0.1:8000"
          state: {tmp_path / 'docs' / 'state'}
        """)
    assert "server.state: inside the root of workspace docs" in problems(path)
    inside = place(body=f"""
        workspaces:
          - id: all
            root: {tmp_path}
        """, accounts=f"""
        accounts:
          - id: ana
            password: "{HASH}"
            workspaces: [all]
        """)
    found = problems(inside)
    assert "workspaces.all.root: holds the configuration file" in found
    assert "workspaces.all.root: inside the state folder" not in found
    assert "server.state: inside the root of workspace all" in found


def test_accounts_in_a_second_file(place, tmp_path):
    write(tmp_path / "accounts.yaml", f"""
        version: 1
        accounts:
          - id: ana
            password: "{HASH}"
            workspaces: [docs]
          - id: bob
            password: "{HASH}"
            enabled: false
            workspaces: [docs]
          - id: eve
            password: "{HASH}"
        """)
    config = load(place(accounts="accounts_file: accounts.yaml\n"))
    assert config.accounts_path == tmp_path / "accounts.yaml"
    assert sorted(config.accounts) == ["ana", "bob", "eve"]
    assert [str(w) for w in config.warnings] == ["accounts_file.accounts[1]: bob is disabled",
                                                 "accounts_file.accounts[2]: eve has no workspace and cannot sign in"]
    both = place(accounts="accounts_file: accounts.yaml\naccounts: []\n")
    assert "accounts_file: give accounts or accounts_file, not both" in problems(both)
    none = place(accounts="")
    assert any(p.startswith("accounts: no accounts") for p in problems(none))


def test_programs_need_an_isolation_backend(place, tmp_path):
    path = place(body=f"""
        execution:
          programs: allow
        workspaces:
          - id: docs
            root: {tmp_path / 'docs'}
        """)
    assert any(p.startswith("execution.programs: allow needs an isolation backend") for p in problems(path))
    other = place(body=f"""
        execution:
          isolation: {"appcontainer" if sys.platform.startswith("linux") else "bubblewrap"}
        workspaces:
          - id: docs
            root: {tmp_path / 'docs'}
        """)
    assert any(p.startswith("execution.isolation: ") and "is for" in p for p in problems(other))
    loose = place(body=f"""
        execution:
          network: host
        workspaces:
          - id: docs
            root: {tmp_path / 'docs'}
        """)
    assert any("need an isolation backend" in p for p in problems(loose))


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="bubblewrap is the Linux backend")
def test_the_execution_section_with_bubblewrap(place, tmp_path):
    (tmp_path / "tools").mkdir()
    path = place(body=f"""
        execution:
          isolation: bubblewrap
          programs: allow
          network: host
          limits: {{memory: 2g, open_files: 1024, file_size: 512m}}
          ro_paths: [{tmp_path / 'tools'}]
        workspaces:
          - id: docs
            root: {tmp_path / 'docs'}
        """)
    execution = load(path).execution
    assert (execution.isolation, execution.programs_allowed, execution.network) == ("bubblewrap", True, "host")
    assert execution.limits == Limits(memory=2 << 30, open_files=1024, file_size=512 << 20)
    assert execution.ro_paths == (tmp_path / "tools",) and execution.rw_paths == ()
    bad = place(body=f"""
        execution:
          isolation: bubblewrap
          limits: {{memory: lots}}
          ro_paths: [relative/path, {tmp_path / 'missing'}]
        workspaces:
          - id: docs
            root: {tmp_path / 'docs'}
        """)
    found = problems(bad)
    assert any(p.startswith("execution.limits.memory: not a size") for p in found)
    assert any("not an absolute path" in p for p in found) and any("does not exist" in p for p in found)


@pytest.mark.skipif(not POSIX, reason="POSIX permissions")
def test_a_file_with_hashes_others_can_read_is_refused(place):
    path = place()
    path.chmod(0o644)
    assert any("chmod 600" in p for p in problems(path))
    path.chmod(0o600)
    assert file_problems(path) == []


def test_durations():
    assert [parse_duration(v) for v in ("90s", "30m", "12h", "7d", 45)] == [90, 1800, 43200, 604800, 45]
    for bad in ("", "10", "5w", "-1m", 0, True, "m"):
        with pytest.raises(ValueError):
            parse_duration(bad)


def test_the_cookie_is_host_only_and_differs_per_application():
    a, b = cookie_name("https://editor.example.org"), cookie_name("https://notes.example.org")
    assert a.startswith("__Host-turboframe_") and b.startswith("__Host-turboframe_") and a != b
    assert cookie_name("https://apps.example.org:8443") != cookie_name("https://apps.example.org:9443")
    assert cookie_name("http://127.0.0.1:8000").startswith("turboframe_")


def test_the_local_web_mode_still_refuses_a_network_address():
    from turboframe.web import WebUsageError, parse_address

    with pytest.raises(WebUsageError):
        parse_address("0.0.0.0:8000")
    assert parse_address("0.0.0.0:8443", loopback_only=False) == ("0.0.0.0", 8443)



def test_min_password_is_8_or_more(place):
    path = place()
    assert load(path).login.min_password == 8
    path.write_text(path.read_text(encoding="utf-8") + "login:\n  min_password: 4\n", encoding="utf-8")
    with pytest.raises(ConfigError, match="login.min_password"):
        load(path)


def test_pending_texts_are_read_instead_of_the_files(place):
    path = place()
    text = path.read_text(encoding="utf-8")
    assert load(path, pending={path: text.replace("name: Ana", "name: Ana Pérez")}).accounts["ana"].name == "Ana Pérez"
    assert load(path).accounts["ana"].name == "Ana"
