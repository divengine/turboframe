# SPDX-License-Identifier: GPL-3.0-or-later
"""The ``turboframe`` console script: ``turboframe web ...`` (turboframe.web.admin), the same for every application.

It imports the hosted mode's tool only when asked, so a missing ``hosted`` extra is a message, not a traceback."""

from __future__ import annotations

import sys
from collections.abc import Sequence

from turboframe.i18n import _

__all__ = ["main"]

USAGE = "usage: turboframe web COMMAND ...  (turboframe web --help)"


def main(argv: Sequence[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if not args or args[0] in ("-h", "--help"):
        print(USAGE)
        return 0 if args else 2
    if args[0] != "web":
        print(USAGE, file=sys.stderr)
        return 2
    try:
        from turboframe.web import admin
    except ModuleNotFoundError as error:
        if (error.name or "").split(".")[0] not in ("ruamel", "argon2", "aiohttp"):
            raise
        print(_("turboframe web needs the hosted extra: pip install \"turboframe[hosted]\""), file=sys.stderr)
        return 1
    return admin.run(args[1:])


if __name__ == "__main__":
    sys.exit(main())
