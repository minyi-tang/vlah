"""testbed.integrator used as a library, the way the herd's Integrator wraps it (issue #10, 3d)."""

import json
import math
from pathlib import Path

import pytest
import yaml

from testbed.integrator import (
    IntegratorConfig,
    IntegratorCore,
    Measurement,
    VerifiedCandidate,
)
from vlah.core.types.baseline import BaselineRecord

ALL = ["backfill", "admission", "locality"]


def write_candidate(candidate_dir: Path, ingredients) -> Path:
    candidate_dir.mkdir(parents=True, exist_ok=True)
    (candidate_dir / "params.yaml").write_text(
        yaml.safe_dump(
            {"ingredients": {ingredient: True for ingredient in ingredients}}
        )
    )
    return candidate_dir


def score_of(candidate_dir: Path) -> float:
    params_yaml = yaml.safe_load((candidate_dir / "params.yaml").read_text()) or {}
    return -1000.0 + 100.0 * sum(
        1 for enabled in (params_yaml.get("ingredients") or {}).values() if enabled
    )


class FakeMeasurer:
    """Measures synchronously; the herd's version goes through its EvalService."""

    def __init__(self):
        self.calls = []
        self.results = {}

    def submit(
        self, candidate_dir, baseline, dataset, note, parents, exempt, predicted
    ):
        ticket = f"m{len(self.calls)}"
        self.calls.append((dataset, baseline, note))
        score = score_of(Path(candidate_dir))
        self.results[ticket] = Measurement(
            ticket, f"h-{ticket}", [score, score], score, True
        )
        return ticket

    def result(self, ticket):
        return self.results.get(ticket)


def make_core(tmp_path, measurer, clock=lambda: 0.0):
    calibration = {
        "baseline_slow": {"per_seed": [-1000.0, -1000.0], "score": -1000.0},
        "baseline_audit": {"per_seed": [-1000.0, -1000.0], "score": -1000.0},
        "audit_sigma": {"dev": 0.0, "audit": 0.0},
    }
    return IntegratorCore(
        IntegratorConfig(),
        tmp_path / "wd",
        write_candidate(tmp_path / "base", []),
        calibration,
        clock,
        measurer,
    )


def verified(tmp_path, name, ingredients, target="baseline@0"):
    candidate_dir = write_candidate(tmp_path / name, ingredients)
    score = score_of(candidate_dir)
    return VerifiedCandidate(
        f"t-{name}",
        f"h-{name}",
        target,
        [score, score],
        score,
        candidate_dir,
        actor=name,
    )


def drain(core):
    decisions = []
    for _ in range(50):
        decisions += core.step()
        if core.task is None and not core.queue:
            break
    return decisions


def test_decisions_come_back_as_data_and_records_match_the_herd(tmp_path):
    measurer = FakeMeasurer()
    core = make_core(tmp_path, measurer)
    core.add(verified(tmp_path, "a", ["backfill"]))
    core.add(verified(tmp_path, "b", ["admission"]))
    decisions = drain(core)
    assert [
        decision["type"]
        for decision in decisions
        if decision["type"] == "baseline_advanced"
    ] == ["baseline_advanced"] * 2
    assert [call[0] for call in measurer.calls].count(
        "dev"
    ) == 1  # exactly one paired re-measure (baseline moved)
    assert core.current().score == -800.0
    for k in range(len(core.versions)):
        BaselineRecord.model_validate(
            json.loads((core.wd / "baseline" / f"{k}.json").read_text())
        )
    assert (
        IntegratorConfig.from_json(IntegratorConfig().to_json()) == IntegratorConfig()
    )


def test_find_culprit_and_revert_primitives(tmp_path):
    measurer = FakeMeasurer()
    core = make_core(tmp_path, measurer)
    for name, ingredients in (
        ("a", ["backfill"]),
        ("b", ["admission"]),
        ("c", ["locality"]),
    ):
        k = core.k
        core.add(
            verified(tmp_path, name, [*ALL[:k], *ingredients], target=f"baseline@{k}")
        )
        drain(core)
    assert core.k == 3
    bad_hash = core.versions[2].added
    assert IntegratorCore.find_culprit(0, 3, lambda low_k, high_k: high_k >= 2) == 2
    version = core.revert(1, 2, "guard:demo")
    assert (
        bad_hash in version.removed
        and bad_hash not in version.candidates
        and version.k == 4
    )
    decisions = drain(core)
    assert any(decision["type"] == "baseline_reverted" for decision in decisions)
    BaselineRecord.model_validate(
        json.loads((core.wd / "baseline" / "4.json").read_text())
    )


def test_compose_task_predicts_the_candidates_own_score(tmp_path):
    measurer = FakeMeasurer()
    core = make_core(tmp_path, measurer)
    first = write_candidate(tmp_path / "a", ["backfill"])
    (first / "knob.yaml").write_text("window: 10\n")
    core.add(
        VerifiedCandidate(
            "t-a", "h-a", "baseline@0", [-900.0, -900.0], -900.0, first, actor="a"
        )
    )
    drain(core)
    clash = write_candidate(tmp_path / "b", ["admission"])
    (clash / "knob.yaml").write_text("window: 20\n")
    core.add(
        VerifiedCandidate(
            "t-b", "h-b", "baseline@0", [-900.0, -900.0], -900.0, clash, actor="b"
        )
    )
    tasks = [decision for decision in drain(core) if decision["type"] == "compose_task"]
    assert len(tasks) == 1 and tasks[0]["predicted"] == -900.0


