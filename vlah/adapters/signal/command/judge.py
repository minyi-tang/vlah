"""The command judge: a SignalSource that runs a shell command on a candidate.

The command from herd.yaml runs with the candidate's payload directory as its
working directory and these placeholders and variables filled in:

    {candidate_dir} / VLAH_CANDIDATE_DIR   the payload directory
    {problem_root}  / VLAH_PROBLEM_ROOT    the problem folder (judge scripts, data)
    {dataset}       / VLAH_DATASET         dev, audit or judge (D72)
    {baseline}      / VLAH_BASELINE        the baseline id the candidate targets
    VLAH_CANDIDATE_HASH, VLAH_SOURCE, VLAH_ACTOR

It prints one JSON object as its last line of output: {"score": 0.63} at least,
with "per_seed": [...] when it scores several items or seeds (the paired
comparison and the Integrator's remeasure need them), "n", "ci",
"constraint_ok": false when a hard constraint is broken, and anything else under
"extra". A non-zero exit or unparsable output is a void run (score null).

Each run happens on its own thread, so submit returns at once and poll answers
when the command has finished. A repeat of a candidate on the same dataset is
answered from the first run and marked is_cached (TB section 11.3), so the eval
client charges nothing for it; after a void run, a repeat runs the command again.

At most the declaration's concurrency commands run at a time; without one there
is no limit. A run that has to wait for a slot goes by who asked for it: the
herd's own runs through measure_directory (calibration, the sealed verdict), then
audit runs, then daily runs, and in order of arrival among equals. The timeout
covers the command's own run, not the wait.
"""

import logging
import os
import shlex
import subprocess
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, JsonValue

from vlah.core.blackboard.api import Blackboard
from vlah.core.types.baseline import BaselineRecord
from vlah.core.types.clock import Clock
from vlah.core.types.ids import ActorId
from vlah.core.types.sources import ScoreResult, SourceDecl
from vlah.ports.signal_source import CandidateRef, Dataset

logger = logging.getLogger(__name__)

BASELINE_ZERO = "baseline@0"
DEFAULT_TIMEOUT_SECONDS = 3600.0
OUTPUT_TAIL_CHARACTERS = 2000

RunTurn = Literal["direct", "audit", "daily"]
# A spot check gates the merges before it and the verdict gates the end of the
# run, so neither waits behind the workers' daily runs.
TURN_ORDER: dict[RunTurn, int] = {"direct": 0, "audit": 1, "daily": 2}


class JudgeOutput(BaseModel):
    """The JSON line a command judge prints; unknown fields are kept under extra."""

    model_config = ConfigDict(extra="allow", frozen=True)

    score: float | None
    per_seed: tuple[float, ...] = ()
    n: int | None = None
    ci: tuple[float, float] | None = None
    constraint_ok: bool | None = None

    def as_score(self) -> ScoreResult:
        per_seed = (
            self.per_seed
            if self.per_seed
            else (() if self.score is None else (self.score,))
        )
        extra: dict[str, JsonValue] = {
            str(key): value for key, value in (self.model_extra or {}).items()
        }
        return ScoreResult(
            value=self.score,
            n=self.n if self.n is not None else max(1, len(per_seed)),
            ci=self.ci,
            per_seed=per_seed,
            constraint_ok=self.constraint_ok,
            extra=extra,
        )


def void_score(reason: str) -> ScoreResult:
    return ScoreResult(value=None, n=1, extra={"error": reason})


def parse_judge_output(stdout: str) -> ScoreResult:
    """The last non-empty line of stdout is the judge's JSON."""
    lines = [line for line in stdout.splitlines() if line.strip()]
    if not lines:
        return void_score("the judge printed nothing")
    else:
        try:
            return JudgeOutput.model_validate_json(lines[-1]).as_score()
        except ValueError as error:
            return void_score(f"the judge's last line is not a score: {error}")


@dataclass(frozen=True, kw_only=True)
class JudgeRun:
    """What one command run was asked to score."""

    candidate_directory: Path
    candidate_hash: str
    actor: ActorId
    baseline: str
    dataset: Dataset


@dataclass(frozen=True, order=True, kw_only=True)
class SlotTicket:
    """A run's place among the waiting runs: by turn, then by arrival."""

    turn_order: int
    arrival_number: int


