"""Sessions are told the run is about to end, once each, before the limit (#201)."""

import dataclasses
from pathlib import Path

import pytest

from tests.fixtures.runtime import (
    MemoryAssembly,
    WaitingRunner,
    random_for_tests,
    result_ready_event,
    toy_problem,
)
from vlah.core.types.clock import FakeClock
from vlah.core.types.ids import ActorId
from vlah.core.types.params import Params
from vlah.core.types.tasks import Task
from vlah.runtime.end_notice import (
    END_NOTICE_RULE,
    NoticeRouter,
    end_notice_lead_seconds,
)
from vlah.runtime.herd import HerdRun, build_herd

pytestmark = pytest.mark.runtime

WORKER = ActorId("worker-01")
OTHER = ActorId("worker-02")
HALF_HOUR_SECONDS = 1800.0
DAY_SECONDS = 86400.0


def prepared_run(
    tmp_path: Path, duration_seconds: float
) -> tuple[HerdRun, NoticeRouter]:
    """A run whose router can show the notice, as the local assembly builds it."""
    clock = FakeClock()
    run = build_herd(
        toy_problem(tmp_path),
        "S2",
        MemoryAssembly(clock=clock, root=tmp_path, use_real_router=True),
        "r-1",
        root=tmp_path,
        worker_count=2,
        duration_seconds=duration_seconds,
        clock=clock,
        random=random_for_tests(),
        runner=WaitingRunner(),
    ).prepare()
    notices = NoticeRouter(router=run.components.router)
    run.supervisor.components = dataclasses.replace(run.components, end_notices=notices)
    return run, notices


def test_the_notice_goes_out_ten_minutes_before_the_end_or_a_fifth_of_a_short_run() -> (
    None
):
    assert end_notice_lead_seconds(DAY_SECONDS) == 600.0
    assert end_notice_lead_seconds(HALF_HOUR_SECONDS) == 360.0


def test_every_agent_is_shown_the_notice_once_before_the_limit(tmp_path: Path) -> None:
    run, notices = prepared_run(tmp_path, HALF_HOUR_SECONDS)
    try:
        run.supervisor.tick(HALF_HOUR_SECONDS - 361.0)
        assert notices.check(WORKER) is None, "too early"
        run.supervisor.tick(HALF_HOUR_SECONDS - 360.0)
        notice = notices.check(WORKER)
        assert notice is not None and notice.rule == END_NOTICE_RULE
        assert "The run ends at 1970-01-01 00:30:00 UTC" in notice.reason
        assert "about 6 minutes from now" in notice.reason
        assert "repo_write" in notice.reason
        assert not run.supervisor.is_stopping, "the notice stops nothing"

        notices.acknowledge(WORKER, notice.id)
        run.supervisor.tick(HALF_HOUR_SECONDS - 100.0)
        assert notices.check(WORKER) is None, "shown once, not at every tick"
        other = notices.check(OTHER)
        assert other is not None and other.id != notice.id
        assert "about 6 minutes" in other.reason, "the text is the one first raised"
    finally:
        run.supervisor.finish()


def test_a_notice_is_never_overdue_and_a_rule_interrupt_comes_first(
    tmp_path: Path,
) -> None:
    """An unread notice must not get a session restarted: only rules are overdue."""
    run, notices = prepared_run(tmp_path, DAY_SECONDS)
    try:
        run.supervisor.tick(DAY_SECONDS - 600.0)
        notice = notices.check(WORKER)
        assert notice is not None and notice.rule == END_NOTICE_RULE
        timeout_seconds = Params().interrupt_ack_timeout_seconds
        assert notices.overdue(DAY_SECONDS - 600.0 + timeout_seconds + 1.0) == ()

        run.components.leases.acquire(
            WORKER,
            Task(
                id="t-1", approach="a-01", kind="advance", goal="g", created_by="queue"
            ),
            "handle-1",
        )
        run.components.blackboard.write(
            ActorId("eval_service"),
            {"events/eval_service/00001.json": result_ready_event(WORKER).encode()},
            "result",
        )
        from_rule = notices.check(WORKER)
        assert from_rule is not None and from_rule.rule == 1
        notices.acknowledge(WORKER, from_rule.id)
        after = notices.check(WORKER)
        assert after is not None and after.id == notice.id, "the notice still waits"
    finally:
        run.supervisor.finish()


def test_a_run_without_a_notice_router_ticks_as_before(tmp_path: Path) -> None:
    clock = FakeClock()
    run = build_herd(
        toy_problem(tmp_path),
        "S2",
        MemoryAssembly(clock=clock, root=tmp_path),
        "r-1",
        root=tmp_path,
        worker_count=1,
        duration_seconds=HALF_HOUR_SECONDS,
        clock=clock,
        random=random_for_tests(),
        runner=WaitingRunner(),
    ).prepare()
    try:
        assert run.components.end_notices is None
        run.supervisor.tick(HALF_HOUR_SECONDS - 1.0)
        assert not run.supervisor.is_stopping
    finally:
        run.supervisor.finish()