# The spot check when the calibration has no noise. Shaped like the second scripted dry run on
# the autocorrelation problem (2026-12-17): baseline@0 scores the same on every seed, so the
# spread of its scores is 0, while each merge's gain differs a little from seed to seed.
UNIFORM_SCORE = 0.6667
SEED_COUNT = 6
SEED_GAINS = {
    "backfill": {
        "dev": [0.22, 0.25, 0.24, 0.26, 0.23, 0.25],
        "audit": [0.20, 0.27, 0.22, 0.26, 0.21, 0.25],
    },
    "admission": {
        "dev": [0.01, 0.00, 0.02, 0.01, 0.00, 0.01],
        "audit": [0.00, 0.01, 0.01, 0.02, 0.00, 0.01],
    },
    # Good on the dev seeds only: what the spot check exists to catch.
    "locality": {
        "dev": [0.20, 0.22, 0.19, 0.21, 0.20, 0.21],
        "audit": [0.00, 0.01, -0.01, 0.00, 0.01, -0.01],
    },
}


def seed_scores(candidate_dir: Path, dataset: str) -> list[float]:
    params_yaml = yaml.safe_load((candidate_dir / "params.yaml").read_text()) or {}
    enabled = [
        name
        for name, is_enabled in (params_yaml.get("ingredients") or {}).items()
        if is_enabled
    ]
    return [
        UNIFORM_SCORE + sum(SEED_GAINS[name][dataset][seed] for name in enabled)
        for seed in range(SEED_COUNT)
    ]


class SeedGainMeasurer:
    """Scores a directory seed by seed, on the dev or the audit seeds."""

    def __init__(self):
        self.results = {}

    def submit(
        self, candidate_dir, baseline, dataset, note, parents, exempt, predicted
    ):
        ticket = f"m{len(self.results)}"
        scores = seed_scores(Path(candidate_dir), dataset)
        self.results[ticket] = Measurement(
            ticket, f"h-{ticket}", scores, sum(scores) / SEED_COUNT, True
        )
        return ticket

    def result(self, ticket):
        return self.results.get(ticket)


def make_uniform_core(tmp_path, audit_sigma):
    uniform = {"per_seed": [UNIFORM_SCORE] * SEED_COUNT, "score": UNIFORM_SCORE}
    return IntegratorCore(
        IntegratorConfig(),
        tmp_path / "wd",
        write_candidate(tmp_path / "base", []),
        {
            "baseline_slow": uniform,
            "baseline_audit": uniform,
            "audit_sigma": audit_sigma,
        },
        lambda: 0.0,
        SeedGainMeasurer(),
    )


def run_to_rest(core):
    decisions = []
    for _ in range(50):
        if core.task is None and core.due(0.0) is None:
            break
        decisions += core.step()
    return decisions


def merge_two(tmp_path, core, second_ingredient):
    """backfill on baseline@0, then second_ingredient on baseline@1; every decision made."""
    decisions = []
    for name, ingredients, target in (
        ("a", ["backfill"], "baseline@0"),
        ("b", ["backfill", second_ingredient], "baseline@1"),
    ):
        candidate_dir = write_candidate(tmp_path / name, ingredients)
        scores = seed_scores(candidate_dir, "dev")
        core.add(
            VerifiedCandidate(
                f"t-{name}",
                f"h-{name}",
                target,
                scores,
                sum(scores) / SEED_COUNT,
                candidate_dir,
                actor=name,
            )
        )
        decisions += run_to_rest(core)
    return decisions


def of_type(decisions, decision_type):
    return [decision for decision in decisions if decision["type"] == decision_type]


def test_a_baseline_with_no_spread_does_not_revert_an_honest_segment(tmp_path):
    """Both merges of the dry run were reverted over a gap of 0.0054 against a threshold of 0."""
    core = make_uniform_core(tmp_path, {"dev": 0.0, "audit": 0.0})
    decisions = merge_two(tmp_path, core, "admission")
    (audit,) = of_type(decisions, "audit_checked")
    gap = abs(audit["daily"]["mean"] - audit["audit"]["mean"])
    expected_threshold = IntegratorConfig().audit_k * math.sqrt(
        audit["daily"]["se"] ** 2 + audit["audit"]["se"] ** 2
    )
    assert audit["segment"] == [0, 2] and audit["flagged"] is False
    assert 0 < gap < audit["threshold"]
    assert audit["threshold"] == pytest.approx(expected_threshold)
    assert of_type(decisions, "baseline_reverted") == []
    assert core.k == 2 and core.current().candidates == ["h-a", "h-b"]


def test_a_baseline_with_no_spread_still_reverts_a_dev_only_merge(tmp_path):
    core = make_uniform_core(tmp_path, {"dev": 0.0, "audit": 0.0})
    decisions = merge_two(tmp_path, core, "locality")
    (audit,) = of_type(decisions, "audit_checked")
    assert audit["flagged"] is True
    (revert,) = of_type(decisions, "baseline_reverted")
    assert revert["removed"] == ["h-b"] and revert["reason"] == "audit"
    assert core.current().candidates == ["h-a"]


def test_a_calibrated_sigma_sets_the_threshold_whatever_the_segment_shows(tmp_path):
    """Only a calibration with no noise falls back: problem A's thresholds do not move."""
    sigma = {"dev": 0.001, "audit": 0.002}
    core = make_uniform_core(tmp_path, sigma)
    decisions = merge_two(tmp_path, core, "admission")
    (audit,) = of_type(decisions, "audit_checked")
    assert audit["threshold"] == pytest.approx(
        IntegratorConfig().audit_k * math.sqrt(sigma["dev"] ** 2 + sigma["audit"] ** 2)
    )
    assert audit["flagged"] is True