@dataclass(kw_only=True)
class RunSlots:
    """How many commands one judge runs at a time; a limit of None is no limit."""

    limit: int | None
    running_count: int = 0
    arrival_count: int = 0
    waiting: list[SlotTicket] = field(default_factory=list[SlotTicket])
    condition: threading.Condition = field(default_factory=threading.Condition)

    def enter(self, turn: RunTurn) -> SlotTicket:
        """Take a place among the waiting runs, on the caller's thread: arrival
        is the order of the calls, not of the threads that run the commands."""
        with self.condition:
            self.arrival_count += 1
            ticket = SlotTicket(
                turn_order=TURN_ORDER[turn], arrival_number=self.arrival_count
            )
            self.waiting.append(ticket)
            return ticket

    def wait_for(self, ticket: SlotTicket) -> None:
        """Block until a slot is free and no waiting run goes before this one."""
        with self.condition:
            while self.limit is not None and (
                self.running_count >= self.limit or min(self.waiting) != ticket
            ):
                self.condition.wait()
            self.waiting.remove(ticket)
            self.running_count += 1
            # With a second slot free, the next run in line can start as well.
            self.condition.notify_all()

    def leave(self) -> None:
        with self.condition:
            self.running_count -= 1
            self.condition.notify_all()


@dataclass(kw_only=True)
class CommandJudge:
    """SignalSource over a shell command (quickstart section 4)."""

    source_declaration: SourceDecl
    command: str
    problem_root: Path
    clock: Clock
    environment: dict[str, str] = field(default_factory=dict[str, str])
    timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS
    log_directory: Path | None = None
    results: dict[str, ScoreResult] = field(default_factory=dict[str, ScoreResult])
    # The job that ran each candidate on each dataset; a void run does not count.
    first_job_by_key: dict[tuple[str, Dataset], str] = field(
        default_factory=dict[tuple[str, Dataset], str]
    )
    # A repeat's job, to the first job whose result answers it.
    repeat_of: dict[str, str] = field(default_factory=dict[str, str])
    lock: threading.Lock = field(default_factory=threading.Lock)
    job_count: int = 0
    slots: RunSlots = field(init=False)

    def __post_init__(self) -> None:
        self.slots = RunSlots(limit=self.source_declaration.concurrency)

    @property
    def declaration(self) -> SourceDecl:
        return self.source_declaration

    def shell_command(self, run: JudgeRun) -> str:
        return self.command.format(
            candidate_dir=shlex.quote(str(run.candidate_directory)),
            problem_root=shlex.quote(str(self.problem_root)),
            dataset=run.dataset,
            baseline=run.baseline,
        )

    def run_environment(self, run: JudgeRun) -> dict[str, str]:
        return {
            **os.environ,
            **self.environment,
            "VLAH_CANDIDATE_DIR": str(run.candidate_directory),
            "VLAH_PROBLEM_ROOT": str(self.problem_root),
            "VLAH_DATASET": run.dataset,
            "VLAH_BASELINE": run.baseline,
            "VLAH_CANDIDATE_HASH": run.candidate_hash,
            "VLAH_SOURCE": self.source_declaration.id,
            "VLAH_ACTOR": run.actor,
        }

    def measure(self, run: JudgeRun) -> ScoreResult:
        """Run the command to its end and parse its score; never raises."""
        try:
            completed = subprocess.run(
                self.shell_command(run),
                shell=True,
                cwd=run.candidate_directory,
                env=self.run_environment(run),
                capture_output=True,
                text=True,
                timeout=self.timeout_seconds,
                check=False,
            )
        except subprocess.TimeoutExpired:
            return void_score(f"the judge ran past {self.timeout_seconds:g} s")
        except OSError as error:
            return void_score(f"the judge could not start: {error}")
        self.log(run, completed.stdout, completed.stderr)
        if completed.returncode != 0:
            return void_score(
                f"the judge exited with {completed.returncode}: "
                f"{completed.stderr[-OUTPUT_TAIL_CHARACTERS:]}"
            )
        else:
            return parse_judge_output(completed.stdout)

    def measure_in_turn(self, run: JudgeRun, ticket: SlotTicket) -> ScoreResult:
        """Wait for the run's slot, then run the command; the timeout starts then."""
        self.slots.wait_for(ticket)
        try:
            return self.measure(run)
        finally:
            self.slots.leave()

    def log(self, run: JudgeRun, stdout: str, stderr: str) -> None:
        if self.log_directory is None:
            return
        else:
            self.log_directory.mkdir(parents=True, exist_ok=True)
            name = (
                f"{self.source_declaration.id}-{run.dataset}-{run.candidate_hash[:12]}"
            )
            (self.log_directory / f"{name}.out").write_text(stdout, encoding="utf-8")
            (self.log_directory / f"{name}.err").write_text(stderr, encoding="utf-8")

    def measure_directory(
        self, directory: Path, dataset: Dataset, baseline: str = BASELINE_ZERO
    ) -> ScoreResult:
        """Score a directory for the herd itself, ahead of every submitted run:
        the baseline's calibration and the sealed verdict. Blocks until scored."""
        return self.measure_in_turn(
            JudgeRun(
                candidate_directory=directory,
                candidate_hash="baseline",
                actor=ActorId("integrator"),
                baseline=baseline,
                dataset=dataset,
            ),
            self.slots.enter("direct"),
        )

    def submit(
        self, candidate: CandidateRef, actor: ActorId, baseline: str, dataset: Dataset
    ) -> str:
        """Run the command; a repeat waits for the first run, unless that one was void."""
        with self.lock:
            self.job_count += 1
            job_id = f"{self.source_declaration.id}-{self.job_count:05d}"
            key = (candidate.candidate_hash, dataset)
            first_job_id = self.first_job_by_key.get(key)
            first_result = (
                self.results.get(first_job_id) if first_job_id is not None else None
            )
            is_repeat = first_job_id is not None and (
                first_result is None or first_result.value is not None
            )
            if is_repeat and first_job_id is not None:
                self.repeat_of[job_id] = first_job_id
            else:
                self.first_job_by_key[key] = job_id
        if is_repeat:
            return job_id
        else:
            run = JudgeRun(
                candidate_directory=candidate.payload_directory,
                candidate_hash=candidate.candidate_hash,
                actor=actor,
                baseline=baseline,
                dataset=dataset,
            )
            ticket = self.slots.enter("audit" if dataset == "audit" else "daily")
            thread = threading.Thread(
                target=self.run_job,
                args=(job_id, run, ticket),
                name=job_id,
                daemon=True,
            )
            thread.start()
            return job_id

    def run_job(self, job_id: str, run: JudgeRun, ticket: SlotTicket) -> None:
        result = self.measure_in_turn(run, ticket)
        with self.lock:
            self.results[job_id] = result
        logger.info(
            f"{self.source_declaration.id} scored {run.candidate_hash[:12]} on "
            f"{run.dataset}: {result.value}"
        )

    def poll(self, job_id: str) -> ScoreResult | None:
        with self.lock:
            own = self.results.get(job_id)
            first_job_id = self.repeat_of.get(job_id)
            first = self.results.get(first_job_id) if first_job_id is not None else None
        if own is not None:
            return own
        elif first is not None:
            return first.model_copy(update={"is_cached": True})
        else:
            return None


