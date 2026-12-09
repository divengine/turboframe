# SPDX-License-Identifier: GPL-3.0-or-later
"""``turboframe web``: the administrator's tool for the hosted mode's file (docs/multiuser-web.md, 3 and 4.3-4.4).

    turboframe web configure [FILE]              guided creation or change of the file
    turboframe web config check [FILE]           validates as the server would; exit status 0, 1 or 2
    turboframe web user add ID [--name NAME] [--workspace WS]...
    turboframe web user passwd|disable|enable ID
    turboframe web user workspaces ID WS...
    turboframe web user list
    turboframe web workspace add ID ROOT [--title TITLE]
    turboframe web workspace remove ID

``FILE`` (or ``--config FILE`` before the command) defaults to ``$TURBOFRAME_WEB_CONFIG``, then to
``./turboframe-web.yaml``. Also ``python -m turboframe.web.admin`` (without the word ``web``).

- Passwords are asked twice through ``getpass``; a terminal that cannot hide them stops the tool. Only their
  Argon2id hashes are written, and no hash is ever printed.
- Every change is checked as the server would check the file (``config.load`` with the new texts) before it is
  written; a change that would leave the file invalid is not written.
- Files are written atomically (a temporary file in the same folder, synced, then ``os.replace``) and private:
  0600 on POSIX; on Windows an access list for the current user, Administrators and SYSTEM only.
- ruamel.yaml's round trip keeps the keys the tool does not touch, their order and their comments.

Needs the ``hosted`` extra (ruamel.yaml, argon2-cffi).
"""

from __future__ import annotations

import argparse
import getpass
import os
import subprocess
import sys
import tempfile
import warnings
from collections.abc import Callable, Sequence
from io import StringIO
from pathlib import Path
from typing import Any

from argon2 import PasswordHasher
from ruamel.yaml import YAML
from ruamel.yaml.comments import CommentedMap, CommentedSeq
from ruamel.yaml.error import YAMLError
from ruamel.yaml.scalarstring import DoubleQuotedScalarString

from turboframe import isolation
from turboframe.i18n import _
from turboframe.web import auth
from turboframe.web.config import HASH_PREFIX, ID, VERSION, ConfigError, HostedConfig, load, parse_duration

__all__ = ["DEFAULT_FILE", "ENV", "Admin", "Stop", "Terminal", "config_path", "main", "run", "write_private"]

ENV = "TURBOFRAME_WEB_CONFIG"
DEFAULT_FILE = "turboframe-web.yaml"
TRIES = 3  # a password asked this many times without two equal entries stops the tool
HIDDEN = "******"  # what a difference shows for a password hash
PLACEHOLDER = HASH_PREFIX + "placeholder"  # stands for the hash while the rest is checked, before a password is asked


class Stop(Exception):
    """The tool stops here: ``str(self)`` is for the administrator, ``status`` is the exit status."""

    def __init__(self, message: str, status: int = 1) -> None:
        super().__init__(message)
        self.status = status


class Terminal:
    """The questions the tool asks and what it says; tests give another one."""

    def say(self, text: str = "") -> None:
        print(text)

    def ask(self, prompt: str, default: str = "") -> str:
        try:
            answer = input(f"{prompt} [{default}]: " if default else f"{prompt}: ").strip()
        except EOFError:
            raise Stop(_("Cancelled.")) from None
        return answer or default

    def secret(self, prompt: str) -> str:
        """A password, never echoed: a terminal where ``getpass`` would show it stops the tool instead."""
        with warnings.catch_warnings():
            warnings.simplefilter("error", getpass.GetPassWarning)
            try:
                return getpass.getpass(prompt)
            except getpass.GetPassWarning:
                raise Stop(_("This terminal cannot hide a password; run the command in a terminal.")) from None
            except EOFError:
                raise Stop(_("Cancelled.")) from None

    def yes(self, prompt: str) -> bool:
        answer = self.ask(f"{prompt} ({_('yes')}/{_('no')})", _("no")).lower()
        return answer in ("y", "yes", _("yes").lower(), _("yes")[:1].lower())


def config_path(given: str | None) -> Path:
    """The file to work on: ``given``, else ``$TURBOFRAME_WEB_CONFIG``, else ``./turboframe-web.yaml``."""
    return Path(given or os.environ.get(ENV) or DEFAULT_FILE).expanduser().absolute()


