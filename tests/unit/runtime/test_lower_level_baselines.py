"""baseline@0's scores on the judges below the top one are known before the run starts (#196)."""

import dataclasses
import shlex
import subprocess
import sys
import time
from pathlib import Path
from random import Random

import pytest
import yaml

from vlah.arms.config import PRESETS
from vlah.core.eval.api import EvalRequest
from vlah.core.eval.service import LadderEvalService
from vlah.core.problem.api import Problem
from vlah.core.problem.loader import load_problem
from vlah.core.types.candidates import CandidateManifest
from vlah.core.types.clock import FakeClock
from vlah.core.types.events import ResultReady
from vlah.core.types.ids import ActorId
from vlah.runtime.assembly import RunContext
from vlah.runtime.local_assembly import LOWER_LEVELS_FILE_NAME, LocalAssembly

pytestmark = pytest.mark.runtime

REPO_ROOT = Path(__file__).resolve().parents[3]
SETUP = REPO_ROOT / "examples" / "prompt_optimization" / "setup.py"
WORKER = ActorId("worker-01")
# The level added below the example's own judge, with the same command.
QUICK = "quick"
TOP = "rubric"
# What a tick that asked a judge for baseline@0 would wait.
SLOW_BASELINE_SECONDS = 5
RESULT_WAIT_SECONDS = 20.0


def recording_command(command: str, source_id: str, runs: Path, gate: Path) -> str:
    """The judge's command, noting every run on baseline@0 as <source> <dataset>;
    once gate exists, such a run also sleeps."""
    return (
        'if [ "$VLAH_CANDIDATE_HASH" = baseline ]; then '
        f"echo {source_id} {{dataset}} >> {shlex.quote(str(runs))}; "
        f"if [ -e {shlex.quote(str(gate))} ]; then sleep {SLOW_BASELINE_SECONDS}; fi; "
        f"fi; {command}"
    )


def two_level_problem(tmp_path: Path, runs: Path, gate: Path) -> Problem:
    """The prompt-optimization example with a cheaper pull judge below its own."""
    root = tmp_path / "prompt-opt"
    subprocess.run([sys.executable, str(SETUP), str(root)], check=True)
    problem = load_problem(root)
    (top,) = problem.sources
    quick = top.model_copy(
        update={"id": QUICK, "latency": "10s", "cost_machine_hours": 0.001}
    )
    top_judge = problem.herd_config.judges[TOP]
    assert top_judge.command is not None
    judges = {
        source_id: top_judge.model_copy(
            update={
                "command": recording_command(top_judge.command, source_id, runs, gate)
            }
        )
        for source_id in (QUICK, TOP)
    }
    return dataclasses.replace(
        problem,
        sources=(quick, top),
        herd_config=problem.herd_config.model_copy(update={"judges": judges}),
    )


def run_context(problem: Problem) -> RunContext:
    return RunContext(
        run_id="r-1",
        run_root=problem.root / ".herd" / "runs" / "r-1",
        arm=PRESETS["S2"],
        params=problem.params,
        problem=problem,
        clock=FakeClock(),
        random=Random(0),
        duration_seconds=60.0,
    )


def baseline_runs(runs: Path) -> list[str]:
    return runs.read_text(encoding="utf-8").splitlines() if runs.exists() else []


def candidate_at(tmp_path: Path, problem: Problem) -> Path:
    candidate = tmp_path / "candidate"
    candidate.mkdir()
    (candidate / "prompt.md").write_text(
        (problem.root / "target" / "prompt.md").read_text(encoding="utf-8")
        + "\nApologize, then offer a refund.\n",
        encoding="utf-8",
    )
    manifest = CandidateManifest(
        kind="artifact",
        target="baseline@0",
        approach="a-01",
        author=WORKER,
        created_at=0.0,
    )
    (candidate / "manifest.yaml").write_text(
        yaml.safe_dump(manifest.model_dump(mode="json")), encoding="utf-8"
    )
    return candidate


def test_a_lower_level_result_is_paired_without_a_judge_run_on_the_tick(
    tmp_path: Path,
) -> None:
    """The first result at a level below the top made the eval client score baseline@0
    on that level's judge from the supervisor's thread and wait for it. Once this run
    is built, a judge asked for baseline@0 records it and sleeps."""
    runs = tmp_path / "baseline-runs"
    gate = tmp_path / "run-is-built"
    problem = two_level_problem(tmp_path, runs, gate)
    assembly = LocalAssembly(allow_unenforced_egress=True)
    try:
        components = assembly.build(run_context(problem))
        runs_at_build = baseline_runs(runs)
        gate.touch()
        response = components.eval_service.request(
            EvalRequest(
                candidate_directory=candidate_at(tmp_path, problem),
                predictions={QUICK: 0.2, TOP: 0.2},
                rationale="worker-01 adds one line to the prompt",
            ),
            WORKER,
        )
        assert response.status == "queued", response
        results: list[ResultReady] = []
        deadline = time.monotonic() + RESULT_WAIT_SECONDS
        while not results and time.monotonic() < deadline:
            results = [
                event.data
                for event in components.eval_service.tick()
                if isinstance(event.data, ResultReady)
            ]
            time.sleep(0.05)
        assert results, "the judges never scored the candidate"
        assert results[0].paired is not None
        assert baseline_runs(runs) == runs_at_build, "a tick ran a judge on baseline@0"
        assert sorted(runs_at_build) == [f"{QUICK} dev", f"{TOP} audit", f"{TOP} dev"]
    finally:
        assembly.close()


def test_a_rebuilt_run_reads_the_lower_levels_back(tmp_path: Path) -> None:
    """As with the calibration: a resume does not spend judge runs on baseline@0."""
    runs = tmp_path / "baseline-runs"
    problem = two_level_problem(tmp_path, runs, tmp_path / "never-made")
    context = run_context(problem)
    first = LocalAssembly(allow_unenforced_egress=True)
    try:
        first.build(context)
    finally:
        first.close()
    runs_at_first_build = baseline_runs(runs)
    stored = yaml.safe_load(
        (context.run_root / LOWER_LEVELS_FILE_NAME).read_text(encoding="utf-8")
    )
    assert list(stored) == [QUICK] and len(stored[QUICK]) > 1
    second = LocalAssembly(allow_unenforced_egress=True)
    try:
        eval_service = second.build(context).eval_service
        assert isinstance(eval_service, LadderEvalService)
        assert baseline_runs(runs) == runs_at_first_build
        assert eval_service.baseline_scores(QUICK, "baseline@0", "dev") == tuple(
            stored[QUICK]
        )
    finally:
        second.close()
