"""What a run's calibration tells the shared merger about the spot check's noise (D72)."""

import logging
from pathlib import Path

import pytest

from testbed.integrator import IntegratorConfig, IntegratorCore, Measurement
from vlah.adapters.signal.command.judge import CommandJudge
from vlah.core.types.clock import FakeClock
from vlah.core.types.sources import SourceBudget, SourceDecl
from vlah.runtime.local_assembly import calibrate

pytestmark = pytest.mark.runtime

RUBRIC = SourceDecl(
    id="rubric",
    mode="pull",
    latency="1m",
    budget=SourceBudget(per_day=100, allocated_by="human"),
    cost_machine_hours=0.05,
    trust=0.9,
    readable_by=("critic",),
)
# The first baseline of the autocorrelation problem: the same score on all six items.
UNIFORM_JUDGE = 'print(\'{"score": 0.6667, "per_seed": [0.6667, 0.6667, 0.6667, 0.6667, 0.6667, 0.6667]}\')\n'
ONE_SCORE_JUDGE = "print('{\"score\": 0.5}')\n"
SEGMENT_STANDARD_ERROR = 0.0041


def make_judge(tmp_path: Path, script: str) -> CommandJudge:
    problem_root = tmp_path / "problem"
    problem_root.mkdir()
    (problem_root / "judge.py").write_text(script, encoding="utf-8")
    return CommandJudge(
        source_declaration=RUBRIC,
        command="python3 {problem_root}/judge.py {candidate_dir} --dataset {dataset}",
        problem_root=problem_root,
        clock=FakeClock(),
        log_directory=tmp_path / "judges",
    )


class NoMeasurer:
    """Reading the noise takes no measurement."""

    def submit(
        self,
        candidate_dir: Path,
        baseline: int,
        dataset: str,
        note: str,
        parents: list[str],
        exempt: bool,
        predicted: float,
    ) -> str:
        raise AssertionError(f"unexpected measurement: {note}")

    def result(self, ticket: str) -> Measurement | None:
        raise AssertionError(f"unexpected measurement: {ticket}")


def baseline_at(tmp_path: Path) -> Path:
    baseline_directory = tmp_path / "baseline"
    baseline_directory.mkdir()
    (baseline_directory / "program.py").write_text("WORKER = 0\n", encoding="utf-8")
    return baseline_directory


def test_a_baseline_with_no_spread_leaves_the_tolerance_to_the_measured_differences(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """The second dry run on the autocorrelation problem: a noise of 0 was the whole
    tolerance, and the spot check reverted both merges over a gap of 0.0054."""
    baseline_directory = baseline_at(tmp_path)
    with caplog.at_level(logging.WARNING):
        calibration = calibrate(
            make_judge(tmp_path, UNIFORM_JUDGE), baseline_directory, None
        )
    assert (calibration.sigma_dev, calibration.sigma_audit) == (0.0, 0.0)
    assert caplog.records == [], "six items a set leave the merger a standard error"
    core = IntegratorCore(
        IntegratorConfig(),
        tmp_path / "integrator",
        baseline_directory,
        calibration.as_core_dict(),
        lambda: 0.0,
        NoMeasurer(),
    )
    difference = {"mean": 0.2461, "se": SEGMENT_STANDARD_ERROR}
    assert core.noise("dev", difference) == SEGMENT_STANDARD_ERROR
    assert core.noise("audit", difference) == SEGMENT_STANDARD_ERROR
    assert core.threshold(difference, difference) > 0


def test_a_judge_with_one_score_a_run_is_warned_of_at_calibration(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.WARNING):
        calibration = calibrate(
            make_judge(tmp_path, ONE_SCORE_JUDGE), baseline_at(tmp_path), None
        )
    assert (calibration.sigma_dev, calibration.sigma_audit) == (0.0, 0.0)
    (warning,) = caplog.messages
    assert "rubric gives one score" in warning
    assert "daily and audit set" in warning
    assert "no tolerance" in warning


def test_a_noise_set_by_hand_is_used_and_not_warned_of(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.WARNING):
        calibration = calibrate(
            make_judge(tmp_path, ONE_SCORE_JUDGE), baseline_at(tmp_path), 0.02
        )
    assert (calibration.sigma_dev, calibration.sigma_audit) == (0.02, 0.02)
    assert caplog.records == []
