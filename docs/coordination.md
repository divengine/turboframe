# Coordination between the three workstreams

Status: in use. Current state: v0.8.2 released (a key in a busy console, the focused console first; v0.8.1: RecordTable's loading, #146; v0.8.0: the UI inspector and the form designer, #21;
v0.7.0, #14 to #20 and #22: forms, file dialogs, large data,
settings, viewers, charts and images, tasks, the interaction contract; v0.6.0: the catalog, commands and the
desktop's windows, #11 to #13; v0.6.1: the keys stay in an open menu, #135), after v0.4.0 (the console, #21), v0.5.0 (the
hosted web mode, #90) and its maintenance releases v0.5.1 to v0.5.3
([roadmap.md](roadmap.md)). divide, turbodoo and Turbops pin v0.7.0; Turbops,
a third application, uses TurboFrame's console with an SSH channel of its own.

There are three independent workstreams: **divide**, **turbodoo** and
**TurboFrame**. Each owns its own repository: its code, branches, issues,
pull requests, CI and releases.

## 1. Boundaries

- The TurboFrame workstream reads divide and turbodoo. It never changes
  their code, branches, issues, pull requests, CI or releases.
- The divide and turbodoo workstreams adopt TurboFrame by updating their
  own dependency in their own integration pull requests, when they choose.
- No Git submodules, no vendored copies, and no permanent duplicated
  framework code. While a consumer has not yet migrated a component, its
  existing copy stays. It is removed in that consumer's integration pull
  request.
- All requests between workstreams are public GitHub issues in the
  repository that has to act.

## 2. Current state

| | TurboFrame | divide | turbodoo | Turbops |
|---|---|---|---|---|
| Version | v0.8.2 (the focused console's output first, 256 KiB read-ahead); v0.8.1 before it (#146) | pins TurboFrame at `v0.7.0` (adopted in `5b6743d`; v0.5.3 in `daaa224` before it) | pins TurboFrame at `1757c01`, v0.7.0 (adopted in `46b9ff1`; v0.6.1 in `2662ad3` before it) | pins TurboFrame at `1757c01`, v0.7.0 (adopted in `8c8885c`; v0.6.1 in `f8357c5`; v0.5.3 in `fe70b67`; the console since v0.4.0, `baef151`) |
| Work | stage 2: the web mode (#67, v0.3.0), the console (#21, v0.4.0), the hosted web mode (#90, v0.5.0), the capability matrix (#10), the catalog (#11), commands (#12) and the windows (#13, v0.6.0); forms, file dialogs, large data, settings, viewers, charts and images, tasks and the interaction contract (#14 to #20, #22, v0.7.0); the inspector and the form designer (#21, v0.8.0); RecordTable's loading (#146, v0.8.1); the focused console first (v0.8.2); #75 waits for a reproduction | may move to v0.8.2; nothing it uses was removed ([releases/0.8.2.md](../releases/0.8.2.md)) | may move to v0.8.2; nothing it uses was removed | may move to v0.8.2; nothing it uses was removed; its keys in busy consoles need it |

Before adopting v0.2.0 both consumers pinned `2d2de2b`, the commit on
TurboFrame's `main` just before the v0.1.0 release commit. What each
replaced, what it kept and what it changed are in the integration section of
[releases/0.2.0.md](../releases/0.2.0.md). In short: each
application module becomes a subclass or a re-export of TurboFrame's plus its
own parts, plugged into the hooks ([architecture.md, 4.2](architecture.md#42-what-an-application-supplies));
turbodoo keeps its narrower Git menu with `GitMixin.GIT_FEATURES =
frozenset()`; divide keeps its settings where they are with
`JsonStore("divide", appdata=False)`.

## 3. Request types

All of these are issues in `divengine/turboframe`, with one label each:

| Label | Opened by | Content | Outcome |
|---|---|---|---|
| `extraction` | any workstream | Component, source files and commits, why now, which consumer needs it | Accepted into the [matrix](extraction-matrix.md), or declined with the reason. During the freeze an accepted extraction waits for stage 2 |
| `api-proposal` | any workstream | The use case, the proposed signature, and alternatives | Agreed API in the issue, then a pull request |
| `bug` | any workstream | TurboFrame version or SHA, a minimal reproduction without the consumer if possible, expected and actual behaviour | A fix with a test, in a patch release |
| `compatibility` | any workstream | A dependency range, Python version or platform that a consumer needs | A decision in the issue; a range change in a minor or patch release |
| `release` | TurboFrame | Tracking issue for the next release: its scope and checklist | Closed when the Release is published |

A bug that turns out to be upstream (textual-vision, Textual) is reproduced
on its own and reported there. The TurboFrame issue links to it.

## 4. Release and migration flow

```mermaid
sequenceDiagram
    participant TF as TurboFrame
    participant D as divide
    participant T as turbodoo
    TF->>TF: pull request (component or fix + tests + provenance)
    TF->>TF: release vX.Y.Z with integration notes
    TF-->>D: issue in divide: "TurboFrame vX.Y.Z available"
    TF-->>T: issue in turbodoo: same
    D->>D: integration pull request: pin vX.Y.Z, replace the copy, run its suites
    T->>T: integration pull request: same, at its own pace
    D-->>TF: bug / compatibility issues, if any
    T-->>TF: bug / compatibility issues, if any
```

Opening an informational issue in a consumer repository is the one write the
TurboFrame workstream makes outside its own repository. The issue only
announces the release; the consumer workstream decides what to do with it.

## 5. Integration instructions (template for every release)

Each `releases/X.Y.Z.md` ends with a section for the consumers:

```markdown
## Integrating in <consumer>

1. Dependency: `turboframe[<extras>] @ git+https://github.com/divengine/turboframe@vX.Y.Z`
2. Replaces: <consumer files or classes> (from the extraction matrix).
3. Changes needed: <imports, subclasses, hooks, class attributes, stores>.
4. Behaviour changes to expect: <what differs from the consumer's copy, and why>.
5. Verify: the consumer's unit, acceptance and real-terminal suites; the
   wheel in a clean environment; a frozen binary collects `turboframe` with
   its `locale/` data.
6. Rollback: pin the previous version or keep the copy; nothing else changes.
```

## 6. Compatibility rules

- TurboFrame keeps its `textual` and `textual-vision` ranges inside the
  ranges both consumers accept. A change of range is a `compatibility`
  issue first.
- TurboFrame supports the oldest Python that any consumer supports
  (currently 3.11).
- A consumer that pins a TurboFrame tag or commit is never broken by later
  TurboFrame work. Only a new pin in its own pull request changes what it
  runs.
- A consumer's own commands stay below `FRAMEWORK_COMMANDS`; it can check
  them with `ui.desktop.check_commands`.

## 7. Regression testing

- TurboFrame's own suite covers each component without any consumer.
- Before a release, the TurboFrame workstream may run each consumer's test
  suite against the release candidate, read-only: a clone, a `pip install`
  of the candidate, `pytest`. Results go in the `release` issue. Nothing is
  pushed to the consumers.
- After a consumer integrates, its own CI is the authority for that
  consumer.
- A regression found by a consumer becomes a `bug` issue with a test in
  TurboFrame that reproduces it.
