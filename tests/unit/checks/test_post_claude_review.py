"""Claude's findings become one review that GitHub accepts and the review check counts."""

import json
import re
import subprocess
from pathlib import Path
from typing import get_args, get_type_hints

import pytest

from scripts import post_claude_review
from scripts.check_independent_review import PullRequest, ReviewProgress, read_progress
from scripts.post_claude_review import (
    ChangedFile,
    ClaudeFinding,
    ClaudeReview,
    build_review,
)

WORKFLOW = Path(__file__).resolve().parents[3] / ".github/workflows/claude-review.yml"
HEAD = "01f2d5af3a4f3039acda19cc0deaf9533d072963"
BASE = "b76ff12e540fc6eec705bed6d92c9be8d71f522b"
# The new file's lines 10 to 13 and 40 to 41. Line 11 replaces a removed line, and has
# a form feed and a line separator inside it, which do not end a line for git.
PATCH = (
    "@@ -10,3 +10,4 @@ def lease():\n"
    " context\n"
    "-removed\n"
    "+added\x0c still line 11\u2028+and still\n"
    "+added\n"
    " \n"
    "@@ -39,2 +40,2 @@\n"
    "-removed\n"
    "+added\n"
    " context\n"
    "\\ No newline at end of file"
)
CHANGED_FILES: list[ChangedFile] = [
    {"filename": "vlah/core/queue/leases.py", "patch": PATCH},
    {"filename": "docs/figure.png"},
]


def finding(path: str, line: int) -> ClaudeFinding:
    return {
        "path": path,
        "line": line,
        "priority": "P1",
        "title": f"Problem at {line}",
        "explanation": "A second claim wins.",
    }


def test_a_finding_is_a_line_comment_only_where_the_pull_request_shows_the_line() -> (
    None
):
    """GitHub rejects the whole review if one comment is on a line outside the diff.

    A form feed inside an added line once counted as the end of that line, so every
    line after it had a number one too high.
    """
    claude_review: ClaudeReview = {
        "summary": "Read the queue.",
        "findings": [
            finding("vlah/core/queue/leases.py", 10),
            finding("vlah/core/queue/leases.py", 12),
            finding("vlah/core/queue/leases.py", 13),
            finding("vlah/core/queue/leases.py", 41),
            # Between the two hunks, and past the end of the second.
            finding("vlah/core/queue/leases.py", 14),
            finding("vlah/core/queue/leases.py", 42),
            # A file whose patch GitHub leaves out, and one the pull request leaves alone.
            finding("docs/figure.png", 0),
            finding("docs/figure.png", 1),
            finding("vlah/core/queue/api.py", 10),
        ],
    }
    review_request = build_review(claude_review, CHANGED_FILES, head_commit=HEAD)
    assert [
        (comment["path"], comment["line"]) for comment in review_request["comments"]
    ] == [
        ("vlah/core/queue/leases.py", 10),
        ("vlah/core/queue/leases.py", 12),
        ("vlah/core/queue/leases.py", 13),
        ("vlah/core/queue/leases.py", 41),
    ]
    assert review_request["comments"][0]["body"] == (
        "**P1: Problem at 10**\n\nA second claim wins."
    )
    for location in (
        "vlah/core/queue/leases.py:14",
        "vlah/core/queue/leases.py:42",
        "docs/figure.png:0",
        "docs/figure.png:1",
        "vlah/core/queue/api.py:10",
    ):
        assert f"({location})" in review_request["body"]
    assert "Read the queue." in review_request["body"]
    assert "leases.py:10" not in review_request["body"]


def test_the_review_check_counts_the_review_this_script_builds() -> None:
    review_request = build_review(
        {"summary": "Nothing found.", "findings": []}, CHANGED_FILES, head_commit=HEAD
    )
    pull_request = PullRequest(
        number=215, author="author", head_commit=HEAD, labels=frozenset()
    )
    progress = read_progress(
        pull_request,
        [
            {
                "user": {"login": "github-actions[bot]"},
                "author_association": "NONE",
                "state": "COMMENTED",
                "commit_id": review_request["commit_id"],
                "body": review_request["body"],
            }
        ],
        comments=[],
        runs=[],
    )
    assert progress == ReviewProgress(reviewers=frozenset({"Claude"}))


def test_the_workflow_asks_claude_for_the_fields_this_script_reads() -> None:
    schema_match = re.search(r"--json-schema '(.+)'", WORKFLOW.read_text())
    assert schema_match is not None
    review_schema = json.loads(schema_match[1])
    finding_schema = review_schema["properties"]["findings"]["items"]
    assert set(review_schema["required"]) == set(get_type_hints(ClaudeReview))
    assert set(finding_schema["required"]) == set(get_type_hints(ClaudeFinding))
    assert tuple(finding_schema["properties"]["priority"]["enum"]) == get_args(
        get_type_hints(ClaudeFinding)["priority"]
    )


def test_the_review_goes_to_the_commit_of_the_event(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Without a commit GitHub files a review under the newest one, which nobody read.

    The lines are checked against the diff of that commit too. The pull request's
    list of files once served for that, and it shows a later push's lines when an
    older run is started again.
    """
    event_file = tmp_path / "event.json"
    event_file.write_text(
        json.dumps(
            {
                "pull_request": {
                    "number": 215,
                    "base": {"sha": BASE},
                    "head": {"sha": HEAD},
                }
            }
        )
    )
    monkeypatch.setenv("GITHUB_EVENT_PATH", str(event_file))
    monkeypatch.setenv("GITHUB_REPOSITORY", "minyi-tang/vlah")
    monkeypatch.setenv(
        "CLAUDE_REVIEW",
        json.dumps(
            {
                "summary": "Read the queue.",
                "findings": [finding("vlah/core/queue/leases.py", 11)],
            }
        ),
    )
    pages_read: list[str] = []
    posted: list[tuple[list[str], str]] = []

    def read_pages(endpoint: str) -> str:
        pages_read.append(endpoint)
        # A long comparison has more pages, and only the first has the files.
        return json.dumps([{"files": CHANGED_FILES}, {"commits": []}])

    def post(
        command: list[str], *, input: str, check: bool, text: bool, timeout: float
    ) -> subprocess.CompletedProcess[str]:
        posted.append((command, input))
        return subprocess.CompletedProcess(command, 0)

    monkeypatch.setattr(post_claude_review, "read_github_pages", read_pages)
    monkeypatch.setattr(post_claude_review.subprocess, "run", post)
    assert post_claude_review.main() == 0
    assert pages_read == [f"repos/minyi-tang/vlah/compare/{BASE}...{HEAD}"]
    [(command, review_json)] = posted
    assert "repos/minyi-tang/vlah/pulls/215/reviews" in command
    review_request = json.loads(review_json)
    assert review_request["commit_id"] == HEAD
    assert [comment["line"] for comment in review_request["comments"]] == [11]
