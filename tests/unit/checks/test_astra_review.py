"""Check review publication with real Git blobs and fake API responses."""

import json
import os
import subprocess
from pathlib import Path
from unittest.mock import Mock

import pytest

from scripts import astra_review
from scripts.check_independent_review import ASTRA_MARKER

REPOSITORY = "owner/vlah"
PATCH = {
    "filename": "queue.py",
    "patch": "@@ -8,2 +8,2 @@ first\n kept\n-old\n+new\n@@ -30 +30,2 @@\n last\n+extra",
    "additions": 2,
    "deletions": 1,
}


def response(*, paths: tuple[str, ...] = (), anchors: tuple[int, ...] = ()) -> Mock:
    findings = [
        {"priority": "P1", "anchor": anchor, "body": "Lose a lease. @codex review"}
        for anchor in anchors
    ]
    answer = json.dumps({"read_files": paths, "findings": findings})
    content = {"type": "output_text", "text": answer}
    message = {"type": "message", "content": [content]}
    return Mock(
        status=200,
        read=Mock(
            return_value=json.dumps({"status": "completed", "output": [message]})
        ),
    )


@pytest.fixture
def runner(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Mock:
    monkeypatch.chdir(tmp_path)
    subprocess.run(["git", "init", "-q"], check=True)
    Path("AGENTS.md").write_text("Trusted review rules")
    Path("docs").mkdir()
    Path("docs/coding_style.md").write_text("Style")
    Path("lease.py").write_text("from_commit = True")
    Path("alias").symlink_to("lease.py")
    subprocess.run(["git", "add", "."], check=True)
    tree = subprocess.check_output(["git", "write-tree"], text=True).strip()
    Path("lease.py").write_text("local_secret = True")
    change = {
        "number": 55,
        "draft": False,
        "user": {"login": "author"},
        "head": {"sha": tree, "repo": {"full_name": REPOSITORY}},
        "labels": [],
        "body": "untrusted description",
        "changed_files": 1,
    }
    event = tmp_path / "event.json"
    event.write_text(json.dumps({"pull_request": change}))
    monkeypatch.setenv("GITHUB_EVENT_PATH", str(event))
    monkeypatch.setenv("GITHUB_REPOSITORY", REPOSITORY)
    monkeypatch.setenv("OPENAI_API_KEY", "fake-key")
    runner = Mock()
    runner.head = tree
    runner.event = event
    runner.reviews = []
    runner.patches = [PATCH]
    runner.connection.getresponse.return_value = response()

    def pages(endpoint: str) -> str:
        return json.dumps(
            [runner.reviews] if endpoint.endswith("/reviews") else [runner.patches]
        )

    def output(command: list[str], *, timeout: int) -> bytes:
        assert "OPENAI_API_KEY" not in os.environ
        if command[0] == "git":
            return subprocess.check_output(command, timeout=timeout)
        else:
            return json.dumps(
                {"state": "open", "draft": False, "head": {"sha": runner.head}}
            ).encode()

    runner.process.check_output.side_effect = output
    monkeypatch.setattr(astra_review, "subprocess", runner.process)
    monkeypatch.setattr(astra_review, "read_github_pages", pages)
    monkeypatch.setattr(
        astra_review, "HTTPSConnection", Mock(return_value=runner.connection)
    )
    return runner


def test_review_reads_head_blobs_and_posts_on_both_sides(runner: Mock) -> None:
    runner.connection.getresponse.side_effect = [
        response(paths=("lease.py",)),
        response(anchors=(1, 3)),
    ]
    astra_review.main()
    first, second = runner.connection.request.call_args_list
    assert first.args == ("POST", "/v1/responses")
    payload = json.loads(first.kwargs["body"])
    assert payload["model"] == "gpt-6.3-astra"
    assert payload["reasoning"] == {"effort": "high"}
    assert payload["store"] is False
    assert "Trusted review rules" in payload["instructions"]
    assert "untrusted description" not in payload["instructions"]
    context = json.loads(json.loads(second.kwargs["body"])["input"])
    assert context["sources"] == {"lease.py": "from_commit = True"}
    assert "alias" not in context["paths"]
    assert "3 +extra" in context["diff"]
    runner.process.run.assert_called_once()
    submission = runner.process.run.call_args
    assert submission.args[0][2] == "repos/owner/vlah/pulls/55/reviews"
    review = json.loads(submission.kwargs["input"])
    assert review["event"] == "COMMENT" and review["commit_id"] == runner.head
    assert review["body"].startswith(ASTRA_MARKER)
    removed, added = review["comments"]
    assert removed["path"] == "queue.py"
    assert (removed["side"], removed["line"]) == ("LEFT", 9)
    assert (added["side"], added["line"]) == ("RIGHT", 31)
    assert "@codex" not in added["body"]


def test_clean_review_counts_once(
    runner: Mock, monkeypatch: pytest.MonkeyPatch
) -> None:
    astra_review.main()
    review = json.loads(runner.process.run.call_args.kwargs["input"])
    assert not review["comments"] and "No P0" in review["body"]
    runner.reviews = [
        {**review, "user": {"login": "github-actions[bot]"}, "state": "COMMENTED"}
    ]
    monkeypatch.setenv("OPENAI_API_KEY", "fake-key")
    astra_review.main()
    runner.connection.request.assert_called_once()
    runner.process.run.assert_called_once()


@pytest.mark.parametrize("reason", ["draft", "fork", "own PR", "no key", "old head"])
def test_skip_before_spending(
    reason: str, runner: Mock, monkeypatch: pytest.MonkeyPatch
) -> None:
    event = json.loads(runner.event.read_text())
    if reason == "draft":
        event["pull_request"]["draft"] = True
    elif reason == "fork":
        event["pull_request"]["head"]["repo"]["full_name"] = "fork/vlah"
    elif reason == "own PR":
        event["pull_request"]["user"]["login"] = "github-actions[bot]"
    elif reason == "no key":
        monkeypatch.delenv("OPENAI_API_KEY")
    else:
        runner.head = "newer"
    runner.event.write_text(json.dumps(event))
    astra_review.main()
    runner.connection.request.assert_not_called()
    runner.process.run.assert_not_called()


def test_push_during_review_discards_findings(runner: Mock) -> None:
    def after_push() -> Mock:
        runner.head = "newer"
        return response(anchors=(1,))

    runner.connection.getresponse.side_effect = after_push
    astra_review.main()
    runner.connection.request.assert_called_once()
    runner.process.run.assert_not_called()


@pytest.mark.parametrize(
    "answer",
    [
        response(paths=("alias",)),
        response(paths=("../outside",)),
        response(anchors=(99,)),
        Mock(status=429),
        Mock(status=200, read=Mock(return_value='{"status":"incomplete","output":[]}')),
    ],
)
def test_failures_do_not_produce_clean_reviews(runner: Mock, answer: Mock) -> None:
    runner.connection.getresponse.return_value = answer
    with pytest.raises((ValueError, RuntimeError)):
        astra_review.main()
    runner.process.run.assert_not_called()


def test_truncated_patches_fail_before_review(runner: Mock) -> None:
    runner.patches = [{**PATCH, "additions": 3}]
    with pytest.raises(ValueError, match="truncated"):
        astra_review.main()
    runner.connection.request.assert_not_called()
    runner.process.run.assert_not_called()


def test_context_rounds_are_bounded(runner: Mock) -> None:
    runner.connection.getresponse.side_effect = [
        response(paths=("lease.py",)),
        response(paths=("AGENTS.md",)),
        response(paths=("docs/coding_style.md",)),
    ]
    with pytest.raises(ValueError, match="more context"):
        astra_review.main()
    runner.process.run.assert_not_called()


def test_review_never_silently_truncates_input(
    runner: Mock, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(astra_review, "MAX_INPUT_BYTES", 64)
    with pytest.raises(ValueError, match="input exceeds"):
        astra_review.main()
    runner.connection.request.assert_not_called()
    runner.process.run.assert_not_called()
