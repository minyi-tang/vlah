"""The composition root and its merge fan-out: where results and verified claims go (D58, D74)."""

import dataclasses
import json
from pathlib import Path
from random import Random

import pytest
import yaml

from tests.fixtures.fakes import RecordingBudget
from tests.fixtures.herd import (
    TOY_APPROACH,
    TOY_SOURCE,
    passing_gate,
    zero_baseline_scores,
)
from tests.fixtures.runtime import (
    FakeIntegrator,
    MemoryAssembly,
    WaitingRunner,
    random_for_tests,
    result_ready_event,
    toy_problem,
)
from tests.fixtures.tools import ScriptedEval
from tests.fixtures.worker import FakeToolServer
from vlah.adapters.memory.signal_source import FAKE_SCORE_FILE_NAME, FakeSlowSource
from vlah.adapters.memory.store import MemoryKeyValueStore
from vlah.arms.config import PRESETS, ArmName
from vlah.core.eval.api import EvalRequest, RemeasureRequest
from vlah.core.eval.service import LadderEvalService
from vlah.core.queue.queue import KeyValueTaskQueue
from vlah.core.types.candidates import CandidateManifest
from vlah.core.types.claims import Claim, EvidenceRef, render_claim
from vlah.core.types.clock import FakeClock
from vlah.core.types.events import RemeasureReady, ResultReady
from vlah.core.types.ids import ActorId
from vlah.core.types.sources import SourceDecl
from vlah.runtime.assembly import RunComponents, RunContext
from vlah.runtime.compose import COMPOSE_AGENT
from vlah.runtime.demo import run_demo
from vlah.runtime.herd import (
    LocalHerd,
    RunFanout,
    build_herd,
    events_on,
    top_level_source,
)
from vlah.tools.herd_tools import HerdTools

pytestmark = pytest.mark.runtime

WORKER = ActorId("worker-01")
JUDGE_SECONDS = 700.0
EARLIER_CLAIM_ID = "c-worker-01-00001"


def built_components(
    tmp_path: Path,
    clock: FakeClock,
    sources: tuple[SourceDecl, ...] = (TOY_SOURCE,),
    arm: ArmName = "S2",
) -> tuple[RunContext, RunComponents]:
    """One run's components without a herd around them, so a test subscribes its own fan-out."""
    problem = dataclasses.replace(toy_problem(tmp_path), sources=sources)
    context = RunContext(
        run_id="r-1",
        run_root=tmp_path / "r-1",
        arm=PRESETS[arm],
        params=problem.params,
        problem=problem,
        clock=clock,
        random=random_for_tests(),
        duration_seconds=60.0,
    )
    return context, MemoryAssembly(clock=clock, root=tmp_path).build(context)


def with_real_eval(
    context: RunContext, components: RunComponents
) -> tuple[RunComponents, LadderEvalService]:
    eval_service = LadderEvalService(
        blackboard=components.blackboard,
        sources=tuple(
            FakeSlowSource(clock=context.clock, declaration=source)
            for source in context.problem.sources
        ),
        indexer=components.indexer,
        budget=RecordingBudget(),
        gates=(),
        gate_runner=passing_gate,
        baseline_scores=zero_baseline_scores,
        arm=context.arm,
        params=context.params,
        clock=context.clock,
        random=Random(0),
    )
    return dataclasses.replace(components, eval_service=eval_service), eval_service


def write_candidate(
    directory: Path, author: ActorId, score: float, constraint_ok: bool = True
) -> Path:
    directory.mkdir(parents=True)
    (directory / "policy.py").write_text(f"SCORE = {score}\n", encoding="utf-8")
    (directory / FAKE_SCORE_FILE_NAME).write_text(
        json.dumps({"per_seed": [score] * 5, "constraint_ok": constraint_ok}),
        encoding="utf-8",
    )
    manifest = CandidateManifest(
        kind="artifact",
        target="baseline@0",
        approach=TOY_APPROACH,
        author=author,
        created_at=0.0,
    )
    (directory / "manifest.yaml").write_text(
        yaml.safe_dump(manifest.model_dump(mode="json")), encoding="utf-8"
    )
    return directory


