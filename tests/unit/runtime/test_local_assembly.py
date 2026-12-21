"""The composition root over the real adapters, built from the prompt-optimization example."""

import dataclasses
import json
import shlex
import socket
import subprocess
import sys
import time
from pathlib import Path
from random import Random

import pytest
import yaml

from tests.fixtures.docker import FakeDockerClient
from tests.fixtures.runtime import toy_problem
from vlah.adapters.executor.docker.executor import ContainerResources, DockerExecutor
from vlah.adapters.executor.local.executor import LocalExecutor
from vlah.adapters.executor.local.passthrough import PassthroughSandbox
from vlah.adapters.executor.sandbox.api import WrappedCommand
from vlah.adapters.executor.sandbox.sandbox import ProcessSandbox
from vlah.adapters.harness.claude_code.harness import ClaudeCodeHarness
from vlah.adapters.harness.scripted.harness import ScriptedWorkerHarness
from vlah.adapters.store.redis.store import RedisKeyValueStore
from vlah.arms.config import PRESETS
from vlah.core.eval.api import EvalRequest
from vlah.core.integrator.service import HerdIntegrator
from vlah.core.problem.api import AdapterChoice, Problem
from vlah.core.problem.loader import load_problem
from vlah.core.types.candidates import CandidateManifest
from vlah.core.types.clock import FakeClock
from vlah.core.types.events import ResultReady
from vlah.core.types.ids import ActorId
from vlah.core.types.params import EgressPolicy
from vlah.core.types.tasks import Task
from vlah.runtime.assembly import RunContext
from vlah.runtime.command import RunRequest, run_problem
from vlah.runtime.driver import RunHeldError
from vlah.runtime.local_assembly import (
    LocalAssembly,
    export_baseline,
    key_value_store,
    worker_harness,
)
from vlah.runtime.map_scripts import NOT_RUN_OUTPUT, SandboxedScriptRunner
from vlah.runtime.stack import Check, RunCommand

pytestmark = pytest.mark.runtime

REPO_ROOT = Path(__file__).resolve().parents[3]
SETUP = REPO_ROOT / "examples" / "prompt_optimization" / "setup.py"
BASELINE_DAILY_SCORE = 0.125
# What a tick that asked the judge for baseline@0 again would wait.
SLOW_BASELINE_SECONDS = 5
RESULT_WAIT_SECONDS = 20.0


def example_problem(tmp_path: Path) -> Path:
    destination = tmp_path / "prompt-opt"
    subprocess.run([sys.executable, str(SETUP), str(destination)], check=True)
    return destination


def test_the_example_problem_loads_and_its_target_exports(tmp_path: Path) -> None:
    root = example_problem(tmp_path)
    problem = load_problem(root)
    assert problem.status == "aligned"
    assert [source.id for source in problem.sources] == ["rubric"]
    assert set(problem.params.slots_per_approach) == {"a-01", "a-02", "a-03", "a-04"}
    assert "private/judge.py" not in problem.public_files.files
    assert "herd.yaml" not in problem.public_files.files
    baseline = export_baseline(root / "target", "main", tmp_path / "baseline0")
    assert sorted(path.name for path in baseline.iterdir()) == ["prompt.md"]


def run_context(problem: Problem, run_root: Path) -> RunContext:
    return RunContext(
        run_id="r-1",
        run_root=run_root,
        arm=PRESETS["S2"],
        params=problem.params,
        problem=problem,
        clock=FakeClock(),
        random=Random(0),
        duration_seconds=60.0,
    )


