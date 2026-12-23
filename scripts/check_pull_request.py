#!/usr/bin/env python3
"""Check one pull request against the rules that need its description, labels or diff.

- description: Motivation, Modifications and Testing are filled in.
- contract: a frozen contract changes under the contract label, with little else.
- design: a crucial change links a design doc in docs/designs/.

CI runs this on every pull request that is not a draft. To run it before opening one,
commit your work and write the description to a file, then:

    python3 -m scripts.check_pull_request --body-file description.md
"""

import argparse
import json
import os
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path

from scripts import check_design_docs
from scripts.markdown_sections import read_sections

REPOSITORY_ROOT = Path(__file__).resolve().parents[1]

REQUIRED_DESCRIPTION_SECTIONS = ("Motivation", "Modifications", "Testing")
CONTRACT_LABEL = "contract"
DESIGN_WAIVED_LABEL = "design-waived"

CONTRACT_PATTERN = re.compile(
    r"^vlah/(?:core/types/|ports/|arms/config\.py$)|^vlah/(?:.*/)?api\.py$"
)
# What a contract change always carries along: its tests, its docs, and the in-memory
# adapters and conformance checks that define what an implementation must do.
CONTRACT_COMPANION_PREFIXES = (
    "tests/",
    "docs/",
    "vlah/adapters/memory/",
    "vlah/testing/",
)
# Enough to keep the other implementations type-correct after a contract gains a method.
CONTRACT_OTHER_LINES_ALLOWED = 20

# A mistake here loses results, spends judge runs or breaks a worker's isolation.
TRUSTED_CORE_PREFIXES = (
    "vlah/core/",
    "vlah/runtime/",
    "vlah/tools/",
    "vlah/adapters/executor/",
    "vlah/adapters/store/",
    "testbed/slow_eval/",
    "testbed/integrator/",
    "testbed/sandbox/",
)
SOURCE_PREFIXES = ("vlah/", "testbed/", "ui/src/", "scripts/", "deploy/")
NOT_SOURCE_SUFFIXES = (".md", ".json", ".lock", ".css", ".svg", ".test.ts")
# docs/designs/2026-12-21-review-guardrails.md says how these limits were chosen.
TRUSTED_CORE_LINE_LIMIT = 100
SOURCE_LINE_LIMIT = 400

DESIGN_PATH_PATTERN = re.compile(r"docs/designs/[\w.-]+\.md")


@dataclass(frozen=True, kw_only=True)
class ChangedFile:
    """One file of the diff. A renamed file has its old path and its new one."""

    paths: tuple[str, ...]
    changed_line_count: int


@dataclass(frozen=True, kw_only=True)
class PullRequest:
    body: str
    labels: frozenset[str]
    changed_files: tuple[ChangedFile, ...]


def parse_numstat(numstat: str) -> tuple[ChangedFile, ...]:
    """Read the output of git diff --numstat -z."""
    fields = iter(numstat.split("\0"))
    changed_files: list[ChangedFile] = []
    for field in fields:
        if field:
            added, removed, path = field.split("\t", 2)
            changed_files.append(
                ChangedFile(
                    # A rename leaves the path empty and puts both paths after it.
                    paths=(path,) if path else (next(fields), next(fields)),
                    # A binary file counts no lines and shows a dash.
                    changed_line_count=(
                        0 if added == "-" else int(added) + int(removed)
                    ),
                )
            )
        else:
            pass
    return tuple(changed_files)


