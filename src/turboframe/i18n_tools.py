# SPDX-License-Identifier: GPL-3.0-or-later
# Adapted from divengine/divide, tools/i18n.py, 44f714b131395d3528155268cfb4ebc6fb877e01;
# changes: any domain, source folder and locale folder (arguments); N_ is a keyword too; a check command.
"""An application's catalogues, with Babel (a development tool; the application itself needs only gettext).

    python -m turboframe.i18n_tools --domain myapp --src src/myapp extract   # src/myapp/locale/myapp.pot
    python -m turboframe.i18n_tools --domain myapp --src src/myapp update    # merge it into every .po
    python -m turboframe.i18n_tools --domain myapp --src src/myapp init es   # start a new language
    python -m turboframe.i18n_tools --domain myapp --src src/myapp compile   # .po -> .mo (shipped)
    python -m turboframe.i18n_tools --domain myapp --src src/myapp all       # extract, update, compile
    python -m turboframe.i18n_tools --domain myapp --src src/myapp check     # what is wrong, if anything

The locale folder is ``<src>/locale`` unless ``--locale`` says otherwise. The texts are the literal
arguments of ``_()``, ``N_()`` and ``ngettext()``. Translate the .po files with any gettext editor (Poedit,
Weblate...), keeping the ``~hotkey~`` marks (one letter, unique in its menu or dialog) and the
``{placeholders}``; ``check`` (``turboframe.testing.i18n``) finds what is not.

Babel comes with the ``i18n`` extra: ``pip install "turboframe[i18n] @ git+..."``.
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path

__all__ = ["Catalogues", "main"]

KEYWORDS = "_ N_ ngettext:1,2"
# Babel's header lines that only hold placeholders, or a date that changes on every run: left out, so a
# catalogue changes only when a text does
PLACEHOLDERS = re.compile(r'^(# (Copyright \(C\) \d+ ORGANIZATION|FIRST AUTHOR <EMAIL@ADDRESS>, \d+\.)\n'
                          r'|"(POT-Creation-Date|PO-Revision-Date: YEAR|Last-Translator: FULL NAME'
                          r'|Language-Team: (LANGUAGE|\w+) <LL@li\.org>|Generated-By)[^\n]*\n)', re.M)


def tidy(path: Path) -> None:
    """``path`` (a .pot or .po) without Babel's placeholder and date lines."""
    text = path.read_text(encoding="utf-8")
    tidied = PLACEHOLDERS.sub("", text).replace('"Project-Id-Version:  ', '"Project-Id-Version: ')
    if tidied != text:
        path.write_text(tidied, encoding="utf-8")


class Catalogues:
    """The catalogues of ``domain``: ``<locale>/<domain>.pot`` and ``<locale>/<lang>/LC_MESSAGES/<domain>.po``,
    made from the texts marked in ``src``."""

    def __init__(self, domain: str, src: Path, locale: Path | None = None, *, project: str | None = None,
                 bugs: str | None = None) -> None:
        self.domain = domain
        self.src = Path(src)
        self.locale = Path(locale) if locale is not None else self.src / "locale"
        self.project = project or domain
        self.bugs = bugs

    @property
    def pot(self) -> Path:
        return self.locale / f"{self.domain}.pot"

    def pos(self) -> list[Path]:
        return sorted(self.locale.glob(f"*/LC_MESSAGES/{self.domain}.po"))

    def _babel(self, *args: str) -> None:
        subprocess.run([sys.executable, "-m", "babel.messages.frontend", *args], check=True)

    def extract(self) -> None:
        self.locale.mkdir(parents=True, exist_ok=True)
        args = ["extract", "--no-location", "--sort-output", f"--keywords={KEYWORDS}", f"--project={self.project}"]
        if self.bugs:
            args.append(f"--msgid-bugs-address={self.bugs}")
        self._babel(*args, "-o", str(self.pot), str(self.src))
        tidy(self.pot)

    def update(self) -> None:
        if self.pos():
            self._babel("update", "--no-fuzzy-matching", "-D", self.domain, "-i", str(self.pot), "-d", str(self.locale))
            for po in self.pos():
                tidy(po)

    def init(self, language: str) -> None:
        self._babel("init", "-D", self.domain, "-i", str(self.pot), "-d", str(self.locale), "-l", language)
        for po in self.pos():
            tidy(po)

    def compile(self) -> None:
        if self.pos():
            self._babel("compile", "--statistics", "-D", self.domain, "-d", str(self.locale))

    def check(self) -> list[str]:
        from turboframe.testing.i18n import catalogue_problems

        return [f"{po.parent.parent.name}: {problem}" for po in self.pos()
                for problem in catalogue_problems(po, src=self.src)]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m turboframe.i18n_tools", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--domain", required=True, help="the gettext domain (the .mo's name)")
    parser.add_argument("--src", required=True, type=Path, help="the package whose texts are marked")
    parser.add_argument("--locale", type=Path, help="the locale folder (default: <src>/locale)")
    parser.add_argument("--project", help="the project's name in the .pot (default: the domain)")
    parser.add_argument("--bugs", help="where translators report a wrong text (msgid-bugs-address)")
    parser.add_argument("command", choices=["extract", "update", "init", "compile", "all", "check"])
    parser.add_argument("language", nargs="?", help="init: the new language (es, fr...)")
    args = parser.parse_args(argv)
    catalogues = Catalogues(args.domain, args.src, args.locale, project=args.project, bugs=args.bugs)
    if args.command == "check":
        problems = catalogues.check()
        print("\n".join(problems) or "no problems")
        return 1 if problems else 0
    if args.command == "init":
        if not args.language:
            parser.error("init needs a language")
        catalogues.init(args.language)
    elif args.command == "extract":
        catalogues.extract()
    elif args.command == "update":
        catalogues.update()
    elif args.command == "compile":
        catalogues.compile()
    else:
        catalogues.extract()
        catalogues.update()
        catalogues.compile()
    return 0


if __name__ == "__main__":
    sys.exit(main())
