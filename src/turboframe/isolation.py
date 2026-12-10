# SPDX-License-Identifier: GPL-3.0-or-later
"""Operating system isolation for a hosted session: one interface, a backend per platform
(docs/multiuser-web.md, 11).

A ``Sandbox`` says what a session may reach (its workspace, its home, the installation, extra paths, the network,
limits, its environment). ``backend(name)`` gives the backend for this platform (``"auto"``) or one by name;
``check()`` runs its trial once and says whether it is available and what it guarantees; ``start()`` runs a
program inside, as an ``asyncio.subprocess.Process`` (on Windows an object with the same interface:
``turboframe.appcontainer.SandboxedProcess``).

The rule that matters: **no backend ever starts a process unconfined.** A backend that is missing, fails its
trial, or does not exist on this platform raises ``IsolationUnavailable`` with the reason; the caller disables
what needs isolation and shows that reason. The backends are a fixed table (``BACKENDS``), not plugins.
"""

from __future__ import annotations

__all__ = ["GUARANTEES", "BACKENDS", "Availability", "Backend", "Bubblewrap", "IsolationUnavailable", "Limits",
           "Sandbox", "Unsupported", "backend", "default_install", "disabled_message", "parse_size"]

import asyncio
import os
import re
import shutil
import subprocess
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, ClassVar

from turboframe.i18n import N_, _

# What a backend may enforce (Availability.guarantees), in the order the matrix of the design shows them.
GUARANTEES = ("files", "processes", "identity", "network", "environment", "limits", "accounts")
NETWORKS = ("none", "host")
ACCOUNT = re.compile(r"^[a-z0-9][a-z0-9._-]{0,63}$")  # as web.config.ID


class IsolationUnavailable(OSError):
    """The sandbox cannot be used here; ``str()`` says why, for the user."""


def disabled_message(reason: str) -> str:
    """What a user is told where programs and consoles are disabled for lack of isolation."""
    return _("Programs and consoles are disabled on this server: {reason}").format(reason=reason)


def parse_size(text: str | int) -> int:
    """``"2g"``, ``"512m"``, ``"64k"`` or a number of bytes, as bytes."""
    if isinstance(text, int) and not isinstance(text, bool):
        if text <= 0:
            raise ValueError(_("must be more than 0"))
        return text
    match = re.fullmatch(r"\s*(\d+)\s*([kmgt]?)b?\s*", str(text).lower())
    if not match or int(match[1]) <= 0:
        raise ValueError(_("not a size: {text} (as 512m or 2g)").format(text=text))
    return int(match[1]) * 1024 ** " kmgt".index(match[2] or " ")


@dataclass(frozen=True)
class Limits:
    """Per session: address space (memory), open files and the largest file written, in bytes and counts."""

    memory: int | None = None
    open_files: int | None = None
    file_size: int | None = None


@dataclass(frozen=True)
class Sandbox:
    """What a session may reach. Paths are the host's; inside, the workspace is the current folder and ``HOME``
    is the account's home. ``install`` is read-only (the interpreter and the application), ``ro_paths`` and
    ``rw_paths`` are the administrator's extra paths, ``env`` the environment's allow-list (8.3)."""

    account: str
    workspace: Path
    home: Path
    install: tuple[Path, ...] = ()
    ro_paths: tuple[Path, ...] = ()
    rw_paths: tuple[Path, ...] = ()
    network: str = "none"
    limits: Limits = Limits()
    env: Mapping[str, str] = field(default_factory=dict)

    def problems(self) -> list[str]:
        """What is wrong with it, as messages: an empty list when a backend may use it."""
        out = []
        if not ACCOUNT.match(self.account):
            out.append(_("not an account id: {id}").format(id=self.account))
        if self.network not in NETWORKS:
            out.append(_("network must be none or host"))
        server_home = Path.home().resolve()
        for kind, paths in (("workspace", (self.workspace,)), ("home", (self.home,)), ("install", self.install),
                            ("ro_paths", self.ro_paths), ("rw_paths", self.rw_paths)):
            for path in paths:
                if not path.is_absolute():
                    out.append(_("{kind}: not an absolute path: {path}").format(kind=kind, path=path))
                    continue
                real = path.resolve()
                if not real.is_dir() and not (kind in ("ro_paths", "install") and real.exists()):
                    out.append(_("{kind}: no such folder: {path}").format(kind=kind, path=path))
                elif real == Path(real.anchor):
                    out.append(_("{kind}: the whole file system cannot be mounted").format(kind=kind))
                elif kind != "home" and (real == server_home or real in server_home.parents):
                    out.append(_("{kind}: {path} would expose the server's home").format(kind=kind, path=path))
        return out