def read_changed_files(
    repository_root: Path, base: str, head: str
) -> tuple[ChangedFile, ...]:
    numstat = subprocess.run(
        ["git", "diff", "--numstat", "-z", "--find-renames", f"{base}...{head}"],
        cwd=repository_root,
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    return parse_numstat(numstat)


def is_contract(changed_file: ChangedFile) -> bool:
    return any(CONTRACT_PATTERN.match(path) for path in changed_file.paths)


def count_source_lines(
    changed_files: tuple[ChangedFile, ...], prefixes: tuple[str, ...]
) -> int:
    """Count a moved file when its old place or its new one has the prefix."""
    return sum(
        changed_file.changed_line_count
        for changed_file in changed_files
        if any(
            path.startswith(prefixes) and not path.endswith(NOT_SOURCE_SUFFIXES)
            for path in changed_file.paths
        )
    )


def find_description_problems(pull_request: PullRequest) -> list[str]:
    sections = read_sections(pull_request.body)
    return [
        f"The description has no text under ## {title}. Fill it in as "
        "CONTRIBUTING.md describes. If the heading is there, check that the "
        "description has real line breaks."
        for title in REQUIRED_DESCRIPTION_SECTIONS
        if not sections.get(title)
    ]


def find_contract_problems(pull_request: PullRequest) -> list[str]:
    contract_paths = [
        changed_file.paths[-1]
        for changed_file in pull_request.changed_files
        if is_contract(changed_file)
    ]
    if not contract_paths:
        return []
    else:
        problems: list[str] = []
        if CONTRACT_LABEL not in pull_request.labels:
            problems.append(
                f"{', '.join(contract_paths)} is a frozen contract. Move the change to "
                f"a contract-only pull request and give it the {CONTRACT_LABEL} label."
            )
        else:
            pass
        other_line_count = sum(
            changed_file.changed_line_count
            for changed_file in pull_request.changed_files
            if not is_contract(changed_file)
            and not all(
                path.startswith(CONTRACT_COMPANION_PREFIXES)
                for path in changed_file.paths
            )
        )
        if other_line_count > CONTRACT_OTHER_LINES_ALLOWED:
            problems.append(
                "This pull request changes a frozen contract and also "
                f"{other_line_count} other lines. Only {CONTRACT_OTHER_LINES_ALLOWED} "
                "are allowed, to keep implementations type-correct. Put the rest in "
                "its own pull request."
            )
        else:
            pass
        return problems


def reasons_for_design(changed_files: tuple[ChangedFile, ...]) -> list[str]:
    """Say why a change is crucial. An empty list means it needs no design doc."""
    trusted_core_line_count = count_source_lines(changed_files, TRUSTED_CORE_PREFIXES)
    source_line_count = count_source_lines(changed_files, SOURCE_PREFIXES)
    reasons: list[str] = []
    if any(is_contract(changed_file) for changed_file in changed_files):
        reasons.append("it changes a frozen contract")
    else:
        pass
    if trusted_core_line_count >= TRUSTED_CORE_LINE_LIMIT:
        reasons.append(f"it changes {trusted_core_line_count} lines of trusted core")
    else:
        pass
    if source_line_count >= SOURCE_LINE_LIMIT:
        reasons.append(f"it changes {source_line_count} lines of source")
    else:
        pass
    return reasons


def find_design_problems(pull_request: PullRequest, repository_root: Path) -> list[str]:
    reasons = reasons_for_design(pull_request.changed_files)
    section = read_sections(pull_request.body).get("Design", "")
    linked_paths = sorted(
        {
            path
            for path in DESIGN_PATH_PATTERN.findall(section)
            if Path(path).name not in check_design_docs.NOT_DESIGNS
        }
    )
    if DESIGN_WAIVED_LABEL in pull_request.labels:
        return []
    elif linked_paths:
        problems: list[str] = []
        for path in linked_paths:
            design_file = repository_root / path
            if design_file.is_file():
                problems.extend(
                    f"{path}: {problem}."
                    for problem in check_design_docs.find_problems(
                        design_file.name, design_file.read_text(encoding="utf-8")
                    )
                )
            else:
                problems.append(f"The description links {path}, which does not exist.")
        return problems
    elif reasons:
        return [
            f"This change is crucial: {' and '.join(reasons)}. Link its design doc, "
            "docs/designs/<date>-<name>.md, under ## Design in the description. "
            "docs/designs/README.md explains the rule. For a mechanical change, ask "
            f"the maintainer for the {DESIGN_WAIVED_LABEL} label."
        ]
    else:
        return []


def find_problems(pull_request: PullRequest, repository_root: Path) -> list[str]:
    return [
        *find_description_problems(pull_request),
        *find_contract_problems(pull_request),
        *find_design_problems(pull_request, repository_root),
    ]


def read_event(event_path: Path, repository_root: Path) -> PullRequest:
    """Read the pull request from the event file GitHub Actions gives a workflow."""
    pull_request = json.loads(event_path.read_text(encoding="utf-8"))["pull_request"]
    return PullRequest(
        # GitHub sends null for an empty description.
        body=pull_request["body"] or "",
        labels=frozenset(label["name"] for label in pull_request["labels"]),
        changed_files=read_changed_files(
            repository_root, pull_request["base"]["sha"], pull_request["head"]["sha"]
        ),
    )


def write_summary(problems: list[str], summary_path: str | None) -> None:
    """Show the problems on the check's own page as well as in its log."""
    if summary_path is not None:
        with Path(summary_path).open("a", encoding="utf-8") as summary_file:
            summary_file.write("### What to fix\n\n")
            summary_file.writelines(f"- {problem}\n" for problem in problems)
            summary_file.write(
                "\nEditing the description or a label runs this check again.\n"
            )
    else:
        pass


def main(
    arguments: list[str] | None = None, repository_root: Path = REPOSITORY_ROOT
) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument(
        "--body-file", type=Path, help="check this description against --base"
    )
    parser.add_argument("--base", default="origin/main", help="with --body-file")
    parser.add_argument(
        "--label", action="append", default=[], help="with --body-file; repeatable"
    )
    options = parser.parse_args(arguments)
    if options.body_file is not None:
        pull_request = PullRequest(
            body=options.body_file.read_text(encoding="utf-8"),
            labels=frozenset(options.label),
            changed_files=read_changed_files(repository_root, options.base, "HEAD"),
        )
    elif "GITHUB_EVENT_PATH" in os.environ:
        pull_request = read_event(
            Path(os.environ["GITHUB_EVENT_PATH"]), repository_root
        )
    else:
        parser.error("pass --body-file, or run this in GitHub Actions")
    problems = find_problems(pull_request, repository_root)
    if problems:
        for problem in problems:
            print(f"- {problem}")
        write_summary(problems, os.environ.get("GITHUB_STEP_SUMMARY"))
        return 1
    else:
        print("The pull request follows the rules.")
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
else:
    pass
