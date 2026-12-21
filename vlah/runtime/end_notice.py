"""Telling running sessions that the run is about to end (#201).

At the time limit the supervisor kills every session at once, and what a session
had not written to the blackboard is lost. So, some minutes before the limit, every
agent is shown one notice through the path that already shows interrupts: the
harness hook before a tool call, and the reply of a herd tool. The notice asks for
a claim now; it stops nothing.

The Router contract has no way to raise an interrupt from outside its rules, and
the tool server asks only the router. NoticeRouter stands in front of the run's
router: a rule's interrupt comes first, then the notice, once per agent. A notice
is never overdue, so the executor never restarts a session over it. It goes out
before the limit, inside the run's time, so the arms stay equal on time.
"""

import threading
from dataclasses import dataclass, field

from vlah.core.blackboard.api import MergedCommit
from vlah.core.router.api import Router
from vlah.core.types.ids import ActorId
from vlah.core.types.interrupts import Interrupt
from vlah.core.worker.start_pack import clock_time_text

# [proposed] in #201: the notice goes out this long before the limit, or at this
# fraction of a run too short for that (6 minutes before the end of 30).
END_NOTICE_SECONDS = 600.0
END_NOTICE_FRACTION = 0.2
# The router's rules are numbered from 1; the notice comes from no rule.
END_NOTICE_RULE = 0
SECONDS_PER_MINUTE = 60.0


def end_notice_lead_seconds(duration_seconds: float) -> float:
    """How long before the limit the notice goes out."""
    return min(END_NOTICE_SECONDS, duration_seconds * END_NOTICE_FRACTION)


def end_notice_reason(deadline_seconds: float, now_seconds: float) -> str:
    minutes_left = max(deadline_seconds - now_seconds, 0.0) / SECONDS_PER_MINUTE
    return (
        f"The run ends at {clock_time_text(deadline_seconds)}, about "
        f"{minutes_left:.0f} minutes from now. A session still running then is "
        "stopped without warning, and whatever it has not written to the "
        "blackboard is lost. Write a claim now with repo_write: what you found, "
        "your best numbers with how you got them, and the leads you did not "
        "finish. Then go on only with work that can finish before the end."
    )


@dataclass(frozen=True, kw_only=True)
class EndNotice:
    reason: str
    written_seconds: float


@dataclass(kw_only=True)
class NoticeRouter:
    """The run's router, plus one end-of-run notice per agent (core.router.api.Router)."""

    router: Router
    notice: EndNotice | None = None
    acknowledged: set[ActorId] = field(default_factory=set[ActorId])
    lock: threading.Lock = field(default_factory=threading.Lock)

    def post(self, deadline_seconds: float, now_seconds: float) -> bool:
        """Raise the notice for every agent; False when it was already raised."""
        with self.lock:
            if self.notice is not None:
                return False
            else:
                self.notice = EndNotice(
                    reason=end_notice_reason(deadline_seconds, now_seconds),
                    written_seconds=now_seconds,
                )
                return True

    def notice_for(self, agent: ActorId) -> Interrupt | None:
        with self.lock:
            if self.notice is None or agent in self.acknowledged:
                return None
            else:
                return Interrupt(
                    id=notice_id(agent),
                    agent=agent,
                    kind="hard",
                    rule=END_NOTICE_RULE,
                    reason=self.notice.reason,
                    written_ts=self.notice.written_seconds,
                )

    def on_commit(self, merged_commit: MergedCommit) -> tuple[Interrupt, ...]:
        return self.router.on_commit(merged_commit)

    def check(self, agent: ActorId) -> Interrupt | None:
        return self.router.check(agent) or self.notice_for(agent)

    def acknowledge(self, agent: ActorId, interrupt_id: str) -> None:
        if interrupt_id == notice_id(agent):
            with self.lock:
                self.acknowledged.add(agent)
        else:
            self.router.acknowledge(agent, interrupt_id)

    def overdue(self, now_seconds: float) -> tuple[Interrupt, ...]:
        return self.router.overdue(now_seconds)


def notice_id(agent: ActorId) -> str:
    return f"i-{agent}-run-end"