@dataclass(frozen=True)
class Availability:
    """Whether a backend can be used here; ``reason`` says why not (for the user), ``guarantees`` what it
    enforces (a subset of ``GUARANTEES``)."""

    available: bool
    reason: str = ""
    guarantees: frozenset[str] = frozenset()


def default_install() -> tuple[Path, ...]:
    """The application's installation, read-only in the sandbox: the frozen executable's folder, or the
    interpreter's prefixes (a virtual environment and the Python it was made from). An editable install's
    sources are not included: give them as ``ro_paths``."""
    if getattr(sys, "frozen", False):
        return (Path(sys.executable).resolve().parent,)
    paths: list[Path] = []
    for prefix in (sys.prefix, sys.base_prefix, sys.exec_prefix, sys.base_exec_prefix):
        path = Path(prefix).resolve()
        if path not in paths and str(path) != "/usr":  # /usr is mounted as the system anyway
            paths.append(path)
    return tuple(paths)


class Backend:
    """One platform's isolation. ``check()`` runs the trial once; ``start()`` runs ``argv`` in a ``Sandbox``."""

    name: ClassVar[str] = ""
    platforms: ClassVar[tuple[str, ...]] = ()
    _availability: Availability | None = None

    def check(self, *, again: bool = False) -> Availability:
        if self._availability is None or again:
            self._availability = self._trial()
        return self._availability

    def require(self) -> None:
        """Raise ``IsolationUnavailable`` unless the trial passed."""
        availability = self.check()
        if not availability.available:
            raise IsolationUnavailable(availability.reason)

    def _trial(self) -> Availability:
        raise NotImplementedError

    async def start(self, argv: Sequence[str], sandbox: Sandbox, **kwargs: Any) -> asyncio.subprocess.Process:
        raise NotImplementedError

    def inside(self, sandbox: Sandbox) -> tuple[Path, Path]:
        """The workspace and the home as the program inside sees them: the host's paths, unless the backend
        mounts them elsewhere (bubblewrap: ``/workspace`` and ``/home/ACCOUNT``)."""
        return sandbox.workspace, sandbox.home


class Unsupported(Backend):
    """A platform, or a backend, with no adequate isolation: never starts anything."""

    def __init__(self, name: str, reason: str) -> None:
        self.name = name  # type: ignore[misc]
        self._reason = reason

    def _trial(self) -> Availability:
        return Availability(False, _(self._reason))

    async def start(self, argv: Sequence[str], sandbox: Sandbox, **kwargs: Any) -> asyncio.subprocess.Process:
        raise IsolationUnavailable(_(self._reason))


# /etc entries a session needs: certificates, time zone, user and group names, the dynamic linker's cache.
ETC = ("ssl", "ca-certificates", "pki", "crypto-policies", "localtime", "timezone", "passwd", "group",
       "nsswitch.conf", "ld.so.cache", "ld.so.conf", "ld.so.conf.d", "alternatives", "mime.types", "os-release")
ETC_NETWORK = ("resolv.conf", "hosts", "host.conf", "gai.conf")
# Top-level folders that are links into /usr on a merged-/usr system, or folders of their own on another.
SYSTEM_TOP = ("bin", "sbin", "lib", "lib32", "lib64", "libx32")


