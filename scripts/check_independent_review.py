#!/usr/bin/env python3
"""Wait until someone other than the author has reviewed the latest commit.

Copilot, Codex, Claude and collaborators count. The author's own review does not, and
neither does a review of an older commit. The check passes once there is such a review
and no reviewer is still at work. When the wait is over, one finished review is enough,
so that a reviewer that is stuck does not hold up every merge. Without any it fails.

What a reviewer thinks of the change does not matter here. Comments are answered in
their threads, and GitHub shows a request for changes next to the merge button. The
maintainer can skip the check for one pull request with the review-waived label.

.github/workflows/independent-review.yml runs this. It reads GitHub through gh.
"""

import argparse
import json
import os
import re
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import TypedDict

REVIEW_WAIVED_LABEL = "review-waived"
POLL_SECONDS = 20
GITHUB_TIMEOUT_SECONDS = 60

COPILOT_LOGIN = "copilot-pull-request-reviewer[bot]"
# When Copilot cannot review, for lack of credits for example, it posts that as a
# review too. A real one starts with this marker.
COPILOT_REVIEW_MARKER = "<!-- ccr-overview"
# Copilot reviews in a workflow run of its own, on the commit it reviews.
COPILOT_RUN_PATH = "dynamic/agents/copilot-pull-request-reviewer"
CODEX_LOGIN = "chatgpt-codex-connector[bot]"
# Codex keeps one comment up to date with what it is doing. A review that found nothing
# leaves no other trace.
CODEX_STATE_PATTERN = re.compile(r"<!-- codex-review-state:v1 (\{.*\}) -->")
# .github/workflows/claude-review.yml posts Claude's review with the token every
# workflow has. Only that one starts its summary with this marker.
ACTIONS_LOGIN = "github-actions[bot]"
CLAUDE_REVIEW_MARKER = "<!-- claude-review -->"
CLAUDE_RUN_PATH = ".github/workflows/claude-review.yml"
# A reviewer that runs as a workflow of the commit it reviews is at work while that
# run is.
RUN_PATH_REVIEWERS = {COPILOT_RUN_PATH: "Copilot", CLAUDE_RUN_PATH: "Claude"}
COLLABORATOR_ASSOCIATIONS = frozenset({"OWNER", "MEMBER", "COLLABORATOR"})
# Not among them: a review that was dismissed, or one that is still being written.
SUBMITTED_STATES = frozenset({"APPROVED", "CHANGES_REQUESTED", "COMMENTED"})


class GitHubUser(TypedDict):
    login: str


class GitHubReview(TypedDict):
    user: GitHubUser
    author_association: str
    state: str
    commit_id: str
    body: str


class GitHubComment(TypedDict):
    user: GitHubUser
    body: str


class GitHubRun(TypedDict):
    path: str
    status: str


@dataclass(frozen=True, kw_only=True)
class PullRequest:
    number: int
    author: str
    head_commit: str
    labels: frozenset[str]


@dataclass(frozen=True, kw_only=True)
class ReviewProgress:
    """Who has reviewed the latest commit, and who is still at it."""

    reviewers: frozenset[str] = frozenset()
    working: frozenset[str] = frozenset()


def read_pull_request(event_path: Path) -> PullRequest:
    """Read the pull request from the event file GitHub Actions gives a workflow."""
    pull_request = json.loads(event_path.read_text(encoding="utf-8"))["pull_request"]
    return PullRequest(
        number=pull_request["number"],
        author=pull_request["user"]["login"],
        head_commit=pull_request["head"]["sha"],
        labels=frozenset(label["name"] for label in pull_request["labels"]),
    )


