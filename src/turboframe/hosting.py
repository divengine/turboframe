# SPDX-License-Identifier: GPL-3.0-or-later
"""The hosted session's context and its execution policy (docs/multiuser-web.md, 8.1, 8.3 and 9).

In the hosted web mode the server starts one process per session, inside the isolation backend's sandbox when
there is one (11.2: the session is sandboxed, not each program), and gives it its context in the environment
(``TURBOFRAME_HOSTED``, JSON): who signed in, the workspace, whether programs may run. Never a secret.

    from turboframe import hosting

    ctx = hosting.current()        # None natively and in the local web mode
    ctx.user                       # Identity: id, name, workspaces
    ctx.workspace                  # HostedWorkspace: id, title, root (as the session sees it); .fs() its VFS
    ctx.programs_allowed           # only with programs: allow and an isolation backend

- ``check_programs()`` raises ``ProgramsNotAllowed`` (an ``OSError``) in a hosted session that may not run
  programs: ``turboframe.process``, the console and the language servers call it before they start anything.
  ``programs_allowed()`` is the same question without raising (True natively), for the components that hide
  their commands instead.
- A context that is present but cannot be read is an error, and programs are refused: a broken context never
  turns a hosted session into a native one.
- ``Folders``: the account's own folders (home, config, data, cache, temp), all inside its home, so a sandbox
  that mounts the home carries them; ``create()`` makes them private (0700 on POSIX).
- ``session_env()``: the session's environment, an allow-list (8.3): nothing else of the server's.
"""

from __future__ import annotations

__all__ = ["ENV", "Folders", "HostedWorkspace", "HostingContext", "HostingError", "Identity", "ProgramsNotAllowed",
           "check_programs", "current", "current_or_refused", "programs_allowed", "session_env", "use"]

import json
import os
import re
import sys
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from turboframe.i18n import N_, _

ENV = "TURBOFRAME_HOSTED"
FORMAT = 1
MAX_CONTEXT = 64 * 1024  # characters of JSON: a context is small; a huge one is a mistake
ACCOUNT = re.compile(r"^[a-z0-9][a-z0-9._-]{0,63}$")  # as web.config.ID
NO_ISOLATION = N_("no isolation backend is configured")
DENIED = N_("the administrator does not allow programs")
BROKEN = N_("the hosted session's context cannot be read")

# The session's environment (8.3): these names, any LC_*, and TurboFrame's and Textual's own; nothing else.
ALLOWED = frozenset({"PATH", "LANG", "LANGUAGE", "TZ", "TERM", "COLORTERM", "NO_COLOR", "SYSTEMROOT", "WINDIR",
                     "COMSPEC", "PATHEXT", "SYSTEMDRIVE", "NUMBER_OF_PROCESSORS", "PROCESSOR_ARCHITECTURE"})
ALLOWED_PREFIXES = ("LC_", "TURBOFRAME_", "TEXTUAL_")


class HostingError(ValueError):
    """The context in the environment is there but cannot be read."""


class ProgramsNotAllowed(OSError):
    """This hosted session may not run programs; ``str()`` says why, for the user. An ``OSError``, so a caller
    that already shows a message for a program not found shows this one."""


@dataclass(frozen=True)
class Identity:
    """Who signed in: never the password or its hash."""

    id: str
    name: str
    workspaces: tuple[str, ...]


@dataclass(frozen=True)
class HostedWorkspace:
    """The session's workspace. ``root`` is the folder as the session's process sees it (inside a sandbox, the
    sandbox's mount point): for opening files through ``fs()``, never to show (the user sees virtual paths)."""

    id: str
    title: str
    root: Path
    hard_links: str = "refuse"
    cross_mounts: str = "refuse"

    def fs(self):
        """A ``turboframe.vfs.RootedFS`` over the workspace."""
        from turboframe.vfs import RootedFS

        return RootedFS(self.root, hard_links=self.hard_links, cross_mounts=self.cross_mounts)


