# SPDX-License-Identifier: GPL-3.0-or-later
"""The hosted web mode's configuration: one YAML file, read and checked whole (the ``hosted`` extra: ruamel.yaml).

``load(path)`` reads the file the administrator wrote (docs/multiuser-web.md, 4) and returns a ``HostedConfig``,
or raises ``ConfigError`` with every problem found, each naming its key (``accounts[2].workspaces``) and never a
password hash. Nothing is started, bound or created: the server and ``turboframe web config check`` call it first
and stop on an error.

- The parser is ruamel.yaml in safe mode (no tags, no Python objects); a key given twice is an error, and so is a
  key this version does not know, so a misspelt option is not ignored.
- Accounts are in the file (``accounts:``) or in a second file it names (``accounts_file:``), not both. The file
  that holds the hashes must not be writable by anyone but its owner nor readable by others, and must belong to
  the user reading it or to root (POSIX); on Windows its access list is the tool's to set.
- An account that cannot sign in (disabled, or without a workspace) is a warning, not an error.
"""

from __future__ import annotations

import hashlib
import os
import re
import stat
import sys
from dataclasses import dataclass, field
from pathlib import Path
from collections.abc import Mapping
from typing import Any
from urllib.parse import urlsplit

from ruamel.yaml import YAML
from ruamel.yaml.error import YAMLError

from turboframe import isolation
from turboframe.i18n import _
from turboframe.isolation import Limits
from turboframe.web import DEFAULT_HOST, DEFAULT_PORT, WebUsageError, is_loopback, parse_address, parse_res

__all__ = ["Account", "ConfigError", "ExecutionPolicy", "HostedConfig", "LoginPolicy", "Problem", "ServerConfig",
           "SessionPolicy", "Workspace", "cookie_name", "file_problems", "load", "parse_duration"]

VERSION = 1
ID = re.compile(r"^[a-z0-9][a-z0-9._-]{0,63}$")
DURATION = re.compile(r"^(\d+)\s*(s|m|h|d)$")
UNITS = {"s": 1, "m": 60, "h": 3600, "d": 86400}
HASH_PREFIX = "$argon2id$"


@dataclass(frozen=True)
class Problem:
    """One thing wrong (or, as a warning, worth knowing) in the configuration: where, and what."""

    key: str
    message: str

    def __str__(self) -> str:
        return f"{self.key}: {self.message}" if self.key else self.message


class ConfigError(ValueError):
    """The configuration cannot be used; ``problems`` says every reason found, each with its key."""

    def __init__(self, path: Path, problems: list[Problem]) -> None:
        self.path = path
        self.problems = list(problems)
        super().__init__("\n".join([str(path)] + [f"  {p}" for p in self.problems]))


@dataclass(frozen=True)
class ServerConfig:
    host: str
    port: int
    public_url: str
    certificate: Path | None = None
    key: Path | None = None
    behind_proxy: bool = False
    res: tuple[int, int] | None = None
    state: Path = Path()
    title: str | None = None
    theme: str | None = None

    @property
    def tls(self) -> bool:
        return self.certificate is not None

    @property
    def secure(self) -> bool:
        """Browsers reach it over HTTPS (its own TLS, or a proxy's)."""
        return self.public_url.startswith("https://")


@dataclass(frozen=True)
class SessionPolicy:
    max_total: int = 16
    max_per_user: int = 3
    max_login: int = 8
    idle: float = 30 * 60.0
    lifetime: float = 12 * 3600.0
    reconnect_grace: float = 120.0
    on_logout: str = "end"


@dataclass(frozen=True)
class LoginPolicy:
    attempts: int = 5
    window: float = 15 * 60.0
    lockout: float = 15 * 60.0
    min_password: int = 8  # characters; turboframe web asks for at least this many


@dataclass(frozen=True)
class ExecutionPolicy:
    """docs/multiuser-web.md, 9 and 11.8: the isolation backend (none, auto, bubblewrap, appcontainer), whether
    sessions may run programs, their network, limits and the administrator's extra paths."""

    isolation: str = "none"
    programs: str = "deny"
    network: str = "none"
    limits: Limits = Limits()
    ro_paths: tuple[Path, ...] = ()
    rw_paths: tuple[Path, ...] = ()

    @property
    def programs_allowed(self) -> bool:
        return self.programs == "allow"