def measure_everything(
    clock: FakeClock, eval_service: LadderEvalService, levels: int
) -> None:
    """Each level takes one tick to submit and one, after the latency, to read."""
    for _ in range(2 * levels):
        clock.advance(JUDGE_SECONDS)
        eval_service.tick()


@pytest.mark.parametrize("submitter", [COMPOSE_AGENT, WORKER])
def test_a_results_follow_up_goes_to_the_submitters_queue(
    tmp_path: Path, submitter: ActorId
) -> None:
    """A compose result's follow-up landed in the arm queue, where any arm worker
    could claim it once the compose slot held no lease (#56 R2, D74)."""
    clock = FakeClock()
    context, components = built_components(tmp_path, clock)
    store = MemoryKeyValueStore(clock=clock, namespace="queues")
    components = dataclasses.replace(
        components,
        task_queue=KeyValueTaskQueue(store=store),
        compose_queue=KeyValueTaskQueue(store=store, pool="external"),
    )
    components.blackboard.subscribe(
        RunFanout(components=components, top_level=TOY_SOURCE.id)
    )
    components.blackboard.write(
        ActorId("eval_service"),
        {"events/eval_service/00001.json": result_ready_event(submitter).encode()},
        "result",
    )
    is_compose = submitter == COMPOSE_AGENT
    compose_task = components.compose_queue.claim_task(COMPOSE_AGENT)
    arm_task = components.task_queue.claim_task(WORKER)
    assert (compose_task is not None) is is_compose
    assert (arm_task is not None) is not is_compose
    assert compose_task is None or compose_task.pool == "external"
    other_arm_worker = components.task_queue.claim_task(ActorId("worker-02"))
    assert other_arm_worker is None, "a follow-up is for its submitter"


def test_the_integrators_remeasure_is_not_fed_back_as_verified(
    tmp_path: Path,
) -> None:
    """A remeasure's claim reaches verified at the top level like a worker's, so the
    fan-out handed the Integrator its own remeasure as a new candidate (#56 R3)."""
    clock = FakeClock()
    context, components = built_components(tmp_path, clock)
    components, eval_service = with_real_eval(context, components)
    blackboard = components.blackboard
    blackboard.subscribe(
        RunFanout(components=components, top_level=top_level_source((TOY_SOURCE,)))
    )
    response = eval_service.request(
        EvalRequest(
            candidate_directory=write_candidate(tmp_path / "worker", WORKER, 2.0),
            predictions={TOY_SOURCE.id: 2.0},
            rationale="the worker's reasoning stays with its claim",
        ),
        WORKER,
    )
    assert response.status == "queued" and response.claim_id is not None
    eval_service.remeasure(
        RemeasureRequest(
            candidate_directory=write_candidate(
                tmp_path / "rebased", ActorId("integrator"), 3.0
            ),
            baseline="baseline@0",
            parent_candidate="0" * 12,
            approach=TOY_APPROACH,
        )
    )
    measure_everything(clock, eval_service, levels=1)
    remeasure_claims = [
        event.data.claim_id
        for event in events_on(blackboard)
        if isinstance(event.data, RemeasureReady)
    ]
    verified_at_top = [
        event.target
        for event in events_on(blackboard)
        if event.type == "claim_status" and event.to == f"verified:{TOY_SOURCE.id}"
    ]
    integrator = components.integrator
    assert isinstance(integrator, FakeIntegrator)
    assert len(remeasure_claims) == 1 and remeasure_claims[0] in verified_at_top
    assert integrator.verified == [response.claim_id]


def test_the_top_level_agrees_with_the_eval_service_on_ties(tmp_path: Path) -> None:
    """With two judges of equal cost and latency the runtime took the first and the
    ladder the last, so on_verified never fired (#56 R6)."""
    judges = (
        TOY_SOURCE.model_copy(update={"id": "judge_a"}),
        TOY_SOURCE.model_copy(update={"id": "judge_b"}),
    )
    clock = FakeClock()
    context, components = built_components(tmp_path, clock, judges)
    components, eval_service = with_real_eval(context, components)
    components.blackboard.subscribe(
        RunFanout(components=components, top_level=top_level_source(judges))
    )
    response = eval_service.request(
        EvalRequest(
            candidate_directory=write_candidate(tmp_path / "worker", WORKER, 2.0),
            predictions={judge.id: 2.0 for judge in judges},
            rationale="two judges, one top level",
        ),
        WORKER,
    )
    measure_everything(clock, eval_service, levels=2)
    (result,) = [
        event.data
        for event in events_on(components.blackboard)
        if isinstance(event.data, ResultReady)
    ]
    assert result.level == top_level_source(judges), "the ladder's last level"
    integrator = components.integrator
    assert isinstance(integrator, FakeIntegrator)
    assert integrator.verified == [response.claim_id]


