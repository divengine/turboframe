# SPDX-License-Identifier: GPL-3.0-or-later
# Adapted from divengine/divide, tests/test_lsp.py (positions, snippets), 44f714b131395d3528155268cfb4ebc6fb877e01;
# and divengine/turbodoo, tests/test_lsp.py (positions, snippets, hovers), 1b0171c4e7b3bf3cba7124116f01ccca42d3d9b1;
# changes: the pure helpers only, no language server.
"""What the Language Server Protocol counts (UTF-16 columns), snippets and hovers as plain text."""

from types import SimpleNamespace

from turboframe import lsp

CARET = "|"


def test_positions_count_utf16():
    text = "añ😀b\nx"
    assert lsp.to_position(text, text.index("b")) == (0, 4)  # the emoji is two units
    assert lsp.to_offset(text, 0, 4) == text.index("b")
    assert lsp.to_offset(text, 1, 0) == text.index("x") and lsp.to_offset(text, 9, 0) == len(text)
    text = "x = '𝄞'\nb"
    assert lsp.to_position(text, text.index("b")) == (1, 0)
    assert lsp.to_position(text, text.index("'", 5)) == (0, 7)  # 𝄞 is two UTF-16 units
    assert lsp.to_offset(text, 0, 7) == text.index("'", 5)
    starts = lsp.line_starts(text)
    assert starts == [0, text.index("b")] and lsp.to_position(text, len(text), starts) == (1, 1)


def test_snippets_become_text():
    assert lsp.from_snippet("total($0)", CARET) == f"total({CARET})"
    assert lsp.from_snippet("f(${1:a}, ${2:b})$0", CARET) == f"f(a, b){CARET}"
    assert lsp.from_snippet("x(\\$y)", CARET) == "x($y)"
    assert lsp.from_snippet("search(${1:domain})$0", CARET) == "search(domain)|"


def test_hovers_become_text():
    assert lsp.clean_hover("```python\ndef f(x)\n```\n---\nSee \\_f\\_") == "def f(x)\n\nSee _f_"
    assert lsp.clean_hover("# Title\n\n\n\nbody&nbsp;here") == "Title\n\nbody here"
    assert lsp.plain_markup(None) == "" and lsp.plain_markup("text") == "text"
    assert lsp.plain_markup([SimpleNamespace(value="a"), "", "b"]) == "a\n\nb"