@dataclass(frozen=True)
class Workspace:
    id: str
    root: Path
    title: str = ""
    hard_links: str = "refuse"
    cross_mounts: str = "refuse"


@dataclass(frozen=True)
class Account:
    id: str
    name: str
    password: str = field(repr=False)  # the Argon2id hash; never shown, never in a message
    enabled: bool = True
    workspaces: tuple[str, ...] = ()

    @property
    def can_sign_in(self) -> bool:
        return self.enabled and bool(self.workspaces)


@dataclass(frozen=True)
class HostedConfig:
    path: Path
    server: ServerConfig
    sessions: SessionPolicy
    login: LoginPolicy
    execution: ExecutionPolicy
    workspaces: dict[str, Workspace]
    accounts: dict[str, Account]
    accounts_path: Path  # the file that holds the hashes: this one, or accounts_file
    warnings: tuple[Problem, ...] = ()


def cookie_name(public_url: str) -> str:
    """The authentication cookie's name for an application served at ``public_url`` (docs/multiuser-web.md, 6.5):
    ``__Host-`` (host only, Secure, Path=/) over HTTPS, and 12 hex digits of the URL's SHA-256, so two
    applications on one host name but two ports do not overwrite each other's cookie."""
    digest = hashlib.sha256(public_url.encode("utf-8")).hexdigest()[:12]
    return f"__Host-turboframe_{digest}" if public_url.startswith("https://") else f"turboframe_{digest}"


def parse_duration(value: Any) -> float:
    """``90s``, ``30m``, ``12h``, ``7d``, or a number of seconds, as seconds (above zero); ``ValueError`` otherwise."""
    if isinstance(value, bool):
        raise ValueError(value)
    if isinstance(value, int | float):
        seconds = float(value)
    else:
        match = DURATION.match(str(value).strip())
        if match is None:
            raise ValueError(value)
        seconds = float(int(match.group(1)) * UNITS[match.group(2)])
    if seconds <= 0:
        raise ValueError(value)
    return seconds


def file_problems(path: Path) -> list[Problem]:
    """Why ``path`` (a file holding password hashes) is not protected enough: on POSIX, writable by group or
    others, readable by others, or owned by another user than the one reading it (root excepted). Empty when it is
    fine, and on Windows, where access lists are the tool's to set."""
    if os.name != "posix":
        return []
    try:
        info = path.stat()
    except OSError as exc:
        return [Problem("", _("{file}: cannot be read ({why})").format(file=path, why=exc.strerror or exc))]
    problems = []
    if info.st_mode & (stat.S_IWGRP | stat.S_IWOTH | stat.S_IROTH):
        problems.append(Problem("", _("{file}: holds password hashes and can be read or written by other users; "
                                      "chmod 600 it").format(file=path)))
    if info.st_uid not in (os.geteuid(), 0):
        problems.append(Problem("", _("{file}: holds password hashes and belongs to another user").format(file=path)))
    return problems


def _yaml() -> YAML:
    yaml = YAML(typ="safe", pure=True)
    yaml.allow_duplicate_keys = False
    return yaml


def _read(path: Path, problems: list[Problem], pending: Mapping[Path, str] | None = None) -> Any:
    try:
        text = pending[path] if pending and path in pending else path.read_text(encoding="utf-8")
    except OSError as exc:
        problems.append(Problem("", _("{file}: cannot be read ({why})").format(file=path, why=exc.strerror or exc)))
        return None
    except UnicodeDecodeError:
        problems.append(Problem("", _("{file}: not UTF-8 text").format(file=path)))
        return None
    try:
        return _yaml().load(text)
    except YAMLError as exc:
        mark = getattr(exc, "problem_mark", None)
        where = f" (line {mark.line + 1})" if mark is not None else ""
        problems.append(Problem("", _("{file}: not valid YAML{where}: {why}").format(
            file=path, where=where, why=getattr(exc, "problem", None) or type(exc).__name__)))
        return None