def _restrict_windows(path: Path) -> None:
    """Only the current user, Administrators (S-1-5-32-544) and SYSTEM (S-1-5-18), nothing inherited."""
    found = subprocess.run(["whoami", "/user", "/fo", "csv", "/nh"], capture_output=True, text=True, check=False)
    sid = found.stdout.strip().rsplit(",", 1)[-1].strip('"') if found.returncode == 0 else ""
    if not sid.startswith("S-1-"):
        raise OSError(f"whoami /user: {(found.stdout + found.stderr).strip()}")
    done = subprocess.run(["icacls", str(path), "/inheritance:r", "/grant:r", f"*{sid}:(F)", "*S-1-5-18:(F)",
                           "*S-1-5-32-544:(F)", "/Q"], capture_output=True, text=True, check=False)
    if done.returncode != 0:
        raise OSError(f"icacls {path}: {(done.stdout + done.stderr).strip()}")


def write_private(path: Path, text: str) -> None:
    """Replace ``path`` with ``text`` at once: a private temporary file in the same folder (0600 from its
    creation on POSIX, its access list set before anything is written on Windows), synced, then renamed."""
    fd, name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    temporary = Path(name)
    try:
        if os.name == "nt":
            _restrict_windows(temporary)
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as stream:
            fd = -1
            stream.write(text)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    except BaseException:
        if fd >= 0:
            os.close(fd)
        temporary.unlink(missing_ok=True)
        raise
    if os.name == "posix":
        folder = os.open(path.parent, os.O_RDONLY)
        try:
            os.fsync(folder)
        finally:
            os.close(folder)


def _yaml() -> YAML:
    yaml = YAML()  # round trip: comments, order and quoting are kept
    yaml.allow_duplicate_keys = False
    yaml.preserve_quotes = True
    yaml.indent(mapping=2, sequence=4, offset=2)
    yaml.width = 4096  # long paths stay on their line
    return yaml


class _Document:
    """One YAML file as a round-trip mapping, and its text as read (empty for a file not there yet)."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.original = ""
        if path.exists():
            try:
                self.original = path.read_text(encoding="utf-8")
                data = _yaml().load(self.original)
            except (OSError, UnicodeDecodeError, YAMLError) as exc:
                raise Stop(_("{file}: cannot be read ({why})").format(file=path, why=exc)) from None
            if data is not None and not isinstance(data, CommentedMap):
                raise Stop(_("{file}: not a YAML mapping").format(file=path))
        else:
            data = None
        self.data: CommentedMap = data if data is not None else CommentedMap([("version", VERSION)])

    def text(self) -> str:
        out = StringIO()
        _yaml().dump(self.data, out)
        return out.getvalue()

    def changed(self) -> bool:
        """Its data differs from the file's: a file whose data did not change is not rewritten."""
        return not self.original or _plain(_yaml().load(self.original)) != _plain(self.data)


