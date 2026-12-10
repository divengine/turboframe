# SPDX-License-Identifier: GPL-3.0-or-later
"""The same application in a web browser: ``app --web [HOST:PORT] [--res COLSxROWS|auto]``, or to several people
with accounts: ``app --web-config FILE`` (the hosted mode, docs/multiuser-web.md).

An application calls ``launch()`` first thing in its ``main``::

    def main() -> None:
        if web.launch():  # --web given: the browser runs the app until the server stops
            return
        MyApp().run()

Without ``--web`` nothing changes: ``launch()`` returns False and the application runs in its terminal. With
it, ``launch()`` serves the application to a browser and returns True when the server stops. Each browser tab is
a session of its own: the application started again, as a child process, with the same arguments less the web
ones, speaking Textual's web protocol (``textual.drivers.web_driver``). Nothing of the application changes: it
is the same TUI, drawn by a terminal in the page.

- ``--web`` alone serves on ``127.0.0.1:8000``; ``--web 127.0.0.1:9090``, ``--web :9090``, ``--web localhost``
  and ``--web [::1]:9090`` (IPv6 in brackets) choose the address. ``--web=ADDRESS`` is never ambiguous; after a
  bare ``--web`` the next argument is taken as the address only when it looks like one.
- ``--res 120x60`` fixes the terminal at 120 columns by 60 rows of cells, whatever the browser's size (the page
  scales it); ``--res auto`` (the default) follows the browser window.
- Only loopback addresses are served (127.0.0.0/8, ::1, ``localhost``). The page is opened with a URL that holds
  a secret token, printed once on the terminal; see ``turboframe.web.server`` for what protects the server.

The hosted mode: ``app --web-config FILE [--web ADDRESS] [--res SIZE]`` serves the application to the accounts
of the configuration (``turboframe web configure`` writes it), each signing in from TurboFrame's login desktop.
Only an application that declares it supports the mode serves it: ``launch(hosted=True)`` says that it starts
programs only through TurboFrame (or checks ``turboframe.hosting.current().programs_allowed`` first). ``--web``
and ``--res`` then replace the file's ``server.listen`` and ``server.res``, under the file's rules (a network
address needs TLS; behind a proxy, loopback only).

The server needs the ``web`` extra (aiohttp), the hosted mode the ``hosted`` extra too; this module needs
neither, so an application can import it always.
"""

from __future__ import annotations

import ipaddress
import os
import re
import sys
from dataclasses import dataclass

from turboframe.i18n import _

__all__ = ["DEFAULT_HOST", "DEFAULT_PORT", "MAX_COLS", "MAX_ROWS", "MIN_COLS", "MIN_ROWS", "WEB_CHILD_ENV",
           "WebOptions", "WebUsageError", "child_argv", "is_loopback", "launch", "parse_address", "parse_res",
           "split_web_args"]

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8000
MIN_COLS, MIN_ROWS = 20, 10
MAX_COLS, MAX_ROWS = 500, 300
WEB_CHILD_ENV = "TURBOFRAME_WEB_CHILD"  # set in a session's process: it never serves again (no recursion)

_ADDRESS = re.compile(r"^(\[[0-9A-Fa-f:.]+\]|[A-Za-z0-9.-]*)(?::(\d+))?$")


class WebUsageError(ValueError):
    """A ``--web`` or ``--res`` the launcher cannot use; the message says why, for the user."""


@dataclass(frozen=True)
class WebOptions:
    """Where to serve and the terminal's size: ``res`` (columns, rows) fixed, or None to follow the browser."""

    host: str = DEFAULT_HOST
    port: int = DEFAULT_PORT
    res: tuple[int, int] | None = None
    config: str | None = None  # --web-config FILE: the hosted mode
    listen: str | None = None  # the --web ADDRESS as given (None: not given)
    res_given: bool = False

    @property
    def url_host(self) -> str:
        """The host as a URL writes it (an IPv6 address in brackets)."""
        return f"[{self.host}]" if ":" in self.host else self.host


def is_loopback(host: str) -> bool:
    """``host`` is this machine only: ``localhost`` or a loopback address (127.0.0.0/8, ::1)."""
    if host.lower() == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def parse_address(text: str | None, *, loopback_only: bool = True) -> tuple[str, int]:
    """``HOST:PORT``, ``HOST``, ``:PORT`` or ``[IPV6]:PORT`` as ``(host, port)``; empty or None is the default.
    Only loopback hosts are accepted (``WebUsageError`` says why another one is not), unless ``loopback_only`` is
    False: the hosted mode's configuration, which requires TLS for the others (``turboframe.web.config``)."""
    text = (text or "").strip()
    match = _ADDRESS.match(text)
    if match is None:
        raise WebUsageError(_("--web {value}: not an address (HOST:PORT, :PORT, or [IPv6]:PORT)").format(value=text))
    host, port_text = match.group(1) or DEFAULT_HOST, match.group(2)
    host = host[1:-1] if host.startswith("[") else host
    if ":" in host:
        try:
            ipaddress.IPv6Address(host)
        except ValueError:
            raise WebUsageError(_("--web {value}: not an IPv6 address").format(value=text)) from None
    port = DEFAULT_PORT if port_text is None else int(port_text)
    if not 1 <= port <= 65535:
        raise WebUsageError(_("--web {value}: the port must be from 1 to 65535").format(value=text))
    if loopback_only and not is_loopback(host):
        raise WebUsageError(_("--web {value}: only this machine's addresses are served (127.0.0.1, localhost, "
                              "[::1]); serving to a network is not supported").format(value=text))
    return host, port


