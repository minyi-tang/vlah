#!/usr/bin/env python3
"""Check that every design doc in docs/designs/ is named, dated and filled in.

A design doc is docs/designs/<date>-<name>.md. It has a status, and text in every
required section of docs/designs/TEMPLATE.md. README.md and TEMPLATE.md are not
designs. Checking does not rewrite files.
"""

import argparse
import re
import sys
from datetime import date
from pathlib import Path

from scripts.markdown_sections import read_sections, read_visible_text

REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
DESIGNS_DIRECTORY = "docs/designs"
NOT_DESIGNS = frozenset({"README.md", "TEMPLATE.md"})
REQUIRED_SECTIONS = (
    "Problem",
    "Goals and non-goals",
    "Design",
    "Failure modes",
    "Alternatives considered",
    "Testing",
)
NAME_PATTERN = re.compile(r"^(\d{4}-\d{2}-\d{2})-[a-z0-9]+(?:-[a-z0-9]+)*\.md$")
STATUS_PATTERN = re.compile(
    r"^- \*\*Status:\*\* (?:Proposed|Accepted|Superseded by \[.+\]\(.+\.md\))$",
    re.MULTILINE,
)


def find_name_problems(name: str) -> list[str]:
    name_match = NAME_PATTERN.match(name)
    if name_match is None:
        return ["name the file <YYYY-MM-DD>-<lower-case-words>.md"]
    else:
        try:
            date.fromisoformat(name_match[1])
        except ValueError:
            return [f"{name_match[1]} in the file name is not a date"]
        else:
            return []


def find_problems(name: str, markdown: str) -> list[str]:
    """Say what a design doc still lacks, one sentence per problem."""
    problems = find_name_problems(name)
    if STATUS_PATTERN.search(read_visible_text(markdown)) is None:
        problems.append(
            "add a status line under the title: - **Status:** Proposed, Accepted, "
            "or Superseded by [title](file.md)"
        )
    else:
        pass
    sections = read_sections(markdown)
    for title in REQUIRED_SECTIONS:
        if title not in sections:
            problems.append(f"add the section ## {title}")
        elif not sections[title]:
            problems.append(f"fill in the section ## {title}")
        else:
            pass
    return problems


def list_design_docs(repository_root: Path) -> list[Path]:
    directory = repository_root / DESIGNS_DIRECTORY
    return sorted(
        path for path in directory.glob("**/*.md") if path.name not in NOT_DESIGNS
    )


def main(arguments: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "paths", nargs="*", type=Path, help="design docs (defaults to all of them)"
    )
    paths = parser.parse_args(arguments).paths or list_design_docs(REPOSITORY_ROOT)
    problem_count = 0
    for path in paths:
        if path.name in NOT_DESIGNS:
            continue
        else:
            for problem in find_problems(path.name, path.read_text(encoding="utf-8")):
                print(f"{path}: {problem}", file=sys.stderr)
                problem_count += 1
    if problem_count:
        print(
            f"{problem_count} problem(s) in {DESIGNS_DIRECTORY}/. "
            f"Start from {DESIGNS_DIRECTORY}/TEMPLATE.md.",
            file=sys.stderr,
        )
        return 1
    else:
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
else:
    pass
