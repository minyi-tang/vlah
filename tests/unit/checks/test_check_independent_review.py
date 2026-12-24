"""A pull request passes once someone other than its author reviewed the latest commit."""

import json
import subprocess
from pathlib import Path

import pytest

from scripts import check_independent_review
from scripts.check_independent_review import (
    ASTRA_MARKER,
    ASTRA_RUN_PATH,
    COPILOT_RUN_PATH,
    GitHubComment,
    GitHubReview,
    GitHubRun,
    PullRequest,
    ReviewProgress,
    read_progress,
)

HEAD = "01f2d5af3a4f3039acda19cc0deaf9533d072963"
OLDER = "b76ff12e540fc6eec705bed6d92c9be8d71f522b"
PULL_REQUEST = PullRequest(
    number=215, author="author", head_commit=HEAD, labels=frozenset()
)
COPILOT = "copilot-pull-request-reviewer[bot]"
CODEX = "chatgpt-codex-connector[bot]"
ACTIONS = "github-actions[bot]"


def review(
    login: str,
    *,
    body: str = "",
    commit: str = HEAD,
    association: str = "NONE",
    state: str = "COMMENTED",
) -> GitHubReview:
    return {
        "user": {"login": login},
        "author_association": association,
        "state": state,
        "commit_id": commit,
        "body": body,
    }


def codex_comment(
    status: str, *, commit: str = HEAD, login: str = CODEX
) -> GitHubComment:
    code_review = {"commit_sha": commit, "has_any_findings": False, "status": status}
    state = json.dumps(
        {"code_review": code_review, "security_review": {"status": None}}
    )
    return {
        "user": {"login": login},
        "body": "<!-- codex-pull-request-review-summary -->\n"
        f"<!-- codex-review-state:v1 {state} -->\n\nCodex Review Summary",
    }


@pytest.mark.parametrize(
    ("submitted_review", "reviewers"),
    [
        (review(COPILOT, body="<!-- ccr-overview-v2 -->\n\nFine."), {"Copilot"}),
        # Copilot posts a failure as a review. Nobody has read the code then.
        (review(COPILOT, body="Copilot was unable to review this pull request"), set()),
        (review(COPILOT, body="<!-- ccr-overview-v2 -->", commit=OLDER), set()),
        (review(CODEX, body="### Codex Review"), {"Codex"}),
        (review(ACTIONS, body=ASTRA_MARKER), {"Astra"}),
        (review(ACTIONS, body=ASTRA_MARKER, commit=OLDER), set()),
        (review(ACTIONS, body=ASTRA_MARKER, state="DISMISSED"), set()),
        (review(ACTIONS, body="Unrelated automation"), set()),
        (review("stranger", body=ASTRA_MARKER), set()),
        (review("colleague", association="COLLABORATOR", body="Fine."), {"colleague"}),
        # GitHub files a reply in a thread as a review of the latest commit.
        (review("colleague", association="COLLABORATOR"), set()),
        (review(CODEX), set()),
        (
            review("colleague", association="COLLABORATOR", state="APPROVED"),
            {"colleague"},
        ),
        (
            review("colleague", association="COLLABORATOR", state="CHANGES_REQUESTED"),
            {"colleague"},
        ),
        (
            review("colleague", association="COLLABORATOR", state="DISMISSED"),
            set(),
        ),
        (review("author", association="OWNER", body="Fine."), set()),
        (review("stranger", body="Fine."), set()),
    ],
)
def test_only_an_independent_review_of_the_latest_commit_counts(
    submitted_review: GitHubReview, reviewers: set[str]
) -> None:
    progress = read_progress(PULL_REQUEST, [submitted_review], comments=[], runs=[])
    assert progress == ReviewProgress(reviewers=frozenset(reviewers))


@pytest.mark.parametrize(
    ("comment", "progress"),
    [
        # Codex found nothing, and says so only in its comment.
        (codex_comment("completed"), ReviewProgress(reviewers=frozenset({"Codex"}))),
        (codex_comment("completed", commit=OLDER), ReviewProgress()),
        (codex_comment("running"), ReviewProgress(working=frozenset({"Codex"}))),
        # Anyone can copy the marker into a comment.
        (codex_comment("completed", login="author"), ReviewProgress()),
    ],
)
def test_codex_reports_its_progress_in_a_comment(
    comment: GitHubComment, progress: ReviewProgress
) -> None:
    assert read_progress(PULL_REQUEST, [], comments=[comment], runs=[]) == progress


