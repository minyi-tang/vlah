"""A command judge says how each run ended, and runs again what was its own failure (#212)."""

import json
import time
from pathlib import Path

import pytest

from vlah.adapters.signal.command.judge import (
    MAX_RUN_ATTEMPTS,
    RETRY_BASE_SECONDS,
    TRANSIENT_EXIT_CODE,
    CommandJudge,
    JudgeUnavailableError,
    outcome_of,
    parse_judge_output,
)
from vlah.core.types.candidates import CandidateManifest
from vlah.core.types.clock import FakeClock
from vlah.core.types.ids import ActorId
from vlah.core.types.sources import ScoreResult, SourceBudget, SourceDecl
from vlah.ports.signal_source import CandidateRef

pytestmark = pytest.mark.runtime

WORKER = ActorId("worker-01")
RUBRIC = SourceDecl(
    id="rubric",
    mode="pull",
    latency="1m",
    budget=SourceBudget(per_day=100, allocated_by="human"),
    cost_machine_hours=0.05,
    trust=0.9,
    readable_by=("critic",),
)
POLL_TIMEOUT_SECONDS = 20.0
# The candidate's plan.json lists what each run of the command does, in order; the
# last entry repeats. An entry is {"exit": code, "print": line or null,
# "sleep": seconds}. Every run adds a line to runs.log in the candidate.
PLAN_SCRIPT = """\
import json, sys, time
from pathlib import Path
candidate = Path.cwd()
runs = candidate / "runs.log"
with runs.open("a") as log:
    log.write("run\\n")
plan = json.loads((candidate / "plan.json").read_text())
step = plan[min(len(runs.read_text().splitlines()), len(plan)) - 1]
time.sleep(step.get("sleep", 0))
print("a log line the judge prints first")
if step.get("print") is not None:
    print(step["print"])
sys.stderr.write(step.get("stderr", ""))
sys.exit(step.get("exit", 0))
"""
SCORE_LINE = json.dumps({"score": 0.6, "per_seed": [0.5, 0.7]})
Step = dict[str, int | float | str | None]


def make_judge(
    tmp_path: Path, waits: list[float], timeout_seconds: float = 30.0
) -> CommandJudge:
    problem_root = tmp_path / "problem"
    problem_root.mkdir()
    (problem_root / "judge.py").write_text(PLAN_SCRIPT, encoding="utf-8")
    return CommandJudge(
        source_declaration=RUBRIC,
        command="python3 {problem_root}/judge.py",
        problem_root=problem_root,
        clock=FakeClock(),
        timeout_seconds=timeout_seconds,
        wait=waits.append,
    )


def candidate_with(tmp_path: Path, plan: list[Step], name: str = "c1") -> CandidateRef:
    payload = tmp_path / name
    payload.mkdir()
    (payload / "plan.json").write_text(json.dumps(plan), encoding="utf-8")
    return CandidateRef(
        candidate_hash=f"{name}-hash",
        payload_directory=payload,
        manifest=CandidateManifest(
            kind="patch",
            target="baseline@0",
            approach="a-01",
            author=WORKER,
            created_at=0.0,
        ),
    )


def run_count(candidate: CandidateRef) -> int:
    return len((candidate.payload_directory / "runs.log").read_text().splitlines())


def wait_for(judge: CommandJudge, job_id: str) -> ScoreResult:
    deadline = time.monotonic() + POLL_TIMEOUT_SECONDS
    while time.monotonic() < deadline:
        result = judge.poll(job_id)
        if result is not None:
            return result
        else:
            time.sleep(0.05)
    raise AssertionError(f"{job_id} never finished")


def score_once(judge: CommandJudge, candidate: CandidateRef) -> ScoreResult:
    return wait_for(judge, judge.submit(candidate, WORKER, "baseline@0", "dev"))


def test_a_scored_run_is_measured(tmp_path: Path) -> None:
    waits: list[float] = []
    judge = make_judge(tmp_path, waits)
    candidate = candidate_with(tmp_path, [{"print": SCORE_LINE}])
    result = score_once(judge, candidate)
    assert result.value == 0.6 and outcome_of(result) == "measured"
    assert run_count(candidate) == 1 and waits == []


def test_a_crash_that_names_nothing_is_the_candidates_and_is_not_run_again(
    tmp_path: Path,
) -> None:
    waits: list[float] = []
    judge = make_judge(tmp_path, waits)
    candidate = candidate_with(tmp_path, [{"exit": 3, "stderr": "Traceback: boom"}])
    result = score_once(judge, candidate)
    assert result.value is None and outcome_of(result) == "run_failed"
    reason = str(result.extra["error"])
    assert reason.startswith("run_failed: the judge exited with 3")
    assert "Traceback: boom" in reason, "the worker gets the tail of the log"
    assert run_count(candidate) == 1 and waits == []