def read_progress(
    pull_request: PullRequest,
    reviews: list[GitHubReview],
    comments: list[GitHubComment],
    runs: list[GitHubRun],
) -> ReviewProgress:
    """Sort what GitHub shows by reviewer. The runs are those of the latest commit."""
    reviewers: set[str] = set()
    working: set[str] = set()
    for review in reviews:
        login = review["user"]["login"]
        # GitHub files a reply in a thread as a review of the latest commit, but without
        # a summary. A comment review that lacks one does not count, to be safe.
        may_be_reply = review["state"] == "COMMENTED" and not review["body"]
        if review["commit_id"] != pull_request.head_commit or may_be_reply:
            pass
        elif login == COPILOT_LOGIN:
            if review["body"].startswith(COPILOT_REVIEW_MARKER):
                reviewers.add("Copilot")
            else:
                pass
        elif login == CODEX_LOGIN:
            reviewers.add("Codex")
        elif login == ACTIONS_LOGIN:
            if review["body"].startswith(CLAUDE_REVIEW_MARKER):
                reviewers.add("Claude")
            else:
                pass
        elif (
            login != pull_request.author
            and review["author_association"] in COLLABORATOR_ASSOCIATIONS
            and review["state"] in SUBMITTED_STATES
        ):
            reviewers.add(login)
        else:
            pass
    for comment in comments:
        state_match = CODEX_STATE_PATTERN.search(comment["body"])
        if comment["user"]["login"] == CODEX_LOGIN and state_match is not None:
            code_review = json.loads(state_match[1])["code_review"]
            if code_review["status"] == "running":
                working.add("Codex")
            elif (
                code_review["status"] == "completed"
                and code_review["commit_sha"] == pull_request.head_commit
            ):
                reviewers.add("Codex")
            else:
                pass
        else:
            pass
    for run in runs:
        reviewer = RUN_PATH_REVIEWERS.get(run["path"])
        if reviewer is not None and run["status"] != "completed":
            working.add(reviewer)
        else:
            pass
    return ReviewProgress(reviewers=frozenset(reviewers), working=frozenset(working))


def read_github_pages(endpoint: str) -> str:
    return subprocess.run(
        ["gh", "api", "--paginate", "--slurp", endpoint],
        check=True,
        capture_output=True,
        text=True,
        timeout=GITHUB_TIMEOUT_SECONDS,
    ).stdout


def fetch_progress(repository: str, pull_request: PullRequest) -> ReviewProgress:
    pull_request_number = pull_request.number
    review_pages = json.loads(
        read_github_pages(f"repos/{repository}/pulls/{pull_request_number}/reviews")
    )
    comment_pages = json.loads(
        read_github_pages(f"repos/{repository}/issues/{pull_request_number}/comments")
    )
    run_pages = json.loads(
        read_github_pages(
            f"repos/{repository}/actions/runs?head_sha={pull_request.head_commit}"
        )
    )
    return read_progress(
        pull_request,
        reviews=[review for page in review_pages for review in page],
        comments=[comment for page in comment_pages for comment in page],
        runs=[run for page in run_pages for run in page["workflow_runs"]],
    )


def wait_for_review(
    repository: str, pull_request: PullRequest, wait_seconds: float
) -> ReviewProgress:
    deadline_seconds = time.monotonic() + wait_seconds
    progress = ReviewProgress()
    while True:
        try:
            progress = fetch_progress(repository, pull_request)
        except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as error:
            print(f"GitHub did not answer: {error}", file=sys.stderr)
        is_settled = bool(progress.reviewers) and not progress.working
        if is_settled or time.monotonic() >= deadline_seconds:
            return progress
        else:
            time.sleep(POLL_SECONDS)


def explain_missing_review(pull_request: PullRequest, progress: ReviewProgress) -> str:
    """Say what is missing, or nothing when the latest commit has its review."""
    if progress.reviewers:
        return ""
    else:
        return (
            f"Nobody but the author has reviewed {pull_request.head_commit[:7]}. Ask "
            "Codex with the comment @codex review, or Copilot with gh pr edit "
            f"{pull_request.number} --add-reviewer @copilot, or run the Claude review "
            "workflow again, or ask a collaborator. Then run this check again. If no "
            "reviewer is available, ask the maintainer "
            f"for the {REVIEW_WAIVED_LABEL} label."
        )


def main(arguments: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument(
        "--wait-minutes", type=float, default=0, help="how long to wait for a review"
    )
    options = parser.parse_args(arguments)
    pull_request = read_pull_request(Path(os.environ["GITHUB_EVENT_PATH"]))
    if REVIEW_WAIVED_LABEL in pull_request.labels:
        print(f"The {REVIEW_WAIVED_LABEL} label is set, so no review is needed.")
        return 0
    else:
        progress = wait_for_review(
            os.environ["GITHUB_REPOSITORY"], pull_request, options.wait_minutes * 60
        )
        problem = explain_missing_review(pull_request, progress)
        if problem:
            print(problem)
            summary_path = os.environ.get("GITHUB_STEP_SUMMARY")
            if summary_path is not None:
                with Path(summary_path).open("a", encoding="utf-8") as summary_file:
                    summary_file.write(f"### Review missing\n\n{problem}\n")
            else:
                pass
            return 1
        else:
            print(
                f"{pull_request.head_commit[:7]} was reviewed by "
                f"{' and '.join(sorted(progress.reviewers))}."
            )
            if progress.working:
                print(f"Still at work: {' and '.join(sorted(progress.working))}.")
            else:
                pass
            return 0


if __name__ == "__main__":
    raise SystemExit(main())
else:
    pass
