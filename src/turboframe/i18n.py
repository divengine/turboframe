# SPDX-License-Identifier: GPL-3.0-or-later
# Adapted from divengine/divide, src/divide/i18n.py (system_language, use, _, ngettext),
# 1d59adf359eea5a8aab8542fba4eed00bb93542b, and (Domain, argv_language, chosen as choose_language)
# 44f714b131395d3528155268cfb4ebc6fb877e01;
# changes: TurboFrame's own domain; the application chooses the language and passes it to use(); an
# application's domain is a Domain, whose use() switches TurboFrame's texts too; the language's sources are
# parameters (the environment variable, the program, the stored setting).
"""The languages of TurboFrame's own texts: gettext catalogues of the ``turboframe`` domain.

TurboFrame's texts are written in English and marked ``_("...")``;
``locale/<lang>/LC_MESSAGES/turboframe.mo`` holds each translation. An
application keeps its own domain for its own texts, and calls ``use()`` with
the language it chose, so both speak the same one. Until it does, TurboFrame
speaks English, so an English-only application never shows a translated
framework text. A language without a catalogue is English.

An application's own texts are a ``Domain`` (its name and its ``locale``
folder): ``Domain.use()`` switches both, so the application and TurboFrame
always speak the same language. ``choose_language`` picks it the way divide
does: an environment variable, then ``--language`` on the command line, then
the stored setting, then the system's.

``turboframe.i18n_tools`` extracts, updates and compiles a domain's
catalogues (with Babel, a development tool); ``turboframe.testing.i18n``
checks them in an application's tests.
"""

from __future__ import annotations

import gettext
import os
import sys
from pathlib import Path

__all__ = ["DOMAIN", "LOCALE_DIR", "SOURCE", "available", "current", "system_language", "use", "_", "N_", "ngettext",
           "Domain", "argv_language", "choose_language"]

DOMAIN = "turboframe"
LOCALE_DIR = Path(__file__).parent / "locale"
SOURCE = "en"  # the language the texts are written in

_translation: gettext.NullTranslations = gettext.NullTranslations()
current = SOURCE


def available() -> list[str]:
    """English and the languages with a compiled catalogue."""
    found = {p.parent.parent.name for p in LOCALE_DIR.glob(f"*/LC_MESSAGES/{DOMAIN}.mo")}
    return [SOURCE, *sorted(found - {SOURCE})]


def system_language() -> str:
    for name in ("LANGUAGE", "LC_ALL", "LC_MESSAGES", "LANG"):
        value = os.environ.get(name, "")
        for part in value.split(":"):  # LANGUAGE may list several: es_ES:es:en
            code = part.split(".")[0].split("@")[0].split("_")[0].lower()
            if code and code not in ("c", "posix"):
                return code
    return SOURCE


def use(language: str) -> str:
    """Translate into ``language`` from now on (English when there is no catalogue). Returns it."""
    global _translation, current
    code = language.split("_")[0].lower()
    if code == SOURCE:
        _translation, current = gettext.NullTranslations(), SOURCE
        return current
    try:
        _translation = gettext.translation(DOMAIN, LOCALE_DIR, languages=[code])
        current = code
    except OSError:
        _translation, current = gettext.NullTranslations(), SOURCE
    return current


def _(text: str) -> str:
    """``text`` in the interface's language."""
    return _translation.gettext(text)


def N_(text: str) -> str:
    """Mark ``text`` for translation without translating it now: a text made at import, before the
    application chose its language, is translated with ``_()`` where it is shown."""
    return text


def ngettext(singular: str, plural: str, n: int) -> str:
    return _translation.ngettext(singular, plural, n)


def argv_language(program: str, argv: list[str] | None = None) -> str | None:
    """``--language X`` (or ``--language=X``) given to ``program``'s command. An application's texts may be
    made when its modules are imported, before its ``main`` parses the arguments, so the language is read
    here first; None when the command is not ``program``'s or has no such option."""
    argv = sys.argv if argv is None else argv
    if not argv or program not in Path(argv[0]).name:
        return None
    args = argv[1:]
    for n, arg in enumerate(args):
        if arg == "--language" and n + 1 < len(args):
            return args[n + 1]
        if arg.startswith("--language="):
            return arg.split("=", 1)[1]
    return None


def choose_language(*, env: str | None = None, program: str | None = None, setting: str | None = None,
                    argv: list[str] | None = None) -> str:
    """The language to use, the first one of: the environment variable ``env`` (the tests and the screenshots
    set it), ``--language`` given to ``program`` (``argv_language``), the stored ``setting`` (an Options >
    Language), the system's. ``"auto"`` (or nothing) passes to the next one."""
    forced = (os.environ.get(env) if env else None) or (argv_language(program, argv) if program else None)
    if forced and forced != "auto":
        return forced
    return system_language() if setting in (None, "", "auto") else str(setting)


class Domain:
    """An application's own texts: the gettext domain ``name`` in ``locale_dir``
    (``<locale_dir>/<lang>/LC_MESSAGES/<name>.mo``).

    ``use()`` switches the application's texts and TurboFrame's to the same language. The application
    exposes the domain's ``_``, ``N_`` and ``ngettext``::

        _domain = Domain("myapp", Path(__file__).parent / "locale")
        _, N_, ngettext = _domain.gettext, N_, _domain.ngettext
        _domain.use(choose_language(env="MYAPP_LANGUAGE", program="myapp", setting=config.load().get("language")))
    """

    def __init__(self, name: str, locale_dir: Path, source: str = SOURCE) -> None:
        self.name = name
        self.locale_dir = Path(locale_dir)
        self.source = source
        self.current = source
        self._translation: gettext.NullTranslations = gettext.NullTranslations()

    def available(self) -> list[str]:
        """The source language and those with a compiled catalogue."""
        found = {p.parent.parent.name for p in self.locale_dir.glob(f"*/LC_MESSAGES/{self.name}.mo")}
        return [self.source, *sorted(found - {self.source})]

    def use(self, language: str) -> str:
        """Translate into ``language`` from now on (the source language when there is no catalogue), the
        application's texts and TurboFrame's. Returns the language in use."""
        code = language.split("_")[0].lower()
        if code == self.source:
            self._translation, self.current = gettext.NullTranslations(), self.source
        else:
            try:
                self._translation = gettext.translation(self.name, self.locale_dir, languages=[code])
                self.current = code
            except OSError:
                self._translation, self.current = gettext.NullTranslations(), self.source
        use(self.current)
        return self.current

    def gettext(self, text: str) -> str:
        """``text`` in the interface's language."""
        return self._translation.gettext(text)

    def ngettext(self, singular: str, plural: str, n: int) -> str:
        return self._translation.ngettext(singular, plural, n)