@pytest.mark.parametrize(
    "outcome", ["build_failed", "lint_failed", "cache_budget_exceeded", "run_failed"]
)
def test_the_judge_names_why_a_candidate_failed_in_its_own_words(
    tmp_path: Path, outcome: str
) -> None:
    """With a zero or a non-zero exit: the last line says why there is no score.
    The names are the judge's; the herd fixes none of them."""
    waits: list[float] = []
    judge = make_judge(tmp_path, waits)
    line = json.dumps({"score": None, "outcome": outcome, "error": "line 3: no ';'"})
    for name, exit_code in (("zero", 0), ("nonzero", 2)):
        candidate = candidate_with(
            tmp_path, [{"exit": exit_code, "print": line}], name=name
        )
        result = score_once(judge, candidate)
        assert result.value is None and outcome_of(result) == outcome
        assert result.extra["error"] == f"{outcome}: line 3: no ';'"
        assert run_count(candidate) == 1
    assert waits == []


def test_a_failed_command_has_no_score_whatever_its_last_line_says(
    tmp_path: Path,
) -> None:
    waits: list[float] = []
    judge = make_judge(tmp_path, waits)
    line = json.dumps({"score": 0.9, "outcome": "constraint_failed"})
    candidate = candidate_with(tmp_path, [{"exit": 1, "print": line}])
    result = score_once(judge, candidate)
    assert result.value is None and result.per_seed == ()
    assert outcome_of(result) == "constraint_failed"


def test_a_run_past_the_timeout_is_a_timeout_and_is_not_run_again(
    tmp_path: Path,
) -> None:
    waits: list[float] = []
    judge = make_judge(tmp_path, waits, timeout_seconds=0.5)
    candidate = candidate_with(tmp_path, [{"sleep": 5, "print": SCORE_LINE}])
    result = score_once(judge, candidate)
    assert result.value is None and outcome_of(result) == "timeout"
    assert str(result.extra["error"]).startswith("timeout: the judge ran past 0.5 s")
    assert run_count(candidate) == 1 and waits == []


@pytest.mark.parametrize(
    "failure",
    [
        {"exit": TRANSIENT_EXIT_CODE, "stderr": "rate limited"},
        {"exit": 0, "print": None},
        {"exit": 0, "print": "not a score"},
    ],
    ids=["exit-75", "printed-nothing", "printed-no-score"],
)
def test_the_judges_own_failure_is_run_again_until_it_scores(
    tmp_path: Path, failure: Step
) -> None:
    """The candidate is scored as if nothing had happened, after a doubling wait."""
    waits: list[float] = []
    judge = make_judge(tmp_path, waits)
    candidate = candidate_with(tmp_path, [failure, failure, {"print": SCORE_LINE}])
    result = score_once(judge, candidate)
    assert result.value == 0.6 and outcome_of(result) == "measured"
    assert result.is_cached is False
    assert run_count(candidate) == MAX_RUN_ATTEMPTS == 3
    assert waits == [RETRY_BASE_SECONDS, 2 * RETRY_BASE_SECONDS]


def test_a_judge_that_stays_unavailable_is_a_judge_failure_not_a_void_run(
    tmp_path: Path,
) -> None:
    """poll raises a ValueError, which the eval client reads as a judge failure:
    the claim keeps its status and the worker may submit again."""
    waits: list[float] = []
    judge = make_judge(tmp_path, waits)
    candidate = candidate_with(tmp_path, [{"exit": TRANSIENT_EXIT_CODE}])
    job_id = judge.submit(candidate, WORKER, "baseline@0", "dev")
    with pytest.raises(JudgeUnavailableError, match="infrastructure_error") as raised:
        wait_for(judge, job_id)
    assert isinstance(raised.value, ValueError)
    assert run_count(candidate) == MAX_RUN_ATTEMPTS
    assert len(waits) == MAX_RUN_ATTEMPTS - 1

    (candidate.payload_directory / "plan.json").write_text(
        json.dumps([{"print": SCORE_LINE}]), encoding="utf-8"
    )
    again = score_once(judge, candidate)
    assert again.value == 0.6 and again.is_cached is False, "a new submission runs"


