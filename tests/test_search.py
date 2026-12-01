# SPDX-License-Identifier: GPL-3.0-or-later
# Adapted from divengine/divide, tests/test_search.py (the search core's tests), 1d59adf359eea5a8aab8542fba4eed00bb93542b;
# changes: turboframe.search; adds find_wrapping (turbodoo's) and the messages in Spanish.
"""Find and replace over plain text."""

import pytest

from turboframe import i18n
from turboframe.search import SearchError, SearchOptions, compile_pattern, find, find_wrapping, replace_all


def test_find_options():
    text = "Name name NAME names"
    assert find(text, compile_pattern("name", SearchOptions()), 0).span() == (0, 4)
    assert find(text, compile_pattern("name", SearchOptions(case_sensitive=True)), 0).span() == (5, 9)
    ww = compile_pattern("name", SearchOptions(whole_words=True))
    assert [m.span() for m in ww.finditer(text)] == [(0, 4), (5, 9), (10, 14)]
    assert find(text, compile_pattern("name", SearchOptions()), 15, backward=True).span() == (10, 14)
    assert find(text, compile_pattern("zzz", SearchOptions()), 0) is None


def test_regex_and_errors():
    opts = SearchOptions(regex=True)
    new, n = replace_all("{$a} {$bb}", compile_pattern(r"\{\$(\w+)\}", opts), r"[\1]", opts)
    assert (new, n) == ("[a] [bb]", 2)
    with pytest.raises(SearchError):
        compile_pattern("(", opts)
    with pytest.raises(SearchError):
        compile_pattern("", SearchOptions())
    # literal mode escapes metacharacters and does not expand groups
    lit = SearchOptions()
    assert replace_all("a.b axb", compile_pattern("a.b", lit), r"\1", lit) == (r"\1 axb", 1)


def test_empty_regex_matches_are_skipped():
    opts = SearchOptions(regex=True)
    p = compile_pattern(r"x*", opts)
    assert find("aaxa", p, 0).span() == (2, 3)
    assert replace_all("aaxa", p, "-", opts) == ("aa-a", 1)


def test_replace_all_from_start_offset():
    o = SearchOptions()
    assert replace_all("ab ab ab", compile_pattern("ab", o), "X", o, start=3) == ("ab X X", 2)


def test_find_wrapping_goes_round_once():
    p = compile_pattern("ab", SearchOptions())
    assert [(m.span(), wrapped) for m, wrapped in [find_wrapping("ab xx ab", p, 7)]] == [((0, 2), True)]
    assert find_wrapping("ab xx ab", p, 1)[1] is False
    assert find_wrapping("xx", p, 0) == (None, False)
    m, wrapped = find_wrapping("ab xx ab", p, 0, backward=True)
    assert (m.span(), wrapped) == ((6, 8), True)


def test_the_messages_follow_the_language():
    try:
        i18n.use("es")
        with pytest.raises(SearchError, match="Texto de búsqueda vacío"):
            compile_pattern("", SearchOptions())
        with pytest.raises(SearchError, match="^Expresión regular incorrecta: "):
            compile_pattern("(", SearchOptions(regex=True))
    finally:
        i18n.use("en")
    with pytest.raises(SearchError, match="Empty search text"):
        compile_pattern("", SearchOptions())
