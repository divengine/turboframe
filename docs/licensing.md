# Licensing

Status: in effect. TurboFrame is GPL-3.0-or-later, and v0.1.0, v0.2.0 and
v0.2.1 were released under it. The recommendation below was accepted; the
permissive alternative (decision D-1) has not been taken. This is an
engineering analysis of provenance, not legal advice.

## 1. Facts

Verified on the commits named in the [comparative study](comparative-study.md),
and for this repository at v0.2.1:

| Source | Declared licence | Notices in files | Commit authors (git history) |
|---|---|---|---|
| divide | GPL-3.0-or-later (`pyproject.toml`), GPL-3.0 text in `LICENSE` | No copyright lines, no SPDX headers. The only matches are Babel's placeholder `Copyright (C) 2026 ORGANIZATION` in the gettext catalogues | One author, under two e-mail identities of the same account |
| turbodoo | GPL-3.0-or-later (`pyproject.toml`, SPDX headers) | SPDX headers, provenance headers on ported files, `docs/third-party.md` | One author, the same person as divide's |
| textual-vision 0.0.1 | Apache-2.0 | Karellen, Inc. | external; used as a dependency only |
| Textual, Rich | MIT | Textualize | external; used as a dependency only |
| pygls, lsprotocol | Apache-2.0, MIT | | external; optional dependency (`lsp`) |
| watchdog | Apache-2.0 | | external; optional dependency (`watch`) |
| Babel | BSD-3-Clause | | external; optional development dependency (`i18n`) |
| tui-test, psutil | MIT, BSD-3-Clause | | external; optional test dependencies (`terminal`) |
| aiohttp | Apache-2.0 | | external; optional dependency (`web`) |
| xterm.js, @xterm/addon-fit | MIT | The xterm.js authors, SourceLair, Christopher Jeffrey (`LICENSE-xterm.txt`) | shipped unmodified in `src/turboframe/web/static/` with their licence; MIT is compatible with GPL-3.0-or-later |
| pytest, pytest-asyncio | MIT, Apache-2.0 | | external; test dependencies (`dev`) |
| turboframe (this repository) | GPL-3.0-or-later (`pyproject.toml`, PEP 639), GPL-3.0 text in `LICENSE` | SPDX header on every source file, provenance header on every adapted file, [third-party.md](third-party.md) | |

The full list of dependencies with their versions and licences is in
[third-party.md](third-party.md#dependencies-not-copied).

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
extracted file explicitly grants it. This is decision **D-1**.
If it is taken:

1. The holder states the grant in writing in this repository, in a file
   that names the source repository, the files and the commit range.
2. Each extracted file's history is checked again (section 4) to confirm
   that the grant covers every contribution in it.
3. The new licence applies from that release onward. Earlier releases keep
   GPL-3.0-or-later.

No such grant exists in this repository, so everything is
GPL-3.0-or-later. The extraction did not depend on the answer: the order was
the same either way.

## 3. Rules for files in this repository

These follow turbodoo's accepted policy, so the three repositories work the
same way:

1. `pyproject.toml` declares `license = "GPL-3.0-or-later"` and
   `license-files = ["LICENSE"]` (PEP 639).
2. Every first-party source file, tests included, starts with
   `# SPDX-License-Identifier: GPL-3.0-or-later` (Python files, the
   workflows, the `.po` catalogue).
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
7. Tests check rules 1, 2 and 4: `tests/test_package.py` checks the
   declared licence, the SPDX header of every `.py` in `src/` and `tests/`,
   and that every file in `src/`, `tests/` or `examples/` with an "Adapted
   from" header has its row in `docs/third-party.md` (and that every row
   names a file that exists). The headers of `examples/`, `acceptance/`,
   `tools/` and the workflows are kept by review.

## 4. Provenance check per extraction

Before a file is extracted, the pull request records:

- `git log --format='%an %ae' -- <file>` for the source file in both apps,
  following renames, to show every contributor;
- a search for copyright notices, licence headers and "adapted from" text in
  the file;
- whether the file contains code copied from a third party, such as a
  snippet from Textual's source or a Stack Overflow answer. If it does, that
  code keeps its own licence and notice, or it is rewritten.
