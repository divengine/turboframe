# TurboFrame documentation

These documents explain how TurboFrame itself is built, why its decisions
were taken, and how to maintain and develop it. They describe v0.8.2. How to
build an application with TurboFrame (installation, the tutorial, a guide to
each component, the API reference) is in the
[wiki](https://github.com/divengine/turboframe/wiki), not here.

State: stage 1 is complete and adopted by divide and turbodoo; v0.2.1 is the
maintenance release that fixed what they met. Stage 2 added the web mode
(v0.3.0), the console, a terminal in a window (v0.4.0), and the hosted web
mode for several people with accounts (v0.5.0, with fixes in v0.5.1).
See [roadmap.md](roadmap.md).

## Design and internals

| Document | What it covers |
|---|---|
| [architecture.md](architecture.md) | the stack, every module and its layer, the layer rules and their test, dependencies, the key design decisions, public API principles and contracts, extension points, command dispatch, integration with Textual and textual-vision (private internals relied upon), the decision log |
| [internals.md](internals.md) | `DesktopApp`'s start-up and shutdown, composing mixins, process management, configuration and persistence, the editor, the explorer, file watching, language servers, git, known limits |
| [web.md](web.md) | the web mode: the launcher, Textual's web protocol, the server and the client, sizes, the security model, sessions and processes, decisions, limits |
| [window-palettes.md](window-palettes.md) | the six window palettes (`TVWindow(palette=...)`, #652, v0.5.0): their roles, how each theme draws them, the fallback for other themes, and the matrix |
| [hosted-web.md](hosted-web.md) | the hosted web mode's guide (v0.5.0): what a user sees, the application's part, installing, configuring, serving, TLS and proxies (Caddy, nginx), isolation, frozen executables, troubleshooting |
| [hosted-acceptance.md](hosted-acceptance.md) | the manual acceptance checklist for the hosted mode or a new server |
| [multiuser-web.md](multiuser-web.md) | the hosted web mode (#90, v0.5.0): the decision, the audit of the web mode, the YAML configuration and its tool, accounts and sign-in, the login desktop, sessions, the User menu, the execution policy, the rooted VFS, isolation, the consumers, tests and the plan |
| [console.md](console.md) | the embedded terminal, the console (#21, v0.4.0): how to use it, its design, interfaces, dependencies, the emulator's evaluation, security in web mode, tests, acceptance criteria and what building it changed |
| [designer.md](designer.md) | the UI inspector and the form designer (#21): what was built, the boundary, and the answers on security, portability, lifecycle and maintenance |
| [interaction-contract.md](interaction-contract.md) | the interaction and quality contract (#22): keyboard only, the mouse's keys, focus, resize, widths in cells, the clipboard's routes, few colours or none, localization, platforms; the checks of `ui.contract` and the known gaps |
| [i18n.md](i18n.md) | the framework's gettext domain, an application's `Domain`, choosing the language, the catalogue tool and checks, maintaining the framework's catalogue |

## Process

| Document | What it covers |
|---|---|
| [testing.md](testing.md) | test levels, rules against timing-dependent tests, fixtures, the package rules, CI |
| [packaging-and-releases.md](packaging-and-releases.md) | GitHub-only distribution, metadata and extras, versioning, the current state, the release procedure |
| [coordination.md](coordination.md) | how TurboFrame works with its consumers: boundaries, current state, requests, release and migration flow |
| [roadmap.md](roadmap.md) | what is implemented (v0.1.0, v0.2.0, v0.2.1, v0.3.0, v0.4.0, v0.5.0, v0.5.1, v0.5.2, v0.5.3, v0.6.0, v0.6.1, v0.7.0, v0.8.0, v0.8.1, v0.8.2), the adoption and its maintenance release, stage 2, the original plan, decisions |

## Origin and provenance

| Document | What it covers |
|---|---|
| [vision.md](vision.md) | why TurboFrame exists, what it is and is not |
| [comparative-study.md](comparative-study.md) | the original research on divide and turbodoo (historical) |
| [capability-matrix.md](capability-matrix.md) | Terminal.Gui v2's capabilities against Textual, textual-vision and TurboFrame; the other Python TUI libraries; why TurboFrame stays on Textual (#10) |
| [extraction-matrix.md](extraction-matrix.md) | where each shared component landed, the original matrix, what stays in the applications and why |
| [licensing.md](licensing.md) | the licence, the rules for files, the provenance check |
| [third-party.md](third-party.md) | the provenance of every adapted file, and every dependency's licence |

Release notes are in [releases/](../releases/).
