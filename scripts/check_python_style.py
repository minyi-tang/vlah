#!/usr/bin/env python3
"""Check the rules of docs/coding_style.md that ruff has no rule for.

Everywhere: no backticks around names in comments or docstrings, and a comment that
switches a check off says why.
In vlah/ also: none of the clipped or generic names the guide calls wrong, no del
statement, and no hasattr or getattr default that hides a missing attribute.
There is no noqa exemption. Checking does not rewrite files.
"""

import argparse
import ast
import io
import re
import sys
import tokenize
from dataclasses import dataclass
from pathlib import Path

REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
CHECKED_DIRECTORIES = ("vlah", "tests", "scripts")
PRODUCT_DIRECTORY = "vlah"
# One or two in a row are markup. Three are a Markdown fence, which a docstring about
# fences has to be able to name.
BACKTICK_PATTERN = re.compile(r"(?<!`)`{1,2}(?!`)")
# Such as noqa: BLE001 - the caller retries. The dash and the reason are what is missing.
# ruff, pyright and coverage obey these comments, and ruff reads NOQA in any case.
UNEXPLAINED_SUPPRESSION_PATTERN = re.compile(
    r"#\s*(?:(?:flake8:\s*)?noqa"
    r"|ruff:\s*(?:noqa|ignore|file-ignore|disable)"
    r"|(?:type|pyright):\s*ignore"
    r"|pragma:\s*no\s+(?:cover|branch))"
    r"(?!.* - \w)",
    re.IGNORECASE,
)
# pyright accepts no reason in a comment that sets the rules for a whole file.
RELAXED_FILE_PATTERN = re.compile(
    r"#\s*pyright:(?!\s*ignore)"
    r".*(?:\b(?:basic|standard)\b|=\s*(?:false|none|warning|information))"
)
SUPPRESSION_RULES = (
    (
        UNEXPLAINED_SUPPRESSION_PATTERN,
        "say why this check is off, after the code: BLE001 - the reason",
    ),
    (
        RELAXED_FILE_PATTERN,
        "relax pyright in pyproject.toml, with a comment that says why",
    ),
)
# The guide lists more. key, data, item, info, n, seq, budget and timeout are left out:
# each is also a field or a parameter of an external contract, which keeps its name.
WRONG_NAMES = frozenset(
    "op rid cmd ctx req fn cb tmp obj handler manager cand wid bb res cfg dur args s c".split()
)


@dataclass(frozen=True, kw_only=True, order=True)
class Violation:
    line_number: int
    message: str


def find_comment_lines(source: str, pattern: re.Pattern[str]) -> set[int]:
    """The lines whose comment matches. A # inside a string is not a comment."""
    return {
        token.start[0]
        for token in tokenize.generate_tokens(io.StringIO(source).readline)
        if token.type == tokenize.COMMENT and pattern.search(token.string)
    }


def find_suppressions(source: str) -> list[Violation]:
    return [
        Violation(line_number=line_number, message=message)
        for pattern, message in SUPPRESSION_RULES
        for line_number in find_comment_lines(source, pattern)
    ]


def find_backticks(source: str, tree: ast.Module) -> list[Violation]:
    line_numbers = find_comment_lines(source, BACKTICK_PATTERN)
    source_lines = source.splitlines()
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Expr)
            and isinstance(node.value, ast.Constant)
            and isinstance(node.value.value, str)
        ):
            line_numbers.update(
                line_number
                for line_number in range(
                    node.lineno, (node.end_lineno or node.lineno) + 1
                )
                if BACKTICK_PATTERN.search(source_lines[line_number - 1])
            )
        else:
            pass
    return [
        Violation(
            line_number=line_number,
            message="no backticks in a comment or docstring; write names in plain text",
        )
        for line_number in line_numbers
    ]


def bound_name(node: ast.AST) -> str | None:
    """The name this node introduces, or None when it introduces none."""
    if isinstance(node, ast.arg):
        return node.arg
    elif isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
        return node.id
    elif isinstance(node, ast.Attribute) and isinstance(node.ctx, ast.Store):
        return node.attr
    elif isinstance(node, ast.alias):
        return node.asname
    elif isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
        return node.name
    elif isinstance(node, ast.ExceptHandler | ast.MatchAs | ast.MatchStar):
        return node.name
    elif isinstance(node, ast.MatchMapping):
        return node.rest
    else:
        return None


def is_attribute_probe(node: ast.AST) -> bool:
    """A call of hasattr, or of getattr with a default."""
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
        return node.func.id == "hasattr" or (
            node.func.id == "getattr" and len(node.args) == 3
        )
    else:
        return False


def find_product_violations(tree: ast.Module) -> list[Violation]:
    violations: list[Violation] = []
    for node in ast.walk(tree):
        # The other nodes, such as an operator, have no line number and bind no name.
        if not isinstance(
            node,
            ast.stmt | ast.expr | ast.arg | ast.alias | ast.pattern | ast.ExceptHandler,
        ):
            continue
        elif (name := bound_name(node)) in WRONG_NAMES:
            message = f"{name} does not say what it is; use a full word for the unit"
        elif isinstance(node, ast.Delete):
            message = "no del; remove an entry with mapping.pop(key)"
        elif is_attribute_probe(node):
            message = "read the attribute directly, so a missing one fails visibly"
        else:
            continue
        violations.append(Violation(line_number=node.lineno, message=message))
    return violations


def check_source(source: str, *, is_product: bool) -> list[Violation]:
    tree = ast.parse(source)
    violations = find_backticks(source, tree) + find_suppressions(source)
    if is_product:
        violations.extend(find_product_violations(tree))
    else:
        pass
    return sorted(violations)


def list_python_files() -> list[Path]:
    return sorted(
        path
        for directory in CHECKED_DIRECTORIES
        for path in (REPOSITORY_ROOT / directory).rglob("*.py")
    )


def main(arguments: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("paths", nargs="*", type=Path, help="defaults to every file")
    paths = parser.parse_args(arguments).paths or list_python_files()
    violation_count = 0
    for path in paths:
        relative_path = path.resolve().relative_to(REPOSITORY_ROOT)
        for violation in check_source(
            path.read_text(encoding="utf-8"),
            is_product=relative_path.parts[0] == PRODUCT_DIRECTORY,
        ):
            print(
                f"{relative_path}:{violation.line_number}: {violation.message}",
                file=sys.stderr,
            )
            violation_count += 1
    if violation_count:
        print(
            f"{violation_count} violation(s) of docs/coding_style.md.", file=sys.stderr
        )
        return 1
    else:
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
else:
    pass
