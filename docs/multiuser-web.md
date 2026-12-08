# The multiuser web mode (design, v0.5.0)

Status: design, not built. Target: v0.5.0, issue [#90](https://github.com/divengine/turboframe/issues/90). This document is the decision record (ADR), the audit of the web mode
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
   status line and the standard login dialog, in a process of its own with no workspace, no account data and no
   application state. The application's process starts only after the server has verified the password.
6. In the hosted mode the application's desktop gets a **User** menu (Profile, Logout) from TurboFrame.
7. Sessions are the server's: limits per user and in total, idle and absolute expiry, reconnection within a
   grace period after a dropped connection, and deliberate logout that ends them.
8. Each workspace is a folder on the server, its root. TurboFrame's file components see it through a rooted
   virtual file system (VFS) in which `/` is that root and nothing outside it can be named.
9. **The VFS is not a sandbox.** An application, a console, a language server or `git` can call the operating
   system directly. So in the hosted mode, consoles and running programs are refused unless the server runs the
   sessions in an effective operating system sandbox; v0.5.0 has none, so they are refused. An application must
   declare that it supports the hosted mode (`launch(hosted=True)`); one that has not is refused with a message.

**Consequences.**

- Applications that only edit and view files in their workspace (the workbench example) can be hosted in v0.5.0.
  divide, turbodoo and Turbops run language servers, debuggers, `git`, Odoo or SSH; they stay native or local web
  until an isolation backend exists (section 11), and the matrix in section 12 says what each would need.
- Linux and Windows both serve the hosted mode. Neither runs programs in it in v0.5.0. Sections 4.2, 10 and 11 say what
  differs between them.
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

## 2. Audit of the web mode in v0.4.0

What `turboframe.web` and `turboframe.web.server` do today, and what each point means for the hosted mode. Nothing
here is a defect of the local mode, which is built for one user on one machine.

| # | Today | For the hosted mode |
|---|---|---|
| A1 | `parse_address` refuses every address that is not loopback. | The hosted mode binds the address in its file; a non-loopback address needs TLS (or a TLS proxy on the same machine, 6.2). The local mode keeps the refusal. |
| A2 | No TLS: plain HTTP on loopback. | `aiohttp` serves TLS from a certificate and key in the file; TLS 1.2 or later; HSTS when served over TLS. |
| A3 | One token, printed once, exchanged for one cookie: one browser per server run; no identity. | Accounts and an authentication cookie per signed-in browser, renewed at sign-in, expiring and revocable on the server. |
| A4 | The cookie has no `Secure` flag and its name depends on the port. | `__Host-turboframe_auth` with `Secure`, `HttpOnly`, `SameSite=Strict`, `Path=/` under TLS; the local mode keeps its cookie. |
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

execution:
  isolation: none                     # none in v0.5.0; a later version adds a backend (11)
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
  start on the first error and says which key and why, never a hash or a password.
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
wins. The tool is a console script `turboframe` of the package, the same for every application; it is also
`python -m turboframe.web.admin`.

### 4.4 The guided configuration and its safety

- Asks, with defaults: where the file goes, the address, TLS files or a proxy, the public URL, the limits, the
  state folder, the first workspace (id and root) and the first account (id, name, password twice).
- Passwords through `getpass`, without echo. When the terminal cannot hide input (`getpass` falls back and warns),
  the tool stops instead of reading a visible password. Two entries that differ are asked again; an empty one is
  refused; there is no minimum policy beyond a length of 8, which the administrator may raise in the file.
- Hashes with `argon2.PasswordHasher()` (Argon2id, random salt from the library, its default cost: 3 passes,
  64 MiB, 4 lanes; RFC 9106's second recommended option). The hash is never printed.
- Ends with a summary without secrets or hashes, and writes only after a yes. An existing file is shown as a
  difference of keys (never hashes) and changed only after a yes.
- Writes atomically: a temporary file in the same folder, created with the final permissions (0600 on POSIX, the
  ACL on Windows), flushed and synced, then `os.replace`. Keys the tool does not touch, their order and their
  comments are kept (`ruamel.yaml`'s round trip).
- Validates the result as the server would before replacing the file: a change that would make the file invalid
  is not written.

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
| `GET /ws` | refused | the application session (new or taken back) |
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
  `reconnect_grace`. A WebSocket from the same sign-in in that time takes it back (the newest detached session
  first) and the application is asked to draw everything again; after it, the session ends. A reload is a dropped
  connection followed by a reconnection, so it no longer starts the application again.
- **Logout** (the User menu, 8.2): ends the sign-in and all its sessions, in every tab of that browser, and clears
  the cookie. Files saved in the workspace stay. A network drop is not a logout.
- **Revocation by the administrator**: disabling an account, or removing it, takes effect at the restart, which
  ends every sign-in (13.3).

## 7. The login desktop

### 7.1 The login context

- A process of its own per browser tab before sign-in: the application's command (as `child_argv`, so frozen
  executables work), with `TURBOFRAME_WEB_ROLE=login` in its environment. `web.launch()` sees it, runs
  `turboframe.ui.login.LoginApp` and returns: the application's own `App` is never built.
- It runs in an empty temporary folder, with a minimal environment (8.3) and no workspace, no account data and no
  state; it is deleted with the folder when the context ends. A context ends after sign-in, after 2 minutes
  without input, or when its tab closes. `max_login` bounds how many exist; beyond it the page says "busy, try
  again" (429).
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
`["turboframe-signed-out", reason]` (logout, idle, lifetime, revoked); from the page, nothing new.

## 8. The application in the hosted mode

### 8.1 The hosting context

```python
from turboframe import hosting

ctx = hosting.current()        # None natively and in the local web mode
ctx.user                       # Identity: id, name, workspaces
ctx.workspace                  # Workspace: id, title, and its VFS (root hidden)
ctx.programs_allowed           # False in v0.5.0
```

The server passes the context to the session's process in its environment (identity, workspace id and root, the
policy), never a secret. `hosting.current()` reads it once. TurboFrame's components consult it; an application
may too.

### 8.2 The User menu

`DesktopApp` adds a **User** menu, last before Help when there is one, only when `hosting.current()` is not
None. The application does nothing for it and gets it in every hosted application; natively and in the local web
mode nothing changes.

- **Profile...**: a standard dialog with the account's name and id, the workspace (title and id), when the sign-in
  started and when it ends. No actions in v0.5.0 (a password change is the administrator's, 13.4).
- **Logout**: closes the editors as quitting does (`close_all`: Yes saves, No discards, Cancel stays signed in),
  then asks the server, through the driver, to end the sign-in (6.3).

### 8.3 The session's environment and folders

- The environment is an allow-list: `PATH`, `LANG`, `LC_*`, `TZ`, `SYSTEMROOT`, `WINDIR`, `COMSPEC`, `PATHEXT`,
  `TEMP`/`TMP`/`TMPDIR` (set per account), `TERM`-related values the driver sets, TurboFrame's own variables and
  the ones an application names in `launch(hosted_env=(...))`. Nothing else of the server's.
- Per account, below `server.state`: `home/` (`HOME`, `USERPROFILE`), `config/` (`XDG_CONFIG_HOME`, `APPDATA`),
  `data/`, `cache/`, `tmp/`; created with 0700 on POSIX. `JsonStore`, histories and recent files therefore are each
  account's own, with no change to them.
- The session's folder is its workspace root.

### 8.4 TurboFrame's web driver

`turboframe.web.driver.TurboFrameWebDriver` subclasses Textual's `WebDriver`: the hosted mode starts both the login
context and the sessions with it (`TEXTUAL_DRIVER`). It adds:

- `send(meta)`: a public way for TurboFrame (login, logout) to write a meta packet, instead of reaching the App's
  private `_driver`;
- meta in: `turboframe-login-result` and `turboframe-redraw` (the whole screen again, after a reconnection) become
  messages to the App.

The local mode keeps Textual's driver.

## 9. Programs and consoles: the execution policy

- `execution.programs: deny` (the only value valid with `isolation: none`): in a hosted session,
  `turboframe.process.start`, `run` and `communicate` raise `ProgramsNotAllowed` (an `OSError`, so callers that
  already handle a missing program show a message), the console's `LocalChannel` refuses the same way, and
  `ConsoleMixin` does not offer New console whatever `CONSOLE_IN_WEB` says.
- TurboFrame's components that run programs (git, language servers, find in files' external tools, if any) see
  `programs_allowed` and hide their commands instead of failing on use.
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

- **Virtual paths.** Always `/`-separated and absolute from the workspace root; `.` and `..` are resolved
  lexically and `..` above `/` stays at `/`. NUL, a drive (`C:`), a UNC or device prefix (`\\?\`, `//server`), a
  backslash, and on Windows reserved names (`CON`, `NUL`...) and trailing dots or spaces are refused. The real
  root never appears in an error or in the UI.
- **Links.** Symbolic links, and junctions and other reparse points on Windows, are not followed, inside the root
  or not: a link is listed as a link and refused on use. Hard links to files outside the root cannot be told
  apart, so `config check` warns when a root is on the same file system as the state folder or the configuration
  and documents the advice to give each workspace its own.
- **Races (TOCTOU).** On POSIX every operation walks from the root's descriptor one component at a time with
  `openat(..., O_NOFOLLOW | O_DIRECTORY)` (`os.open` with `dir_fd`), so a link swapped in after a check is not
  followed; writes create a temporary file in the target's folder by its descriptor and rename it there
  (`os.replace` with `src_dir_fd`/`dst_dir_fd`). On Windows Python has no `dir_fd`: each component is opened and
  checked for reparse points before use and the final path is checked again after opening; a race remains
  possible against a local user who can write in the root, and the document says so.
- **Saves.** `write_bytes` keeps what `turboframe.files.write_source` guarantees (atomic replace, a change on disk
  since the stamp is refused), through the descriptors above.
- **Use.** In the hosted mode TurboFrame's `FileDialog`, explorer, find files, recent files and editor open and
  save through the session's `RootedFS` and show virtual paths. Natively nothing changes: they take a plain path
  as now. Applications adopt the VFS where they handle files themselves; nothing forces it on them.

The VFS keeps a user of TurboFrame's components inside their workspace. It does not keep the application's own
code there: that is trusted code, and its declaration (9) is the contract.

## 11. Isolation, now and later

v0.5.0 runs every session as the server's operating system user, in its own process (group on POSIX, job object on
Windows), with its own folders and environment and its workspace as its folder, and runs no program in it. That is
separation of TurboFrame's state, not a sandbox: a defect in an application could still reach another account's
files. Running programs (consoles, language servers, `git`, interpreters) needs an operating system boundary:

- **Linux, proposed next**: a backend that starts each session in `bubblewrap` (unprivileged user and PID
  namespaces, only the workspace and the account's state mounted writable, the system read-only, a private
  `/tmp`, optionally no network) or as a dedicated operating system account per TurboFrame account. Either
  enables `programs: allow` for that server. Not in v0.5.0 unless the owner moves it in.
- **Windows**: no backend is planned. Hosted on Windows, programs stay denied.

`execution.isolation` exists in the file from the first version so that adding a backend is a value, not a new
format.

## 12. Consumers

| Application | Hostable in v0.5.0 | What it would need |
|---|---|---|
| Examples (workbench) | yes | `launch(hosted=True)` |
| divide | no | language servers, `git`, consoles: an isolation backend; its own file handling on the VFS |
| turbodoo | no | Odoo, DAP, `git`: an isolation backend; per-user Odoo configuration |
| Turbops | no | per-user inventory, SSH keys and sessions, never the host's keys; an isolation backend for its channels |

TurboFrame does not change them. Each decides whether and when to adopt the hosted mode; the release notes will
say what adopting takes.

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
| `turboframe.ui.app` | UI | the User menu, Profile, Logout |

The layer rules (architecture.md, 2.4) hold: core modules import no UI; the UI reads `turboframe.hosting`.

### 13.3 Changes need a restart

The server reads the file once. Restarting ends every sign-in, which is also how a disabled account is shut out.
A reload on a signal would have to decide what happens to the sign-ins of changed accounts; it is left for later.

### 13.4 Not in v0.5.0

An identity provider, a proxy's identity header, public sign-up, password changes or account administration from
the browser, password recovery, two-factor sign-in, sharing a session between users, file uploads and downloads,
the clipboard beyond [web.md](web.md), 5 (#648 stays deferred), an isolation backend, and running programs in the
hosted mode.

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
| 9 | `turboframe.ui.login` and the User menu (Profile, Logout); `client.js` | 8 |
| 10 | TurboFrame's file components on the VFS in a hosted session | 5, 6 |
| 11 | `launch(hosted=True)` and `--web-config`, the hosted example and its sample file, the guide, the wiki, the release notes and the manual acceptance checklist | all |

Each is reviewed and merged before the next that depends on it; 5 can go alongside 2 to 4. No release until the
owner approves it.