@dataclass(frozen=True)
class Folders:
    """An account's folders. Everything is inside ``home``, the one folder a sandbox mounts for the account:
    ``.config``, ``.local/share``, ``.cache`` and ``.tmp`` (the XDG places; on Windows ``APPDATA`` and
    ``LOCALAPPDATA`` point at the first two)."""

    home: Path

    @classmethod
    def of(cls, state: Path, account: str) -> Folders:
        """The folders of ``account`` below the server's ``state`` folder: ``STATE/ACCOUNT/home``."""
        if not ACCOUNT.match(account):
            raise ValueError(f"not an account id: {account!r}")
        return cls(Path(state) / account / "home")

    @property
    def config(self) -> Path:
        return self.home / ".config"

    @property
    def data(self) -> Path:
        return self.home / ".local" / "share"

    @property
    def cache(self) -> Path:
        return self.home / ".cache"

    @property
    def tmp(self) -> Path:
        return self.home / ".tmp"

    def create(self) -> None:
        """Make them, private: 0700 on POSIX, the account folder above ``home`` too. On Windows they inherit the
        state folder's access list (the AppContainer backend grants the account's container its home)."""
        self.home.parent.parent.mkdir(parents=True, exist_ok=True)  # the server's state folder
        for path in (self.home.parent, self.home, self.config, self.home / ".local", self.data, self.cache,
                     self.tmp):
            path.mkdir(mode=0o700, exist_ok=True)
            if os.name == "posix":
                os.chmod(path, 0o700)


@dataclass(frozen=True)
class HostingContext:
    """What a hosted session knows of itself (8.1). ``isolation`` names the backend the server ran it in
    (``none`` without one); ``refusal`` is the reason shown when programs are refused, if the server has a more
    precise one (a platform without isolation)."""

    user: Identity
    workspace: HostedWorkspace
    home: Path
    programs: str = "deny"
    isolation: str = "none"
    guarantees: tuple[str, ...] = ()
    refusal: str = ""
    started: float | None = None  # when the sign-in started and when it ends (seconds since the epoch)
    ends: float | None = None
    extra: Mapping[str, str] = field(default_factory=dict)  # reserved for the server; never secrets

    @property
    def programs_allowed(self) -> bool:
        """Programs, consoles and the components that start them: only with ``programs: allow`` and a backend."""
        return self.programs == "allow" and self.isolation != "none"

    @property
    def folders(self) -> Folders:
        return Folders(self.home)

    def reason(self) -> str:
        """Why programs are refused, for the user: "Programs and consoles are disabled on this server: ..."."""
        from turboframe.isolation import disabled_message

        why = self.refusal or (NO_ISOLATION if self.isolation == "none" else DENIED)
        return disabled_message(_(why))

    def to_json(self) -> str:
        data: dict[str, Any] = {
            "format": FORMAT,
            "user": {"id": self.user.id, "name": self.user.name, "workspaces": list(self.user.workspaces)},
            "workspace": {"id": self.workspace.id, "title": self.workspace.title, "root": str(self.workspace.root),
                          "hard_links": self.workspace.hard_links, "cross_mounts": self.workspace.cross_mounts},
            "home": str(self.home), "programs": self.programs, "isolation": self.isolation,
            "guarantees": list(self.guarantees), "refusal": self.refusal, "started": self.started,
            "ends": self.ends, "extra": dict(self.extra),
        }
        return json.dumps(data, ensure_ascii=False, separators=(",", ":"))

    def environ(self) -> dict[str, str]:
        """The variable the server puts in the session's environment."""
        return {ENV: self.to_json()}

    @classmethod
    def from_json(cls, text: str) -> HostingContext:
        """The context in ``text``; ``HostingError`` for anything unexpected (a key missing, a wrong type)."""
        if len(text) > MAX_CONTEXT:
            raise HostingError("too long")
        try:
            data = json.loads(text)
            if data["format"] != FORMAT:
                raise HostingError(f"format {data['format']!r}")
            u, w = data["user"], data["workspace"]
            user = Identity(_text(u["id"]), _text(u["name"]), tuple(_text(n) for n in _list(u["workspaces"])))
            workspace = HostedWorkspace(_text(w["id"]), _text(w["title"]), _path(w["root"]),
                                        _choice(w.get("hard_links", "refuse")),
                                        _choice(w.get("cross_mounts", "refuse")))
            context = cls(user=user, workspace=workspace, home=_path(data["home"]),
                          programs=_one_of(data["programs"], ("deny", "allow")), isolation=_text(data["isolation"]),
                          guarantees=tuple(_text(g) for g in _list(data.get("guarantees", []))),
                          refusal=_text(data.get("refusal", "")), started=_time(data.get("started")),
                          ends=_time(data.get("ends")),
                          extra={_text(k): _text(v) for k, v in _mapping(data.get("extra", {})).items()})
        except HostingError:
            raise
        except (ValueError, KeyError, TypeError) as error:
            raise HostingError(f"{type(error).__name__}: {error}") from None
        if not ACCOUNT.match(user.id) or not ACCOUNT.match(workspace.id):
            raise HostingError("not an id")
        return context


