# Vision

Status: accepted. Its first stage, one shared implementation of what both
applications had copied, is delivered in v0.2.0 ([roadmap.md](roadmap.md)).
The problem below is the situation at the start of the project, kept as the
reason for it.

## Problem

Two terminal applications, [divide](https://github.com/divengine/divide) and
[turbodoo](https://github.com/divengine/turbodoo), are desktop-style
Textual programs in the Turbo Vision tradition. Each has its own copy of the
same infrastructure: dialogs, window chrome, drop shadows, themes, list
filters, input histories, a diff viewer, git and process management, and the
test harness around them.

The copies already differ. turbodoo copied about 25 modules from divide at
commit `ecad7e0` (2026-11-27). Since then, divide has had 39 more commits, and
4 of them changed files that turbodoo had copied. turbodoo has also fixed
things that divide lacks. Each fix now has to be made twice, or it is lost in
one of the two applications. The
[comparative study](comparative-study.md) has the details.

## What TurboFrame is

TurboFrame is a Python microframework for building desktop-style terminal
applications. It is built on [Textual](https://github.com/Textualize/textual)
and [textual-vision](https://github.com/karellen/textual-vision).

- **textual-vision** provides the Turbo Vision widgets: the application frame,
  menus, status line, windows, buttons, input lines, list boxes and commands.
- **TurboFrame** provides what applications build on top of those widgets:
  dialogs and their conventions, the desktop and its windows, progress boxes,
  themes with colour roles, filters, histories, viewers, and the non-visual
  services that a terminal workbench needs, such as child process lifecycle
  and git. It also provides the test utilities to verify all of it.

## What TurboFrame is not

- It is not a rendering engine. It does not replace or duplicate Textual or
  textual-vision.
- It is not divide's or turbodoo's library. It never imports either, and it
  holds no Div, PHP or Odoo logic.
- It is not a fork of textual-vision. A fix that belongs there is proposed
  upstream (see [architecture.md, section 6](architecture.md#6-upstream-first)).
- It is not a monolith. An application uses only the modules it imports, and
  heavy dependencies are optional extras.

## Who it is for

1. **divide and turbodoo**, its first consumers. They adopt TurboFrame one
   component at a time, through their own pull requests.
2. **Third-party applications** that want a keyboard-first, Turbo
   Vision-style terminal desktop without first writing the infrastructure
   that divide and turbodoo had to write.

## Goals

- One maintained implementation of each proven component, with the fixes
  from both consumers merged.
- Small public APIs, documented and tested, that a consumer can rely on
  between versions.
- Distribution from GitHub only: Git tags and GitHub Releases.
- Consumers that keep developing independently and adopt new versions when
  they choose.

## Where it stands

- Stage 1 is complete: the shared infrastructure is in TurboFrame, with the
  fixes from both copies merged ([extraction-matrix.md](extraction-matrix.md)).
- divide, turbodoo and Turbops are built on it, each pinning a release in
  its own repository ([coordination.md](coordination.md)).
- Stage 2, towards the third-party applications above, has started: the web
  mode (v0.3.0), the console (v0.4.0), the hosted web mode (v0.5.0), and the
  capability matrix ([capability-matrix.md](capability-matrix.md)).

## Non-goals for now

- PyPI publication.
- Native binaries, installers or package manager manifests for the library.
- A plugin system, dependency injection container or command registry that
  no consumer needs yet.
- Extracting application features (Div tooling, Odoo tooling, debuggers for a
  specific language, the MCP server).
