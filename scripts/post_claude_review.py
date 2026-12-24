#!/usr/bin/env python3
"""Post Claude's review of a pull request on the commit Claude read.

.github/workflows/claude-review.yml runs Claude with a token that can only read, and
hands what it found to this script in CLAUDE_REVIEW. A finding on a line the pull
request shows becomes a comment on that line, so that it has a thread to answer and
resolve. GitHub takes no comment on any other line, so those findings go into the
summary. scripts/check_independent_review.py knows the review by the marker its
summary starts with.
"""

import json
import os
import re
import subprocess
from pathlib import Path
from typing import Literal, NotRequired, TypedDict

from scripts.check_independent_review import (
    CLAUDE_REVIEW_MARKER,
    GITHUB_TIMEOUT_SECONDS,
    read_github_pages,
    read_pull_request,
)

HUNK_PATTERN = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)")


class ClaudeFinding(TypedDict):
    """One finding. The schema in the workflow's claude_args has the same fields."""

    path: str
    line: int
    priority: Literal["P0", "P1", "P2"]
    title: str
    explanation: str


class ClaudeReview(TypedDict):
    summary: str
    findings: list[ClaudeFinding]


class ChangedFile(TypedDict):
    filename: str
    # GitHub leaves it out for a binary file and for a very large change.
    patch: NotRequired[str]


class LineComment(TypedDict):
    path: str
    line: int
    side: Literal["RIGHT"]
    body: str


class ReviewRequest(TypedDict):
    commit_id: str
    event: Literal["COMMENT"]
    body: str
    comments: list[LineComment]


def read_shown_lines(patch: str) -> frozenset[int]:
    """Give the line numbers of the new file that a patch shows."""
    shown_lines: set[int] = set()
    line_number = 0
    # Only a line feed ends a line of a patch. A form feed inside a line does not,
    # though splitlines would break there.
    for patch_line in patch.split("\n"):
        hunk_start = HUNK_PATTERN.match(patch_line)
        if hunk_start is not None:
            line_number = int(hunk_start[1])
        elif patch_line.startswith(("+", " ")):
            shown_lines.add(line_number)
            line_number += 1
        else:
            # A removed line, the note that a file does not end in a newline, or the
            # nothing that is left of a file without a patch.
            pass
    return frozenset(shown_lines)


def build_review(
    claude_review: ClaudeReview, changed_files: list[ChangedFile], head_commit: str
) -> ReviewRequest:
    """Sort the findings into comments on lines and paragraphs of the summary."""
    shown_lines_by_path = {
        changed_file["filename"]: read_shown_lines(changed_file.get("patch", ""))
        for changed_file in changed_files
    }
    comments: list[LineComment] = []
    paragraphs = [CLAUDE_REVIEW_MARKER, claude_review["summary"]]
    for finding in claude_review["findings"]:
        heading = f"**{finding['priority']}: {finding['title']}**"
        if finding["line"] in shown_lines_by_path.get(finding["path"], frozenset()):
            comments.append(
                {
                    "path": finding["path"],
                    "line": finding["line"],
                    "side": "RIGHT",
                    "body": f"{heading}\n\n{finding['explanation']}",
                }
            )
        else:
            location = f"{finding['path']}:{finding['line']}"
            paragraphs.append(f"{heading} ({location})\n\n{finding['explanation']}")
    return {
        "commit_id": head_commit,
        "event": "COMMENT",
        "body": "\n\n".join(paragraphs),
        "comments": comments,
    }


def main() -> int:
    repository = os.environ["GITHUB_REPOSITORY"]
    pull_request = read_pull_request(Path(os.environ["GITHUB_EVENT_PATH"]))
    claude_review: ClaudeReview = json.loads(os.environ["CLAUDE_REVIEW"])
    file_pages = json.loads(
        read_github_pages(f"repos/{repository}/pulls/{pull_request.number}/files")
    )
    review_request = build_review(
        claude_review,
        changed_files=[changed_file for page in file_pages for changed_file in page],
        head_commit=pull_request.head_commit,
    )
    subprocess.run(
        [
            "gh",
            "api",
            "--method",
            "POST",
            f"repos/{repository}/pulls/{pull_request.number}/reviews",
            "--input",
            "-",
        ],
        input=json.dumps(review_request),
        check=True,
        text=True,
        timeout=GITHUB_TIMEOUT_SECONDS,
    )
    print(
        f"Posted Claude's review of {pull_request.head_commit[:7]}: "
        f"{len(claude_review['findings'])} findings, {len(review_request['comments'])} "
        "of them on a line."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
else:
    pass