def _text(value: Any) -> str:
    if not isinstance(value, str):
        raise TypeError("not a string")
    return value


def _list(value: Any) -> list:
    if not isinstance(value, list):
        raise TypeError("not a list")
    return value


def _mapping(value: Any) -> dict:
    if not isinstance(value, dict):
        raise TypeError("not a mapping")
    return value


def _path(value: Any) -> Path:
    path = Path(_text(value))
    if not path.is_absolute():
        raise ValueError("not an absolute path")
    return path


def _one_of(value: Any, choices: tuple[str, ...]) -> str:
    if value not in choices:
        raise ValueError(f"not one of {choices}")
    return value


def _choice(value: Any) -> str:
    return _one_of(value, ("refuse", "allow"))


def _time(value: Any) -> float | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise TypeError("not a time")
    return float(value)


_UNSET = object()
_current: Any = _UNSET


def current() -> HostingContext | None:
    """This process's context: None natively and in the local web mode. Read from the environment once.
    ``HostingError`` when the variable is there but cannot be read (and stays so: it is not read again)."""
    global _current
    if _current is _UNSET:
        text = os.environ.get(ENV)
        try:
            _current = None if text is None else HostingContext.from_json(text)
        except HostingError as error:
            _current = error
    if isinstance(_current, HostingError):
        raise _current
    return _current


def use(context: HostingContext | None | object = _UNSET) -> None:
    """Set this process's context (tests; a server that runs a session in its own process), or, without an
    argument, forget it so that ``current()`` reads the environment again."""
    global _current
    _current = context


def current_or_refused() -> HostingContext | bool | None:
    """``current()``, or True when the context cannot be read: anything but None means a hosted session."""
    try:
        return current()
    except HostingError:
        return True


def programs_allowed() -> bool:
    """True natively and in the local web mode; in a hosted session, its policy. False if the context cannot be
    read (refused, never allowed by mistake)."""
    try:
        context = current()
    except HostingError:
        return False
    return context is None or context.programs_allowed


def check_programs() -> None:
    """Raise ``ProgramsNotAllowed`` with the reason in a hosted session that may not run programs."""
    try:
        context = current()
    except HostingError:
        from turboframe.isolation import disabled_message

        raise ProgramsNotAllowed(disabled_message(_(BROKEN))) from None
    if context is not None and not context.programs_allowed:
        raise ProgramsNotAllowed(context.reason())


def session_env(folders: Folders, *, base: Mapping[str, str] | None = None, names: Iterable[str] = (),
                platform: str | None = None) -> dict[str, str]:
    """The environment of a session whose folders are ``folders`` (as the session sees them): from ``base``
    (``os.environ``) only the allowed names (8.3), ``LC_*``, TurboFrame's and Textual's variables, and the
    ``names`` the application asks for; then the account's home, configuration, data, cache and temporary
    folders. The context itself is added by the server (``HostingContext.environ()``)."""
    base = os.environ if base is None else base
    platform = platform or sys.platform
    wanted = set(names)
    env = {k: v for k, v in base.items()
           if k in ALLOWED or k in wanted or k.startswith(ALLOWED_PREFIXES)}
    env.pop(ENV, None)
    home, tmp = str(folders.home), str(folders.tmp)
    env.update({"HOME": home, "TMPDIR": tmp, "TEMP": tmp, "TMP": tmp, "XDG_CONFIG_HOME": str(folders.config),
                "XDG_DATA_HOME": str(folders.data), "XDG_CACHE_HOME": str(folders.cache)})
    if platform == "win32":
        env.update({"USERPROFILE": home, "APPDATA": str(folders.config), "LOCALAPPDATA": str(folders.data)})
    return env
