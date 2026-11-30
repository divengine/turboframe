# Coordination between the three workstreams

Status: proposal, for review.

There are three independent workstreams: **divide**, **turbodoo** and
**TurboFrame**. Each owns its own repository: its code, branches, issues,
PRs, CI and releases.

## 1. Boundaries

- The TurboFrame workstream reads divide and turbodoo. It never changes
  their code, branches, issues, PRs, CI or releases.
- The divide and turbodoo workstreams adopt TurboFrame by updating their
  own dependency in their own integration PRs, when they choose.
- No Git submodules, no vendored copies, and no permanent duplicated
  framework code. While a consumer has not yet migrated a component, its
  existing copy stays. It is removed in that consumer's integration PR.
- All requests between workstreams are public GitHub issues in the
  repository that has to act. Discussions do not happen in private systems.

## 2. Request types

All of these are issues in `divengine/turboframe`, with one label each:

| Label | Opened by | Content | Outcome |
|---|---|---|---|
| `extraction` | any workstream | Component, source files and commits, why now, which consumer needs it | Accepted into the [matrix](extraction-matrix.md) with a priority, or declined with the reason (for example "stays in the app") |
| `api-proposal` | any workstream | The use case, the proposed signature, and alternatives | Agreed API in the issue, then a PR |
| `bug` | any workstream | TurboFrame version or SHA, a minimal reproduction without the consumer if possible, expected and actual behaviour | Fix in a patch release |
| `compatibility` | any workstream | A dependency range, Python version or platform that a consumer needs | A decision in the issue; a range change in a minor or patch release |
| `release` | TurboFrame | Tracking issue for the next release: its scope and checklist | Closed when the Release is published |

A bug that turns out to be upstream (textual-vision, Textual) is reproduced
on its own and reported there. The TurboFrame issue links to it.

## 3. Release and migration flow

```mermaid
sequenceDiagram
    participant TF as TurboFrame
    participant D as divide
    participant T as turbodoo
    TF->>TF: extraction PR (component + tests + provenance)
    TF->>TF: release vX.Y.Z with integration notes
    TF-->>D: issue in divide: "TurboFrame vX.Y.Z available: <component>"
    TF-->>T: issue in turbodoo: same
    D->>D: integration PR: pin vX.Y.Z, replace the copy, run its suites
    T->>T: integration PR: same, at its own pace
    D-->>TF: bug / compatibility issues, if any
    T-->>TF: bug / compatibility issues, if any
```

Opening an informational issue in a consumer repository is the one write
the TurboFrame workstream makes outside its own repository. It happens only
once the owner has approved this plan, and the issue only announces the
release. The consumer workstream decides what to do with it.

## 4. Integration instructions (template for every release)

Each `releases/X.Y.Z.md` ends with a section per consumer:

```markdown
## Integrating in <consumer>

1. Dependency: `turboframe @ git+https://github.com/divengine/turboframe@vX.Y.Z`
2. Replaces: <consumer files or classes> (from the extraction matrix).
3. Changes needed: <imports, renamed names, injected protocols>.
4. Kept differences: <behaviour that differs from the consumer's copy, and why>.
5. Verify: the consumer's unit, acceptance and real-terminal suites; the
   checks listed here: <specific tests>.
6. Rollback: pin the previous version or keep the copy; nothing else changes.
```

## 5. Compatibility rules

- TurboFrame keeps its `textual` and `textual-vision` ranges inside the
  ranges both consumers accept. A change of range is a `compatibility`
  issue first.
- TurboFrame supports the oldest Python that any consumer supports
  (currently 3.11).
- A consumer that pins a TurboFrame tag is never broken by later TurboFrame
  work. Only a new pin in its own PR changes what it runs.

## 6. Regression testing

- TurboFrame's own suite covers each component without any consumer.
- Before a release, the TurboFrame workstream may run each consumer's test
  suite against the release candidate locally, read-only: a clone, a
  `pip install` of the candidate, `pytest`. Results go in the `release`
  issue. Nothing is pushed to the consumers.
- After a consumer integrates, its own CI is the authority for that
  consumer.
- A regression found by a consumer becomes a `bug` issue with a test in
  TurboFrame that reproduces it.