def _plain(value: Any) -> Any:
    if isinstance(value, dict):
        return {str(k): _plain(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_plain(v) for v in value]
    return value


def _flatten(value: Any, prefix: str = "") -> dict[str, str]:
    """``{"server.listen": "...", "accounts.ana.password": "******", ...}``: lists of mappings with an ``id`` by
    id, so a difference names what changed; password hashes are compared but never shown."""
    out: dict[str, str] = {}
    if isinstance(value, dict):
        for key, item in value.items():
            out.update(_flatten(item, f"{prefix}.{key}" if prefix else str(key)))
    elif isinstance(value, list) and value and all(isinstance(i, dict) and "id" in i for i in value):
        for item in value:
            rest = {k: v for k, v in item.items() if k != "id"}
            out.update(_flatten(rest, f"{prefix}.{item['id']}") or {f"{prefix}.{item['id']}": ""})
    else:
        out[prefix] = repr(value) if not isinstance(value, list) else ", ".join(map(str, value))
    return out


def _difference(before: dict[str, str], after: dict[str, str]) -> list[str]:
    lines = []
    for key in sorted(before.keys() | after.keys()):
        old, new = before.get(key), after.get(key)
        secret = key.endswith(".password")
        if old == new:
            continue
        if old is None:
            lines.append(f"  + {key}: {HIDDEN if secret else new}")
        elif new is None:
            lines.append(f"  - {key}")
        else:
            lines.append(f"  ~ {key}: {HIDDEN + ' ' + _('(new)') if secret else f'{old} -> {new}'}")
    return lines


class Admin:
    """The commands, over the file at ``path`` (and the accounts file it names, if any)."""

    def __init__(self, path: Path, terminal: Terminal | None = None, *,
                 hasher: Callable[[], PasswordHasher] = auth.hasher) -> None:
        self.path = path
        self.term = terminal or Terminal()
        self.hasher = hasher
        self.main: _Document | None = None
        self.accounts: _Document | None = None

    # -- the files ------------------------------------------------------------------------------------------

    def _open(self, *, create: bool = False) -> None:
        if not self.path.exists() and not create:
            raise Stop(_("{file}: no such file; create it with turboframe web configure").format(file=self.path))
        self.main = _Document(self.path)
        name = self.main.data.get("accounts_file")
        if isinstance(name, str) and name:
            self.accounts = _Document((self.path.parent / Path(name).expanduser()).absolute())
        else:
            self.accounts = self.main

    def _documents(self) -> list[_Document]:
        assert self.main is not None and self.accounts is not None
        return [self.main] if self.accounts is self.main else [self.main, self.accounts]

    def _check(self) -> tuple[HostedConfig, dict[Path, str]]:
        """The configuration the change would leave, checked as the server checks it; ``Stop`` listing every
        problem otherwise (nothing is written then)."""
        texts = {d.path: d.text() for d in self._documents() if d.changed()}
        try:
            return load(self.path, pending=texts), texts
        except ConfigError as error:
            raise Stop("\n".join([_("Not written: the file would not be valid."), str(error)])) from None

    def _commit(self, *, confirm: bool = False) -> HostedConfig:
        config, texts = self._check()
        changed = [d for d in self._documents() if d.path in texts]
        if confirm:
            before: dict[str, str] = {}
            after: dict[str, str] = {}
            for d in self._documents():
                before.update(_flatten(_plain(_yaml().load(d.original)) if d.original else {}))
                after.update(_flatten(_plain(d.data)))
            lines = _difference(before, after)
            if not lines:
                self.term.say(_("Nothing to change."))
                return config
            self.term.say(_("Changes to {file}:").format(file=self.path))
            for line in lines:
                self.term.say(line)
            if not self.term.yes(_("Write them?")):
                raise Stop(_("Nothing written."))
        for d in changed:
            d.path.parent.mkdir(parents=True, exist_ok=True)
            write_private(d.path, texts[d.path])
            d.original = texts[d.path]
        for warning in config.warnings:
            self.term.say(_("warning: {problem}").format(problem=warning))
        return config

    def _account_list(self) -> CommentedSeq:
        assert self.accounts is not None
        items = self.accounts.data.get("accounts")
        if items is None:
            items = self.accounts.data["accounts"] = CommentedSeq()
        if not isinstance(items, list):
            raise Stop(_("{file}: accounts is not a list").format(file=self.accounts.path))
        return items

    def _account(self, ident: str) -> CommentedMap:
        for item in self._account_list():
            if isinstance(item, dict) and item.get("id") == ident:
                return item
        raise Stop(_("No account {id}.").format(id=ident))

    def _workspace_list(self) -> CommentedSeq:
        assert self.main is not None
        items = self.main.data.get("workspaces")
        if items is None:
            items = self.main.data["workspaces"] = CommentedSeq()
        if not isinstance(items, list):
            raise Stop(_("{file}: workspaces is not a list").format(file=self.path))
        return items

    def _min_password(self) -> int:
        assert self.main is not None
        login = self.main.data.get("login")
        value = login.get("min_password", 8) if isinstance(login, dict) else 8
        return value if isinstance(value, int) and not isinstance(value, bool) and value >= 8 else 8

    def _new_password(self) -> DoubleQuotedScalarString:
        """Asked twice, without echo; only its hash leaves this method."""
        minimum = self._min_password()
        for _try in range(TRIES):
            first = self.term.secret(_("Password: "))
            if len(first) < minimum:
                self.term.say(_("At least {count} characters.").format(count=minimum))
                continue
            if len(first) > auth.MAX_PASSWORD:
                self.term.say(_("At most {count} characters.").format(count=auth.MAX_PASSWORD))
                continue
            if self.term.secret(_("The same password again: ")) != first:
                self.term.say(_("The two entries differ."))
                continue
            return DoubleQuotedScalarString(auth.hash_password(first, using=self.hasher()))
        raise Stop(_("No password set."))

    @staticmethod
    def _valid_id(ident: str) -> str:
        if not ID.match(ident):
            raise Stop(_("{id}: lower-case letters, digits, '.', '_' and '-', up to 64, starting with a letter or "
                         "digit").format(id=ident), 2)
        return ident

    # -- the commands ---------------------------------------------------------------------------------------

    def check(self) -> int:
        """``config check``: the file as the server reads it, plus what only a check reports (old hashes, the
        isolation backend's trial). 0 when it can be served, 1 otherwise."""
        try:
            config = load(self.path)
        except ConfigError as error:
            self.term.say(str(error))
            return 1
        failed = False
        for warning in config.warnings:
            self.term.say(_("warning: {problem}").format(problem=warning))
        for account in config.accounts.values():
            if auth.needs_rehash(account.password):
                self.term.say(_("warning: account {id}: its hash was made with other parameters; set its password "
                                "again with turboframe web user passwd").format(id=account.id))
        if config.execution.isolation != "none":
            availability = isolation.backend(config.execution.isolation).check()
            if not availability.available:
                self.term.say(_("execution.isolation: {reason}").format(reason=availability.reason))
                failed = True
        if failed:
            return 1
        self.term.say(_("{file}: valid ({accounts} accounts, {workspaces} workspaces).").format(
            file=config.path, accounts=len(config.accounts), workspaces=len(config.workspaces)))
        return 0

    def user_add(self, ident: str, name: str | None, workspaces: Sequence[str]) -> None:
        self._open()
        self._valid_id(ident)
        items = self._account_list()
        if any(isinstance(i, dict) and i.get("id") == ident for i in items):
            raise Stop(_("Account {id} exists.").format(id=ident))
        assigned = CommentedSeq(dict.fromkeys(workspaces))
        assigned.fa.set_flow_style()
        account = CommentedMap([("id", ident), ("name", name or ident), ("password", PLACEHOLDER),
                                ("enabled", True), ("workspaces", assigned)])
        items.append(account)
        self._check()  # everything but the password, before it is asked
        account["password"] = self._new_password()
        self._commit()
        self.term.say(_("Account {id} added.").format(id=ident))

    def user_passwd(self, ident: str) -> None:
        self._open()
        account = self._account(ident)
        account["password"] = self._new_password()
        self._commit()
        self.term.say(_("Password of {id} changed.").format(id=ident))

    def user_enable(self, ident: str, enabled: bool) -> None:
        self._open()
        self._account(ident)["enabled"] = enabled
        self._commit()
        self.term.say((_("Account {id} enabled.") if enabled else _("Account {id} disabled.")).format(id=ident))

    def user_workspaces(self, ident: str, workspaces: Sequence[str]) -> None:
        self._open()
        account = self._account(ident)
        assigned = CommentedSeq(dict.fromkeys(workspaces))
        assigned.fa.set_flow_style()
        account["workspaces"] = assigned
        self._commit()
        self.term.say(_("Workspaces of {id}: {workspaces}.").format(id=ident, workspaces=", ".join(assigned)))

    def user_list(self) -> None:
        self._open()
        rows = []
        for item in self._account_list():
            if not isinstance(item, dict):
                continue
            state = _("enabled") if item.get("enabled", True) is not False else _("disabled")
            spaces = item.get("workspaces") or []
            rows.append((str(item.get("id", "")), str(item.get("name", "")), state,
                         ", ".join(map(str, spaces)) if isinstance(spaces, list) else "?"))
        if not rows:
            self.term.say(_("No accounts."))
            return
        widths = [max(len(row[i]) for row in rows) for i in range(3)]
        for row in rows:
            self.term.say("  ".join(cell.ljust(width) for cell, width in zip(row, widths, strict=False)) + "  "
                          + row[3])

    def workspace_add(self, ident: str, root: str, title: str | None) -> None:
        self._open()
        self._valid_id(ident)
        items = self._workspace_list()
        if any(isinstance(i, dict) and i.get("id") == ident for i in items):
            raise Stop(_("Workspace {id} exists.").format(id=ident))
        workspace = CommentedMap([("id", ident), ("root", str(Path(root).expanduser().absolute()))])
        if title:
            workspace["title"] = title
        items.append(workspace)
        self._commit()
        self.term.say(_("Workspace {id} added.").format(id=ident))

    def workspace_remove(self, ident: str) -> None:
        self._open()
        items = self._workspace_list()
        index = next((n for n, i in enumerate(items) if isinstance(i, dict) and i.get("id") == ident), None)
        if index is None:
            raise Stop(_("No workspace {id}.").format(id=ident))
        users = [str(a.get("id")) for a in self._account_list()
                 if isinstance(a, dict) and isinstance(a.get("workspaces"), list) and ident in a["workspaces"]]
        if users:
            raise Stop(_("Workspace {id} is assigned to {accounts}; change their workspaces first.").format(
                id=ident, accounts=", ".join(users)))
        del items[index]
        self._commit()
        self.term.say(_("Workspace {id} removed.").format(id=ident))

    # -- configure ------------------------------------------------------------------------------------------

    def _ask_valid(self, prompt: str, default: str, convert: Callable[[str], Any]) -> Any:
        for _try in range(TRIES):
            answer = self.term.ask(prompt, default)
            try:
                return convert(answer)
            except ValueError:
                self.term.say(_("Not a valid answer: {answer}").format(answer=answer))
        raise Stop(_("Nothing written."))

    def configure(self) -> None:
        """Guided: the address, TLS or a proxy, the public URL, the state folder, the limits, and the first
        workspace and account when there are none; a summary (a difference for a file that exists), then
        written after a yes."""
        self.path = config_path(self.term.ask(_("Configuration file"), str(self.path)))
        self._open(create=True)
        assert self.main is not None
        data = self.main.data
        data.setdefault("version", VERSION)
        server = data.get("server")
        if not isinstance(server, CommentedMap):
            server = data["server"] = CommentedMap()
        listen = self.term.ask(_("Address to listen on (HOST:PORT)"), str(server.get("listen", "127.0.0.1:8000")))
        server["listen"] = listen
        current = "tls" if "tls" in server else "proxy" if server.get("behind_proxy") else "local"
        mode = self._ask_valid(_("How browsers reach it: tls (its own certificate), proxy (a TLS proxy on this "
                                 "machine) or local (this machine only)"), current, _mode)
        host_port = listen if ":" in listen else f"{listen}:8000"
        if mode == "tls":
            tls = server.get("tls") if isinstance(server.get("tls"), CommentedMap) else CommentedMap()
            tls["certificate"] = self.term.ask(_("Certificate file (PEM)"), str(tls.get("certificate", "")))
            tls["key"] = self.term.ask(_("Private key file (PEM)"), str(tls.get("key", "")))
            server["tls"] = tls
            server.pop("behind_proxy", None)
            url = f"https://{host_port}"
        elif mode == "proxy":
            server["behind_proxy"] = True
            server.pop("tls", None)
            url = ""
        else:
            server.pop("tls", None)
            server.pop("behind_proxy", None)
            url = f"http://{host_port}"
        server["public_url"] = self.term.ask(_("Public URL, as browsers open it"), str(server.get("public_url", url)))
        server["state"] = self.term.ask(_("State folder (one folder per account below it)"),
                                        str(server.get("state", self.path.parent / "turboframe-state")))
        sessions = data.get("sessions")
        if not isinstance(sessions, CommentedMap):
            sessions = data["sessions"] = CommentedMap()
        sessions["max_total"] = self._ask_valid(_("Sessions on this server, at most"),
                                                str(sessions.get("max_total", 16)), int)
        sessions["max_per_user"] = self._ask_valid(_("Sessions per account, at most"),
                                                   str(sessions.get("max_per_user", 3)), int)
        sessions["idle"] = self._ask_valid(_("End a session after no input for (90s, 30m, 12h, 7d)"),
                                           str(sessions.get("idle", "30m")), _duration)
        sessions["lifetime"] = self._ask_valid(_("A sign-in lasts at most"), str(sessions.get("lifetime", "12h")),
                                               _duration)
        workspaces = self._workspace_list()
        if not workspaces:
            ident = self._ask_valid(_("First workspace: id"), "docs", self._valid_answer)
            root = self._ask_valid(_("Its folder"), "", _required)
            workspaces.append(CommentedMap([("id", ident), ("root", str(Path(root).expanduser().absolute()))]))
        accounts = self._account_list()
        if not accounts:
            ident = self._ask_valid(_("First account: user name"), "", self._valid_answer)
            name = self.term.ask(_("Full name"), ident)
            first = CommentedSeq([workspaces[0].get("id")])
            first.fa.set_flow_style()
            account = CommentedMap([("id", ident), ("name", name), ("password", PLACEHOLDER), ("enabled", True),
                                    ("workspaces", first)])
            accounts.append(account)
            self._check()  # everything but the password, before it is asked
            account["password"] = self._new_password()
        self._commit(confirm=True)
        self.term.say(_("Written: {file}. Check it with turboframe web config check.").format(file=self.path))

    def _valid_answer(self, text: str) -> str:
        if not ID.match(text):
            raise ValueError(text)
        return text


def _mode(text: str) -> str:
    text = text.strip().lower()
    if text not in ("tls", "proxy", "local"):
        raise ValueError(text)
    return text


def _required(text: str) -> str:
    if not text.strip():
        raise ValueError(text)
    return text.strip()


def _duration(text: str) -> str:
    parse_duration(text)
    return text.strip()


def _parser(prog: str) -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog=prog, description=_("Configure the hosted web mode: its file, accounts "
                                                              "and workspaces."))
    parser.add_argument("--config", metavar="FILE", help=_("the configuration file (default: ${env}, then ./{file})")
                        .format(env=ENV, file=DEFAULT_FILE))
    commands = parser.add_subparsers(dest="command", required=True, metavar="COMMAND")
    configure = commands.add_parser("configure", help=_("guided creation or change of the file"))
    configure.add_argument("file", nargs="?", metavar="FILE")
    config = commands.add_parser("config", help=_("check the file")).add_subparsers(dest="action", required=True)
    check = config.add_parser("check", help=_("validate the file as the server would"))
    check.add_argument("file", nargs="?", metavar="FILE")
    user = commands.add_parser("user", help=_("accounts")).add_subparsers(dest="action", required=True)
    add = user.add_parser("add", help=_("add an account; asks its password twice"))
    add.add_argument("id")
    add.add_argument("--name")
    add.add_argument("--workspace", action="append", default=[], metavar="WS")
    for action, text in (("passwd", _("set a new password, asked twice")), ("disable", _("disable an account")),
                         ("enable", _("enable an account"))):
        user.add_parser(action, help=text).add_argument("id")
    spaces = user.add_parser("workspaces", help=_("set an account's workspaces"))
    spaces.add_argument("id")
    spaces.add_argument("workspaces", nargs="+", metavar="WS")
    user.add_parser("list", help=_("ids, names, state and workspaces; never hashes"))
    workspace = commands.add_parser("workspace", help=_("workspaces")).add_subparsers(dest="action", required=True)
    wadd = workspace.add_parser("add", help=_("add a workspace"))
    wadd.add_argument("id")
    wadd.add_argument("root")
    wadd.add_argument("--title")
    workspace.add_parser("remove", help=_("remove a workspace no account has")).add_argument("id")
    return parser