@pytest.mark.parametrize("arm", ["B1", "S1", "S2"])
def test_the_compose_slot_gets_the_same_tools_in_every_arm(
    tmp_path: Path, arm: ArmName
) -> None:
    """The compose agent used the arm's tool server, so its eval_request carried the
    sync-point diff in S1 and S2 and not in B1 (#56 R5, D74)."""
    clock = FakeClock()
    run = build_herd(
        toy_problem(tmp_path),
        arm,
        MemoryAssembly(clock=clock, root=tmp_path),
        f"r-{arm}",
        root=tmp_path,
        worker_count=1,
        duration_seconds=60.0,
        clock=clock,
        random=random_for_tests(),
        runner=WaitingRunner(),
    ).prepare()
    components = run.components
    (compose,) = [slot for slot in run.supervisor.slots if slot.is_compose]
    assert compose.deps.tool_server is components.compose_tool_server
    assert compose.deps.tool_server is not components.tool_server
    assert isinstance(compose.deps.tool_server, FakeToolServer)
    tools = compose.deps.tool_server.tools
    assert isinstance(tools, HerdTools)
    assert tools.arm.arm == arm, "the recorder still attributes the run to its arm"
    assert tools.arm.diff_since == "off" and not tools.arm.failure_refresh
    tools.register_agent(COMPOSE_AGENT, tmp_path)
    (tmp_path / "composed").mkdir()
    reply = tools.eval_request(
        COMPOSE_AGENT, "composed", {TOY_SOURCE.id: 1.0}, "a and b", (), None, None
    )
    assert reply.diff is None, "no sync-point diff for compose, whatever the arm"
    assert isinstance(tools.eval_service, ScriptedEval)
    assert tools.eval_service.requests[-1].kind == "compose"
    run.supervisor.finish()


def test_judge_runs_count_only_the_runs_the_judge_made(tmp_path: Path) -> None:
    """judge_runs counted every eval-service claim_status event, so a judge cache hit
    and a dead end's confirmation each counted as a judge run."""
    clock = FakeClock()
    context, components = built_components(tmp_path, clock, arm="B1")
    components, eval_service = with_real_eval(context, components)
    fanout = RunFanout(components=components, top_level=TOY_SOURCE.id)
    components.blackboard.subscribe(fanout)
    for name, score, constraint_ok in (
        ("first", 2.0, True),
        ("repeat", 2.0, True),
        ("constraint", 2.0, False),
    ):
        response = eval_service.request(
            EvalRequest(
                candidate_directory=write_candidate(
                    tmp_path / name, WORKER, score, constraint_ok
                ),
                predictions={TOY_SOURCE.id: score},
                rationale=name,
            ),
            WORKER,
        )
        assert response.status == "queued", name
    measure_everything(clock, eval_service, levels=1)
    statuses = [
        event.to
        for event in events_on(components.blackboard)
        if event.type == "claim_status"
    ]
    assert statuses.count("confirmed") == 1, "the constraint dead end is confirmed"
    assert statuses.count(f"verified:{TOY_SOURCE.id}") == 2, "one is a cache hit"
    assert fanout.judge_runs == 2


