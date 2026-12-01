# SPDX-License-Identifier: GPL-3.0-or-later
# Adapted from divengine/divide, src/divide/i18n.py (system_language, use, _, ngettext),
# 1d59adf359eea5a8aab8542fba4eed00bb93542b;
# changes: TurboFrame's own domain; the application chooses the language and passes it to use().
"""The languages of TurboFrame's own texts: gettext catalogues of the ``turboframe`` domain.

TurboFrame's texts are written in English and marked ``_("...")``;
``locale/<lang>/LC_MESSAGES/turboframe.mo`` holds each translation. An
application keeps its own domain for its own texts, and calls ``use()`` with
the language it chose, so both speak the same one. Until it does, TurboFrame
speaks English, so an English-only application never shows a translated
framework text. A language without a catalogue is English.
"""

from __future__ import annotations

import gettext
import os
from pathlib import Path

__all__ = ["DOMAIN", "LOCALE_DIR", "SOURCE", "available", "current", "system_language", "use", "_", "N_", "ngettext"]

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
