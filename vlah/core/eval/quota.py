"""Judge quota, counted by the eval client and nobody else (v2.2 D40, D74; TB section 11.8.1).

Four budgets:
- each level's daily runs (budget.per_day);
- each worker's daily runs at the cheaper levels (t1_per_worker_per_day);
- the Integrator's own quota, a total and a per-hour cap, spent by its remeasures
  and by compose candidates, which are its work too (D74);
- the spot checks' audit-set measurements, capped per run (holdout_run_cap, D72)
  and outside the Integrator's slots, so a spot check never stalls integration.

A submission is charged when it is sent, so the slot is held while the judge works,
and refunded when the judge reports it answered from its cache (TB section 11.3).
"""

from dataclasses import dataclass, field
from typing import Literal

from vlah.core.types.clock import Clock
from vlah.core.types.ids import ActorId
from vlah.core.types.params import Params
from vlah.core.types.sources import SourceDecl
from vlah.ports.signal_source import Dataset

DAY_SECONDS = 86400.0
HOUR_SECONDS = 3600.0

RequestKind = Literal["worker", "remeasure", "compose"]


@dataclass(kw_only=True)
class QuotaTracker:
    clock: Clock
    params: Params
    top_level_id: str
    runs_by_level: dict[str, list[float]] = field(
        default_factory=dict[str, list[float]]
    )
    cheap_runs_by_worker: dict[ActorId, list[float]] = field(
        default_factory=dict[ActorId, list[float]]
    )
    integrator_runs: list[float] = field(default_factory=list[float])
    audit_runs: list[float] = field(default_factory=list[float])

    def count_since(self, run_times: list[float], window_seconds: float) -> int:
        now_seconds = self.clock.now_seconds()
        return sum(
            1 for run_time in run_times if run_time > now_seconds - window_seconds
        )

    def allows(
        self,
        kind: RequestKind,
        caller: ActorId,
        level: SourceDecl,
        dataset: Dataset = "dev",
    ) -> bool:
        if dataset == "audit":
            return len(self.audit_runs) < self.params.holdout_run_cap
        elif kind in ("remeasure", "compose"):
            return (
                len(self.integrator_runs) < self.params.quota_integrator_total
                and self.count_since(self.integrator_runs, HOUR_SECONDS)
                < self.params.quota_integrator_per_hour
            )
        elif self.count_since(self.runs_by_level.get(level.id, []), DAY_SECONDS) >= (
            level.budget.per_day
        ):
            return False
        elif level.id != self.top_level_id:
            return (
                self.count_since(self.cheap_runs_by_worker.get(caller, []), DAY_SECONDS)
                < self.params.t1_per_worker_per_day
            )
        else:
            return True

    def run_lists(
        self, kind: RequestKind, caller: ActorId, level_id: str, dataset: Dataset
    ) -> list[list[float]]:
        if dataset == "audit":
            return [self.audit_runs]
        elif kind in ("remeasure", "compose"):
            return [self.integrator_runs]
        elif level_id != self.top_level_id:
            return [
                self.runs_by_level.setdefault(level_id, []),
                self.cheap_runs_by_worker.setdefault(caller, []),
            ]
        else:
            return [self.runs_by_level.setdefault(level_id, [])]

    def record(
        self,
        kind: RequestKind,
        caller: ActorId,
        level_id: str,
        submitted_at_seconds: float,
        dataset: Dataset = "dev",
    ) -> None:
        for run_times in self.run_lists(kind, caller, level_id, dataset):
            run_times.append(submitted_at_seconds)

    def refund(
        self,
        kind: RequestKind,
        caller: ActorId,
        level_id: str,
        submitted_at_seconds: float,
        dataset: Dataset = "dev",
    ) -> None:
        """Give back a submission the judge answered from its cache, or could not
        measure at all."""
        for run_times in self.run_lists(kind, caller, level_id, dataset):
            run_times.remove(submitted_at_seconds)