class Bubblewrap(Backend):
    """Linux: the session in a bubblewrap sandbox (docs/multiuser-web.md, 11.4)."""

    name = "bubblewrap"
    platforms = ("linux",)
    GUARANTEES = frozenset({"files", "processes", "identity", "network", "environment", "limits"})
    WORKSPACE = "/workspace"
    TRIAL_TIMEOUT = 20.0

    def __init__(self, program: str | None = None, root: Path = Path("/")) -> None:
        self.program = program
        self.root = root  # the host's /, read for the system layout (a test gives another)

    def executable(self) -> str | None:
        return self.program or shutil.which("bwrap")

    def home_inside(self, sandbox: Sandbox) -> str:
        return f"/home/{sandbox.account}"

    def inside(self, sandbox: Sandbox) -> tuple[Path, Path]:
        return Path(self.WORKSPACE), Path(self.home_inside(sandbox))

    def _system(self, network: str) -> list[str]:
        args = ["--ro-bind", "/usr", "/usr"]
        for name in SYSTEM_TOP:
            path = self.root / name
            if path.is_symlink():
                args += ["--symlink", os.readlink(path), f"/{name}"]
            elif path.is_dir():
                args += ["--ro-bind", f"/{name}", f"/{name}"]
        for name in ETC + (ETC_NETWORK if network == "host" else ()):
            args += ["--ro-bind-try", f"/etc/{name}", f"/etc/{name}"]
        return args

    def command(self, argv: Sequence[str], sandbox: Sandbox) -> list[str]:
        """The ``bwrap`` command that runs ``argv`` in ``sandbox`` (no check of the sandbox: see ``start``)."""
        program = self.executable() or "bwrap"
        home = self.home_inside(sandbox)
        args = [program, "--unshare-all", "--die-with-parent", "--new-session", "--cap-drop", "ALL", "--clearenv"]
        if sandbox.network == "host":
            args.append("--share-net")
        args += self._system(sandbox.network)
        args += ["--proc", "/proc", "--dev", "/dev", "--tmpfs", "/tmp", "--dir", "/home"]
        for path in sandbox.install:
            args += ["--ro-bind", str(path), str(path)]
        for path in sandbox.ro_paths:
            args += ["--ro-bind", str(path), str(path)]
        for path in sandbox.rw_paths:
            args += ["--bind", str(path), str(path)]
        args += ["--bind", str(sandbox.workspace), self.WORKSPACE, "--bind", str(sandbox.home), home]
        env = {**sandbox.env, "HOME": home, "TMPDIR": "/tmp", "USER": sandbox.account, "LOGNAME": sandbox.account}
        env.setdefault("PATH", "/usr/local/bin:/usr/bin:/bin")
        for key, value in env.items():
            args += ["--setenv", key, value]
        args += ["--chdir", self.WORKSPACE, "--", *argv]
        return args

    def _trial(self) -> Availability:
        if not sys.platform.startswith("linux"):
            return Availability(False, _("bubblewrap is for Linux"))
        program = self.executable()
        if program is None:
            return Availability(False, _("bubblewrap (bwrap) is not installed: install the bubblewrap package"))
        args = [program, "--unshare-all", "--die-with-parent", "--new-session", "--cap-drop", "ALL", "--clearenv",
                *self._system("none"), "--proc", "/proc", "--dev", "/dev", "--", self._true()]
        try:
            done = subprocess.run(args, capture_output=True, text=True, timeout=self.TRIAL_TIMEOUT, check=False)
        except (OSError, subprocess.TimeoutExpired) as error:
            return Availability(False, _("bubblewrap's trial failed: {error}").format(error=error))
        if done.returncode != 0:
            detail = (done.stderr.strip().splitlines() or [f"status {done.returncode}"])[-1]
            reason = _("bubblewrap's trial failed: {error}").format(error=detail)
            if self._apparmor_restricts():
                reason += " " + _("(AppArmor restricts unprivileged user namespaces on this system, "
                                  "kernel.apparmor_restrict_unprivileged_userns = 1: bwrap needs an AppArmor profile "
                                  "that allows them; docs/hosted-web.md, \"bubblewrap on Ubuntu\")")
            return Availability(False, reason)
        return Availability(True, "", self.GUARANTEES)

    APPARMOR_USERNS = Path("/proc/sys/kernel/apparmor_restrict_unprivileged_userns")

    @classmethod
    def _apparmor_restricts(cls) -> bool:
        """Ubuntu 23.10 and later: user namespaces need an AppArmor profile, and bwrap has none by default."""
        try:
            return cls.APPARMOR_USERNS.read_text(encoding="ascii").strip() == "1"
        except OSError:
            return False

    def _true(self) -> str:
        return next((p for p in ("/usr/bin/true", "/bin/true") if (self.root / p[1:]).exists()), "/usr/bin/true")

    @staticmethod
    def _limits(limits: Limits):
        if limits == Limits():
            return _core_only
        import resource

        def apply() -> None:  # in the child, before bwrap: inherited by everything inside
            resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
            for kind, value in ((resource.RLIMIT_AS, limits.memory), (resource.RLIMIT_NOFILE, limits.open_files),
                                (resource.RLIMIT_FSIZE, limits.file_size)):
                if value is not None:
                    resource.setrlimit(kind, (value, value))
        return apply

    async def start(self, argv: Sequence[str], sandbox: Sandbox, **kwargs: Any) -> asyncio.subprocess.Process:
        """Run ``argv`` in ``sandbox``; ``kwargs`` go to ``asyncio.create_subprocess_exec`` (pipes). Raises
        ``IsolationUnavailable`` if the trial failed and ``ValueError`` if the sandbox is wrong."""
        self.require()
        problems = sandbox.problems()
        if problems:
            raise ValueError("; ".join(problems))
        for key in ("env", "preexec_fn", "cwd", "shell"):
            if key in kwargs:
                raise TypeError(f"start() sets {key} itself")
        return await asyncio.create_subprocess_exec(*self.command(argv, sandbox), env={},
                                                    preexec_fn=self._limits(sandbox.limits),
                                                    start_new_session=True, **kwargs)