def parse_res(text: str | None) -> tuple[int, int] | None:
    """``COLSxROWS`` (cells, not pixels) as ``(cols, rows)``; ``auto``, empty or None is None (follow the
    browser). The size must be from ``MIN_COLS``x``MIN_ROWS`` to ``MAX_COLS``x``MAX_ROWS``."""
    text = (text or "auto").strip().lower()
    if text == "auto":
        return None
    match = re.fullmatch(r"(\d+)x(\d+)", text)
    if match is None:
        raise WebUsageError(_("--res {value}: COLSxROWS (120x60) or auto").format(value=text))
    cols, rows = int(match.group(1)), int(match.group(2))
    if not (MIN_COLS <= cols <= MAX_COLS and MIN_ROWS <= rows <= MAX_ROWS):
        raise WebUsageError(_("--res {value}: from {low} to {high} cells").format(
            value=text, low=f"{MIN_COLS}x{MIN_ROWS}", high=f"{MAX_COLS}x{MAX_ROWS}"))
    return cols, rows


def _looks_like_address(text: str) -> bool:
    return bool(text) and not text.startswith("-") and (text.startswith((":", "[")) or ":" in text
                                                        or text.lower() == "localhost"
                                                        or re.fullmatch(r"\d+(\.\d+){3}", text) is not None)


def split_web_args(args: list[str]) -> tuple[WebOptions | None, list[str]]:
    """``args`` (without the program) as ``(options, the rest)``: ``options`` is None without ``--web`` or
    ``--web-config``. ``--res`` without either is a ``WebUsageError``, as is a value given twice. The rest keeps its
    order. With ``--web-config`` the address may be any (the configuration's rules apply to it)."""
    web: str | None = None
    res: str | None = None
    config: str | None = None
    seen_web = seen_res = seen_config = False
    rest: list[str] = []
    i = 0
    while i < len(args):
        arg = args[i]
        if arg == "--":
            rest += args[i:]
            break
        if arg == "--web-config" or arg.startswith("--web-config="):
            if seen_config:
                raise WebUsageError(_("--web-config given twice"))
            seen_config = True
            if arg.startswith("--web-config="):
                config = arg[len("--web-config="):]
            elif i + 1 < len(args) and not args[i + 1].startswith("-"):
                config = args[i + 1]
                i += 1
            if not config:
                raise WebUsageError(_("--web-config needs the configuration file"))
        elif arg == "--web" or arg.startswith("--web="):
            if seen_web:
                raise WebUsageError(_("--web given twice"))
            seen_web = True
            if arg.startswith("--web="):
                web = arg[len("--web="):]
            elif i + 1 < len(args) and _looks_like_address(args[i + 1]):
                web = args[i + 1]
                i += 1
        elif arg == "--res" or arg.startswith("--res="):
            if seen_res:
                raise WebUsageError(_("--res given twice"))
            seen_res = True
            if arg.startswith("--res="):
                res = arg[len("--res="):]
            elif i + 1 < len(args):
                res = args[i + 1]
                i += 1
            else:
                raise WebUsageError(_("--res needs a size: COLSxROWS or auto"))
        else:
            rest.append(arg)
        i += 1
    if seen_config:
        host, port = parse_address(web, loopback_only=False)
        return WebOptions(host, port, parse_res(res), config=config, listen=web if seen_web else None,
                          res_given=seen_res), rest
    if not seen_web:
        if seen_res:
            raise WebUsageError(_("--res goes with --web"))
        return None, rest
    host, port = parse_address(web)
    return WebOptions(host, port, parse_res(res)), rest


def child_argv(rest: list[str]) -> list[str]:
    """The command that starts the application again with ``rest`` as its arguments: the same interpreter and
    script (or ``-m`` module) as now, or the frozen executable itself. Never a shell."""
    if getattr(sys, "frozen", False):  # PyInstaller and the like: the executable is the application
        return [sys.executable, *rest]
    original = list(getattr(sys, "orig_argv", []) or [])
    head: list[str] = [sys.executable]
    # the interpreter's own options and the script or module, as this process was started
    tail = original[1:]
    while tail:
        token = tail.pop(0)
        if token == "-m" and tail:
            head += ["-m", tail.pop(0)]
            break
        if token == "-c" and tail:
            head += ["-c", tail.pop(0)]
            break
        if token.startswith("-") and token != "-":
            head.append(token)
            if token in ("-W", "-X") and tail:
                head.append(tail.pop(0))
            continue
        head.append(token)  # the script
        break
    else:
        head.append(sys.argv[0])
    return [*head, *rest]