class _Reader:
    """Reads one mapping's values, recording a problem for each wrong one and for each key it does not know."""

    def __init__(self, data: Any, key: str, problems: list[Problem], known: tuple[str, ...]) -> None:
        self.key = key
        self.problems = problems
        if data is None:
            data = {}
        if not isinstance(data, dict):
            self.fail("", _("must be a mapping of keys and values"))
            data = {}
        self.data = data
        for name in data:
            if name not in known:
                self.fail(str(name), _("unknown key"))

    def where(self, name: str) -> str:
        return f"{self.key}.{name}" if self.key and name else (self.key or name)

    def fail(self, name: str, message: str) -> None:
        self.problems.append(Problem(self.where(name), message))

    def has(self, name: str) -> bool:
        return name in self.data

    def text(self, name: str, default: str | None = None, *, required: bool = False) -> str | None:
        value = self.data.get(name)
        if value is None:
            if required:
                self.fail(name, _("required"))
            return default
        if not isinstance(value, str) or not value.strip():
            self.fail(name, _("must be text"))
            return default
        return value.strip()

    def boolean(self, name: str, default: bool) -> bool:
        value = self.data.get(name, default)
        if not isinstance(value, bool):
            self.fail(name, _("must be true or false"))
            return default
        return value

    def integer(self, name: str, default: int, low: int, high: int) -> int:
        value = self.data.get(name, default)
        if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
            self.fail(name, _("must be a whole number from {low} to {high}").format(low=low, high=high))
            return default
        return value

    def duration(self, name: str, default: float) -> float:
        if name not in self.data:
            return default
        try:
            return parse_duration(self.data[name])
        except ValueError:
            self.fail(name, _("must be a duration: 90s, 30m, 12h or 7d"))
            return default

    def choice(self, name: str, default: str, choices: tuple[str, ...]) -> str:
        value = self.data.get(name, default)
        if value not in choices:
            self.fail(name, _("must be one of: {choices}").format(choices=", ".join(choices)))
            return default
        return value

    def path(self, name: str, *, required: bool = False) -> Path | None:
        value = self.text(name, required=required)
        if value is None:
            return None
        path = Path(value).expanduser()
        if not path.is_absolute():
            self.fail(name, _("must be an absolute path"))
            return None
        return path


def _execution(data: Any, problems: list[Problem]) -> ExecutionPolicy:
    """The ``execution`` section, checked alone: the values, the backend for this platform, the paths. The
    backend's trial is ``config check``'s and the server's start's (isolation.backend().check())."""
    e = _Reader(data, "execution", problems, ("isolation", "programs", "network", "limits", "ro_paths", "rw_paths"))
    name = e.choice("isolation", "none", ("none", "auto", *isolation.BACKENDS))
    programs = e.choice("programs", "deny", ("deny", "allow"))
    network = e.choice("network", "none", isolation.NETWORKS)
    limits = Limits()
    if e.has("limits"):
        lm = _Reader(e.data.get("limits"), "execution.limits", problems, ("memory", "open_files", "file_size"))
        sizes = {}
        for key in ("memory", "file_size"):
            if lm.has(key):
                try:
                    sizes[key] = isolation.parse_size(lm.data[key])
                except ValueError as error:
                    lm.fail(key, str(error))
        limits = Limits(memory=sizes.get("memory"), file_size=sizes.get("file_size"),
                        open_files=lm.integer("open_files", 0, 16, 1 << 20) if lm.has("open_files") else None)
    paths = {}
    for key in ("ro_paths", "rw_paths"):
        items = e.data.get(key, [])
        if not isinstance(items, list):
            e.fail(key, _("must be a list of folders"))
            items = []
        found = []
        for item in items:
            path = Path(str(item)).expanduser()
            if not path.is_absolute():
                e.fail(key, _("not an absolute path: {path}").format(path=item))
            elif not path.exists():
                e.fail(key, _("does not exist: {path}").format(path=item))
            else:
                found.append(path)
        paths[key] = tuple(found)
    policy = ExecutionPolicy(isolation=name, programs=programs, network=network, limits=limits, **paths)
    if name != "none":
        chosen = isolation.backend(name)
        if isinstance(chosen, isolation.Unsupported):
            e.fail("isolation", chosen.check().reason)
    elif network != "none" or paths["ro_paths"] or paths["rw_paths"] or limits != Limits():
        e.fail("isolation", _("network, limits and paths need an isolation backend"))
    if policy.programs_allowed and name == "none":
        e.fail("programs", _("allow needs an isolation backend; without one, programs are refused"))
    return policy


