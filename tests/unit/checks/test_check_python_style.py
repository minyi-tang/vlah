"""The style check reports what docs/coding_style.md forbids and nothing it allows."""

import pytest

from scripts.check_python_style import check_source


@pytest.mark.parametrize(
    ("source", "line_numbers"),
    [
        ('"""Calls `submit`."""\n', [1]),
        ('def judge() -> None:\n    """One.\n\n    Calls ``submit``.\n    """\n', [4]),
        ("score = 1  # from `poll`\n", [1]),
        # Three name a Markdown fence, and a string that is not a docstring is data.
        ('"""The first ```yaml block."""\n', []),
        ('PROMPT = "Run `vlah stop`."\n', []),
    ],
)
def test_backticks_are_reported_in_comments_and_docstrings_only(
    source: str, line_numbers: list[int]
) -> None:
    violations = check_source(source, is_product=False)
    assert [violation.line_number for violation in violations] == line_numbers


@pytest.mark.parametrize(
    ("comment", "is_allowed"),
    [
        ("# noqa: BLE001 - the caller retries", True),
        ("# noqa: BLE001", False),
        ("# type: ignore[misc]", False),
        ("# NOQA: BLE001", False),
        ("# ruff: noqa: F401", False),
        ("# ruff: ignore[BLE001]", False),
        ("# ruff: disable[BLE001]", False),
        ("# ruff: file-ignore[BLE001]", False),
        ("# ruff: file-ignore[BLE001] - a crash here stops every worker", True),
        ("# ruff: enable[BLE001]", True),
        ("# pragma: no cover", False),
        ("# pyright: ignore[reportPrivateUsage]", False),
        ("# pyright: ignore[reportPrivateUsage] - there is none to call", True),
        # pyright rejects a reason in a comment for the whole file.
        ("# pyright: basic", False),
        ("# pyright: strict, reportPrivateUsage=false", False),
        ("# pyright: strict", True),
        ("# pyright: reportPrivateUsage=true", True),
        # Only a mention, so there is nothing to explain.
        ("# the noqa above covers both", True),
    ],
)
def test_a_comment_that_switches_a_check_off_gives_a_reason(
    comment: str, is_allowed: bool
) -> None:
    violations = check_source(f"score = 1  {comment}\n", is_product=False)
    assert (violations == []) is is_allowed


@pytest.mark.parametrize(
    "source",
    [
        "def run(ctx: Context) -> None: ...\n",
        "cfg = load()\n",
        "self.cfg = load()\n",
        "for c in candidates: ...\n",
        "with open(path) as fn: ...\n",
        "import pathlib as cfg\n",
        "from pathlib import Path as res\n",
        "match task:\n    case str() as c: ...\n",
        "match task:\n    case {'mode': 'run', **cfg}: ...\n",
        "def judge(*args: int) -> None: ...\n",
        "del leases[agent]\n",
        "hasattr(store, 'path')\n",
        "getattr(store, 'path', None)\n",
    ],
)
def test_product_code_has_stricter_rules_than_tests(source: str) -> None:
    assert len(check_source(source, is_product=True)) == 1
    assert check_source(source, is_product=False) == []


def test_reading_a_wrong_name_or_a_computed_attribute_is_allowed() -> None:
    """Another library's parameter or attribute keeps the name that library gave it."""
    source = (
        "from library import cmd\nclient.run(cmd=command, args=options)\n"
        "parser.args\ngetattr(store, name)\n"
    )
    assert check_source(source, is_product=True) == []
