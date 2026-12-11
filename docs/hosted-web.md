# The hosted web mode: a guide

TurboFrame 0.5.0 can serve an application to several people on a network. Each person signs in with an account,
works in the workspaces assigned to them, and gets their own sessions, settings and history. The design and its
reasons are in [multiuser-web.md](multiuser-web.md); this guide is for whoever installs and runs it.

The local `--web` mode (one browser on this machine, the address printed once) does not change: see
[web.md](web.md).

## 1. What a user sees

1. The address opens TurboFrame's login desktop: Username, Password, Login. Nothing of the application runs
   before a password is verified.
2. An account with several workspaces chooses one.
3. The application's desktop, as in a terminal, with a **User** menu before Help:
   - **Profile** shows the account, the workspace, when the sign-in ends, and whether programs may run.
   - **Logout** closes this tab's editors as quitting does, asks about unsaved files in the account's other tabs,
     and ends every tab of the sign-in.
4. The files are the workspace's: `/` is the workspace's folder. The file dialog, the explorer, Find in files, Go
   to file, recent files and the editors cannot name anything outside it.
5. Each tab is a session of its own. A reload or a dropped connection takes the same session back within
   `reconnect_grace` (2 minutes by default). A session ends after `idle` without input (30 minutes) and when the
   sign-in reaches its `lifetime` (12 hours); five minutes before, the application warns.

## 2. The application

An application declares that it supports the hosted mode, in its `main`:

```python
from turboframe import web

def main() -> None:
    if web.launch(title="My app", hosted=True):   # --web or --web-config given: served until stopped
        return
    MyApp().run()
```

- `hosted=True` says that the application starts programs only through TurboFrame (`turboframe.process`, the
  console), or checks `turboframe.hosting.current().programs_allowed` before starting one itself. Without it,
  `--web-config` stops with "this application does not support the hosted web mode".
- `hosted_env=("MY_LICENSE",)` names variables of the server's environment that sessions need. Nothing else of the
  server's environment reaches them.
- `turboframe.hosting.current()` is the session's context (None natively): the account, the workspace, the home
  folder, whether programs may run and why not.
- TurboFrame's file components already use the workspace. Code that handles files itself should make its paths
  with `turboframe.workspace.path(...)`: it is `pathlib.Path` natively and a virtual path in a hosted session, and
  a virtual path refuses to be used as a path of the computer (`open` raises `TypeError`). `workspace.real(p)`
  gives a program the real path.
- In a hosted session git and language servers are off in v0.5.0 (they work on real paths). With programs
  allowed, the console has git.

`examples/workbench/workbench.py` does all of this; `examples/workbench/hosted.yaml` is a configuration for it.

## 3. Installing

```bash
pip install "turboframe[web,hosted] @ git+https://github.com/divengine/turboframe@v0.5.1"
pip install my-app                     # the application, in the same environment
```

The `hosted` extra brings `ruamel.yaml` and `argon2-cffi`. Run the server as an ordinary user that owns the
configuration and the state folder, never as root.

## 4. Configuring

The guided way asks for everything, with defaults, and writes the file only after you agree:

```bash
turboframe web configure /etc/myapp/web.yaml
```

Or step by step (`--config` goes before the command):

```bash
turboframe web --config /etc/myapp/web.yaml workspace add docs /srv/myapp/docs --title Documentation
turboframe web --config /etc/myapp/web.yaml user add ana --name "Ana Pérez" --workspace docs
turboframe web --config /etc/myapp/web.yaml user passwd ana
turboframe web --config /etc/myapp/web.yaml user disable bea
turboframe web --config /etc/myapp/web.yaml user list
turboframe web config check /etc/myapp/web.yaml      # 0, 1 (errors) or 2 (usage); runs the sandbox's trial
```

- Passwords are asked twice, hidden; only Argon2id hashes are written, and the file is private (0600 on POSIX,
  an access list for you, Administrators and SYSTEM on Windows). The server refuses a file others can read.
- Every change is checked as the server would check it before it is written.
- Changes take effect when the server restarts; a restart ends every sign-in.