def _server(data: Any, problems: list[Problem]) -> ServerConfig:
    r = _Reader(data, "server", problems, ("listen", "public_url", "tls", "behind_proxy", "res", "state", "title",
                                           "theme"))
    host, port = DEFAULT_HOST, DEFAULT_PORT
    listen = r.text("listen")
    if listen is not None:
        try:
            host, port = parse_address(listen, loopback_only=False)
        except WebUsageError as exc:
            r.fail("listen", str(exc))
    behind_proxy = r.boolean("behind_proxy", False)
    certificate = key = None
    if r.has("tls"):
        t = _Reader(r.data["tls"], "server.tls", problems, ("certificate", "key"))
        certificate, key = t.path("certificate", required=True), t.path("key", required=True)
        for name, path in (("certificate", certificate), ("key", key)):
            if path is not None and not (path.is_file() and os.access(path, os.R_OK)):
                t.fail(name, _("not a readable file"))
        if behind_proxy:
            r.fail("tls", _("give tls or behind_proxy, not both"))
    public_url = r.text("public_url", required=True) or ""
    if public_url:
        public_url = _check_public_url(r, public_url, tls=r.has("tls"), behind_proxy=behind_proxy)
    if not is_loopback(host):
        if behind_proxy:
            r.fail("listen", _("behind a proxy, listen on this machine's loopback address only"))
        elif not r.has("tls"):
            r.fail("listen", _("a network address needs tls (or behind_proxy on loopback)"))
    res = None
    if r.has("res"):
        try:
            res = parse_res(str(r.data["res"]))
        except WebUsageError as exc:
            r.fail("res", str(exc))
    state = r.path("state", required=True)
    if state is not None and state.exists() and not state.is_dir():
        r.fail("state", _("not a folder"))
    return ServerConfig(host=host, port=port, public_url=public_url, certificate=certificate, key=key,
                        behind_proxy=behind_proxy, res=res, state=state or Path(), title=r.text("title"),
                        theme=r.text("theme"))


def _check_public_url(r: _Reader, url: str, *, tls: bool, behind_proxy: bool) -> str:
    parts = urlsplit(url)
    if (parts.scheme not in ("http", "https") or not parts.hostname or parts.username or parts.password
            or parts.path not in ("", "/") or parts.query or parts.fragment):
        r.fail("public_url", _("must be http(s)://HOST[:PORT] with no path: one application per host name"))
        return url
    try:
        parts.port  # noqa: B018 - raises on a bad port
    except ValueError:
        r.fail("public_url", _("not a valid port"))
        return url
    if (tls or behind_proxy) and parts.scheme != "https":
        r.fail("public_url", _("must be https:// with tls or behind_proxy"))
    if not (tls or behind_proxy) and not is_loopback(parts.hostname):
        r.fail("public_url", _("without tls or behind_proxy, only this machine can be served"))
    return f"{parts.scheme}://{parts.netloc.lower()}"


