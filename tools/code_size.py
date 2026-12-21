# SPDX-License-Identifier: GPL-3.0-or-later
"""The code each starter takes (examples/starters), as the table in examples/README.md has it.

    python tools/code_size.py

Code lines: the lines with code on them, without blank lines, comments or docstrings; an expression split over
several lines counts each line. Of them, imports: the import statements' lines. Lines: the whole file.
"""

from __future__ import annotations

import ast
import io
import tokenize
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
STARTERS = ROOT / "examples" / "starters"
ORDER = ("minimal.py", "crud.py", "inline.py")


def docstring_lines(tree: ast.AST) -> set[int]:
    lines: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and node.body:
            first = node.body[0]
            if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant) \
                    and isinstance(first.value.value, str):
                lines.update(range(first.lineno, first.end_lineno + 1))
    return lines


def measure(path: Path) -> tuple[int, int, int]:
    """(code lines, of them imports, lines)."""
    source = path.read_text(encoding="utf-8")
    tree = ast.parse(source)
    skip = docstring_lines(tree)
    code: set[int] = set()
    for token in tokenize.generate_tokens(io.StringIO(source).readline):
        if token.type in (tokenize.COMMENT, tokenize.NL, tokenize.NEWLINE, tokenize.INDENT, tokenize.DEDENT,
                          tokenize.ENDMARKER):
            continue
        code.update(line for line in range(token.start[0], token.end[0] + 1) if line not in skip)
    imports = {line for node in ast.walk(tree) if isinstance(node, (ast.Import, ast.ImportFrom))
               for line in range(node.lineno, node.end_lineno + 1)}
    return len(code), len(code & imports), len(source.splitlines())


def main() -> None:
    print("| Starter | Code lines | Of them, imports | Lines |")
    print("|---|---|---|---|")
    for name in ORDER:
        code, imports, lines = measure(STARTERS / name)
        print(f"| [{name}](starters/{name}) | {code} | {imports} | {lines} |")


if __name__ == "__main__":
    main()
