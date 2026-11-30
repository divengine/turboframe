# Licensing

Status: recommendation, for review. This is an engineering analysis of
provenance, not legal advice.

## 1. Facts

Verified on the commits named in the [comparative study](comparative-study.md):

| Source | Declared licence | Notices in files | Commit authors (git history) |
|---|---|---|---|
| divide | GPL-3.0-or-later (`pyproject.toml`), GPL-3.0 text in `LICENSE` | No copyright lines, no SPDX headers. The only matches are Babel's placeholder `Copyright (C) 2026 ORGANIZATION` in the gettext catalogues | One author, under two e-mail identities of the same account |
| turbodoo | GPL-3.0-or-later (`pyproject.toml`, SPDX headers) | SPDX headers, provenance headers on ported files, `docs/third-party.md` | One author, the same person as divide's |
| textual-vision 0.0.1 | Apache-2.0 | Karellen, Inc. | external; used as a dependency only |
| Textual, Rich | MIT | Textualize | external; used as a dependency only |
| pygls, lsprotocol | Apache-2.0, MIT | | external; optional dependency |
| watchdog | Apache-2.0 | | external; optional dependency |
| turboframe (this repository) | GPL-3.0 text in `LICENSE` at the initial commit | none yet | |

Notes:

- A commit author is not automatically the copyright holder. Neither app
  names one, and turbodoo's policy is not to invent one. TurboFrame follows
  that policy.
- No file inspected for extraction carries a third-party copyright notice.
  The provenance check in section 4 still runs per file, before each
  extraction.

## 2. Recommendation

**License TurboFrame under GPL-3.0-or-later**, the same as the code it is
extracted from:

- It matches actual provenance. Every candidate component is
  GPL-3.0-or-later today, so extraction needs no relicensing step and no
  assumption about who may relicense.
- It needs no change for the two first consumers. Both are already
  GPL-3.0-or-later.
- It is compatible with the dependencies. MIT and Apache-2.0 code can be
  combined with GPLv3 code.
- The repository already contains the GPL-3.0 text.

### 2.1 The trade-off

A GPL library requires the applications that use it to be distributed under
compatible terms. That limits third-party adoption, which the vision wants.
A more permissive licence (LGPL-3.0-or-later, Apache-2.0 or MIT) would remove
that limit, but it **cannot be applied to extracted code by assumption**.

It is possible only if the copyright holder (or every holder) of each
extracted file explicitly grants it. This is decision **D-1** for the owner.
If it is taken:

1. The holder states the grant in writing in this repository, in a file
   that names the source repository, the files and the commit range.
2. Each extracted file's history is checked again (section 4) to confirm
   that the grant covers every contribution in it.
3. The new licence applies from that release onward. Earlier releases keep
   GPL-3.0-or-later.

Until D-1 is decided, everything is GPL-3.0-or-later. Nothing in this plan
depends on the answer, because the order of extraction is the same either
way.

## 3. Rules for files in this repository

These follow turbodoo's accepted policy, so the three repositories work the
same way:

1. `pyproject.toml` declares `license = "GPL-3.0-or-later"` and
   `license-files = ["LICENSE"]` (PEP 639).
2. Every first-party source file, tests included, starts with
   `# SPDX-License-Identifier: GPL-3.0-or-later`.
3. Every extracted file also carries its provenance:

   ```python
   # SPDX-License-Identifier: GPL-3.0-or-later
   # Adapted from divengine/divide, src/divide/<path>, <full commit SHA>;
   # and divengine/turbodoo, src/turbodoo/<path>, <full commit SHA>;
   # changes: <what was changed>.
   ```

4. `docs/third-party.md` lists every extracted file with the same
   information. It repeats the headers and does not replace them.
5. Existing notices are kept verbatim. No copyright holder is invented.
6. No code is copied from textual-vision, Textual or any other dependency.
   They are used as dependencies.
7. A test checks rule 2 (adapted from turbodoo's `test_licensing.py`).

## 4. Provenance check per extraction

Before a file is extracted, the PR records:

- `git log --format='%an %ae' -- <file>` for the source file in both apps,
  following renames, to show every contributor;
- a search for copyright notices, licence headers and "adapted from" text in
  the file;
- whether the file contains code copied from a third party, such as a
  snippet from Textual's source or a Stack Overflow answer. If it does, that
  code keeps its own licence and notice, or it is rewritten.
