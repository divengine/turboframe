# Third-party provenance

Code adapted from other projects, file by file. Each file listed here also
carries the same provenance in its header, next to its
`SPDX-License-Identifier`. This list repeats those headers and does not
replace them. The policy is in [licensing.md](licensing.md).

Neither repository names a copyright holder, so none is stated here.

| TurboFrame file | Adapted from | Commit | Changes |
|---|---|---|---|
| `src/turboframe/process.py` | divide `src/divide/run/children.py`; divide `src/divide/run/git.py` (`Result`, `run`) | `1d59adf359eea5a8aab8542fba4eed00bb93542b` | One module; the app's names left out; `run()` takes any argv, kills the group of a `group=True` process, and keeps a `\r\n` split between two reads as one line. |
| | turbodoo `src/turbodoo/services/children.py` (`options(group=)`, `kill_group`); turbodoo `src/turbodoo/services/git.py` (the gather's error read on cancel) | `a7c65ca882a3fd627f12d880a5ef6a85d03e054e` | Merged into the above. |
| `tests/test_process.py` | divide `tests/test_children.py`, `tests/test_exit_settles_workers.py` | `1d59adf359eea5a8aab8542fba4eed00bb93542b` | A bare Textual App closes instead of divide; adds the group kill, the exit kill and `run()`'s tests. |

## Dependencies (not copied)

- [Textual](https://github.com/Textualize/textual): MIT.
- [textual-vision](https://github.com/karellen/textual-vision) 0.0.1:
  Apache-2.0, pinned exactly.