@pytest.mark.parametrize(
    ("run", "working"),
    [
        ({"path": COPILOT_RUN_PATH, "status": "in_progress"}, {"Copilot"}),
        ({"path": COPILOT_RUN_PATH, "status": "completed"}, set()),
        ({"path": ASTRA_RUN_PATH, "status": "queued"}, {"Astra"}),
        ({"path": ASTRA_RUN_PATH, "status": "completed"}, set()),
        # Other workflows of the commit, this check's own among them.
        ({"path": ".github/workflows/ci.yml", "status": "in_progress"}, set()),
    ],
)
def test_working_reviewers_follow_their_runs(run: GitHubRun, working: set[str]) -> None:
    progress = read_progress(PULL_REQUEST, [], comments=[], runs=[run])
    assert progress == ReviewProgress(working=frozenset(working))


@pytest.fixture
def event_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    event_file = tmp_path / "event.json"
    monkeypatch.setenv("GITHUB_EVENT_PATH", str(event_file))
    monkeypatch.setenv("GITHUB_REPOSITORY", "minyi-tang/vlah")
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(tmp_path / "summary.md"))
    monkeypatch.setattr(check_independent_review.time, "sleep", lambda seconds: None)
    write_event(event_file)
    return event_file


def write_event(event_file: Path, *labels: str) -> None:
    event_file.write_text(
        json.dumps(
            {
                "pull_request": {
                    "number": 215,
                    "user": {"login": "author"},
                    "head": {"sha": HEAD},
                    "labels": [{"name": label} for label in labels],
                }
            }
        )
    )


def answer_polls(
    monkeypatch: pytest.MonkeyPatch,
    *polls: tuple[list[GitHubReview], list[GitHubComment], str] | None,
) -> None:
    """Let GitHub answer one poll after another. None is a poll that fails."""
    remaining_polls = iter(polls)
    current_poll = polls[0]

    def answer(endpoint: str) -> str:
        nonlocal current_poll
        if endpoint.endswith("/reviews"):
            current_poll = next(remaining_polls)
        else:
            pass
        if current_poll is None:
            raise subprocess.CalledProcessError(1, "gh")
        else:
            reviews, comments, copilot_status = current_poll
            if endpoint.endswith("/reviews"):
                return json.dumps([reviews])
            elif endpoint.endswith("/comments"):
                return json.dumps([comments])
            else:
                run = {"path": COPILOT_RUN_PATH, "status": copilot_status}
                return json.dumps([{"workflow_runs": [run]}])

    monkeypatch.setattr(check_independent_review, "read_github_pages", answer)


def test_the_check_waits_until_every_reviewer_is_done(
    event_file: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Codex answers first here. Passing at once would merge before Copilot has read it."""
    copilot_review = review(COPILOT, body="<!-- ccr-overview-v2 -->\n\nFine.")
    answer_polls(
        monkeypatch,
        ([], [codex_comment("running")], "queued"),
        None,
        ([], [codex_comment("completed")], "in_progress"),
        ([copilot_review], [codex_comment("completed")], "completed"),
    )
    assert check_independent_review.main(["--wait-minutes", "1"]) == 0
    assert "was reviewed by Codex and Copilot" in capsys.readouterr().out


def test_a_reviewer_that_never_finishes_holds_nobody_up_for_good(
    event_file: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    codex_review = review(CODEX, body="### Codex Review")
    answer_polls(monkeypatch, ([codex_review], [], "in_progress"))
    assert check_independent_review.main([]) == 0
    assert "Still at work: Copilot" in capsys.readouterr().out


def test_without_a_review_the_check_fails_and_says_how_to_get_one(
    event_file: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    answer_polls(
        monkeypatch, ([review("author", association="OWNER")], [], "completed")
    )
    assert check_independent_review.main([]) == 1
    summary = (tmp_path / "summary.md").read_text()
    assert "@codex review" in summary and "gh pr edit 215" in summary


def test_the_maintainer_can_waive_the_review(
    event_file: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    answer_polls(monkeypatch, None)
    write_event(event_file, "review-waived")
    assert check_independent_review.main([]) == 0