def _workspaces(data: Any, problems: list[Problem]) -> dict[str, Workspace]:
    result: dict[str, Workspace] = {}
    if data is None:
        data = []
    if not isinstance(data, list):
        problems.append(Problem("workspaces", _("must be a list")))
        return result
    for index, item in enumerate(data):
        r = _Reader(item, f"workspaces[{index}]", problems, ("id", "root", "title", "hard_links", "cross_mounts"))
        ident = r.text("id", required=True)
        if ident is not None and not ID.match(ident):
            r.fail("id", _("lower-case letters, digits, '.', '_' and '-', up to 64, starting with a letter or "
                           "digit"))
            ident = None
        elif ident in result:
            r.fail("id", _("given twice"))
            ident = None
        root = r.path("root", required=True)
        if root is not None and not root.is_dir():
            r.fail("root", _("not an existing folder"))
            root = None
        workspace = Workspace(id=ident or "", root=root or Path(), title=r.text("title", "") or "",
                              hard_links=r.choice("hard_links", "refuse", ("refuse", "allow")),
                              cross_mounts=r.choice("cross_mounts", "refuse", ("refuse", "allow")))
        if ident is not None and root is not None:
            result[ident] = workspace
    roots = sorted(((w.root.resolve(), w.id) for w in result.values()), key=lambda item: len(item[0].parts))
    for i, (outer, outer_id) in enumerate(roots):
        for inner, inner_id in roots[i + 1:]:
            if inner == outer or outer in inner.parents:
                problems.append(Problem(f"workspaces.{inner_id}.root",
                                        _("inside the root of workspace {other}").format(other=outer_id)))
    return result


def _accounts(data: Any, key: str, workspaces: dict[str, Workspace], problems: list[Problem],
              warnings: list[Problem]) -> dict[str, Account]:
    result: dict[str, Account] = {}
    if not isinstance(data, list):
        problems.append(Problem(key, _("must be a list")))
        return result
    for index, item in enumerate(data):
        r = _Reader(item, f"{key}[{index}]", problems, ("id", "name", "password", "enabled", "workspaces"))
        ident = r.text("id", required=True)
        if ident is not None and not ID.match(ident):
            r.fail("id", _("lower-case letters, digits, '.', '_' and '-', up to 64, starting with a letter or "
                           "digit"))
            ident = None
        elif ident in result:
            r.fail("id", _("given twice"))
            ident = None
        password = r.data.get("password")
        if password is None:
            r.fail("password", _("required: set it with turboframe web user passwd"))
        elif not isinstance(password, str) or not password.startswith(HASH_PREFIX):
            r.fail("password", _("not an Argon2id hash (a password is never written here: use turboframe web user "
                                 "passwd)"))
            password = None
        assigned: list[str] = []
        names = r.data.get("workspaces", [])
        if not isinstance(names, list) or not all(isinstance(n, str) for n in names):
            r.fail("workspaces", _("must be a list of workspace ids"))
        else:
            for name in names:
                if name not in workspaces:
                    r.fail("workspaces", _("no workspace {id}").format(id=name))
                elif name not in assigned:
                    assigned.append(name)
        account = Account(id=ident or "", name=r.text("name", ident) or ident or "", password=password or "",
                          enabled=r.boolean("enabled", True), workspaces=tuple(assigned))
        if ident is None or password is None:
            continue
        result[ident] = account
        if not account.enabled:
            warnings.append(Problem(f"{key}[{index}]", _("{id} is disabled").format(id=ident)))
        elif not account.workspaces:
            warnings.append(Problem(f"{key}[{index}]", _("{id} has no workspace and cannot sign in").format(
                id=ident)))
    return result


def _check_places(server: ServerConfig, workspaces: dict[str, Workspace], path: Path, accounts_path: Path,
                  problems: list[Problem], warnings: list[Problem]) -> None:
    """The state folder and the configuration outside every root; hard links worth a warning."""
    state = server.state.resolve() if server.state.parts else None
    for workspace in workspaces.values():
        root = workspace.root.resolve()
        if state is None:
            pass
        elif state == root or root in state.parents:
            problems.append(Problem("server.state", _("inside the root of workspace {id}").format(id=workspace.id)))
        elif state in root.parents:
            problems.append(Problem(f"workspaces.{workspace.id}.root", _("inside the state folder")))
        for held in {path, accounts_path}:
            if root in held.resolve().parents:
                problems.append(Problem(f"workspaces.{workspace.id}.root", _("holds the configuration file")))
    if sys.platform.startswith("linux"):
        try:
            protected = Path("/proc/sys/fs/protected_hardlinks").read_text(encoding="ascii").strip()
        except OSError:
            protected = "1"
        if protected == "0":
            warnings.append(Problem("", _("fs.protected_hardlinks is 0: users can hard-link files they do not own "
                                          "into a workspace")))


