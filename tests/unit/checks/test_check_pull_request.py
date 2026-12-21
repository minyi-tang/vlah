"""The pull request check asks for a design, a label or a description when it should."""

import json
import subprocess
from pathlib import Path

import pytest

from scripts import check_pull_request
from scripts.check_pull_request import (
    CONTRACT_OTHER_LINES_ALLOWED,
    SOURCE_LINE_LIMIT,
    TRUSTED_CORE_LINE_LIMIT,
    ChangedFile,
    PullRequest,
    find_contract_problems,
    find_description_problems,
    find_design_problems,
    reasons_for_design,
)

REPOSITORY_ROOT = Path(__file__).resolve().parents[3]
DESCRIPTION = """## Motivation

Why.

## Modifications

- What.

## Testing

```
pytest
```
"""
DESIGN = """# Keep one driver per run

- **Status:** Proposed

## Problem
Two drivers.
## Goals and non-goals
One.
## Design
A lock.
## Failure modes
A crash.
## Alternatives considered
None fit.
## Testing
A race.
"""


def changed(path: str, line_count: int) -> ChangedFile:
    return ChangedFile(paths=(path,), changed_line_count=line_count)


def pull_request(
    *changed_files: ChangedFile, body: str = DESCRIPTION, labels: tuple[str, ...] = ()
) -> PullRequest:
    return PullRequest(body=body, labels=frozenset(labels), changed_files=changed_files)


@pytest.mark.parametrize(
    ("body", "lacking"),
    [
        (DESCRIPTION, []),
        (
            DESCRIPTION.replace("Why.", "<!-- The problem this solves. -->"),
            ["Motivation"],
        ),
        (DESCRIPTION.replace("## Testing", "## Tests"), ["Testing"]),
        # The headings are an example inside a code block, not sections.
        (f"~~~\n{DESCRIPTION}~~~\n", ["Motivation", "Modifications", "Testing"]),
        # Each <!-- here is text to GitHub, so it hides nothing up to the next comment.
        (DESCRIPTION.replace("Why.", "```\n<!--\n```") + "<!-- Optional. -->\n", []),
        (
            DESCRIPTION.replace("Why.", "- Why.\n\n    ```\n    <!--\n    ```")
            + "<!-- Optional. -->\n",
            [],
        ),
        (DESCRIPTION.replace("Why.", "A `<!--` alone.") + "<!-- Optional. -->\n", []),
        (DESCRIPTION.replace("Why.", "Why. <!-- What") + "<!-- Optional. -->\n", []),
        # One that starts a line and is never closed hides everything after it.
        (
            DESCRIPTION.replace("Why.", "Why.\n\n<!-- What"),
            ["Modifications", "Testing"],
        ),
        # GitHub's web page saves a description with Windows line endings.
        (DESCRIPTION.replace("\n", "\r\n"), []),
        # An agent passed the description through a shell that kept \n as two characters.
        (DESCRIPTION.replace("\n", "\\n"), ["Motivation", "Modifications", "Testing"]),
    ],
)
def test_description_needs_text_in_every_required_section(
    body: str, lacking: list[str]
) -> None:
    problems = find_description_problems(pull_request(body=body))
    assert [problem.split("## ")[1].split(".")[0] for problem in problems] == lacking