@pytest.mark.parametrize("scripted", [False, True], ids=["copilot", "scripted"])
def test_the_local_assembly_builds_every_real_component(
    tmp_path: Path, scripted: bool
) -> None:
    root = example_problem(tmp_path)
    problem = load_problem(root)
    if scripted:
        problem = dataclasses.replace(
            problem,
            herd_config=problem.herd_config.model_copy(
                update={
                    "harness": AdapterChoice(
                        kind="scripted", settings={"script": "sleep"}
                    )
                }
            ),
        )
    context = run_context(problem, root / ".herd" / "runs" / "r-1")
    assembly = LocalAssembly(allow_unenforced_egress=True, executor_poll_seconds=0.5)
    components = assembly.build(context)
    try:
        assert components.blackboard.list_paths("spec.md", None) == ("spec.md",)
        assert "herd.yaml" not in components.blackboard.list_paths("", None)
        integrator = components.integrator
        assert isinstance(integrator, HerdIntegrator)
        assert integrator.calibration.score == BASELINE_DAILY_SCORE
        assert integrator.calibration.audit_per_seed is not None
        assert isinstance(integrator.script_runner, SandboxedScriptRunner)
        assert integrator.current().k == 0
        assert (context.run_root / "baseline0" / "prompt.md").exists()
        assert components.target_repository == str(root / "target")
        if scripted:
            assert isinstance(components.harness, ScriptedWorkerHarness)
            assert components.harness.config.source_ids == ("rubric",)
            assert components.harness.config.script == "sleep"
        executor = assembly.parts[0].executor
        assert isinstance(executor, LocalExecutor)
        assert executor.sandbox_root == root / ".herd" / "sandboxes" / "r-1"
        assert not executor.sandbox_root.is_relative_to(context.run_root)
        assert isinstance(executor.sandbox, ProcessSandbox)
        protected = executor.sandbox.protected_directories
        assert context.run_root in protected and root / "private" in protected
        assert root / "target" in protected and root / "herd.yaml" in protected
        for written_by_workers in (executor.sandbox_root, executor.log_root):
            assert not any(
                written_by_workers.is_relative_to(directory) for directory in protected
            ), f"a worker must be able to write {written_by_workers}"
        assert executor.log_root == root / ".herd" / "logs" / "r-1"
        for served in assembly.parts[0].tool_servers:
            with socket.create_connection((served.server.host, served.server.port), 2):
                pass
        assert components.tool_server is not components.compose_tool_server
        assert components.eval_service is integrator.eval_service
    finally:
        assembly.close()


def test_a_rebuilt_run_keeps_its_store_and_its_calibration(tmp_path: Path) -> None:
    """The store lived in the process and baseline@0 was measured at every start, so
    a resumed run lost its queue and spent two judge runs (#120). The second build's
    judge fails, so only a calibration read back lets it build."""
    root = example_problem(tmp_path)
    problem = load_problem(root)
    context = run_context(problem, root / ".herd" / "runs" / "r-1")
    first_assembly = LocalAssembly(allow_unenforced_egress=True)
    try:
        first = first_assembly.build(context)
        first.task_queue.put(
            Task(
                id="t-kept",
                approach="a-01",
                kind="advance",
                goal="g",
                created_by="queue",
            )
        )
        assert isinstance(first.integrator, HerdIntegrator)
        calibration = first.integrator.calibration
    finally:
        first_assembly.close()
    broken_judges = {
        source_id: judge.model_copy(update={"command": "exit 1"})
        for source_id, judge in problem.herd_config.judges.items()
    }
    broken_problem = dataclasses.replace(
        problem,
        herd_config=problem.herd_config.model_copy(update={"judges": broken_judges}),
    )
    second_assembly = LocalAssembly(allow_unenforced_egress=True)
    try:
        second = second_assembly.build(
            dataclasses.replace(context, problem=broken_problem)
        )
        assert isinstance(second.integrator, HerdIntegrator)
        assert second.integrator.calibration == calibration
        kept = second.task_queue.claim_task(ActorId("worker-01"))
        assert kept is not None and kept.id == "t-kept"
        assert (context.run_root / "state.sqlite").is_file()
    finally:
        second_assembly.close()