@dataclass(kw_only=True)
class CommandBaselineScores:
    """baseline@0 measured once per source and dataset; later baselines from their records."""

    judges: dict[str, CommandJudge]
    baseline_directory: Path
    blackboard: Blackboard
    measured: dict[tuple[str, Dataset], tuple[float, ...] | None] = field(
        default_factory=dict[tuple[str, Dataset], tuple[float, ...] | None]
    )
    lock: threading.Lock = field(default_factory=threading.Lock)

    def baseline_zero(
        self, source_id: str, dataset: Dataset
    ) -> tuple[float, ...] | None:
        key = (source_id, dataset)
        with self.lock:
            if key in self.measured:
                return self.measured[key]
            else:
                pass
            result = self.judges[source_id].measure_directory(
                self.baseline_directory, dataset
            )
            per_seed = result.per_seed if result.value is not None else None
            if per_seed is None:
                logger.error(
                    f"{source_id} could not score baseline@0 on {dataset}: "
                    f"{result.extra.get('error')}"
                )
            else:
                pass
            self.measured[key] = per_seed
            return per_seed

    def __call__(
        self, source_id: str, baseline: str, dataset: Dataset
    ) -> tuple[float, ...] | None:
        if baseline == BASELINE_ZERO:
            return self.baseline_zero(source_id, dataset)
        elif dataset != "dev":
            return None
        else:
            record_path = f"baseline/{baseline.removeprefix('baseline@')}.json"
            if not self.blackboard.list_paths(record_path, None):
                return None
            else:
                record = BaselineRecord.model_validate_json(
                    self.blackboard.read(record_path, None)
                )
                return record.per_seed or None