def test_a_run_after_a_judge_failure_is_counted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A job the judge could not run leaves no result.json. Its hash must stay
    uncounted, or the run that does measure it is never counted (#214)."""
    clock = FakeClock()
    context, components = built_components(tmp_path, clock, arm="B1")
    components, eval_service = with_real_eval(context, components)
    fanout = RunFanout(components=components, top_level=TOY_SOURCE.id)
    components.blackboard.subscribe(fanout)
    request = EvalRequest(
        candidate_directory=write_candidate(tmp_path / "outage", WORKER, 2.0, True),
        predictions={TOY_SOURCE.id: 2.0},
        rationale="outage",
    )
    (judge,) = eval_service.ladder

    def unavailable(job_id: str) -> None:
        raise ValueError("the judge could not run")

    with monkeypatch.context() as outage:
        outage.setattr(judge, "poll", unavailable)
        assert eval_service.request(request, WORKER).status == "queued"
        measure_everything(clock, eval_service, levels=1)
    assert fanout.judge_runs == 0, "nothing was measured"

    # A judge that could not run has nothing in its cache to answer from.
    assert isinstance(judge, FakeSlowSource)
    judge.first_job_id_by_key.clear()
    assert eval_service.request(request, WORKER).status == "queued"
    measure_everything(clock, eval_service, levels=1)
    assert fanout.judge_runs == 1


def test_a_restarted_runtime_rebuilds_the_indexer(tmp_path: Path) -> None:
    """A fresh indexer only ever saw apply, so after a process restart every earlier
    claim was unknown and search and diffs started empty (D13)."""

    @dataclasses.dataclass
    class RestartedAssembly:
        """Builds a run whose blackboard already holds an earlier process's claim."""

        inner: MemoryAssembly

        def build(self, context: RunContext) -> RunComponents:
            components = self.inner.build(context)
            claim = Claim(
                id=EARLIER_CLAIM_ID,
                type="insight",
                status="proposed",
                approach=TOY_APPROACH,
                author=WORKER,
                evidence=(EvidenceRef(path="spec.md"),),
                body="written before the restart",
            )
            components.blackboard.write(
                WORKER,
                {f"claims/{WORKER}/{claim.id}.md": render_claim(claim).encode()},
                "earlier",
            )
            return components

    clock = FakeClock()
    problem = toy_problem(tmp_path)
    run = LocalHerd(
        context=RunContext(
            run_id="r-1",
            run_root=tmp_path / "r-1",
            arm=PRESETS["S2"],
            params=problem.params,
            problem=problem,
            clock=clock,
            random=random_for_tests(),
            duration_seconds=60.0,
        ),
        assembly=RestartedAssembly(inner=MemoryAssembly(clock=clock, root=tmp_path)),
        worker_count=1,
        runner=WaitingRunner(),
        poll_seconds=1.0,
    ).prepare()
    assert run.components.indexer.claim_state(EARLIER_CLAIM_ID).status == "proposed"
    run.supervisor.finish()


def test_b0_is_one_agent(tmp_path: Path) -> None:
    """D58: B0 is a single agent; a second worker would make it a sharing arm."""
    clock = FakeClock()
    for worker_count in (1, 2):
        herd = build_herd
        if worker_count == 1:
            run = herd(
                toy_problem(tmp_path, worker_count),
                "B0",
                MemoryAssembly(clock=clock, root=tmp_path),
                "r-B0",
                root=tmp_path,
                worker_count=worker_count,
                duration_seconds=60.0,
                clock=clock,
                random=random_for_tests(),
                runner=WaitingRunner(),
            ).prepare()
            pool = [slot for slot in run.supervisor.slots if not slot.is_compose]
            assert len(pool) == 1
            run.supervisor.finish()
        else:
            with pytest.raises(ValueError, match="one agent"):
                herd(
                    toy_problem(tmp_path, worker_count),
                    "B0",
                    MemoryAssembly(clock=clock, root=tmp_path),
                    "r-B0",
                    root=tmp_path,
                    worker_count=worker_count,
                    duration_seconds=60.0,
                    clock=clock,
                    random=random_for_tests(),
                    runner=WaitingRunner(),
                )


def test_the_demo_gives_the_same_deliverable_for_the_same_seed() -> None:
    """runtime.api.RunDemo raised NotSupportedError; the deliverable must also not
    be the empty baseline@0, which any seed would repeat trivially."""
    first, second = run_demo(7), run_demo(7)
    assert first.deliverable == second.deliverable
    assert first.deliverable.k >= 2, "wins stack onto the baseline"
    assert run_demo(8).deliverable.per_seed != first.deliverable.per_seed
