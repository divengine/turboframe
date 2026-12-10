# The web mode (`turboframe.web`)

Status: in v0.3.0 (issue [#67](https://github.com/divengine/turboframe/issues/67)); 4.2, an application with a
console, since v0.4.0. How to use it is in the
wiki's "Web Mode" guide; this document is how it is built and why. The hosted mode for several people with
accounts (`--web-config`, v0.5.0) is [multiuser-web.md](multiuser-web.md) and its guide [hosted-web.md](hosted-web.md).

`app --web [HOST:PORT] [--res COLSxROWS|auto]` serves the same application to a web browser. Nothing of the
application changes: each browser tab runs the application's own process, as it runs in a terminal, and the page
is a terminal that shows what it draws and sends it the keys and the mouse. There is no second UI.

## 1. Pieces

| Piece | Where | What it does |
|---|---|---|
| Launcher | `turboframe.web` (no extra) | `launch()`, called first in an application's `main`: parses `--web` and `--res`, validates them, builds the child's command and runs the server. Without `--web` it returns False and nothing else happens. |
| Server | `turboframe.web.server` (extra `web`: aiohttp) | the page, the static files and the WebSocket; one session (the application's process) per tab; the security checks; the life of the processes. |
| Client | `turboframe/web/static/client.js` | xterm.js in the page; fixed or automatic size; the WebSocket messages. |
| Terminal | `turboframe/web/static/xterm.js`, `xterm.css`, `addon-fit.js` | xterm.js 6.0.0 and @xterm/addon-fit 0.11.0 (MIT), pinned and shipped in the package: no CDN, no network, no external fonts. |
| Protocol | Textual (`textual.drivers.web_driver.WebDriver`) | the application's side, already in Textual. |

## 2. The protocol

The server starts the application with `TEXTUAL_DRIVER=textual.drivers.web_driver:WebDriver`, so Textual speaks
its web protocol on the process's standard streams instead of driving a terminal:

- Out (standard output): any text, then a `__GANGLION__` line, then packets: one type byte, a 4-byte big-endian
  length, the payload. `D` is data for the terminal (the escape sequences a terminal would get). `M` is JSON meta:
  `exit` (the application ended), `open_url`. `P` (packed file deliveries) is not served: downloads are not part of
  the web mode yet.
- In (standard input): `D` packets are the bytes a terminal would send (keys, mouse reports, pastes), `M` packets
  are `resize` (width, height), `focus`, `blur` and `quit`.

Escape and Alt+letter, on Windows. Textual waits `ESCDELAY` (100 ms) after an Escape for what may follow it, and
gives a lone Escape, and an Escape and a letter (Alt+X), only on its parser's next tick; complete sequences (F-keys,
the mouse) come at once (`test_textual_resolves_escape_and_alt_keys_on_a_tick` pins this). Its web driver ticks after
each read of its input. On Linux that read has a timeout, so the tick comes on time; on Windows
(`_input_reader_windows`) it blocks until more input arrives, so Escape (closing a menu) and Alt+X waited for the next
key. The browser tests on Windows found it, and the server's trace showed Alt+X reaching the server but not the
application. The server works around it: after a browser message with an Escape in it, it sends, 150 and 400 ms
later (more with a larger `ESCDELAY`), a meta packet of a type the driver ignores (`turboframe-tick`), which only
wakes the read so the parser ticks. An empty `D` packet would not do: Textual's parser takes empty input as the end
of its input.

Between the page and the server, a WebSocket carries the data as binary messages and JSON text messages from the
page: `["stdin", text]`, `["resize", {"width", "height"}]`, `["focus"]`, `["blur"]`, `["ping", value]`.
Anything else is ignored. `COLUMNS` and `ROWS` give the first size.

## 3. Sizes

- `--res COLSxROWS` (from `MIN_COLS`x`MIN_ROWS`, 20x10, to `MAX_COLS`x`MAX_ROWS`, 500x300): the application
  starts at that size and the server ignores every resize from the page. The page creates the terminal with those
  columns and rows and fits it to the window by its font size: one step per animation frame, because xterm.js
  measures a new font on its next frame, until the cells fit and fill one side. The cells are drawn sharp. A first
  version scaled the terminal with a CSS transform, and fractional scales left seams between the rows of xterm's
  DOM renderer.
- `--res auto` (the default): xterm's fit addon follows the window, and each new size goes to the server, which
  passes it on within the same bounds.

## 4. Security

A page on any site can talk to any port of this machine: the browser is the attacker's way in. What the server
does about it:

| Threat | Answer |
|---|---|
| Another machine on the network | only loopback addresses are served (`is_loopback`: 127.0.0.0/8, `::1`, `localhost`); `--web 0.0.0.0` is refused with a message. There is no supported way to serve to a network. |
| Another local user, or a page that guesses the port | a secret token (`secrets.token_urlsafe(32)`) in the URL to open, printed once. It opens **once**, within `TOKEN_TTL` (10 minutes), for a cookie (another secret), HttpOnly, SameSite=Strict, `Max-Age` `COOKIE_TTL` (12 hours, also enforced by the server). The page and the WebSocket need the cookie; the comparisons are constant-time. See 4.1. |
| DNS rebinding (an attacker's name resolved to 127.0.0.1) | every request's `Host` must name the address served (and `localhost`); another one gets 421. |
| A page of another site opening the WebSocket (CSWSH) | the WebSocket's `Origin` must be `http://` plus the request's own `Host`; a missing or other origin gets 403. The SameSite cookie is not sent from another site either. |
| Code injected into the page | `Content-Security-Policy`: scripts, styles, fonts and connections from this server only, no frames, no forms; plus `nosniff`, `no-referrer`, `Cache-Control: no-store`. |
| A command run by the browser | none: the command is the application's, fixed when the server started (`child_argv`, never a shell); the page's messages are only keys, sizes and focus. An application with a console is the exception: see 4.2. |
| Resource exhaustion | `max_sessions` (4 by default; 429 beyond) and `MAX_MESSAGE` (1 MiB per WebSocket message); the static route serves a fixed list of files. |
| Secrets in logs | no access log; the token appears only on the terminal that started the server, and is spent once used. `TURBOFRAME_WEB_TRACE`, which records what the pages send (keys included), is for the tests only. |
| A request to read the clipboard (OSC 52 `?`) | never answered: the page only writes to the clipboard (5). |

### 4.1 The token's life

- Issued when the server starts listening; it opens the page once, within `TOKEN_TTL`. Unused, it expires: a URL
  forgotten in a scrollback opens nothing ten minutes later.
- Opening it sets the cookie and redirects to `/`: the token leaves the address bar. The browser keeps the first URL
  in its history; once used, that URL opens nothing for another browser ("opened already"), and the browser that
  used it gets in by its cookie.
- The cookie lets that browser in, tabs and reloads included, for `COOKIE_TTL`; the server checks the time itself,
  not only the browser's `Max-Age`. Another browser cannot join with the same address: one browser per server run.
- The cookie is named `turboframe_session_<port>`. A browser sends a host's cookies to every port of it, so two
  servers on one machine (two applications, or one at two sizes) would otherwise overwrite each other's cookie.
- Revocation: restarting the server. Both secrets are new; every cookie and address stops working, and the
  sessions end with the old server.
- No renewal: the cookie is not extended while in use. After `COOKIE_TTL`, or in another browser, another profile or
  a private window (none has the cookie), getting in needs a restart and its new address.
- **The cookie's expiry stops new sessions; it does not end the connections already open.** The cookie is checked
  when a page or a WebSocket opens, not while it is open: a session open at `COOKIE_TTL` lasts until its tab closes,
  as a terminal does, and a reload or a new tab after that is refused. To end open sessions: close their tabs, or
  stop or restart the server (which ends them all).
- A cookie of another port, or the unnamed `turboframe_session` of a TurboFrame before v0.3.0, is ignored: each
  server reads only its own name.
- Two requests with the token at the same moment let one browser in: the token is checked and spent with no
  `await` between, so the other one is refused ("opened already").
- An address not opened yet is as secret as a password until it expires: whoever opens it first gets in.
- Where the token is: the terminal that started the server (and a file, if its output is redirected: keep it
  private), the browser's history once spent. Never in a log of the server's, never in the `Referer` (no-referrer,
  and the page has no outside link).

TLS is not used: the traffic stays on loopback. Serving to a network would need TLS and real authentication, and
is a follow-up, not a configuration.

### 4.2 An application with a console gives a shell

The console ([console.md](console.md)) runs a shell or another program in a window of the application. In web mode
that window is in the browser, so **whoever has the browser's session has a shell on this machine, as the user who
started the server**: the printed address (until it is opened or expires) and the session cookie (12 hours) are
then credentials for a shell, and an open console outlives the cookie's expiry. The checks above keep out another
machine, another site and another local user without the address; they do nothing against what already acts as
this user in the browser or on the machine, nor against a port forwarded with SSH, whose user has the shell too.

So `ConsoleMixin` offers its New console command in web mode only when the application sets
`CONSOLE_IN_WEB = True` (False by default), and never opens a console by itself; a `ConsoleWindow` opened directly
is the application's decision. The example `examples/console` sets it, because it is about consoles, and warns
about it in its docstring. The reasoning is in [console.md](console.md), 6.1.

## 5. Copying to the clipboard

An application copies with Textual's `copy_to_clipboard(text)` (the editor's Ctrl+C, for one), which writes OSC 52
(`ESC ] 52 ; c ; <base64> BEL`). xterm.js ignores it by itself; the page handles it (`registerOscHandler(52)`):

- a write goes to the system clipboard through `navigator.clipboard.writeText`, which the browser allows on a
  secure context (`localhost` and `127.0.0.1` are) and, in some browsers, only soon after a key or a click (the
  copy follows the key that asked for it, so it is in time);
- a read (`?`) is never answered: the application cannot see what the clipboard holds;
- at most 1 MiB of base64; anything that is not base64 is ignored; a refusal of the browser is silent.

The browser test copies a line with Ctrl+C in the workbench's editor and reads it back from the clipboard, and
checks that a read request sends nothing back.

## 6. Sessions and processes

- One tab, one session: the WebSocket opens, `process.start(*argv, group=True)` starts the application (a
  process group of its own on POSIX, tracked by `turboframe.process`), and two tasks pump its output and its errors.
- The tab closes or reloads (the page asks first): the server sends `quit`; after `QUIT_GRACE` (5 s) without an end
  it kills the process group. On Windows `kill_group` kills the process alone: the application's own exit (on
  `quit`) ends what it started, as it does in a terminal.
- The application exits by itself (Alt+X): its `exit` meta ends the session, and the page says so.
- Ctrl+C on the server (SIGINT or SIGTERM; on Windows Ctrl+C, and Ctrl+Break through a SIGBREAK handler, since
  by default it ends the process with no cleanup) ends every session, then the server, then `process.kill_all()`.
- A session's process has `TURBOFRAME_WEB_CHILD` set and its command has no web arguments: it cannot serve again
  (no recursion), and a nested `--web` is refused.
- An application that ends with an error has the end of its error output printed by the server.
- A server started again on the same port right after a stop binds at once: the stop closed the browser's
  connections from its side, which leaves them in TIME_WAIT there for a minute, and the socket is bound with
  `SO_REUSEADDR` as asyncio sets it on POSIX (it is not set on Windows). A port another server listens on is still
  refused, with exit status 2.

## 7. Launching an application

`child_argv(rest)` rebuilds the command that started the application: the same interpreter with its options and
the script or `-m module` (from `sys.orig_argv`), or the frozen executable itself (`sys.frozen`, PyInstaller), with
the application's arguments less `--web` and `--res`. After a bare `--web`, the next argument is taken as the
address only when it looks like one (`:port`, `host:port`, `[v6]`, `localhost`, a dotted IPv4), so `app --web
folder` keeps `folder` for the application. `--web=ADDRESS` is never ambiguous.

The frozen path: the executable must carry `turboframe/web/static` as data, and Textual's web driver, which
Textual imports by the name in `TEXTUAL_DRIVER`, so PyInstaller's analysis does not find it. Verified with
PyInstaller 6.22.3 on Linux, freezing `examples/workbench/workbench.py`:

```bash
pyinstaller --onedir --name workbench --collect-data turboframe --collect-data textual \
    --collect-submodules textual.drivers examples/workbench/workbench.py
dist/workbench/workbench FOLDER --web 127.0.0.1:9393 --res 100x30
```

The executable served the page from its own data, each session started the executable itself (`sys.frozen`), the
workbench was drawn in Chromium at 100x30, Alt+X ended the session, and Ctrl+C ended the server with status 0 and no
process left. (`--collect-data turboframe` also brings TurboFrame's `locale/`.)

`collect_all` (`--collect-all turboframe --collect-all textual --collect-all textual_vision`), the recipe divide's
spec uses, carries both as well. CI checks it on every pull request on Linux and Windows (job `frozen`): it builds
`tests/web_app.py` as one file that way and serves it to Chromium (`acceptance/web`, RT-WEB-7, run when
`TURBOFRAME_WEB_FROZEN` names the executable). The page comes from the executable's data, the session is the
executable itself, F10 and Alt+X reach it, a reload starts a new one, and stopping the server (Ctrl+C, or Ctrl+Break
on Windows) leaves no process. Either way the build environment needs the `web` extra (aiohttp) installed.

## 8. Decisions

- **Reuse what holds, write what must hold.** textual-serve (MIT) was evaluated first, as #67 asks. Its protocol
  is Textual's and is reused. Its server launches the command with `create_subprocess_shell`, has no
  authentication, no `Host` or `Origin` check and no limits, and its `stop()` waits forever on an application that
  does not quit. Its client is a minified bundle whose terminal always fits its container, so a fixed size needs
  patching it, and its page loads Google fonts. The spike (in #67) showed a small client on xterm.js doing both
  sizes; TurboFrame keeps that client and its own server.
- **aiohttp** for the server (the `web` extra): HTTP and WebSocket in one dependency, and the one textual-serve
  and Textual's ecosystem use.
- **Assets in the package** rather than a CDN: offline, pinned, reviewed. Updating xterm.js is a reviewed change
  of `static/` and of `LICENSE-xterm.txt`.
- **Loopback only.** The MVP serves this machine; a network mode needs TLS and accounts. That is the hosted web
  mode, a separate mode designed in [multiuser-web.md](multiuser-web.md) (#90); this one does not change.

## 9. Limits

- A browser keeps some keys for itself. Chromium does not give a page Ctrl+W, Ctrl+T, Ctrl+N or Ctrl+Tab, among
  others, and the operating system keeps its own. Ctrl+P, F-keys (F5 included: xterm.js handles it, so the page is
  not reloaded), Alt+letters and the mouse reach the application.
- Pasting is the browser's: what it pastes into the terminal reaches the application as typed text.
- Downloads, uploads, reconnection to a session after a reload, several users and a reverse proxy are not part of
  it.

## 10. Tests

- `tests/test_web.py`: the launcher (addresses, IPv6, ports, loopback, sizes, the split of the arguments, the
  child's command, the recursion guard, a port in use), without the extra.
- `tests/test_web_server.py`: the server with `tests/web_app.py` behind it: the token and the cookie, `Host` and
  `Origin`, the CSP, the static files, a fixed size the browser cannot change, an automatic one, bad messages,
  independent and limited sessions, and the application ending with its tab, with the server and by itself.
- `acceptance/web/test_web_browser.py` (CI job `web`, Linux and Windows): Chromium through Playwright, the URL the
  launcher printed: 120x60 kept through window sizes (and fitted to them), auto, a second tab and its end, a
  reload, the workbench example (Alt+S and Escape on a menu, Ctrl+P, Unicode typed in the editor, F5, the
  question about unsaved changes), a click on the menu bar, clicks on it right after a click on the desktop (#73),
  and the editor's copy reaching the clipboard while a read request goes unanswered. Screenshots are kept as
  evidence, and a failed wait prints each page's screen and what the pages sent (`TURBOFRAME_WEB_TRACE`, a trace
  the server writes for the tests).