def run(argv: Sequence[str] | None = None, *, prog: str = "turboframe web", terminal: Terminal | None = None,
        hasher: Callable[[], PasswordHasher] = auth.hasher) -> int:
    """The tool's commands; the exit status (0 done, 1 refused or invalid, 2 usage)."""
    args = _parser(prog).parse_args(argv)
    term = terminal or Terminal()
    admin = Admin(config_path(getattr(args, "file", None) or args.config), term, hasher=hasher)
    try:
        if args.command == "configure":
            admin.configure()
        elif args.command == "config":
            return admin.check()
        elif args.command == "user":
            if args.action == "add":
                admin.user_add(args.id, args.name, args.workspace)
            elif args.action == "passwd":
                admin.user_passwd(args.id)
            elif args.action in ("enable", "disable"):
                admin.user_enable(args.id, args.action == "enable")
            elif args.action == "workspaces":
                admin.user_workspaces(args.id, args.workspaces)
            else:
                admin.user_list()
        elif args.action == "add":
            admin.workspace_add(args.id, args.root, args.title)
        else:
            admin.workspace_remove(args.id)
    except Stop as stop:
        print(str(stop), file=sys.stderr)
        return stop.status
    except KeyboardInterrupt:
        print(_("Cancelled."), file=sys.stderr)
        return 1
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    return run(argv, prog="python -m turboframe.web.admin")


if __name__ == "__main__":
    sys.exit(main())
