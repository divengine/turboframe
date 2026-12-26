# The multiuser web mode (design, v0.5.0)

Status: built, in v0.5.0, issue [#90](https://github.com/divengine/turboframe/issues/90); how to use it is
[hosted-web.md](hosted-web.md). This document is the decision record (ADR), the audit of the web mode
of v0.4.0 it starts from, the configuration, the public contracts and the plan of small pull requests. It is
reviewed before any code; what building it changes is added at the end, as [console.md](console.md) did.

The web mode of v0.3.0 ([web.md](web.md)) serves one application to one browser on this machine. The multiuser
web mode serves it to several people over a network: each signs in with an account the administrator declared in
a YAML file, works in the workspaces assigned to them, and keeps their sessions apart from everybody else's.

## 1. Decision (ADR)

**Context.** `app --web` serves loopback only, to the one browser that opened the printed address. It has no
accounts, no TLS, no reconnection and no workspaces, and every session runs as the user who started the server,
in the server's folder, with the server's environment. Applications built on TurboFrame need to be offered to
several people on a network without each of them writing a server, and without a database, a directory service or
an identity provider.

**Decision.**

1. A second, explicit mode, the *hosted* web mode, is started by `--web-config FILE`. `--web` alone stays as it is
   (loopback, one browser, the printed address). Native mode does not change.
2. The configuration is one YAML file (accounts may live in a second file it names), validated whole before the
   server starts. Every TurboFrame application reads the same file with the same options: the mode is
   TurboFrame's, not the application's.
3. Accounts are local: an id, a display name, an Argon2id hash of the password, enabled or not, and the workspaces
   assigned. No identity provider, no public sign-up, no account on first start. A small `Authenticator`
   contract lets a later version, or an application, pass another source of accounts as an object; there is no
   plugin system and nothing is discovered.
4. A command line tool, the same for every application (`turboframe web ...`), creates and changes the file:
   a guided `configure`, and commands to add users, change passwords, disable accounts, assign workspaces and
   check the file. Passwords are typed hidden, twice, and only their hash is written.
5. Before signing in, a browser gets only a throwaway login context: a TurboFrame desktop with no menu bar and no
   status line and the standard login dialog, in a process of its own that runs none of the application's code
   (7.1) and has no workspace, no account data and no application state. The application's process starts only
   after the server has verified the password.
6. In the hosted mode the application's desktop gets a **User** menu (Profile, Logout) from TurboFrame.
7. Sessions are the server's: limits per user and in total, idle and absolute expiry, reconnection within a
   grace period after a dropped connection, and deliberate logout that ends them.
8. Each workspace is a folder on the server, its root. TurboFrame's file components see it through a rooted
   virtual file system (VFS) in which `/` is that root and nothing outside it can be named.
9. **The VFS is not a sandbox.** An application, a console, a language server or `git` can call the operating
   system directly. So in the hosted mode, consoles and running programs are refused unless the server runs the
   sessions in an effective operating system sandbox. The core of v0.5.0 is built with them refused. Section 11
   gives one isolation interface with a backend per platform: bubblewrap on Linux (approved), AppContainer on
   Windows (its gate passed), none on macOS, where programs and consoles stay disabled with a message. Never a
   silent run without isolation. An application must declare
   that it supports the hosted mode (`launch(hosted=True)`); one that has not is refused with a message.

**Consequences.**

- Without the isolation backend, only applications that edit and view files in their workspace (the workbench
  example) can be hosted. divide, turbodoo and Turbops run language servers, debuggers, `git`, Odoo or SSH: they
  need the backend of section 11, and the matrix in section 12 says what else each would need.
- Linux and Windows both serve the hosted mode. Only Linux would run programs in it, with the backend; Windows
  has no backend. Sections 4.2, 10 and 11 say what differs between them.
- Two new dependencies, in a new extra `hosted`: `argon2-cffi` and `ruamel.yaml` (section 13).

**Rejected.**

- *An identity provider (OIDC, LDAP) or a trusted proxy's header as the only way in*: decided against for the
  first version by the owner; the YAML accounts are enough, and the `Authenticator` contract keeps the door open.
- *An HTML login form*: the first screen is TurboFrame's own desktop and dialog, as the rest of the application.
- *Starting the application and asking for the password inside it*: the application, its workspace and its data
  would exist before anybody signed in.
- *Plugins or entry points for authenticators, isolation backends or menus*: objects passed explicitly, as every
  other TurboFrame extension point (architecture.md, 3.3 and 4.2).
- *Trusting the VFS to separate users*: it constrains TurboFrame's components, not the process.
- *A container system or an infrastructure manager* (Docker, Podman, Kubernetes, systemd units per session) as the
  isolation: section 11 uses bubblewrap, one existing program, and no daemon.
- *Starting the login desktop from the application's own entry point*: the application's code before
  `launch()` would run for anybody who opens the page (7.1).

## 2. Audit of the web mode in v0.4.0

What `turboframe.web` and `turboframe.web.server` do today, and what each point means for the hosted mode. Nothing
here is a defect of the local mode, which is built for one user on one machine.

| # | Today | For the hosted mode |
|---|---|---|
| A1 | `parse_address` refuses every address that is not loopback. | The hosted mode binds the address in its file; a non-loopback address needs TLS (or a TLS proxy on the same machine, 6.2). The local mode keeps the refusal. |
| A2 | No TLS: plain HTTP on loopback. | `aiohttp` serves TLS from a certificate and key in the file; TLS 1.2 or later; HSTS when served over TLS. |
| A3 | One token, printed once, exchanged for one cookie: one browser per server run; no identity. | Accounts and an authentication cookie per signed-in browser, renewed at sign-in, expiring and revocable on the server. |
| A4 | The cookie has no `Secure` flag and its name depends on the port. | `__Host-turboframe_<ID>` with `Secure`, `HttpOnly`, `SameSite=Strict`, `Path=/` (6.5); the local mode keeps its cookie. |
| A5 | `Host` must name the bound address; the WebSocket's `Origin` must be `http://` plus the `Host`. | `Host` and `Origin` checked against the configured public URL (`https://` under TLS or a proxy). |
| A6 | A session lives exactly as long as its WebSocket: a dropped connection ends the application. | A session outlives its connection for `reconnect_grace`; the same signed-in browser takes it back; then it ends. |
| A7 | `max_sessions` counts every tab of the one browser; no idle limit. | Limits in total and per user, a limit on login contexts, idle and absolute expiry. |
| A8 | **The child gets the server's whole environment** (`dict(os.environ, ...)`). | The child's environment is built from an allow-list; the server's secrets, proxies' credentials and the like never reach a session. |
| A9 | The child runs in the server's folder with the server's `HOME`: every session shares `~/.config`, histories and recent files. | Each account has its own state folder (home, config, cache, temp); the session runs in its workspace root. |
| A10 | The end of a failed session's error output is printed on the server's terminal. | It may hold a user's data: the hosted log records metadata only (who, when, which session, exit status). |
| A11 | `TURBOFRAME_WEB_TRACE` writes every key the pages send, for the tests. | Refused in the hosted mode: it would record passwords. |
| A12 | Consoles are offered on the web only when the application sets `CONSOLE_IN_WEB`. | In the hosted mode they are refused whatever the application sets, unless the execution policy allows them (9). |
| A13 | `turboframe.process.start`, `run` and `communicate`, and the console's `LocalChannel`, start any program. | They refuse in the hosted mode unless the execution policy allows it (9). Programs an application starts by itself are its own responsibility: hence `launch(hosted=True)`. |
| A14 | On Windows `kill_group` kills the session's process alone. | The hosted mode puts each session in a job object (as the console already does for its programs) so that ending a session ends what it started. |
| A15 | No limit on failed attempts (there are none to make). | Attempts limited per account and per client address, with a growing delay; the same answer and about the same time for an unknown account and a wrong password. |
| A16 | The server prints the address with the token. | The hosted mode prints only where it listens; there is no token. |
| A17 | The page's protocol has no messages for sign-in, sign-out or reconnection. | New messages (7.3), and a small change to `client.js`. |

Kept as they are, because they hold for the hosted mode: the fixed command (`child_argv`, never a shell), the
Content-Security-Policy and the other headers, the fixed list of static files, `MAX_MESSAGE`, no access log, the
WebSocket heartbeat, and the end of a session (quit, then kill after `QUIT_GRACE`).

## 3. What an administrator does

```bash
pip install "turboframe[hosted]"          # with the application
turboframe web configure                  # guided: file, address, TLS, limits, first workspace, first account
turboframe web user add ana               # asks the password twice, hidden; writes its Argon2id hash
turboframe web workspace add docs /srv/turboframe/docs
turboframe web user workspaces ana docs
turboframe web config check               # validates the file, its permissions and every reference
myapp --web-config /etc/myapp/web.yaml    # serves it
```

Changes to accounts, workspaces and limits take effect when the server restarts (13.3 says why). `config check`
reads the file the way the server does and exits non-zero on any error, so it can run before a restart.

## 4. Configuration

### 4.1 The file

```yaml
version: 1

server:
  listen: "0.0.0.0:8443"              # HOST:PORT; [IPv6]:PORT
  public_url: "https://apps.example.org:8443"   # what browsers open; Host and Origin are checked against it
  tls:
    certificate: /etc/myapp/tls/cert.pem
    key: /etc/myapp/tls/key.pem
  # behind_proxy: true                # instead of tls: listen on loopback behind a TLS proxy on this machine (6.2)
  res: auto                           # or COLSxROWS, as --res
  state: /var/lib/myapp/web           # one folder per account below it: home, config, cache, temp

sessions:
  max_total: 16                       # application sessions on this server
  max_per_user: 3
  max_login: 8                        # login contexts (processes) at once, all browsers together
  idle: 30m                           # no input for this long: the session ends
  lifetime: 12h                       # a sign-in lasts at most this long
  reconnect_grace: 2m                 # a dropped connection's session waits this long to be taken back
  on_logout: end                      # the only value in v0.5.0: logout ends the account's sessions in that browser

login:
  attempts: 5                         # failed attempts per account, and per client address, within window
  window: 15m
  lockout: 15m
  min_password: 8                     # characters turboframe web asks for; 8 to 1024

execution:
  isolation: none                     # none | auto | bubblewrap | appcontainer (section 11)
  programs: deny                      # deny, or allow when isolation is not none

workspaces:
  - id: docs
    root: /srv/turboframe/docs
    title: Documentation              # optional, shown in the profile and the workspace choice

accounts_file: accounts.yaml          # optional; relative to this file. Or an "accounts:" list here, not both.
```

`accounts.yaml` (or an `accounts:` list in the main file):

```yaml
version: 1
accounts:
  - id: ana
    name: Ana Pérez
    password: "$argon2id$v=19$m=65536,t=3,p=4$..."
    enabled: true
    workspaces: [docs]
```

### 4.2 Rules

- **Parser.** `ruamel.yaml` in safe mode for loading: no tags, no Python objects. Duplicate keys are an error.
  An unknown key is an error, so a mistyped option is not silently ignored.
- **Validation before anything starts.** The whole file is checked before binding a port: types, ranges,
  durations (`90s`, `30m`, `12h`, `7d`), ids (`[a-z0-9][a-z0-9._-]{0,63}`, unique), every workspace an account
  names exists, every root is an absolute path to an existing folder, no root is inside another, the state folder
  is not inside a root, TLS files are readable, `public_url` matches TLS or `behind_proxy`. The server refuses to
  start on any error and lists every one, each with its key and why, never a hash or a password.
- **Fail closed.** An account with no workspace, a disabled account, or an account whose hash is not an Argon2id
  hash cannot sign in; the check reports it as a warning, the server as an error for a malformed hash.
- **Permissions.** On POSIX the file holding hashes must not be writable by group or others, nor readable by
  others, and must belong to the user running the server or to root; otherwise the server refuses it (as `ssh`
  does with keys). On Windows the tool writes it with an ACL for the current user, Administrators and SYSTEM
  only; the server checks that the file is not writable by Everyone or Users and warns otherwise.
- **No secrets on the command line.** Nothing secret is an option. Passwords are never in the file, the
  environment, an argument or a log; only their hashes are in the file.
- **Precedence.** For the operational options that are not secret, the command line wins over the file: `--web
  ADDRESS` over `server.listen`, `--res` over `server.res`. Accounts, workspaces, TLS, limits and execution come
  from the file only.

### 4.3 The command line

| Command | What it does |
|---|---|
| `app --web-config FILE [--web ADDRESS] [--res SIZE]` | serves `app` in the hosted mode. |
| `app --web [ADDRESS] [--res SIZE]` | the local mode, unchanged. |
| `turboframe web configure [FILE]` | guided creation or change of the file (4.4). |
| `turboframe web config check [FILE]` | validates; exit status 0, 1 (errors) or 2 (usage). |
| `turboframe web user add ID [--name NAME] [--workspace ID]...` | adds an account; asks the password twice. |
| `turboframe web user passwd ID` | a new password, asked twice. |
| `turboframe web user disable ID` / `enable ID` | |
| `turboframe web user workspaces ID WS...` | sets the account's workspaces. |
| `turboframe web user list` | ids, names, enabled, workspaces; never hashes. |
| `turboframe web workspace add ID ROOT [--title TITLE]` / `remove ID` | removing one still assigned is refused. |

`FILE` defaults to `./turboframe-web.yaml`; `TURBOFRAME_WEB_CONFIG` may name it instead, and an explicit argument
wins. For the `user` and `workspace` commands the argument is `--config FILE`, before the command
(`turboframe web --config /etc/myapp/web.yaml user list`). When the file names an `accounts_file`, the account
commands change that file and leave the main one as it is. The tool is a console script `turboframe` of the
package, the same for every application; it is also `python -m turboframe.web.admin` (without the word `web`).
Without the `hosted` extra, `turboframe web` says which extra to install. Exit status: 0 done, 1 refused or invalid,
2 usage.

### 4.4 The guided configuration and its safety

- Asks, with defaults: where the file goes, the address, TLS files or a proxy, the public URL, the limits, the
  state folder, the first workspace (id and root) and the first account (id, name, password twice).
- Passwords through `getpass`, without echo. When the terminal cannot hide input (`getpass` falls back and warns),
  the tool stops instead of reading a visible password. Two entries that differ are asked again; an empty one is
  refused; there is no minimum policy beyond a length of 8, which the administrator may raise in the file
  (`login.min_password`). Three tries without two equal entries stop the tool, and nothing is written.
- Hashes with `argon2.PasswordHasher()` (Argon2id, random salt from the library, its default cost: 3 passes,
  64 MiB, 4 lanes; RFC 9106's second recommended option). The hash is never printed.
- Ends with a summary without secrets or hashes, and writes only after a yes. An existing file is shown as a
  difference of keys (never hashes) and changed only after a yes.
- Writes atomically: a temporary file in the same folder, created with the final permissions (0600 on POSIX, the
  ACL on Windows), flushed and synced, then `os.replace`. Keys the tool does not touch, their order and their
  comments are kept (`ruamel.yaml`'s round trip).
- Validates the result as the server would before replacing the file (`config.load` with the new texts in
  place of the files): a change that would make the file invalid is not written. A new account is checked before
  its password is asked, so a mistyped workspace does not cost a password.
- `config check` also reports what only a check can: hashes made with older parameters (`needs_rehash`), and the
  isolation backend's trial when `execution.isolation` is not `none`.

## 5. Accounts and authentication

```python
@dataclass(frozen=True)
class Identity:
    id: str
    name: str
    workspaces: tuple[str, ...]

class Authenticator(Protocol):
    def authenticate(self, username: str, password: str) -> Identity | None: ...
```

- `YamlAccounts(config)` is the authenticator of v0.5.0. It runs in a worker thread (Argon2id is slow on purpose),
  with at most two at once, so sign-ins cannot exhaust the server's memory (64 MiB each).
- An unknown or disabled account is verified against a fixed dummy hash, so it costs the same time as a wrong
  password; the answer is the same ("Wrong user name or password.").
- `LoginThrottle` counts failures per account and per client address in `login.window`; past `login.attempts`
  either one is refused for `login.lockout` with the same answer, and every failure adds a short delay. The client
  address is the peer's, or `X-Forwarded-For`'s last entry only behind a proxy on loopback (6.2).
- `check_needs_rehash` is reported by `config check`; the server cannot rewrite the file (it reads it once).
- Nothing about a sign-in is logged but the account id, the client address, the time and the result.

## 6. The server

### 6.1 Requests

| Path | Before sign-in | After sign-in |
|---|---|---|
| `GET /` | the page, in login state | the page, in application state |
| `GET /static/*` | the fixed files | the same |
| `GET /ws/login` | a login context (7.1), within `max_login` | refused |
| `POST /auth` | exchanges a one-use sign-in ticket for the authentication cookie | refused |
| `GET /ws[?session=ID]` | refused | the application session: this tab's own, taken back, or a new one (6.3) |
| `POST /logout` | refused | ends the sign-in, clears the cookie |

Every request: `Host` must be the public URL's; every WebSocket and `POST` must have the public URL's `Origin`;
`POST` bodies are small JSON (no forms), so a cross-site form cannot post them. The headers of [web.md](web.md), 4
stay, plus `Strict-Transport-Security` under TLS.

### 6.2 TLS and proxies

- `server.tls`: the server terminates TLS itself (`ssl.create_default_context(Purpose.CLIENT_AUTH)`, TLS 1.2 or
  later, the certificate and key from the file). A non-loopback `listen` without `tls` is refused.
- `server.behind_proxy: true`: the server listens on loopback only, plain HTTP, behind a TLS proxy on the same
  machine; `public_url` must be `https://`. Then, and only for connections from loopback, the last entry of
  `X-Forwarded-For` is the client address for the throttle. Other forwarded headers are ignored.

### 6.3 Sign-in, sessions and their ends

- A sign-in is an `Auth` record on the server: a random id (32 bytes), the identity, the chosen workspace, its
  start and its last use. The browser holds only the id, in the cookie. Its sessions belong to it.
- Sign-in renews the id: there is no cookie before it, and the ticket that brings the cookie is single-use, valid
  for 30 seconds, and bound to the login context that earned it.
- A session (one tab) belongs to one sign-in. It counts against `max_per_user` and `max_total`.
- **Idle**: no input from any of the sign-in's tabs for `sessions.idle` ends the sign-in and its sessions.
- **Lifetime**: `sessions.lifetime` after sign-in, the same, whatever the activity. The page goes back to the
  login desktop, and says why.
- **Dropped connection**: the session is detached, its process keeps running, its output is read and dropped, for
  `reconnect_grace`; then it ends. Only the tab it belonged to takes it back (6.4); the application is then asked
  to draw everything again. A reload is a dropped connection followed by a reconnection of the same tab, so it no
  longer starts the application again.
- **Logout** (the User menu, 8.2): ends the sign-in and all its sessions, in every tab of that browser, and clears
  the cookie. Files saved in the workspace stay. A network drop is not a logout. Unsaved changes in other tabs:
  8.2.
- **Before the lifetime ends**: five minutes before, each session gets a notice (TurboFrame's notification, "The
  session ends at HH:MM; save your work"). Idle expiry gives none: nobody is there to read it. Changes not saved
  when a session ends for idle or lifetime are lost; v0.5.0 has no recovery files, and the guide says so.

### 6.4 One tab, one session

Reconnection takes back the session of that tab, never another one:

- When a session starts, the server sends its id to the page: `["turboframe-session", ID]`, 16 random bytes. The
  page keeps it in `sessionStorage`, which belongs to the tab: it survives a reload of the tab and is not seen by
  other tabs.
- A reconnection opens `/ws?session=ID`. The server takes the session back only when all hold: the id exists,
  the session belongs to the sign-in of the request's cookie, and it is detached. Otherwise it starts a new session
  (within the limits), and the page replaces the id it kept. The id is not a credential: without the sign-in's
  cookie it opens nothing, and it is compared in constant time.
- A session attached to a connection is never taken over. A duplicated tab (the browser copies `sessionStorage`
  into it) presents an attached id and gets a new session of its own.
- A tab that was closed leaves its session detached until `reconnect_grace` ends it. While it waits it counts
  against the limits; a new session refused by `max_per_user` because of detached ones is told so ("a closed tab's
  session is still ending; try again in N seconds"), and no detached session is ended to make room.

### 6.4.1 Where the rules live

`turboframe.web.sessions.SessionManager` holds 6.3 and 6.4 without HTTP or processes: `open_login`, `issue_ticket`
and `redeem` (single use, 30 seconds; only SHA-256 digests of tickets and sign-in ids are kept), `attach` (a tab's
own detached session, or a new one within the limits; `Refused` with `busy`, `user`, `ending` or `full`),
`detach`, `input`, `logout`, `revoke`, and `tick()`, which the server calls periodically and which returns what is
due: sessions ended (`idle`, `lifetime`, `grace`), one notice per session five minutes before the lifetime ends (a
tab opened later included), login contexts idle for 2 minutes. The server ends the processes it is told to end.
A sign-in whose tabs have all closed stays valid until it is idle or its lifetime ends, so a new tab opens without
signing in again.

### 6.4.2 The server (`turboframe.web.hosted`)

`HostedServer(argv, config)` is the hosted mode's server, beside the local mode's `WebServer`, which does not
change. It checks `Host` against the public URL on every request and `Origin` on every WebSocket and `POST`; sends
`Strict-Transport-Security` under HTTPS; runs the backend's trial before it binds (11.2, rule 5); and runs a
timer every second that acts on `SessionManager.tick()`. A login context gets `turboframe-login-setup` (title and
theme) when it starts; `turboframe-login` is the only type it may send, and the answer is `turboframe-login-result`
(`ok: false` with the message, or `choose` with the account's workspaces, after which the login desktop sends
`turboframe-login` again with one). A session's process gets the account's folders, `hosting.session_env`, TurboFrame's
driver and its `HostingContext`, with the paths as it sees them (`Backend.inside`: bubblewrap mounts the workspace
at `/workspace` and the home at `/home/ACCOUNT`). Inside a sandbox the application's own files must be readable:
the interpreter's prefixes are (`default_install`); a script elsewhere goes in `execution.ro_paths`.

The page (`client.js`, `data-mode="hosted"`): in login state it opens `/ws/login` (with `reason=` after a
sign-out, so the login desktop says why); on `turboframe-signed-in` it posts the ticket to `/auth` and opens `/ws`
with the tab's session id from `sessionStorage`; on `turboframe-signed-out` it posts `/logout` (which clears the
cookie even when the sign-in has ended) and goes back to the login desktop; on a dropped connection it opens `/ws`
again with the same id, a little later each time, and asks the page's state first so an ended sign-in goes to the
login desktop. A reload no longer asks before leaving: the session waits on the server.

### 6.5 Several applications on one machine

Each TurboFrame application is its own server: its own process, port, configuration, accounts, state folder and
sign-ins. Nothing is shared between them, and a sign-in to one opens nothing in another.

- **One origin per application.** Each is published at its own host name, for example `editor.example.org` and
  `notes.example.org`, through its own `public_url`, by its own TLS listener or the same TLS proxy. A path prefix
  (`example.org/editor/`) is not supported in v0.5.0: the cookie must have `Path=/` (below).
- **Cookies.** The authentication cookie is `__Host-turboframe_<ID>`, where `<ID>` is the first 12 hex digits of
  the SHA-256 of `public_url`. The `__Host-` prefix makes the browser accept it only with `Secure`, `Path=/` and no
  `Domain`, so it is sent to that host name alone, and another host (a sibling subdomain included) cannot set or
  overwrite it. The `<ID>` keeps two applications on one host name but different ports apart, since cookies do not
  tell ports apart; the configuration's check warns that one host name per application is still the advice.
- **Sibling subdomains are the same site.** `SameSite=Strict` does not separate `editor.example.org` from
  `notes.example.org`, so a page of one could send requests to the other with its cookies. What stops it is the
  exact `Origin` check on every WebSocket and `POST` (6.1), and that a `GET` changes nothing. Subdomains of the same
  domain that serve content TurboFrame does not control (user pages, uploads) are still a risk to avoid: the guide
  says to keep the applications on a domain of their own.
- **HSTS** is sent without `includeSubDomains`: it is the domain owner's decision, not an application's.
- **The proxy.** With `behind_proxy`, each application listens on its own loopback port and the proxy routes each
  host name to it, passing `Host` unchanged and the WebSocket upgrade. The guide gives one example for Caddy and one
  for nginx; TurboFrame does not configure the proxy.
- **State.** Each application has its own `server.state`; the check refuses a state folder that is a workspace
  root or inside one, and warns when two configurations on the machine (given to `config check` together) share
  one.
- **Revocation by the administrator**: disabling an account, or removing it, takes effect at the restart, which
  ends every sign-in (13.3).

## 7. The login desktop

### 7.1 The login context

- A process of its own per browser tab before sign-in, which runs **none of the application's code**: not its
  module, not its `main`, not its imports.
  - From an installed or source application, it is `python -I -m turboframe.ui.login` with the server's own
    interpreter (`sys.executable`). `-I` keeps the current folder, `PYTHON*` variables and the user's
    site-packages out of `sys.path`; the module imports TurboFrame, Textual and textual-vision only. The theme
    and title the desktop shows come from the server as data (8.4), not from the application's classes.
  - From a frozen executable, the executable is the application, and running it would run the application's
    entry point. So TurboFrame ships a PyInstaller runtime hook (`turboframe/web/pyinstaller/login_hook.py`, its
    path given by `python -m turboframe.web.pyinstaller`), added to the build with `--runtime-hook`. Runtime
    hooks run before the application's script: with `TURBOFRAME_WEB_ROLE=login` set, the hook runs the login
    desktop and exits, and the script never starts. The hook also marks the executable as having it; a frozen
    executable without the mark refuses `--web-config` ("built without TurboFrame's login hook"), so a build that
    forgot it fails closed instead of starting the application for the login.
  - A test pins it: an application module that records being imported is served, a login context is started,
    and the record stays empty (unit level: the command and environment the server builds, and the hook run in a
    subprocess without Textual's screen).
- It runs in an empty temporary folder, with a minimal environment (8.3) and no workspace, no account data and no
  state; it is deleted with the folder when the context ends. A context ends after sign-in, after 2 minutes
  without input, or when its tab closes. `max_login` bounds how many exist; beyond it the page says "busy, try
  again" (429). With the isolation backend (11) it runs in the sandbox too, with nothing writable but its folder.
- It speaks Textual's web protocol through TurboFrame's own driver (8.4), the same as the application's sessions.

### 7.2 What it shows

A TurboFrame desktop with no menu bar and no status line (`init_menu_bar` and `init_status_line` return None),
in the application's theme, and centred on it the standard `TVDialog` titled "Login": Username, Password (masked),
and a Login button. Tab and Shift+Tab move, Enter signs in from either field, Escape clears. A failure says "Wrong
user name or password." under the fields, clears the password and keeps the user name; a lockout says the same.
An account with several workspaces then gets a second standard dialog to choose one; with one, it is used.

### 7.3 How the password travels

The password is typed into the login desktop: keys go over the WebSocket (TLS) to the login context's process.
When the user signs in, the login context writes a meta packet `{"type": "turboframe-login", "username": ...,
"password": ..., "workspace": ...}` to the server on its standard output. The server never forwards that type to
the page, verifies it (5), and answers the context with `{"type": "turboframe-login-result", "ok": false, ...}` or,
on success, sends the page `["turboframe-signed-in", ticket]` and ends the context. The page posts the ticket to
`/auth`, gets the cookie and opens `/ws`. The password is never in a URL, a cookie, a log or a file.

Page messages added to those of [web.md](web.md), 2: from the server, `["turboframe-signed-in", ticket]`,
`["turboframe-session", ID]` (6.4) and `["turboframe-signed-out", reason]` (`logout`, `logout-elsewhere`, `idle`,
`lifetime`, `revoked`, `ended` when the application quit); from the page, nothing new (the session id goes in the
WebSocket's URL).

The login desktop is `turboframe.ui.login.LoginApp`. Escape clears the fields instead of closing the dialog;
`turboframe-login-setup` brings the title, the theme (one of TurboFrame's, else ignored) and the reason the last
session ended. A frozen executable gets it through `turboframe/web/pyinstaller/login_hook.py`
(`--runtime-hook "$(python -m turboframe.web.pyinstaller)"`), which sets the mark `sys._turboframe_login_hook`
and, with `TURBOFRAME_WEB_ROLE=login`, runs the login desktop and exits before the application's script.

## 8. The application in the hosted mode

### 8.1 The hosting context

```python
from turboframe import hosting

ctx = hosting.current()        # None natively and in the local web mode
ctx.user                       # Identity: id, name, workspaces
ctx.workspace                  # HostedWorkspace: id, title, root (as the session sees it); .fs() its VFS
ctx.programs_allowed           # programs: allow and an isolation backend
ctx.reason()                   # "Programs and consoles are disabled on this server: ..."
```

The server passes the context to the session's process in its environment (`TURBOFRAME_HOSTED`, JSON: identity,
workspace id and root, home, the policy, the backend's name and guarantees, when the sign-in started and ends),
never a secret. `hosting.current()` reads it once. A variable that is there but cannot be read is an error, and
programs are refused: a broken context never makes a hosted session native. `Identity` lives in
`turboframe.hosting` (`web.auth` re-exports it), so a session knows it without the `hosted` extra.
TurboFrame's components consult `hosting.programs_allowed()` (True natively) or `hosting.check_programs()`
(raises `ProgramsNotAllowed`); an application may too.

### 8.2 The User menu

`DesktopApp` adds a **User** menu, last before Help when there is one, only when `hosting.current()` is not
None. The application does nothing for it and gets it in every hosted application; natively and in the local web
mode nothing changes.

- **Profile...**: a standard dialog with the account's name and id, the workspace (title and id), when the sign-in
  started and when it ends. No actions in v0.5.0 (a password change is the administrator's, 13.4).
- **Logout**: ends the sign-in and every session of it (6.3), in this order:
  1. This tab's own editors close as quitting does (`close_all`: Yes saves, No discards, Cancel stays signed in
     and stops here).
  2. The session asks the server, through the driver, which other sessions of the sign-in hold unsaved changes.
     The server asks each of them (`turboframe-unsaved?`, attached or detached); each answers with how many
     documents are unsaved and their titles (`turboframe-unsaved`, from `EditingMixin`, or an application's
     `unsaved_documents()`), within 2 seconds. Nothing is saved or closed in another tab by this question.
  3. If none has any, logout goes on. Otherwise a standard dialog lists them ("2 other tabs have unsaved changes:
     notes.md, plan.md. Logging out ends them and those changes are lost.") with **Cancel** (the default) and
     **Log out anyway**. A session that did not answer in time is listed as "a tab that did not answer". Cancel
     keeps everything as it was, so the user can go to those tabs and save.
  4. Log out anyway: the server ends the sign-in, then each session is asked to quit (not to save) and ends; every
     tab of the sign-in goes back to the login desktop with "You logged out" (or, in the other tabs, "Logged out
     in another tab").
  A change made in another tab between the question and the confirmation is lost as well.

The packets (`turboframe.ui.user`, `web.hosted`): the session sends `turboframe-logout-check`; the server sends
`turboframe-unsaved?` with a question id to each other session of the sign-in, which answers
`turboframe-unsaved` (id, count, titles), and returns `turboframe-logout-check-result` with the tabs that hold
something or did not answer within 2 seconds; the session then sends `turboframe-logout`, and every tab gets
`["turboframe-signed-out", "logout"]` (this one) or `"logout-elsewhere"`. The server handles them outside the
session's output pump, so its screen keeps coming while the others answer. The menu's commands are
`FRAMEWORK_COMMANDS[60]` and `[61]`; `DesktopApp.on_command_message` handles them after the application's own
handler, which does not know them.

### 8.3 The session's environment and folders

- The environment is an allow-list: `PATH`, `LANG`, `LC_*`, `TZ`, `SYSTEMROOT`, `WINDIR`, `COMSPEC`, `PATHEXT`,
  `TEMP`/`TMP`/`TMPDIR` (set per account), `TERM`-related values the driver sets, TurboFrame's own variables and
  the ones an application names in `launch(hosted_env=(...))`. Nothing else of the server's.
- Per account, `server.state/ACCOUNT/home` (`HOME`, `USERPROFILE`), and inside it, so a sandbox that mounts the
  home carries them: `.config` (`XDG_CONFIG_HOME`, `APPDATA`), `.local/share` (`XDG_DATA_HOME`, `LOCALAPPDATA`),
  `.cache` (`XDG_CACHE_HOME`) and `.tmp` (`TMPDIR`, `TEMP`, `TMP`); created with 0700 on POSIX
  (`hosting.Folders`). `JsonStore`, histories and recent files therefore are each account's own, with no change
  to them. `hosting.session_env()` builds the environment from the allow-list and these folders.
- The session's folder is its workspace root.

### 8.4 TurboFrame's web driver

`turboframe.web.driver.TurboFrameWebDriver` subclasses Textual's `WebDriver`: the hosted mode starts both the login
context and the sessions with it (`TEXTUAL_DRIVER`). It adds:

- `send(meta)`: a public way for TurboFrame (login, logout) to write a meta packet, instead of reaching the App's
  private `_driver`;
- meta in: `turboframe-login-result`, `turboframe-redraw` (the whole screen again, after a reconnection),
  `turboframe-unsaved?` (8.2) and `turboframe-notice` (6.3) become messages to the App; `turboframe-login-setup`
  gives the login desktop its title and theme as data (`server.title` and `server.theme` in the file, or the
  `title` given to `launch()`).

The local mode keeps Textual's driver.

## 9. Programs and consoles: the execution policy

- `execution.programs: deny` (the only value valid with `isolation: none`): in a hosted session,
  `turboframe.process.start`, `run` and `communicate` raise `ProgramsNotAllowed` (an `OSError`, so callers that
  already handle a missing program show a message), the console's `LocalChannel` refuses the same way, and
  `ConsoleMixin` does not offer New console whatever `CONSOLE_IN_WEB` says.
- TurboFrame's components that run programs see `programs_allowed` and hide their commands instead of failing on
  use: `git.program()` is None (the git commands are hidden, as without git), `lsp.session.find_command` finds no
  server, and the language server's start refuses (pygls starts it, not `turboframe.process`).
  `files.project_files` walks the folder instead of asking `git ls-files`.
- Inside a session the policy is the context's: the server ran the whole session in the sandbox (11.2), so a
  session that may run programs starts them as natively, already confined, and runs no trial of its own.
- `launch(hosted=True)` is the application's declaration that it starts programs only through TurboFrame, or
  checks `hosting.current().programs_allowed` before starting one by itself. `--web-config` without it ends
  with "this application does not support the hosted web mode", status 2.

## 10. The rooted VFS (`turboframe.vfs`)

```python
class RootedFS:
    def __init__(self, root: str | os.PathLike) -> None: ...
    def resolve(self, path: str) -> Path        # "/a/b" -> the real path, or VfsError
    def virtual(self, real: Path) -> str        # the real path -> "/a/b", or VfsError
    def list(self, path: str) -> list[Entry]
    def stat(self, path: str) -> Entry
    def read_bytes(self, path: str, *, limit: int | None = None) -> bytes
    def write_bytes(self, path: str, data: bytes, *, expected: Stamp | None = None) -> Stamp
    def mkdir(self, path: str) -> None
    def move(self, source: str, target: str) -> None
    def delete(self, path: str) -> None          # a file, or an empty folder
    def walk(self, path: str = "/", *, limit: int) -> Iterator[str]
```

**Threat model.** Who can put something unexpected in a workspace root: the hosted user, only through the VFS,
which has no operation that makes links; the administrator; another local operating system user with write access
to the root; the application's own code; and, with the isolation backend (11), programs the user runs in the
sandbox, which can make any link the sandbox allows. The VFS assumes all of them except the administrator may be
hostile, and that the attacker can change the tree *while* an operation runs.

- **Virtual paths.** Always `/`-separated and absolute from the workspace root; empty segments and `.` are dropped,
  `..` is resolved lexically and `..` above `/` stays at `/`. Refused, with a `VfsError` that names the virtual
  path only: NUL and other control characters; a backslash; a drive (`C:`), a UNC or device prefix (`\\?\`,
  `\\.\`, `//server`); a colon anywhere (Windows alternate data streams, `file.txt:secret`); on Windows, and
  everywhere for portability, reserved device names with or without an extension (`CON`, `PRN`, `AUX`, `NUL`,
  `COM1` to `COM9`, `LPT1` to `LPT9`, and their superscript-digit forms) and names ending in a dot or a space; a
  segment longer than 255 bytes, a path longer than 4096. The real root never appears in an error or in the UI.
- **Names are compared as the file system does.** On Windows names are case-insensitive and 8.3 short names
  (`PROGRA~1`) are aliases: the VFS never decides access by comparing a name with a list (no deny-lists of
  names), only by where the opened object is. Unicode is passed as it is (no normalisation), so two names that
  look alike are two files on Linux and may be one on Windows; listings show what the file system returns.
- **Only folders and regular files.** A FIFO, a socket or a device node is listed as "other" and refused on use.
  Files are opened with `O_NONBLOCK` and checked with `fstat` on the opened descriptor before any read, so a FIFO
  swapped in after the listing cannot block the session.
- **Symbolic links, junctions, reparse points** are not followed, inside the root or not: a link is listed as a
  link and refused on use. Following links inside the root was rejected: a link that is inside when checked can
  point elsewhere when used, and links made in the sandbox resolve differently outside it.
- **Hard links.** A hard link is the file itself: nothing distinguishes the name inside the root from one outside
  it. Rules:
  - Reading or writing a regular file whose link count (`st_nlink`, from `fstat` on the opened descriptor, so it
    cannot be swapped) is more than 1 is refused by default (`workspaces[].hard_links: refuse`), because the other
    name may be outside the root: reading it would read an outside file, and an in-place write would change it.
    `allow` is for roots where the administrator knows they are safe (a `git` checkout with hard-linked objects).
  - Saves never write in place: they write a new file and rename it over the old name, which breaks a hard link
    instead of writing through it. So even with `allow`, a save cannot change the outside name.
  - On Linux, `fs.protected_hardlinks=1` (the default of current distributions) already stops a user from
    hard-linking files they do not own; `config check` warns when it is 0. A hosted user cannot make hard links
    through the VFS; in the sandbox, only to files the sandbox can see, which are inside it.
  - `config check` warns when a root is on the same file system as the configuration, the state folder or the
    server's home, and the guide advises one file system (or at least one folder tree no one else writes) per
    workspace.
- **Mount points.** An operation that would cross into another file system (`st_dev` differs from the root's) is
  refused by default (`workspaces[].cross_mounts: refuse`), so a mount inside a root (a network share, `/proc` in
  a bind) is not reached by accident.
- **Races on POSIX (TOCTOU).** The VFS holds a descriptor of the root, opened when the session starts (so renaming
  the root's parent changes nothing), and each operation walks from it one component at a time with
  `os.open(name, O_RDONLY | O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC, dir_fd=parent)`: a link swapped in after any
  check is not followed, because no path string is ever resolved by the kernel past a held descriptor. The final
  component is opened the same way (`O_NOFOLLOW`), then checked with `fstat`. Listing uses `os.scandir(fd)`;
  creation `O_CREAT | O_EXCL | O_NOFOLLOW` by descriptor; deletion `os.unlink(name, dir_fd=parent)` and
  `os.rmdir(name, dir_fd=parent)`; saves write a temporary file by descriptor and `os.replace(tmp, name,
  src_dir_fd=parent, dst_dir_fd=parent)`.
  - What remains: moving onto a name that appears between the check and the rename replaces it (Python has no
    `renameat2(RENAME_NOREPLACE)`; on Linux the VFS calls it through `ctypes` when available and falls back to
    check-then-rename, documented). A directory being renamed by another actor while it is walked makes the
    operation see the new tree under the held descriptor, which is still inside the root.
- **Windows.** Python's `dir_fd` does not exist there, so the VFS uses the Win32 API through `ctypes` (no new
  dependency):
  - Each folder of the path, from the root down, is opened with `CreateFileW(FILE_FLAG_BACKUP_SEMANTICS |
    FILE_FLAG_OPEN_REPARSE_POINT)` and a share mode without `FILE_SHARE_DELETE`, and kept open for the operation:
    while held, it cannot be renamed, deleted or replaced by a junction. Each handle is checked for
    `FILE_ATTRIBUTE_REPARSE_POINT` (`GetFileInformationByHandleEx`), and its final path
    (`GetFinalPathNameByHandleW`) must lie under the root's.
  - The last component is opened the same way, its handle checked, then given to Python (`msvcrt.open_osfhandle`).
  - Saves write a temporary file in the held folder and replace with `SetFileInformationByHandle(FileRenameInfo)`
    on its handle, or `MoveFileExW(MOVEFILE_REPLACE_EXISTING)` with the folder held.
  - Limits that remain and are documented: holding folders without delete sharing makes another program that
    renames them in the same moment fail (which is the point, but users may see it); hard links have the same
    rules as POSIX (`nNumberOfLinks`); 8.3 names and case-insensitivity as above; paths longer than 260
    characters go through the `\\?\` form internally; the backend has no sandbox (11), so on Windows the threat
    from programs does not arise because programs are refused.
- **Saves.** `write_bytes` keeps what `turboframe.files.write_source` guarantees (atomic replace, a change on disk
  since the stamp is refused), through the descriptors above.
- **Use.** In the hosted mode TurboFrame's `FileDialog`, explorer, find in files, go to file, recent files and
  editor open and save through the session's `RootedFS` and show virtual paths. Natively nothing changes: they
  take a plain path as now. Applications adopt the VFS where they handle files themselves; nothing forces it on
  them. How (`turboframe.workspace`):
  - `workspace.path(x)` is what a component makes a path with: `Path` natively, a `WorkspacePath` hosted. A
    `WorkspacePath` is a `PurePosixPath` whose `exists`, `is_dir`, `stat`, `iterdir`, `read_bytes`,
    `write_bytes`, `mkdir`, `rename`, `unlink` and `rmdir` go through the VFS, and whose `__fspath__` raises
    `TypeError`: a component that forgot this module fails instead of reaching a real path with the same name.
    A real path given to it (the application's `folder`, from its current folder) becomes the virtual one when
    it is under the root, and is refused otherwise.
  - `turboframe.files` reads, saves (the VFS's atomic save and stamp check) and lists (the VFS's walk, without
    git) a `WorkspacePath`; `workspace.copy`, `rmtree`, `count`, `typed` and `normal` cover what the explorer
    did with `shutil` and `os.path`. A folder holding links is not copied (said, before anything is written).
  - The explorer's watcher watches the folders' real paths (`workspace.real`, after the VFS's checks) and maps
    what it reports back to virtual paths.
  - Recent files are kept per workspace (`recent:<id>` in the account's store).
  - Git and the language servers stay off in a hosted session in v0.5.0 (as without git or a server): they work
    on real paths. With programs allowed, the console has git. Profile says so.
- **Tests** are negative first: every refused form above has its test, and a link or a FIFO swapped in between a
  listing and the operation (made by the test, not by timing) is refused. Windows-only cases run on the Windows CI.

The VFS keeps a user of TurboFrame's components inside their workspace. It does not keep the application's own
code there: that is trusted code, and its declaration (9) is the contract.

## 11. Isolation: one interface, a backend per operating system

Status: the owner approved bubblewrap on Linux (2026-12-09) and asked for the same study on Windows and macOS,
one interface for all three without plugins, security before parity, and never a silent run without isolation.
This section is the result. The core of v0.5.0 (configuration, authentication, sessions, VFS) does not wait for
it and runs with programs refused.

### 11.1 The problem

Without a backend, every session runs as the server's operating system user, in its own process (group on POSIX,
job object on Windows), with its own folders and environment and its workspace as its folder, and runs no
program. That separates TurboFrame's state; it is not a sandbox. divide, turbodoo and Turbops cannot be hosted
that way: they run language servers, debuggers, `git`, Odoo, shells and SSH, any of which can read and write
whatever the server's user can.

### 11.2 Rules

1. **The session is sandboxed, not each program.** The whole session process (the application, and so everything
   it starts) runs inside the sandbox. The application needs no change: its consoles, language servers and `git`
   run inside with it and see only what it sees. The login context runs in one too.
2. **Never a silent fallback.** No backend ever starts a process unconfined. A backend that is missing, fails
   its trial or does not exist on the platform raises `IsolationUnavailable` with the reason. `isolation: none`
   is a separate, explicit choice that refuses programs.
3. **Security before parity.** A platform without an adequate mechanism does not get a weak one. What needs
   isolation (programs, consoles, the components that start programs) is disabled there, and the user sees why:
   "Programs and consoles are disabled on this server: <reason>". Editing files in the workspace through the
   VFS works on every platform.
4. **No plugins.** The backends are a fixed table in `turboframe.isolation`, one per platform. There is no
   registration API and no entry point: a new backend is a change to TurboFrame, reviewed like any other.
5. **Checked at start.** `config check` and the server's start run the backend's trial. If it fails, the server
   does not start (with `programs: allow`) rather than run sessions unconfined.

### 11.3 The interface (`turboframe.isolation`)

```python
Sandbox(account, workspace, home, install=(...), ro_paths=(...), rw_paths=(...),
        network="none" | "host", limits=Limits(memory=..., open_files=..., file_size=...), env={...})

backend = isolation.backend("auto")          # the platform's backend, or one by name
availability = backend.check()               # Availability(available, reason, guarantees); runs a trial once
process = await backend.start(argv, sandbox, stdin=PIPE, stdout=PIPE)   # raises IsolationUnavailable
```

- `Sandbox` describes what a session may reach. It is the same on every platform, and each backend maps it to
  its mechanism. Inside, the workspace is the current folder and `HOME` is the account's home.
- `Availability.guarantees` names what the backend enforces, from a fixed list: `files`, `processes`,
  `identity`, `network`, `environment`, `limits`, `accounts`. The User menu's Profile and `config check` show it.
- `backend.start()` returns an `asyncio.subprocess.Process`, so the server reads and writes the session's
  driver protocol the same way on every platform.
- `isolation.backend(name)`: `auto` gives the platform's backend; `bubblewrap` and `appcontainer` name one. On a
  platform without one (macOS today), the result is a backend whose `check()` says why and whose `start()`
  raises `IsolationUnavailable`.

### 11.4 Linux: bubblewrap (in v0.5.0)

[bubblewrap](https://github.com/containers/bubblewrap) (`bwrap`, LGPL-2.0-or-later) is run as a program, not
linked, and is a system package.

| Resource | Inside the sandbox |
|---|---|
| Files | the system read-only (`/usr` and its links, `/etc` entries from a fixed list: certificates, time zone, `passwd`/`group` for names, the dynamic linker's cache; `resolv.conf` and `hosts` only with network); the application's installation read-only (`install`, by default `sys.prefix`, `sys.base_prefix`, or the frozen executable's folder); **the workspace** read-write at `/workspace`; **the account's home** read-write at `/home/<account>`; a private `/tmp`; nothing else of the host: not the server's home, not other accounts' homes or workspaces, not the configuration. |
| Processes | a PID namespace of its own (a fresh `/proc`): it cannot see or signal other sessions or the server. `--die-with-parent`: it ends with the server. `--new-session`: no terminal injection. |
| Identity | a user namespace; all capabilities dropped; `no_new_privs`, so a setuid program inside gains nothing. |
| Network | none by default (`--unshare-net`: no interfaces, no abstract Unix sockets of the host). `network: host` shares the host's network, including services on loopback, and the guide says so. |
| IPC, host name | private (`--unshare-all`). |
| Environment | `--clearenv`, then the allow-list of 8.3, with `HOME` and `TMPDIR` inside. |
| Resources | `RLIMIT_AS` (memory), `RLIMIT_NOFILE`, `RLIMIT_FSIZE` and `RLIMIT_CORE=0`, set before `bwrap` runs. |

Its limits, said plainly:

- **One operating system user for all accounts.** Every sandbox runs as the server's user, mapped. The sandbox
  stops accounts from seeing each other's files and processes; it does not give them separate host accounts. A
  kernel vulnerability in user namespaces would cross that line. A host account per TurboFrame account needs a
  privileged helper; it is left out (no setuid, no root in TurboFrame).
- **CPU and process counts** are not per session: `RLIMIT_NPROC` counts per host user, and cgroups need systemd
  or delegation. The guide shows how to run the server under a systemd unit with `TasksMax`, `MemoryMax` and
  `CPUQuota`, which bounds all sessions together.
- **System calls** are not filtered (no seccomp profile).
- **Network policy** is all or nothing.
- A mount that would expose the server's home (the home itself or a folder above it) is refused, and so is `/`.

Availability (checked): this project's development machine (Ubuntu 26.04, kernel 7.0, bubblewrap 0.11.1, with
`kernel.apparmor_restrict_unprivileged_userns=1`) runs it as an unprivileged user, because the distribution
ships an AppArmor profile for `bwrap`. The CI's Ubuntu runner installs the `bubblewrap` package and runs the
trial and the negative tests.

### 11.5 Windows: AppContainer and a job object (in v0.5.0; its gate passed)

The mechanisms Windows has:

| Mechanism | Verdict |
|---|---|
| **AppContainer** (Windows 8.1 and later; `CreateProcessW` with `PROC_THREAD_ATTRIBUTE_SECURITY_CAPABILITIES`) | **Chosen.** A documented, supported boundary, used by Edge, Chrome and UWP. Access is denied unless an ACL grants it to the container's SID (or to ALL APPLICATION PACKAGES), on files, registry and objects. Children inherit the container. No network without capabilities. |
| **Job object** | **With it**, not alone. It kills the session's whole tree when it ends, and limits memory, process count and CPU rate **per session** (better than Linux). It does not confine access by itself. |
| Low integrity level, restricted tokens | Rejected alone. Low integrity stops writes, not reads: a session could read every account's files. Restricted tokens are Chromium's own sandbox, too much to build and maintain here. |
| Windows Sandbox, Hyper-V, Windows containers | Rejected. A virtual machine or a container runtime per session: Pro or Enterprise editions, Docker or similar, one Windows Sandbox at a time, heavy. |
| A Windows account per TurboFrame account | Rejected: it needs privileges and passwords for `LogonUser`, the same objection as on Linux. |
| `Experimental_CreateProcessInSandbox` | Not yet: Microsoft marks it experimental. |

How the backend maps a `Sandbox`:

- **Accounts.** One AppContainer profile per account (`TurboFrame.<application>.<account>`), so each account has
  its own SID. Two accounts cannot reach each other's workspace even though both run as the server's user. That
  is stronger than Linux on this point.
- **Files.** The server grants the account's SID read-write on its workspace and home, and read-and-execute on
  the installation and `ro_paths`, with inheritable ACEs. These grants persist on disk: the server adds them at
  start and `user remove` takes them away, and `config check` reports any that are missing or stale. System
  folders stay readable, as for every packaged application (ALL APPLICATION PACKAGES). That is broader than
  bubblewrap's `/usr`, but it is read-only. A Less Privileged AppContainer would remove even that; it is to be
  tried.
- **Processes.** A container cannot open processes outside it. The job object ends the tree and applies the
  limits.
- **Network.** None without capabilities. `network: host` gives `internetClient` and
  `privateNetworkClientServer`. Loopback stays blocked for AppContainers unless an administrator exempts the
  container (`CheckNetIsolation LoopbackExempt`), so an Odoo database on `localhost` needs that step, documented.
- **Environment.** The backend builds the environment block itself.

Cost and risk: about 600 to 900 lines of `ctypes`:
- the profile and its SID;
- the ACLs;
- `STARTUPINFOEX` with the attribute list;
- pipes the asyncio Proactor can read;
- the job object.

Tests run on the Windows CI runner. One combination is not verified: AppContainer with a pseudo console
(ConPTY), which the consoles need. **Gate:** Windows gets `programs: allow` in v0.5.0 only if these negative
tests pass on the Windows runner:
- a session cannot read a file outside its grants;
- it cannot reach another account's workspace;
- it has no network with `network: none`;
- its tree dies with the job;
- a console works inside the container.

If the console part fails, consoles stay disabled on Windows with the message, and programs without a console
work. If the gate fails, Windows ships with programs disabled and the message, and the work is planned for later.

**Result (pull request 13):** the gate passed on GitHub's Windows Server runner, with Python 3.12: every test
in `tests/test_appcontainer.py`, the console in a pseudo console inside the container included. Two details
the build found:
- `CreateProcessW` points `LOCALAPPDATA`, `TEMP` and `TMP` at the container's own folder, and fails with
  error 203 if the environment block lacks them; the backend gives them.
- A grant already present is not applied again, because applying it walks the whole folder tree.

Not covered by the gate, and documented in the guide:
- `network: host` (it needs a network the tests do not rely on);
- the loopback exemption;
- the memory limit under pressure.

### 11.6 macOS: no adequate mechanism (disabled in v0.5.0)

| Mechanism | Verdict |
|---|---|
| **Seatbelt** (`sandbox-exec`, `sandbox_init`, profiles in SBPL) | Kernel-enforced and strong, inherited by children, and still working on macOS 26. Browsers and several developer tools use it. But Apple deprecates `sandbox-exec` and `sandbox_init_with_parameters`, says SBPL has never been documented for third parties and is not API, and answers that it is not supported for restricting command-line processes. A profile can break, or stop confining, between macOS releases, and this project does not run macOS CI routinely. **Not adequate under rule 3.** |
| **App Sandbox** (entitlements) | Needs a signed application bundle with entitlements; a child inherits it only if signed to. Not usable for an interpreter started per session. |
| **Containerization** (macOS 26, Apple silicon: Linux in lightweight virtual machines) | Viable later: the session would run the Linux build inside a VM, with bubblewrap or the VM as the boundary. Heavy, Apple silicon only, and a different deployment. |
| Endpoint Security | Observes; it does not confine. |

On macOS, `isolation: auto` resolves to no backend. `check()` explains why, and in hosted mode programs and
consoles are disabled with the message. Editing in the workspace works.

**Decision (owner, 2026-12-26): macOS stays without programs in hosted mode.** Neither Seatbelt nor
Containerization is planned. This is the supported behaviour, not a gap waiting for work.

Re-evaluated after v0.5.1 (December 2026) and postponed. Both options are blocked by macOS itself, not by
TurboFrame:
- Seatbelt would need macOS CI on every pull request and a profile checked on each macOS release, for a
  mechanism Apple does not support. The project has no Mac to develop it on, and the macOS workflow runs only by
  hand.
- Containerization needs macOS 26 on Apple silicon with virtualization. GitHub's macOS runners are virtual
  machines without nested virtualization, so it could not be tested in CI at all.

The current behaviour was checked on macOS with v0.5.1 (the manual `macos` workflow, Python 3.11 and 3.12):
`auto` resolves to no backend, and `check()` gives the reason. The decision is revisited only if a user needs hosted
programs on macOS, or Apple offers a supported way to confine a command-line process.

### 11.7 What works where

| Feature, guarantee | Linux (bubblewrap) | Windows (AppContainer) | macOS |
|---|---|---|---|
| Hosted sessions: editing in the workspace (VFS) | yes | yes | yes |
| Programs (`git`, language servers, Odoo...) | yes | yes | **disabled**, with the message |
| Consoles | yes | yes (ConPTY inside the container, checked) | **disabled**, with the message |
| Files: only the workspace, the home, the installation, `ro_paths` and `rw_paths` | yes, plus the system read-only | yes, plus system folders read-only | not applicable |
| Accounts kept apart | by mounts (same host user) | by SID per account (same host user) | not applicable |
| Other processes invisible | yes (PID namespace) | cannot be opened (listing is limited, not empty) | not applicable |
| Network off by default; `host` on request | yes; `host` includes loopback | yes; `host` without loopback unless exempted | not applicable |
| Clean environment | yes | yes | not applicable |
| Memory per session | yes (rlimit on address space) | yes (job object, the whole tree) | not applicable |
| Open files, file size per session | yes (rlimits) | no (Windows has no such limit) | not applicable |
| CPU and process count per session | no (systemd unit for the whole server) | yes (job object) | not applicable |
| System call filter | no | not applicable (AppContainer checks access) | not applicable |
| Isolation crosses only through | a kernel flaw in user namespaces | a kernel or AppContainer flaw | not applicable |

### 11.8 Configuration

```yaml
execution:
  isolation: auto           # none (default) | auto | bubblewrap | appcontainer
  programs: allow           # allow is valid only with an isolation backend
  network: none             # none (default) | host
  limits: {memory: 2g, open_files: 1024, file_size: 1g}
  ro_paths: [/opt/odoo/17.0]
  rw_paths: []
```

`config.load` checks the file alone: the values, whether the backend exists for this platform, and whether the
paths are absolute and exist. `config check` and the server's start then run the trial. `programs: allow` with
`isolation: none`, or with a backend this platform does not have, is an error that names the reason. Isolation
applies to the whole session even with `programs: deny`.

### 11.9 What it means for each component

- `turboframe.hosting.current().programs_allowed` is True only with an available backend. Then `process`, the
  console and `ConsoleMixin` work as in native mode, inside the sandbox. `CONSOLE_IN_WEB` still applies: the
  application decides whether to offer consoles, and the sandbox decides what a console can reach.
- The VFS keeps its rules (10): it is the application's view of the workspace, and the sandbox is the boundary.
- Turbops: each account's SSH keys, known hosts and inventory live in its own home in the sandbox. The host's
  keys are never mounted.

### 11.10 Plan

- Pull request 12: `turboframe.isolation` (the interface, the bubblewrap backend, the explicit refusals for
  Windows until 13 and for macOS) and the configuration's `execution` keys. Unit tests of the command built for
  each `Sandbox`, and the trial and negative tests on Linux when `bwrap` is present. The server uses it in
  pull request 8.
- Pull request 13: the AppContainer backend and the Windows gate (11.5), which passed.
- Decided: macOS stays without programs in hosted mode (11.6). Possible later: per-session cgroups on Linux; a seccomp profile; per-destination
  network rules.

## 12. Consumers

| Application | Without isolation | With an isolation backend (11: Linux or Windows) |
|---|---|---|
| Examples (workbench) | yes, with `launch(hosted=True)` | yes |
| divide | no: language servers, `git`, consoles | yes, `network: none`; its toolchains in `ro_paths` if outside the system |
| turbodoo | no: Odoo, DAP, `git` | yes, with `network: host` for Odoo's database and HTTP; Odoo's sources in `ro_paths`; per-account Odoo configuration in the account's home |
| Turbops | no: SSH | yes, with `network: host`; keys, known hosts and inventory per account in its home, never the host's |

Each still needs `launch(hosted=True)` and a look at where it keeps settings and files (8.3, 10). TurboFrame does
not change them; each decides whether and when to adopt the hosted mode, and the release notes will say what
adopting takes.

## 13. Decisions in detail

### 13.1 Dependencies

- `argon2-cffi` (MIT; 25.1.0 checked on 2026-12-08): the maintained binding of the reference Argon2
  implementation, with wheels for Linux and Windows. `hashlib.scrypt` was considered; Argon2id is what the owner
  asked for and what OWASP recommends first.
- `ruamel.yaml` (MIT; 0.19.1 checked on 2026-12-08): safe loading, and a round trip that keeps comments and order
  when the tool edits the file. PyYAML (MIT) would load safely but lose the administrator's comments on each
  change. Its wheels and its C extension's status on Windows are checked in the configuration pull request.
- Both in a new extra, `hosted` (which also brings `web`). The local mode and native mode need neither.

### 13.2 Where things live

| Module | Layer | What |
|---|---|---|
| `turboframe.web.config` | core | the schema, loading, validation, permissions; writing for the tool |
| `turboframe.web.auth` | core | `Identity`, `Authenticator`, `YamlAccounts`, `LoginThrottle`, hashing |
| `turboframe.web.admin` | core | the `turboframe web` commands and the guided configuration |
| `turboframe.web.sessions` | core | sign-ins, sessions, limits and expiry, without aiohttp (testable alone) |
| `turboframe.web.server` | core, `web` | the HTTP and WebSocket wiring of both modes |
| `turboframe.web.driver` | Textual | TurboFrame's web driver |
| `turboframe.hosting` | core | the session's hosting context, the execution policy |
| `turboframe.vfs` | core | `RootedFS` |
| `turboframe.ui.login` | UI | `LoginApp`, the login dialog, the workspace choice |
| `turboframe.web.pyinstaller` | core | the runtime hook that runs the login desktop in a frozen executable (7.1) |
| `turboframe.web.isolation` | core | the bubblewrap backend (11), if approved |
| `turboframe.ui.app` | UI | the User menu, Profile, Logout |

The layer rules (architecture.md, 2.4) hold: core modules import no UI; the UI reads `turboframe.hosting`.

### 13.3 Changes need a restart

The server reads the file once. Restarting ends every sign-in, which is also how a disabled account is shut out.
A reload on a signal would have to decide what happens to the sign-ins of changed accounts; it is left for later.

### 13.4 Not in v0.5.0

An identity provider, a proxy's identity header, public sign-up, password changes or account administration from
the browser, password recovery, two-factor sign-in, sharing a session between users, file uploads and downloads,
the clipboard beyond [web.md](web.md), 5 (#648 stays deferred), recovery files for unsaved changes, serving under
a path prefix, per-session CPU and process limits on Linux, and isolation on macOS (11.6).

## 14. Tests

Unit tests only, small and focused, on Linux and Windows CI; no new browser or end-to-end tests. Acceptance is the
owner's, by hand, with the checklist in the last pull request.

- Configuration: every rule of 4.2, one test each; the error names the key and never shows a hash.
- Hashing and authentication: a right and a wrong password, an unknown and a disabled account answered alike, the
  dummy hash, the throttle's counts, window and lockout with a fake clock; hashes at a low cost in tests.
- The tool: each command against a temporary file, `getpass` replaced; a refused visible prompt, two passwords that
  differ, the confirmation, the atomic write, the permissions, comments kept.
- Sessions: limits, idle and lifetime with a fake clock, detach and take back, logout, revocation; no processes.
- Server: the new routes with aiohttp's test client and a fake authenticator: `Host`, `Origin`, the ticket's single
  use and expiry, the cookie's flags, refused WebSockets before sign-in, the child's environment allow-list.
- VFS: traversal, absolute and drive paths, links and junctions, a link swapped during a walk (POSIX), atomic
  writes and changes on disk, Windows reserved names.
- Execution policy: `process.start`, `LocalChannel` and New console refused in a hosted context.
- Login context: the command and environment built for it (`-I -m turboframe.ui.login`), the runtime hook's
  mark, and an application module that records its import never imported.
- Reconnection: a session taken back only by its own tab's id with its own sign-in; an attached session never
  taken over; a duplicated tab gets a new one (in the sessions module, without HTTP).
- Logout with unsaved changes elsewhere: the question, the answers and the dialog's text, with fake sessions.
- Cookies: the `__Host-` name derived from `public_url`, its flags, two public URLs giving two names.
- Isolation (if approved): the `bwrap` command for each configuration; one trial sandbox on Linux when present.
- UI: the login dialog and the User menu with Textual's Pilot and a fake context.

## 15. Plan: small pull requests

| # | Pull request | Depends on |
|---|---|---|
| 1 | This design, the roadmap and the issue | |
| 2 | `turboframe.web.config`: schema, loading, validation, permissions; the `hosted` extra | 1 |
| 3 | `turboframe.web.auth`: hashing, `YamlAccounts`, `LoginThrottle` | 2 |
| 4 | `turboframe.web.admin`: the `turboframe` script, `configure`, `user`, `workspace`, `config check` | 3 |
| 5 | `turboframe.vfs`: `RootedFS` and its negative tests | 1 |
| 6 | `turboframe.hosting` and the execution policy in `process`, the console and its mixin; the child's environment allow-list and per-account folders | 2 |
| 7 | `turboframe.web.sessions`: sign-ins, sessions, limits, expiry, reconnection (no HTTP) | 3 |
| 8 | `turboframe.web.driver` and the server's hosted mode: TLS, proxy, routes, login contexts, tickets, cookie | 6, 7 |
| 9 | `turboframe.ui.login` and the User menu (Profile, Logout, the question of 8.2); `client.js` (login, ticket, cookie, the tab's session id, reconnection); the frozen executable's login hook | 8 |
| 10 | TurboFrame's file components on the VFS in a hosted session | 5, 6 |
| 11 | `launch(hosted=True)` and `--web-config`, the hosted example and its sample file, the guide (with the subdomain and proxy examples), the wiki, the release notes and the manual acceptance checklist | all |
| 12 | `turboframe.isolation`: the interface, the bubblewrap backend, the explicit refusals elsewhere; the `execution` keys | 2 |
| 13 | the AppContainer backend for Windows and its gate (11.5) | 12 |

Each is reviewed and merged before the next that depends on it; 5 goes alongside 2 to 4. No release until the
owner approves it.

## 16. What building it changed

- **Git and language servers in hosted sessions** (9, 10): they work on the computer's paths, and TurboFrame's
  components on the workspace's, so in v0.5.0 they are off in a hosted session (as if not installed), with
  programs allowed or not. The console has git when programs are allowed. Profile says so. Planned for later.
- **How components reach the VFS** (10): `turboframe.workspace.path()` instead of `Path()`. Its `WorkspacePath`
  refuses `os.fspath`, so a component that missed the change fails instead of reaching a real path that happens to
  have the same name. A real path given to a hosted component (the application's `folder`, from its current folder)
  becomes the virtual one when it is under the root.
- **`--web` and `--res` with `--web-config`** (4.2): they replace `server.listen` and `server.res` under the file's
  rules: a network address needs TLS, and behind a proxy only loopback is accepted.
- **The busy page** (7.1): a WebSocket refused with 429 cannot be read by the page, so the page says the server is
  busy (or the account's tabs are all open) when its first connection is refused before it opens.
- **AppArmor on Ubuntu** (11.4): with `kernel.apparmor_restrict_unprivileged_userns = 1` (Ubuntu 23.10 and later),
  `bwrap` without an AppArmor profile cannot set up its namespaces, and the trial fails. The server refuses to start
  as designed, and the reason now names AppArmor; the guide gives the profile. Found on an Ubuntu 24.04 machine
  while accepting the mode.
- **The login desktop's setup can come after its dialog** (7.2): the reason the last session ended is shown in the
  open dialog when it arrives late (found by the browser test).