def test_the_herds_own_measurement_is_run_again_too_and_never_raises(
    tmp_path: Path,
) -> None:
    """Calibration and the sealed verdict: a passing failure costs no run of the n."""
    waits: list[float] = []
    judge = make_judge(tmp_path, waits)
    flaky = candidate_with(
        tmp_path, [{"exit": TRANSIENT_EXIT_CODE}, {"print": SCORE_LINE}], name="flaky"
    )
    assert judge.measure_directory(flaky.payload_directory, "judge").value == 0.6
    assert waits == [RETRY_BASE_SECONDS]

    down = candidate_with(tmp_path, [{"exit": TRANSIENT_EXIT_CODE}], name="down")
    result = judge.measure_directory(down.payload_directory, "judge")
    assert result.value is None and outcome_of(result) == "infrastructure_error"


def test_a_judge_can_say_itself_that_the_failure_is_its_own(tmp_path: Path) -> None:
    waits: list[float] = []
    judge = make_judge(tmp_path, waits)
    own = json.dumps({"score": None, "outcome": "infrastructure_error"})
    candidate = candidate_with(tmp_path, [{"print": own}, {"print": SCORE_LINE}])
    assert score_once(judge, candidate).value == 0.6
    assert run_count(candidate) == 2 and waits == [RETRY_BASE_SECONDS]


def test_a_run_without_a_name_gets_the_herds() -> None:
    assert outcome_of(parse_judge_output('{"score": null}')) == "run_failed"
    assert outcome_of(parse_judge_output('{"score": 0.5}')) == "measured"
    scored = parse_judge_output('{"score": 0.5, "outcome": "passed_with_warnings"}')
    assert scored.value == 0.5 and outcome_of(scored) == "passed_with_warnings"


def test_the_judges_report_is_kept_as_it_wrote_it_with_or_without_a_score(
    tmp_path: Path,
) -> None:
    waits: list[float] = []
    judge = make_judge(tmp_path, waits)
    rows = [
        {"case": f"t-{number}", "quality": 0.5, "cache_tokens": number}
        for number in range(300)
    ]
    scored = json.dumps({"score": 0.6, "report": {"rows": rows, "note": "3 slow"}})
    result = score_once(judge, candidate_with(tmp_path, [{"print": scored}]))
    assert result.extra["report"] == {"rows": rows, "note": "3 slow"}

    failed = json.dumps(
        {"score": None, "outcome": "build_failed", "report": "src/a.c:3: error"}
    )
    broken = candidate_with(tmp_path, [{"exit": 1, "print": failed}], name="broken")
    result = score_once(judge, broken)
    assert outcome_of(result) == "build_failed"
    assert result.extra["report"] == "src/a.c:3: error"


def test_a_failed_command_keeps_its_report_when_it_names_no_outcome(
    tmp_path: Path,
) -> None:
    waits: list[float] = []
    judge = make_judge(tmp_path, waits)
    line = json.dumps({"score": None, "report": "compiler diagnostics"})
    candidate = candidate_with(
        tmp_path, [{"exit": 2, "print": line, "stderr": "make: *** Error 1"}]
    )
    result = score_once(judge, candidate)
    assert outcome_of(result) == "run_failed"
    assert result.extra["report"] == "compiler diagnostics"
    reason = str(result.extra["error"])
    assert reason.startswith("run_failed: the judge exited with 2")
    assert "make: *** Error 1" in reason


def test_a_failed_line_the_score_type_refuses_does_not_strand_the_job(
    tmp_path: Path,
) -> None:
    """n must be at least 1 in a score; a failed run that says 0 is still answered."""
    waits: list[float] = []
    judge = make_judge(tmp_path, waits)
    line = json.dumps({"score": None, "outcome": "build_failed", "n": 0})
    candidate = candidate_with(tmp_path, [{"exit": 1, "print": line}])
    result = score_once(judge, candidate)
    assert result.value is None and outcome_of(result) == "build_failed"
    assert result.n == 1


@pytest.mark.parametrize(
    "command",
    ["./no-such-judge", "{problem_root}/judge.py"],
    ids=["not-found-127", "not-executable-126"],
)
def test_a_judge_the_shell_cannot_run_is_the_judges_failure(
    tmp_path: Path, command: str
) -> None:
    """With a shell, a missing or non-executable judge is an exit code, not an
    OSError. It must not refute the candidate."""
    waits: list[float] = []
    judge = make_judge(tmp_path, waits)
    judge.command = command
    candidate = candidate_with(tmp_path, [{"print": SCORE_LINE}])
    result = judge.measure_directory(candidate.payload_directory, "dev")
    assert result.value is None and outcome_of(result) == "infrastructure_error"
    assert len(waits) == MAX_RUN_ATTEMPTS - 1
    with pytest.raises(JudgeUnavailableError):
        wait_for(judge, judge.submit(candidate, WORKER, "baseline@0", "dev"))
