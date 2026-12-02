# SPDX-License-Identifier: GPL-3.0-or-later
"""Run a Python program; if it fails, write the failing calls (innermost first) and their variables as JSON.

    python examples/debugger/tracer.py PROGRAM.py REPORT.json

The program's own output goes to the standard streams as usual, and its traceback (with the paths relative to
the program's folder) to the standard error.
"""

from __future__ import annotations

import json
import os
import runpy
import sys
import traceback
from pathlib import Path


def frames_of(error: BaseException, program: Path) -> list[dict]:
    found = []
    tb = error.__traceback__
    while tb is not None:
        frame = tb.tb_frame
        if Path(frame.f_code.co_filename).resolve() == program:  # the program's calls, not runpy's
            found.append({
                "function": frame.f_code.co_name, "file": str(program), "line": tb.tb_lineno,
                "locals": {k: repr(v)[:200] for k, v in frame.f_locals.items() if not k.startswith("__")},
                "error": f"{type(error).__name__}: {error}",
            })
        tb = tb.tb_next
    return list(reversed(found))


def main() -> int:
    program, report = Path(sys.argv[1]).resolve(), Path(sys.argv[2])
    sys.argv = [str(program)]
    try:
        runpy.run_path(str(program), run_name="__main__")
    except Exception as error:  # noqa: BLE001 (any failure of the program is what this reports)
        # the traceback as Python prints it, the program's calls only, their paths relative to its folder
        shown = traceback.TracebackException.from_exception(error)
        shown.stack = traceback.StackSummary.from_list(
            [f for f in shown.stack if Path(f.filename).resolve() == program])
        sys.stderr.write("".join(shown.format()).replace(str(program.parent) + os.sep, ""))
        report.write_text(json.dumps(frames_of(error, program)), encoding="utf-8")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
