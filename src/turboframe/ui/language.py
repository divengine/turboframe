# SPDX-License-Identifier: GPL-3.0-or-later
# Adapted from divengine/divide, src/divide/ui/language.py, 445d141819ffeeacd808c723421214e2d47c605d;
# changes: the languages are the application's Domain's (language_domain, TurboFrame's own without one), named
# from its LANGUAGES; the choice kept in its store (language_store), its note after OK a hook; Options >
# Language a command in TurboFrame's range; the note names no application; TurboFrame's i18n.
"""Options > Language: the language of the interface, from the next start.

An application's texts are made when it starts (see ``turboframe.i18n``), so
the choice is kept in its store (``"language"``) and applies the next time:
the application passes it to ``choose_language(setting=...)`` when it starts.
Each language is named in itself (English, Español), so anyone finds theirs.

An application mixes ``LanguageMixin`` into its ``DesktopApp``, sets
``language_store`` (an object with ``load() -> dict`` and ``save(dict)``: its
config) and ``language_domain`` (its ``turboframe.i18n.Domain``), names its
languages in ``LANGUAGES``, and calls ``choose_language()`` from a worker (or
``language_command(command)`` for ``CM_LANGUAGE``).
"""

from __future__ import annotations

from textual.app import ComposeResult
from textual.containers import Horizontal
from textual.widgets import Static
from textual_vision.button import Button
from textual_vision.cluster import RadioButtons
from textual_vision.constants import Command
from textual_vision.label import Label

from turboframe import i18n
from turboframe.i18n import N_, _
from turboframe.ui.desktop import FRAMEWORK_COMMANDS
from turboframe.ui.dialogs import TVDialog, information
from turboframe.ui.history import MemoryStore

__all__ = ["AUTO", "CM_LANGUAGE", "KEY", "LANGUAGES", "LanguageDialog", "LanguageMixin", "hotkey_label"]

CM_LANGUAGE = FRAMEWORK_COMMANDS[50]
AUTO = "auto"  # the system's language: choose_language passes it on
KEY = "language"  # where the store keeps the choice
# each language named in itself, with its own hotkey; "auto" in TurboFrame's catalogue
LANGUAGES = {AUTO: N_("~A~utomatic (the system's)"), "en": "~E~nglish", "es": "E~s~pañol"}


def hotkey_label(name: str) -> str:
    """``name`` with a hotkey: its own ``~X~``, else its first letter."""
    return name if "~" in name or not name else f"~{name[0]}~{name[1:]}"


class LanguageDialog(TVDialog):
    """The languages (``codes``, named by ``labels``) as radio buttons. ``chosen`` holds the code (``auto``,
    ``en``, ``es``...) once it ends with OK."""

    DEFAULT_CSS = """
    LanguageDialog { width: 50; }
    LanguageDialog RadioButtons { width: 1fr; margin-bottom: 1; }
    LanguageDialog .lang-note { color: $text-muted; background: $surface; height: auto; }
    """

    def __init__(self, codes: list[str], labels: list[str], current: str) -> None:
        super().__init__(title=_("Interface language"))
        self.codes = list(codes)
        self.radio = RadioButtons(list(labels))
        self.radio.value = 1 << (self.codes.index(current) if current in self.codes else 0)  # one bit per button
        self.styles.height = len(self.codes) + 10
        self.chosen = current

    def compose_content(self) -> ComposeResult:
        yield Label(_("~L~anguage"), link=self.radio)
        yield self.radio
        yield Static(_("It applies from the next start."), classes="lang-note", markup=False)
        with Horizontal(classes="dlg-buttons"):
            yield Button(_("O~K~"), Command.OK, is_default=True, id="ok")
            yield Button(_("Cancel"), Command.CANCEL, id="cancel")

    def valid(self, command: Command) -> bool:
        if command == Command.OK:
            self.chosen = self.codes[max(0, self.radio.value.bit_length() - 1)]
        return True


class LanguageMixin:
    """Options > Language, mixed into a ``DesktopApp``. The class attributes and hooks below have defaults; an
    application sets or overrides the ones that differ."""

    language_store = None  # load() -> dict, save(dict): where "language" is kept; None: for the session
    language_domain: i18n.Domain | None = None  # the application's texts; None: TurboFrame's languages
    LANGUAGES: dict[str, str] = LANGUAGES

    # ------------------------------------------------------------- hooks
    def language_choices(self) -> list[str]:
        """``auto`` and the languages with a catalogue: the domain's, or TurboFrame's without one."""
        domain = self.language_domain
        return [AUTO, *(domain.available() if domain is not None else i18n.available())]

    def language_label(self, code: str) -> str:
        """A language's name, from ``LANGUAGES`` (``auto`` in the interface's language, TurboFrame's name for
        it when ``LANGUAGES`` has none), with a hotkey; the code itself for a language it does not name."""
        name = self.LANGUAGES.get(code) or (LANGUAGES[AUTO] if code == AUTO else code)
        return hotkey_label(_(name) if code == AUTO else name)

    async def language_saved(self, code: str) -> None:
        """The choice was kept: say it applies from the next start."""
        await self.run_dialog(information(  # type: ignore[attr-defined]
            _("Interface language"), _("The language chosen applies the next time the application starts.")))

    # ------------------------------------------------------------- the store
    def _language_store(self):
        if self.language_store is None:
            self.language_store = MemoryStore()
        return self.language_store

    def language_setting(self) -> str:
        """The language kept in the store (``auto`` when there is none)."""
        value = self._language_store().load().get(KEY, AUTO)
        return value if isinstance(value, str) and value else AUTO

    # ------------------------------------------------------------- the command
    async def choose_language(self) -> None:
        """Run the dialog (from a worker); OK keeps a new choice in ``language_store``."""
        codes = self.language_choices()
        current = self.language_setting()
        dialog = LanguageDialog(codes, [self.language_label(c) for c in codes], current if current in codes else AUTO)
        if await self.run_dialog(dialog) != Command.OK or dialog.chosen == current:  # type: ignore[attr-defined]
            return
        store = self._language_store()
        data = store.load()
        data[KEY] = dialog.chosen
        try:
            store.save(data)
        except OSError as exc:
            warning = _("The language could not be kept for the next start: {why}")
            self.notify(warning.format(why=exc.strerror or exc), severity="warning")  # type: ignore[attr-defined]
            return
        await self.language_saved(dialog.chosen)

    async def language_command(self, command: int) -> bool:
        """Run ``CM_LANGUAGE`` (from a worker); False for another command."""
        if command != CM_LANGUAGE:
            return False
        await self.choose_language()
        return True