The file, with every key, is in [multiuser-web.md, 4.1](multiuser-web.md#41-the-file). The keys you will change
most:

| Key | Default | |
|---|---|---|
| `server.listen` | `127.0.0.1:8000` | a network address needs `tls` |
| `server.public_url` | (required) | what browsers open; `Host` and `Origin` are checked against it |
| `server.tls` / `server.behind_proxy` | | the server's own certificate, or a TLS proxy on this machine |
| `server.state` | (required) | one folder per account below it: home, settings, cache, temporary files |
| `sessions.max_total`, `max_per_user` | 16, 3 | |
| `sessions.idle`, `lifetime`, `reconnect_grace` | 30m, 12h, 2m | |
| `login.attempts`, `window`, `lockout` | 5, 15m, 15m | per account and per client address |
| `execution.isolation`, `programs` | `none`, `deny` | section 7 |

## 5. Serving

```bash
myapp --web-config /etc/myapp/web.yaml
myapp --web-config /etc/myapp/web.yaml --web 127.0.0.1:9000 --res 120x40   # the file's listen and res, replaced
```

It prints where it serves, the number of workspaces and accounts, and whether programs may run. Ctrl+C (or
SIGTERM) stops it and every session. A systemd unit for it:

```ini
[Unit]
Description=My app, hosted
After=network.target

[Service]
User=myapp
ExecStart=/opt/myapp/venv/bin/myapp --web-config /etc/myapp/web.yaml
Restart=on-failure

[Install]
WantedBy=multi-user.target
```

## 6. TLS, proxies and several applications

Browsers reach the server by HTTPS, either from the server itself (`server.tls`: TLS 1.2 or later) or through a
TLS proxy on the same machine (`server.behind_proxy: true`, the server on a loopback address). Plain HTTP is only
for a loopback `public_url`, such as the workbench's sample.

**One host name per application.** Each application is its own server, with its own port, configuration,
accounts and state. Publish each at its own host name; a path prefix (`example.org/editor/`) is not supported.
Keep them on a domain of their own, without pages TurboFrame does not control (user pages, uploads): sibling
subdomains are the same site to a browser, and what separates them is the server's exact `Origin` check.

```yaml
# /etc/editor/web.yaml                          # /etc/notes/web.yaml
server:                                         server:
  listen: "127.0.0.1:8101"                        listen: "127.0.0.1:8102"
  public_url: "https://editor.example.org"        public_url: "https://notes.example.org"
  behind_proxy: true                              behind_proxy: true
  state: /var/lib/editor/web                      state: /var/lib/notes/web
```

**Caddy** (it gets and renews the certificates, passes `Host` unchanged and the WebSocket upgrade, and adds
`X-Forwarded-For`):

```caddy
editor.example.org {
    reverse_proxy 127.0.0.1:8101
}
notes.example.org {
    reverse_proxy 127.0.0.1:8102
}
```

**nginx** (one server block per application):

```nginx
server {
    listen 443 ssl;
    server_name editor.example.org;
    ssl_certificate     /etc/letsencrypt/live/editor.example.org/fullchain.pem;
    ssl_certificate_key /etc/letsencrypt/live/editor.example.org/privkey.pem;

    location / {
        proxy_pass http://127.0.0.1:8101;
        proxy_http_version 1.1;
        proxy_set_header Host $host;
        proxy_set_header Upgrade $http_upgrade;
        proxy_set_header Connection "upgrade";
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_read_timeout 1h;           # a session's WebSocket stays open while it is used
    }
}
```

Behind a proxy, the address the login throttle counts is the last entry of `X-Forwarded-For`, and only when the
request comes from loopback. HSTS is sent without `includeSubDomains`; that is the domain owner's decision.

## 7. Programs, consoles and isolation

By default (`isolation: none`, `programs: deny`) sessions may not run programs: no console, no Run, no git, no
language server; the application says why, and Profile too. That is enough for applications that edit and view
files.

To allow programs, the server runs every session in a sandbox:

```yaml
execution:
  isolation: bubblewrap        # Linux; appcontainer on Windows; auto picks the platform's
  programs: allow
  network: none                # or host
```

- **Linux, bubblewrap.** Install the `bubblewrap` package. A session sees its workspace at `/workspace` and its
  home at `/home/ACCOUNT`, the system read-only, and nothing of the server's or of other accounts. The server runs
  a trial before it binds, and refuses to start when the sandbox does not work: it never runs sessions
  unconfined.
- **bubblewrap on Ubuntu.** Ubuntu 23.10 and later (`kernel.apparmor_restrict_unprivileged_userns = 1`) let a
  program create user namespaces only with an AppArmor profile, and `bwrap` has none by default; the trial then
  fails with "Operation not permitted" and the server says so. Give `bwrap` a profile, as root:

  ```bash
  cat > /etc/apparmor.d/bwrap <<'EOF'
  abi <abi/4.0>,
  include <tunables/global>

  profile bwrap /usr/bin/bwrap flags=(unconfined) {
    userns,
    include if exists <local/bwrap>
  }
  EOF
  apparmor_parser -r /etc/apparmor.d/bwrap
  turboframe web config check /etc/myapp/web.yaml      # runs the trial again
  ```

  This lets any user run `bwrap` with user namespaces, as on other distributions; decide it with whoever looks
  after the machine's security.
- **Windows, AppContainer.** A session runs in an AppContainer with a job object; see
  [multiuser-web.md, 11.5](multiuser-web.md#115-windows-appcontainer-and-a-job-object-in-v050-its-gate-passed).
- **macOS** has no backend: programs stay disabled there.
- Files the application itself needs inside the sandbox (a script outside the interpreter's folders) go in
  `execution.ro_paths`.

## 8. Frozen executables

A PyInstaller executable is the application itself, so it needs TurboFrame's login hook, or the login desktop
would run the application's code:

```bash
pyinstaller --onefile --runtime-hook "$(python -m turboframe.web.pyinstaller)" \
    --collect-all turboframe --collect-all textual --collect-all textual_vision myapp.py
```

An executable built without it refuses `--web-config`.

## 9. What v0.5.0 does not do

- No identity provider (OIDC, LDAP), no self sign-up, no password reset by mail: the administrator manages the
  accounts with `turboframe web`.
- No path prefix: one host name per application.
- Changes to the configuration need a restart, which ends every sign-in.
- Git and language servers are off in hosted sessions; programs run only in a sandbox.
- No sandbox on macOS.

## 10. When something is wrong

| What you see | Why, and what to do |
|---|---|
| `this application does not support the hosted web mode` | the application does not call `launch(hosted=True)` |
| `--web-config needs the web and hosted extras` | `pip install "turboframe[web,hosted]"` |
| the file's errors, each with its key | fix them; `turboframe web config check FILE` checks again |
| `... is readable by others` (or writable) | `chmod 600 FILE`; the tool writes it that way |
| `bubblewrap's trial failed ... AppArmor` | section 7, bubblewrap on Ubuntu |
| the page says the server is busy | `sessions.max_login` login desktops are open at once, `max_total` sessions run, or the account has `max_per_user` tabs open |
| "Wrong user name or password." for a right password | the account is disabled, has no workspace, or is locked for `login.lockout` after `login.attempts` failures |
| a session ends by itself | `sessions.idle` without input, or the sign-in's `lifetime` |

The manual acceptance checklist for a new server is [hosted-acceptance.md](hosted-acceptance.md).