@pytest.mark.parametrize(
    ("changed_files", "reason_count"),
    [
        ((changed("vlah/core/queue/queue.py", TRUSTED_CORE_LINE_LIMIT - 1),), 0),
        ((changed("vlah/core/queue/queue.py", TRUSTED_CORE_LINE_LIMIT),), 1),
        # The limit is on the pull request, not on each file.
        (
            (
                changed("vlah/runtime/herd.py", TRUSTED_CORE_LINE_LIMIT // 2),
                changed("vlah/tools/server.py", TRUSTED_CORE_LINE_LIMIT // 2),
            ),
            1,
        ),
        ((changed("ui/src/city.ts", SOURCE_LINE_LIMIT - 1),), 0),
        ((changed("ui/src/city.ts", SOURCE_LINE_LIMIT),), 1),
        ((changed("vlah/core/queue/queue.py", SOURCE_LINE_LIMIT),), 2),
        # Moving code out of the trusted core changes the trusted core.
        (
            (
                ChangedFile(
                    paths=("vlah/core/queue/lease.py", "vlah/adapters/signal/lease.py"),
                    changed_line_count=TRUSTED_CORE_LINE_LIMIT,
                ),
            ),
            1,
        ),
        ((changed("vlah/ports/store.py", 1),), 1),
        ((changed("vlah/adapters/executor/sandbox/api.py", 1),), 1),
        (
            (
                changed("tests/unit/queue/test_queue.py", SOURCE_LINE_LIMIT),
                changed("docs/spec/README.md", SOURCE_LINE_LIMIT),
                changed("ui/src/city.css", SOURCE_LINE_LIMIT),
                changed("ui/src/replay.test.ts", SOURCE_LINE_LIMIT),
            ),
            0,
        ),
    ],
)
def test_a_change_is_crucial_by_what_it_touches_and_how_much(
    changed_files: tuple[ChangedFile, ...], reason_count: int
) -> None:
    assert len(reasons_for_design(changed_files)) == reason_count


@pytest.mark.parametrize(
    ("labels", "other_line_count", "problem_count"),
    [
        (("contract",), CONTRACT_OTHER_LINES_ALLOWED, 0),
        (("contract",), CONTRACT_OTHER_LINES_ALLOWED + 1, 1),
        ((), 0, 1),
    ],
)
def test_a_contract_changes_under_its_label_and_nearly_alone(
    labels: tuple[str, ...], other_line_count: int, problem_count: int
) -> None:
    problems = find_contract_problems(
        pull_request(
            changed("vlah/ports/store.py", 30),
            changed("vlah/adapters/memory/store.py", 500),
            changed("tests/unit/ports/test_memory_adapters.py", 500),
            changed("vlah/core/indexer/indexer.py", other_line_count),
            labels=labels,
        )
    )
    assert len(problems) == problem_count


def test_a_crucial_change_links_a_finished_design_doc(tmp_path: Path) -> None:
    designs = tmp_path / "docs" / "designs"
    designs.mkdir(parents=True)
    (designs / "2026-12-21-one-driver.md").write_text(DESIGN)
    (designs / "2026-12-21-empty.md").write_text(DESIGN.replace("Two drivers.", ""))
    (designs / "README.md").write_text("# Design docs\n")
    crucial = changed("vlah/runtime/driver.py", TRUSTED_CORE_LINE_LIMIT)

    def problems_with(section: str, *labels: str) -> list[str]:
        return find_design_problems(
            pull_request(
                crucial,
                body=f"{DESCRIPTION}\n## Design\n\n{section}\n",
                labels=labels,
            ),
            tmp_path,
        )

    link = "https://github.com/minyi-tang/vlah/blob/main/docs/designs"
    assert problems_with(f"[One driver]({link}/2026-12-21-one-driver.md)") == []
    assert problems_with("docs/designs/2026-12-21-one-driver.md") == []
    assert "Link its design doc" in problems_with("Not needed, it is small.")[0]
    assert "Link its design doc" in problems_with("docs/designs/README.md")[0]
    assert "does not exist" in problems_with("docs/designs/2026-12-21-gone.md")[0]
    assert "## Problem" in problems_with("docs/designs/2026-12-21-empty.md")[0]
    assert problems_with("A rename.", "design-waived") == []


def test_the_check_reads_the_event_and_the_diff_of_a_real_repository(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Moving a contract away still changes it, though only its old path is frozen."""

    def git(*arguments: str) -> str:
        identity = ["-c", "user.name=test", "-c", "user.email=test@example.com"]
        return subprocess.run(
            ["git", *identity, *arguments],
            cwd=tmp_path,
            check=True,
            capture_output=True,
            text=True,
        ).stdout.strip()

    git("init", "--quiet", "--initial-branch=main")
    contract = tmp_path / "vlah" / "ports" / "store.py"
    contract.parent.mkdir(parents=True)
    contract.write_text("".join(f"LINE_{number} = {number}\n" for number in range(50)))
    (tmp_path / "image.png").write_bytes(b"\x00\x01")
    git("add", ".")
    git("commit", "--quiet", "--message=base")
    base = git("rev-parse", "HEAD")
    git("mv", "vlah/ports/store.py", "vlah/store with a space.py")
    (tmp_path / "image.png").write_bytes(b"\x00\x02")
    git("commit", "--quiet", "--all", "--message=move")

    event = {
        "pull_request": {
            "body": None,
            "labels": [],
            "base": {"sha": base},
            "head": {"sha": git("rev-parse", "HEAD")},
        }
    }
    event_file = tmp_path / "event.json"
    summary_file = tmp_path / "summary.md"
    event_file.write_text(json.dumps(event))
    monkeypatch.setenv("GITHUB_EVENT_PATH", str(event_file))
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary_file))
    assert check_pull_request.main([], repository_root=tmp_path) == 1
    output = capsys.readouterr().out
    assert "vlah/store with a space.py is a frozen contract" in output
    assert "it changes a frozen contract" in output
    assert "no text under ## Motivation" in summary_file.read_text()

    event["pull_request"]["body"] = DESCRIPTION
    event["pull_request"]["labels"] = [{"name": "contract"}, {"name": "design-waived"}]
    event_file.write_text(json.dumps(event))
    assert check_pull_request.main([], repository_root=tmp_path) == 0


def test_the_guide_states_the_rule_the_check_applies() -> None:
    guide = (REPOSITORY_ROOT / "docs/designs/README.md").read_text(encoding="utf-8")
    assert f"{TRUSTED_CORE_LINE_LIMIT} or more lines of the trusted core" in guide
    assert f"{SOURCE_LINE_LIMIT} or more lines of source" in guide
    for prefix in (
        *check_pull_request.TRUSTED_CORE_PREFIXES,
        *check_pull_request.SOURCE_PREFIXES,
    ):
        assert f"`{prefix.removeprefix('testbed/') or prefix}`" in guide