def load(path: str | os.PathLike, *, pending: Mapping[Path, str] | None = None) -> HostedConfig:
    """The configuration in ``path``, checked whole; ``ConfigError`` with every problem otherwise.

    ``pending`` maps absolute paths to texts not written yet, read instead of those files: ``turboframe web``
    checks a change this way before writing it. Their permissions are not checked (the tool writes them 0600)."""
    path = Path(path).expanduser().absolute()
    pending = {Path(k).absolute(): v for k, v in (pending or {}).items()}
    problems: list[Problem] = []
    warnings: list[Problem] = []
    data = _read(path, problems, pending)
    if problems:
        raise ConfigError(path, problems)
    r = _Reader(data, "", problems, ("version", "server", "sessions", "login", "execution", "workspaces",
                                     "accounts_file", "accounts"))
    if r.data.get("version") != VERSION:
        r.fail("version", _("must be {version}").format(version=VERSION))
    server = _server(r.data.get("server"), problems)
    s = _Reader(r.data.get("sessions"), "sessions", problems, ("max_total", "max_per_user", "max_login", "idle",
                                                               "lifetime", "reconnect_grace", "on_logout"))
    sessions = SessionPolicy(max_total=s.integer("max_total", 16, 1, 1000),
                             max_per_user=s.integer("max_per_user", 3, 1, 100),
                             max_login=s.integer("max_login", 8, 1, 100), idle=s.duration("idle", 1800.0),
                             lifetime=s.duration("lifetime", 43200.0),
                             reconnect_grace=s.duration("reconnect_grace", 120.0),
                             on_logout=s.choice("on_logout", "end", ("end",)))
    if sessions.max_per_user > sessions.max_total:
        s.fail("max_per_user", _("more than max_total"))
    lg = _Reader(r.data.get("login"), "login", problems, ("attempts", "window", "lockout", "min_password"))
    login = LoginPolicy(attempts=lg.integer("attempts", 5, 1, 100), window=lg.duration("window", 900.0),
                        lockout=lg.duration("lockout", 900.0), min_password=lg.integer("min_password", 8, 8, 1024))
    execution = _execution(r.data.get("execution"), problems)
    workspaces = _workspaces(r.data.get("workspaces"), problems)
    accounts_path = path
    if r.has("accounts_file") and r.has("accounts"):
        r.fail("accounts_file", _("give accounts or accounts_file, not both"))
        accounts: dict[str, Account] = {}
    elif r.has("accounts_file"):
        name = r.text("accounts_file") or ""
        accounts_path = (path.parent / Path(name).expanduser()).absolute()
        sub: list[Problem] = []
        other = _read(accounts_path, sub, pending) if name else None
        problems += sub
        a = _Reader(other, "accounts_file", problems, ("version", "accounts")) if not sub else None
        if a is not None and a.data.get("version") != VERSION:
            a.fail("version", _("must be {version}").format(version=VERSION))
        accounts = _accounts(a.data.get("accounts"), "accounts_file.accounts", workspaces, problems,
                             warnings) if a is not None else {}
    elif r.has("accounts"):
        accounts = _accounts(r.data.get("accounts"), "accounts", workspaces, problems, warnings)
    else:
        r.fail("accounts", _("no accounts: add one with turboframe web user add"))
        accounts = {}
    if accounts_path.exists() and accounts_path not in pending:
        problems += file_problems(accounts_path)
    _check_places(server, workspaces, path, accounts_path, problems, warnings)
    if problems:
        raise ConfigError(path, problems)
    return HostedConfig(path=path, server=server, sessions=sessions, login=login, execution=execution,
                        workspaces=workspaces, accounts=accounts, accounts_path=accounts_path,
                        warnings=tuple(warnings))