def test_a_slow_judge_does_not_hold_up_a_tick_for_baseline_zero(tmp_path: Path) -> None:
    """The first result to need pairing made the eval client score baseline@0 again,
    on the supervisor's thread; behind a judge that queues its runs the loop stood
    still for eight minutes (#196). Once this run is built its judge records any run
    on baseline@0 and then sleeps, so only ticks that never ask for one pair the
    result without leaving the record."""
    root = example_problem(tmp_path)
    problem = load_problem(root)
    run_is_built = tmp_path / "run-is-built"
    baseline_scored_again = tmp_path / "baseline-scored-again"
    slow_judges = {
        source_id: judge.model_copy(
            update={
                "command": (
                    f'if [ "$VLAH_CANDIDATE_HASH" = baseline ] '
                    f"&& [ -e {shlex.quote(str(run_is_built))} ]; then "
                    f"touch {shlex.quote(str(baseline_scored_again))}; "
                    f"sleep {SLOW_BASELINE_SECONDS}; fi; {judge.command}"
                )
            }
        )
        for source_id, judge in problem.herd_config.judges.items()
    }
    context = run_context(
        dataclasses.replace(
            problem,
            herd_config=problem.herd_config.model_copy(update={"judges": slow_judges}),
        ),
        root / ".herd" / "runs" / "r-1",
    )
    candidate = tmp_path / "candidate"
    candidate.mkdir()
    (candidate / "prompt.md").write_text(
        (root / "target" / "prompt.md").read_text(encoding="utf-8")
        + "\nApologize, then offer a refund.\n",
        encoding="utf-8",
    )
    manifest = CandidateManifest(
        kind="artifact",
        target="baseline@0",
        approach="a-01",
        author=ActorId("worker-01"),
        created_at=0.0,
    )
    (candidate / "manifest.yaml").write_text(
        yaml.safe_dump(manifest.model_dump(mode="json")), encoding="utf-8"
    )
    assembly = LocalAssembly(allow_unenforced_egress=True)
    try:
        components = assembly.build(context)
        assert isinstance(components.integrator, HerdIntegrator)
        calibration = components.integrator.calibration
        run_is_built.touch()
        response = components.eval_service.request(
            EvalRequest(
                candidate_directory=candidate,
                predictions={"rubric": BASELINE_DAILY_SCORE},
                rationale="worker-01 adds one line to the prompt",
            ),
            ActorId("worker-01"),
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
        assert results, "the judge never scored the candidate"
        paired = results[0].paired
        assert paired is not None and paired.n_items == len(calibration.per_seed)
        assert not baseline_scored_again.exists()
    finally:
        assembly.close()


def test_a_new_run_refuses_keys_an_earlier_run_left_under_its_id(
    tmp_path: Path,
) -> None:
    """Redis on the stack kept the queue and follow-ups of an earlier run with the same
    id; the new run started on top of them and never ran its own follow-ups (#174)."""
    root = example_problem(tmp_path)
    problem = load_problem(root)
    context = run_context(problem, root / ".herd" / "runs" / "r-1")
    context.run_root.mkdir(parents=True)
    key_value_store(problem.herd_config, context).set("followup/6", b"t-00017", None)
    assembly = LocalAssembly(allow_unenforced_egress=True)
    try:
        with pytest.raises(
            ValueError, match="already holds 1 key.*stack down --run r-1"
        ):
            assembly.build(context)
    finally:
        assembly.close()


def test_herd_yaml_can_keep_the_run_state_in_redis(tmp_path: Path) -> None:
    problem = toy_problem(tmp_path)
    herd_config = problem.herd_config.model_copy(
        update={
            "stores": {
                "key_value": AdapterChoice(
                    kind="redis", settings={"url": "redis://redis.example:6390/2"}
                )
            }
        }
    )
    context = run_context(problem, tmp_path / "r-1")
    store = key_value_store(herd_config, context)
    assert isinstance(store, RedisKeyValueStore)
    connection = store.client.connection_pool.connection_kwargs
    assert (connection["host"], connection["port"], connection["db"]) == (
        "redis.example",
        6390,
        2,
    )
    assert store.namespace == context.run_id


def test_run_neither_reuses_a_run_id_nor_resumes_a_missing_run(tmp_path: Path) -> None:
    root = example_problem(tmp_path)
    runs_root = tmp_path / "runs"
    with pytest.raises(ValueError, match="no run r-missing to resume"):
        run_problem(
            RunRequest(
                problem_root=root,
                arm="S2",
                worker_count=1,
                duration_hours=0.01,
                run_id="r-missing",
                runs_root=runs_root,
                is_resume=True,
            )
        )
    (runs_root / "r-taken").mkdir(parents=True)
    with pytest.raises(ValueError, match="--resume r-taken"):
        run_problem(
            RunRequest(
                problem_root=root,
                arm="S2",
                worker_count=1,
                duration_hours=0.01,
                run_id="r-taken",
                runs_root=runs_root,
            )
        )


def test_the_stack_preflight_counts_the_memory_herd_yaml_gives_each_worker(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A 12-worker run with 1g containers was refused for needing 24 GiB: the
    pre-flight assumed 2g a worker whatever herd.yaml said."""
    root = example_problem(tmp_path)
    herd_path = root / "herd.yaml"
    config = yaml.safe_load(herd_path.read_text(encoding="utf-8"))
    config["executor"]["settings"]["resources"] = {"cpus": 1, "memory": "1g"}
    herd_path.write_text(yaml.safe_dump(config), encoding="utf-8")
    seen: list[tuple[int, str]] = []

    def failing_check(
        run: RunCommand, *, image: str, worker_count: int, memory_text: str
    ) -> list[Check]:
        seen.append((worker_count, memory_text))
        return [Check(name="docker", passed=False, detail="stopped by the test")]

    monkeypatch.setattr("vlah.runtime.command.check_stack", failing_check)
    with pytest.raises(ValueError, match="the stack is not ready"):
        run_problem(
            RunRequest(
                problem_root=root,
                arm="S2",
                worker_count=12,
                duration_hours=0.01,
                runs_root=tmp_path / "runs",
                stack="docker",
            )
        )
    assert seen == [(12, "1g")]


def test_run_refuses_an_unsigned_problem_or_one_without_slots(tmp_path: Path) -> None:
    root = example_problem(tmp_path)
    (root / "charter" / "status.md").write_text("draft\n", encoding="utf-8")
    with pytest.raises(ValueError, match="sign the charter"):
        run_problem(
            RunRequest(problem_root=root, arm="S2", worker_count=1, duration_hours=0.01)
        )
    (root / "charter" / "status.md").write_text("aligned\n", encoding="utf-8")
    (root / "charter" / "params.yaml").write_text("{}\n", encoding="utf-8")
    with pytest.raises(ValueError, match="slots_per_approach"):
        run_problem(
            RunRequest(problem_root=root, arm="S2", worker_count=1, duration_hours=0.01)
        )


def test_the_example_can_run_claude_code_workers_and_a_model_graded_judge(
    tmp_path: Path,
) -> None:
    destination = tmp_path / "prompt-opt-claude"
    subprocess.run(
        [
            sys.executable,
            str(SETUP),
            str(destination),
            "--judge",
            "llm",
            "--harness",
            "claude_code",
            "--claude-command",
            "/opt/gateway/claude-ghcp",
            "--claude-bin",
            "/opt/claude",
            "--model-api-url",
            "http://127.0.0.1:4000",
            "--effort",
            "low",
            "--slots",
            "2",
        ],
        check=True,
    )
    problem = load_problem(destination)
    assert problem.params.slots_per_approach == {
        "a-01": 2,
        "a-02": 2,
        "a-03": 2,
        "a-04": 2,
    }
    judge = problem.herd_config.judges["rubric"].command
    assert judge is not None and "private/llm_judge.py" in judge
    assert (destination / "private" / "llm_judge.py").is_file()
    harness = worker_harness(problem.herd_config, problem.params, ("rubric",))
    assert isinstance(harness, ClaudeCodeHarness)
    assert harness.config.claude_command == ("/opt/gateway/claude-ghcp",)
    assert harness.config.environment == {"CLAUDE_BIN": "/opt/claude"}
    assert harness.config.model == "claude-opus-5-5"
    assert harness.config.effort == "low"
    assert harness.config.model_api_urls == ("http://127.0.0.1:4000",)


def test_the_model_graded_judge_fails_a_long_prompt_without_calling_a_model(
    tmp_path: Path,
) -> None:
    candidate = tmp_path / "candidate"
    candidate.mkdir()
    (candidate / "prompt.md").write_text("word " * 400, encoding="utf-8")
    judge = REPO_ROOT / "examples" / "prompt_optimization" / "judge" / "llm_judge.py"
    completed = subprocess.run(
        [sys.executable, str(judge), str(candidate), "--dataset", "dev"],
        env={"PATH": "/usr/bin:/bin", "VLAH_JUDGE_BASE_URL": "http://127.0.0.1:1"},
        capture_output=True,
        text=True,
        check=True,
    )
    result = json.loads(completed.stdout.splitlines()[-1])
    assert result["constraint_ok"] is False and result["score"] == 0.0
    assert result["words"] == 400 and len(result["per_seed"]) == 8


def test_the_assembly_builds_a_docker_executor_from_herd_yaml(tmp_path: Path) -> None:
    """executor.kind docker: one container per session, the tool servers reachable
    from containers, and the hook's Python the image's (#128)."""
    root = example_problem(tmp_path)
    wrapper = tmp_path / "gateway" / "claude-ghcp"
    wrapper.parent.mkdir()
    wrapper.write_text("#!/bin/sh\n", encoding="utf-8")
    herd_path = root / "herd.yaml"
    config: object = yaml.safe_load(herd_path.read_text(encoding="utf-8"))
    assert isinstance(config, dict)
    config["executor"] = {
        "kind": "docker",
        "settings": {
            "target_repository": str(root / "target"),
            "target_ref": "main",
            "image": "vlah-worker:test",
            "resources": {"cpus": 1, "memory": "1g"},
            "mounts_read_only": {str(wrapper): "/opt/gateway/claude-ghcp"},
        },
    }
    config["harness"] = {"kind": "claude_code", "settings": {}}
    herd_path.write_text(yaml.safe_dump(config), encoding="utf-8")
    problem = load_problem(root)
    context = RunContext(
        run_id="r-2",
        run_root=root / ".herd" / "runs" / "r-2",
        arm=PRESETS["S2"],
        params=problem.params,
        problem=problem,
        clock=FakeClock(),
        random=Random(0),
        duration_seconds=60.0,
    )
    assembly = LocalAssembly(docker=FakeDockerClient(), executor_poll_seconds=0.5)
    components = assembly.build(context)
    try:
        executor = assembly.parts[0].executor
        assert isinstance(executor, DockerExecutor)
        assert executor.image == "vlah-worker:test"
        assert executor.resources == ContainerResources(cpus=1.0, memory="1g")
        assert [mount.destination for mount in executor.mounts_read_only] == [
            "/opt/gateway/claude-ghcp"
        ]
        assert executor.sandbox_root == root / ".herd" / "sandboxes" / "r-2"
        for served in assembly.parts[0].tool_servers:
            assert served.server.host == "host.docker.internal", "the containers' name"
            with socket.create_connection(("127.0.0.1", served.server.port), 2):
                pass
        harness = components.harness
        assert isinstance(harness, ClaudeCodeHarness)
        assert harness.config.python_executable == "python", "the image's"
    finally:
        assembly.close()


def test_a_second_driver_of_the_same_run_is_refused_until_the_first_closes(
    tmp_path: Path,
) -> None:
    """With a TTL the assembly takes the run's driver lock before anything else, so
    two control planes cannot assign sequence numbers to one run (D56, #130)."""
    root = example_problem(tmp_path)
    problem = load_problem(root)
    context = RunContext(
        run_id="r-locked",
        run_root=root / ".herd" / "runs" / "r-locked",
        arm=PRESETS["S2"],
        params=problem.params,
        problem=problem,
        clock=FakeClock(),
        random=Random(0),
        duration_seconds=60.0,
    )
    first = LocalAssembly(driver_lock_ttl_seconds=100.0, executor_poll_seconds=0.5)
    first.build(context)
    second = LocalAssembly(driver_lock_ttl_seconds=100.0, executor_poll_seconds=0.5)
    try:
        with pytest.raises(RunHeldError, match="r-locked is driven by"):
            second.build(context)
        assert second.parts == [], "a refused build starts nothing"
    finally:
        first.close()
    second.build(context)
    try:
        assert second.parts[0].driver_lock is not None
        assert second.parts[0].driver_lock.is_held
    finally:
        second.close()


class RefusingSandbox(PassthroughSandbox):
    def wrap(
        self,
        agent: ActorId,
        argv: tuple[str, ...],
        env: dict[str, str],
        policy: EgressPolicy,
    ) -> WrappedCommand:
        raise RuntimeError("no OS-level egress enforcement on this platform")


def test_a_map_script_sees_none_of_the_drivers_environment_and_never_runs_unsandboxed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A worker's map script ran as the driver and printed the testbed's system key
    into its output on the blackboard."""
    monkeypatch.setenv("TB_SYSTEM_KEY", "operator-secret")
    baseline = tmp_path / "baseline"
    baseline.mkdir()
    (baseline / "params.yaml").write_text("weight: 1\n")
    script = tmp_path / "measure.py"
    script.write_text(
        "import os, pathlib, sys\n"
        "baseline = pathlib.Path(sys.argv[1])\n"
        "print(os.environ.get('TB_SYSTEM_KEY'), sorted(path.name for path in baseline.iterdir()))\n"
        "(baseline / 'written').touch()\n"
    )
    runner = SandboxedScriptRunner(
        sandbox=PassthroughSandbox(), scratch_root=tmp_path / "scratch"
    )
    assert runner(script, baseline).strip() == "None ['params.yaml']"
    assert not (baseline / "written").exists(), "the script got a copy"
    assert list((tmp_path / "scratch").iterdir()) == []
    refused = SandboxedScriptRunner(
        sandbox=RefusingSandbox(), scratch_root=tmp_path / "scratch"
    )
    assert refused(script, baseline) == NOT_RUN_OUTPUT