def _core_only() -> None:
    import resource

    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))


MACOS_NONE = N_("macOS has no supported isolation for command-line programs (docs/multiuser-web.md, 11.6)")
OTHER_NONE = N_("this operating system has no isolation backend")

# The fixed table: a backend is a change to TurboFrame, not a plugin.
BACKENDS: dict[str, Any] = {
    "bubblewrap": Bubblewrap,
    "appcontainer": lambda: _appcontainer(),
}
PLATFORM_BACKEND = {"linux": "bubblewrap", "win32": "appcontainer"}
NOT_HERE = {"bubblewrap": N_("bubblewrap is for Linux"), "appcontainer": N_("AppContainer is for Windows")}


def _appcontainer() -> Backend:
    from turboframe.appcontainer import AppContainer  # Windows' backend, in its own module (ctypes, Win32)

    return AppContainer()


def _platform() -> str:
    return "linux" if sys.platform.startswith("linux") else sys.platform


def backend(name: str = "auto", *, platform: str | None = None) -> Backend:
    """The backend called ``name``, or this platform's for ``"auto"``: always a ``Backend``, whose ``check()``
    says why when it cannot be used (it never falls back to running unconfined)."""
    platform = platform or _platform()
    if name == "auto":
        name = PLATFORM_BACKEND.get(platform, "")
        if not name:
            return Unsupported("none", MACOS_NONE if platform == "darwin" else OTHER_NONE)
    if name not in BACKENDS:
        raise ValueError(f"no isolation backend {name!r} (one of {', '.join(BACKENDS)})")
    if PLATFORM_BACKEND.get(platform) != name:
        return Unsupported(name, NOT_HERE[name])
    return BACKENDS[name]()

