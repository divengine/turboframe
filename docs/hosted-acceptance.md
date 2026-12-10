# The hosted web mode: manual acceptance checklist

For a person accepting v0.5.0's hosted mode, or a new server, by hand. Each step says what to do and what must
happen. The automatic part is `acceptance/web/test_web_hosted_browser.py` (rt_web_10, in CI on Linux and Windows):
it signs in, edits and saves, reloads, opens a second tab, shows Profile and logs out. This list covers the rest.

Setup: the workbench and its sample (`examples/workbench/hosted.yaml`), copied, with the two paths changed, and
two accounts: `ana` with workspaces `notes` and `docs`, and `bea` with `notes` only.

```bash
pip install -e ".[web,hosted]"
turboframe web --config hosted.yaml workspace add docs /path/to/docs
turboframe web --config hosted.yaml user add ana --workspace notes --workspace docs
turboframe web --config hosted.yaml user add bea --workspace notes
turboframe web config check hosted.yaml
python examples/workbench/workbench.py --web-config hosted.yaml
```

## Configuration and the tool

- [ ] `turboframe web user add` asks the password twice, hidden; two different entries are asked again; nothing
      shows the password or the hash afterwards (`user list`, the file's diff on the screen).
- [ ] `chmod 644 hosted.yaml`, then serving: refused, saying the file is readable by others. `chmod 600` again.
- [ ] A mistyped key (`sesions:`) is refused by `config check` and by the server, naming the key.
- [ ] `turboframe web user disable bea`, restart: bea cannot sign in ("Wrong user name or password."); `enable`.

## Sign-in

- [ ] Before signing in, the page shows only the login desktop: no menu bar, no status line; the title is the
      configuration's.
- [ ] A wrong password: "Wrong user name or password.", the password cleared, the user name kept.
- [ ] Six wrong passwords in a row for one account: the next right one is refused too until `login.lockout` ends.
- [ ] Escape clears both fields; it does not close the dialog.
- [ ] `ana` (two workspaces) gets the workspace choice; `bea` goes straight in.
- [ ] Nothing of the application started before the sign-in (`ps`, or Task Manager: only `turboframe.ui.login`).

## The workspace

- [ ] The explorer's root is `/`; the files are the workspace's; nothing of the folder above it can be reached:
      `../..` in File > Open, in a rename, in Move to... all stay at `/`.
- [ ] A symbolic link in the workspace pointing outside (made by the administrator): listed, refused on open.
- [ ] Save, Save as, New file, New folder, Rename, Move, Copy, Delete in the explorer change the workspace's
      folder on disk and nothing else.
- [ ] Find in files and Go to file find the workspace's files only.
- [ ] File > recent files lists only this workspace's files; signing in to the other workspace shows its own list.
- [ ] Settings (Options > Colors, Language) kept per account: bea's change does not reach ana.

## Sessions

- [ ] Two tabs: two sessions, each its own desktop.
- [ ] A reload takes the tab's own session back, with unsaved text still there.
- [ ] Unplug the network (or stop the proxy) for less than `reconnect_grace`: the tab comes back to its session.
- [ ] More tabs than `max_per_user`: the extra one says the server is busy.
- [ ] Leave a tab untouched for `idle` (set it to 2m to test): its session ends and the page goes to the login
      desktop saying why.
- [ ] Set `lifetime` to 10m: a notice 5 minutes before; then every tab of the sign-in ends.

## The User menu

- [ ] Profile shows the name, the user, the workspace, when the sign-in started and ends, and whether programs may
      run (and why not).
- [ ] Logout with an unsaved editor in this tab: asked to save, as on quitting; Cancel keeps everything.
- [ ] Logout with an unsaved editor in another tab: the dialog names it, Cancel is the default; Log out anyway ends
      both tabs: this one says "You logged out.", the other "Logged out in another tab."
- [ ] After Logout, Back in the browser does not reach the application.

## Programs

- [ ] With `programs: deny`: Run > Run file says why it does not run; no New console; no git commands.
- [ ] Linux with `isolation: bubblewrap`, `programs: allow`: Run file runs; the program sees `/workspace` and its
      home, not the server's files (`ls /home`, `cat /etc/shadow` refused); with `network: none` it has no network.
- [ ] Ubuntu 24.04 without the AppArmor profile for bwrap: the server refuses to start and names AppArmor.
- [ ] Windows with `isolation: appcontainer`: the same as Linux, inside the AppContainer.

## Proxy and TLS

- [ ] Behind Caddy or nginx (the guide's examples), at its own host name: sign-in, a session, a reload.
- [ ] A request with another `Host`, or a WebSocket from another `Origin`, is refused (403).
- [ ] Under HTTPS the cookie is `__Host-turboframe_...`, `Secure`, `HttpOnly`, `SameSite=Strict`; HSTS is sent.

## Frozen executable

- [ ] Built with `--runtime-hook "$(python -m turboframe.web.pyinstaller)"`: serves `--web-config`; the login
      desktop is the hook's (the application's code does not run before a sign-in).
- [ ] Built without it: `--web-config` is refused, naming the login hook.
