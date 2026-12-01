# SPDX-License-Identifier: GPL-3.0-or-later
# Adapted from divengine/divide, src/divide/editor/search.py, 1d59adf359eea5a8aab8542fba4eed00bb93542b;
# and divengine/turbodoo, src/turbodoo/core/search.py (find_wrapping), a7c65ca882a3fd627f12d880a5ef6a85d03e054e;
# changes: the messages in TurboFrame's i18n (standard library only).
"""Find / replace over plain text (UI-independent).

Offsets are code-point indexes into the text. Options follow the Turbo Pascal
Find and Replace dialogs: case sensitive, whole words only, regular
expression, direction and origin.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from turboframe.i18n import _

__all__ = ["SearchOptions", "SearchError", "compile_pattern", "find", "expand", "replace_all", "find_wrapping"]


@dataclass
class SearchOptions:
    case_sensitive: bool = False
    whole_words: bool = False
    regex: bool = False
    backward: bool = False
    entire_scope: bool = False  # origin: False = from cursor
    prompt: bool = True  # replace: ask on every occurrence


class SearchError(ValueError):
    """The search text is not a valid pattern."""


def compile_pattern(query: str, opts: SearchOptions) -> re.Pattern[str]:
    if not query:
        raise SearchError(_("Empty search text"))
    body = query if opts.regex else re.escape(query)
    if opts.whole_words:
        body = rf"(?<!\w)(?:{body})(?!\w)"
    flags = re.MULTILINE | (0 if opts.case_sensitive else re.IGNORECASE)
    try:
        return re.compile(body, flags)
    except re.error as exc:
        raise SearchError(_("Bad regular expression: {exc}").format(exc=exc)) from exc


def find(text: str, pattern: re.Pattern[str], pos: int, *, backward: bool = False) -> re.Match[str] | None:
    """First match at/after ``pos``, or the last one ending at/before ``pos`` when backward.

    Empty matches are skipped so that repeated searches always move.
    """
    if backward:
        last = None
        for m in pattern.finditer(text, 0, pos):
            if m.end() > m.start():
                last = m
        return last
    while pos <= len(text):
        m = pattern.search(text, pos)
        if m is None:
            return None
        if m.end() > m.start():
            return m
        pos = m.start() + 1
    return None


def expand(match: re.Match[str], replacement: str, opts: SearchOptions) -> str:
    """Replacement text for one match (``\\1`` / ``\\g<name>`` when regex)."""
    if not opts.regex:
        return replacement
    try:
        return match.expand(replacement)
    except (re.error, IndexError) as exc:
        raise SearchError(_("Bad replacement: {exc}").format(exc=exc)) from exc


def replace_all(text: str, pattern: re.Pattern[str], replacement: str, opts: SearchOptions, start: int = 0) -> tuple[str, int]:
    """Replace every non-empty match from ``start`` on. Returns (new text, count)."""
    out: list[str] = [text[:start]]
    pos = last = start
    count = 0
    while (m := find(text, pattern, pos)) is not None:
        out.append(text[last : m.start()])
        out.append(expand(m, replacement, opts))
        last = pos = m.end()
        count += 1
    out.append(text[last:])
    return "".join(out), count


def find_wrapping(text: str, pattern: re.Pattern[str], pos: int, *, backward: bool = False) -> tuple[re.Match[str] | None, bool]:
    """``find``, then from the other end of the text: (the match, whether it wrapped)."""
    found = find(text, pattern, pos, backward=backward)
    if found is not None:
        return found, False
    found = find(text, pattern, len(text) if backward else 0, backward=backward)
    return found, found is not None