def launch(argv: list[str] | None = None, *, title: str | None = None, max_sessions: int = 4,
           open_browser: bool = False, hosted: bool = False, hosted_env: tuple[str, ...] = ()) -> bool:
    """Serve the application to a browser when ``argv`` (by default ``sys.argv``) has ``--web`` (or, with
    ``hosted``, ``--web-config``); True once the server stopped (Ctrl+C), False without them: the application then
    runs in its terminal as always.

    ``hosted=True`` declares that the application supports the hosted mode (docs/multiuser-web.md, 9): it starts
    programs only through TurboFrame, or checks ``turboframe.hosting.current().programs_allowed`` first.
    ``hosted_env`` names environment variables of the server its sessions get (8.3); nothing else of the
    server's environment reaches them.

    A usage error, a missing extra, an invalid configuration or a port in use ends the program with a message and
    exit status 2. In a session's own process (``WEB_CHILD_ENV``) it returns False: the web arguments were removed,
    and a nested ``--web`` is refused rather than served again."""
    args = list(sys.argv if argv is None else argv)[1:]
    try:
        options, rest = split_web_args(args)
    except WebUsageError as exc:
        print(exc, file=sys.stderr)
        raise SystemExit(2) from None
    if options is None:
        return False
    if os.environ.get(WEB_CHILD_ENV):
        print(_("--web is not served from a web session"), file=sys.stderr)
        raise SystemExit(2)
    if options.config is not None:
        _serve_hosted(options, rest, title=title, hosted=hosted, hosted_env=hosted_env)
        return True
    try:
        from turboframe.web.server import WebServer
    except ImportError as exc:  # aiohttp: the web extra
        print(_("--web needs the web extra: pip install \"turboframe[web]\" ({why})").format(why=exc),
              file=sys.stderr)
        raise SystemExit(2) from None
    server = WebServer(child_argv(rest), options, title=title, max_sessions=max_sessions)
    try:
        server.serve(open_browser=open_browser)
    except OSError as exc:  # the port is taken, the address is not this machine's
        print(_("cannot serve on {where}: {why}").format(where=f"{options.url_host}:{options.port}",
                                                         why=exc.strerror or exc), file=sys.stderr)
        raise SystemExit(2) from None
    return True


def _fail(text: str) -> None:
    print(text, file=sys.stderr)
    raise SystemExit(2)


def _serve_hosted(options: WebOptions, rest: list[str], *, title: str | None, hosted: bool,
                  hosted_env: tuple[str, ...]) -> None:
    """``--web-config``: load and check the file, apply ``--web`` and ``--res``, serve until stopped."""
    if not hosted:
        _fail(_("this application does not support the hosted web mode (--web-config): it has not declared it "
                "with launch(hosted=True)"))
    try:
        import dataclasses

        from turboframe import isolation
        from turboframe.web import config as config_mod
        from turboframe.web.hosted import HostedServer, login_command
    except ImportError as exc:  # aiohttp, ruamel.yaml, argon2-cffi
        _fail(_("--web-config needs the web and hosted extras: pip install \"turboframe[web,hosted]\" ({why})").format(
            why=exc))
    try:
        config = config_mod.load(options.config)
    except config_mod.ConfigError as exc:
        _fail(str(exc))
    except OSError as exc:
        _fail(_("cannot read {file}: {why}").format(file=options.config, why=exc.strerror or exc))
    for warning in config.warnings:
        print(_("warning: {problem}").format(problem=warning), file=sys.stderr)
    server = config.server
    if options.listen is not None:
        if server.behind_proxy and not is_loopback(options.host):
            _fail(_("--web {value}: behind a proxy, listen on this machine's loopback address only").format(
                value=options.listen))
        if not server.tls and not server.behind_proxy and not is_loopback(options.host):
            _fail(_("--web {value}: a network address needs tls in the configuration").format(value=options.listen))
        server = dataclasses.replace(server, host=options.host, port=options.port)
    if options.res_given:
        server = dataclasses.replace(server, res=options.res)
    config = dataclasses.replace(config, server=server)
    try:
        login_command()  # a frozen executable without the login hook stops here
        hosted_server = HostedServer(child_argv(rest), config, title=title, hosted_env=hosted_env)
        hosted_server.serve()
    except WebUsageError as exc:
        _fail(str(exc))
    except isolation.IsolationUnavailable as exc:
        _fail(str(exc))
    except OSError as exc:
        _fail(_("cannot serve on {where}: {why}").format(where=f"{server.host}:{server.port}",
                                                         why=exc.strerror or exc))
