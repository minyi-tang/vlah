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
"extra".

Every run ends with an outcome, kept under extra["outcome"] (#212). The herd
needs only three kinds, and the judge names the rest:

    measured                the command printed a score
    any name of the judge's the candidate's doing: the judge prints "outcome"
                            beside "score": null, for example build_failed or
                            lint_failed, with the reason under "error". The names
                            are the judge's own; none is fixed here. A non-zero
                            exit that names none is run_failed
    timeout                 the command ran past the timeout
    infrastructure_error    the judge's doing: it says so itself, or the command
                            could not start (the shell's 126 or 127 included),
                            exited with 75 (EX_TEMPFAIL), or exited with 0 and
                            no score

A run that ends without a score is a void run (score null), and its reason starts
with the outcome. An infrastructure error is not the candidate's: the command is
run again, MAX_RUN_ATTEMPTS times in all with a doubling wait between, and if it
still fails poll raises JudgeUnavailableError, which the eval client reads as a
judge failure: the claim keeps its status and the worker may submit again. No
other outcome is run again.

Whatever the judge prints under "report" is for the workers, with a score or
without one: any JSON, such as a row per test case, token counts or a build log.
The eval client writes it into the candidate's result.json, where a worker reads
it. Nothing else the judge prints is shown to workers, so a judge decides what of
its hidden material a report gives away.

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
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal, Protocol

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

# The outcomes the herd acts on. Any other name is the judge's own, for a run the
# candidate failed, and is passed on to the worker as it is.
MEASURED = "measured"
RUN_FAILED = "run_failed"
TIMEOUT = "timeout"
INFRASTRUCTURE_ERROR = "infrastructure_error"
OUTCOME_KEY = "outcome"
REPORT_KEY = "report"
# EX_TEMPFAIL of sysexits.h: the judge says the failure is its own and may pass.
TRANSIENT_EXIT_CODE = 75
# What the shell exits with when it cannot run the command: found but not
# executable, and not found. The judge did not run, so nothing is the candidate's.
NOT_EXECUTABLE_EXIT_CODE = 126
NOT_FOUND_EXIT_CODE = 127
JUDGE_FAILURE_EXIT_CODES = (
    TRANSIENT_EXIT_CODE,
    NOT_EXECUTABLE_EXIT_CODE,
    NOT_FOUND_EXIT_CODE,
)
# [proposed] in #212: an infrastructure error gets this many runs in all, with
# RETRY_BASE_SECONDS, then twice that, between them.
MAX_RUN_ATTEMPTS = 3
RETRY_BASE_SECONDS = 30.0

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
    # Why there is no score, in the judge's own words; see the module docstring.
    outcome: str | None = None

    def as_score(self) -> ScoreResult:
        per_seed = (
            self.per_seed
            if self.per_seed
            else (() if self.score is None else (self.score,))
        )
        extra: dict[str, JsonValue] = {
            str(key): value for key, value in (self.model_extra or {}).items()
        }
        outcome = self.outcome or (RUN_FAILED if self.score is None else MEASURED)
        extra[OUTCOME_KEY] = outcome
        if self.score is None:
            said = extra.get("error") or extra.get("reasons") or "no reason given"
            extra["error"] = f"{outcome}: {said}"
        else:
            pass
        return ScoreResult(
            value=self.score,
            n=self.n if self.n is not None else max(1, len(per_seed)),
            ci=self.ci,
            per_seed=per_seed,
            constraint_ok=self.constraint_ok,
            extra=extra,
        )


class JudgeUnavailableError(ValueError):
    """The judge could not score the candidate, and not because of the candidate.

    A ValueError, which the eval client reads as a judge failure for good: the
    claim keeps its status and the hash is released (core.eval.ladder).
    """


def void_score(outcome: str, reason: str) -> ScoreResult:
    return ScoreResult(
        value=None, n=1, extra={OUTCOME_KEY: outcome, "error": f"{outcome}: {reason}"}
    )


def outcome_of(result: ScoreResult) -> str:
    """How the run that gave this result ended, in the herd's or the judge's name."""
    outcome = result.extra.get(OUTCOME_KEY)
    if isinstance(outcome, str) and outcome:
        return outcome
    else:
        return RUN_FAILED if result.value is None else MEASURED


def last_line(stdout: str) -> str | None:
    lines = [line for line in stdout.splitlines() if line.strip()]
    return lines[-1] if lines else None


def parse_judge_output(stdout: str) -> ScoreResult:
    """The last non-empty line of stdout is the judge's JSON.

    A command that exits with 0 and leaves no score has failed as a judge, whatever
    the candidate did: an infrastructure error.
    """
    line = last_line(stdout)
    if line is None:
        return void_score(INFRASTRUCTURE_ERROR, "the judge printed nothing")
    else:
        try:
            return JudgeOutput.model_validate_json(line).as_score()
        except ValueError as error:
            return void_score(
                INFRASTRUCTURE_ERROR,
                f"the judge's last line is not a score: {error}",
            )


def named_output(stdout: str) -> JudgeOutput | None:
    """What a failed command said on its last line, when that line is the judge's JSON."""
    line = last_line(stdout)
    try:
        return None if line is None else JudgeOutput.model_validate_json(line)
    except ValueError:
        return None


def parse_failed_output(returncode: int, stdout: str, stderr: str) -> ScoreResult:
    """A non-zero exit: the outcome the judge named on its last line, else run_failed.

    The report and the reason on that line are kept either way. An exit code that
    says the judge itself did not run is an infrastructure error, whatever else
    was printed.
    """
    exited = f"the judge exited with {returncode}: {stderr[-OUTPUT_TAIL_CHARACTERS:]}"
    named = named_output(stdout)
    if returncode in JUDGE_FAILURE_EXIT_CODES:
        return void_score(INFRASTRUCTURE_ERROR, exited)
    elif named is None:
        return void_score(RUN_FAILED, exited)
    else:
        outcome = RUN_FAILED if named.outcome in (None, MEASURED) else named.outcome
        try:
            # A failed command has no score, whatever its last line says.
            result = named.model_copy(
                update={
                    "score": None,
                    "per_seed": (),
                    "n": None,
                    "ci": None,
                    "outcome": outcome,
                }
            ).as_score()
        except ValueError:
            return void_score(RUN_FAILED, exited)
        said = named.model_extra or {}
        if said.get("error") or said.get("reasons"):
            return result
        else:
            return result.model_copy(
                update={"extra": {**result.extra, "error": f"{outcome}: {exited}"}}
            )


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


class RetryWait(Protocol):
    def __call__(self, seconds: float, /) -> None:
        """Let this much time pass before the command runs again."""
        ...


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
    # How the judge waits between two runs of one command; tests pass their own.
    wait: RetryWait = time.sleep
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
            return void_score(TIMEOUT, f"the judge ran past {self.timeout_seconds:g} s")
        except OSError as error:
            return void_score(
                INFRASTRUCTURE_ERROR, f"the judge could not start: {error}"
            )
        self.log(run, completed.stdout, completed.stderr)
        if completed.returncode != 0:
            return parse_failed_output(
                completed.returncode, completed.stdout, completed.stderr
            )
        else:
            return parse_judge_output(completed.stdout)

    def measure_in_turn(
        self, run: JudgeRun, ticket: SlotTicket, turn: RunTurn
    ) -> ScoreResult:
        """Wait for the run's slot, then run the command; the timeout starts then.

        After an infrastructure error the command is run again, MAX_RUN_ATTEMPTS
        times in all. The slot is given up for the wait, and the run takes a new
        place among the waiting runs of its turn.
        """
        result = self.measure_once(run, ticket)
        for attempt in range(1, MAX_RUN_ATTEMPTS):
            if outcome_of(result) != INFRASTRUCTURE_ERROR:
                break
            else:
                wait_seconds = RETRY_BASE_SECONDS * 2 ** (attempt - 1)
                logger.warning(
                    f"{self.source_declaration.id} could not score "
                    f"{run.candidate_hash[:12]} on {run.dataset} (run {attempt} of "
                    f"{MAX_RUN_ATTEMPTS}): {result.extra.get('error')}; running it "
                    f"again in {wait_seconds:g} s"
                )
                self.wait(wait_seconds)
                result = self.measure_once(run, self.slots.enter(turn))
        return result

    def measure_once(self, run: JudgeRun, ticket: SlotTicket) -> ScoreResult:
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
        the baseline's calibration and the sealed verdict. Blocks until scored.

        Never raises: a judge that stayed unavailable gives a void score whose
        outcome is infrastructure_error."""
        return self.measure_in_turn(
            JudgeRun(
                candidate_directory=directory,
                candidate_hash="baseline",
                actor=ActorId("integrator"),
                baseline=baseline,
                dataset=dataset,
            ),
            self.slots.enter("direct"),
            "direct",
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
            turn: RunTurn = "audit" if dataset == "audit" else "daily"
            ticket = self.slots.enter(turn)
            thread = threading.Thread(
                target=self.run_job,
                args=(job_id, run, ticket, turn),
                name=job_id,
                daemon=True,
            )
            thread.start()
            return job_id

    def run_job(
        self, job_id: str, run: JudgeRun, ticket: SlotTicket, turn: RunTurn
    ) -> None:
        result = self.measure_in_turn(run, ticket, turn)
        with self.lock:
            self.results[job_id] = result
        logger.info(
            f"{self.source_declaration.id} scored {run.candidate_hash[:12]} on "
            f"{run.dataset}: {result.value}"
        )

    def poll(self, job_id: str) -> ScoreResult | None:
        """The score once the command has finished, else None.

        Raises JudgeUnavailableError when every run ended in an infrastructure
        error: that says nothing about the candidate, so it is not a void run.
        """
        with self.lock:
            own = self.results.get(job_id)
            first_job_id = self.repeat_of.get(job_id)
            first = self.results.get(first_job_id) if first_job_id is not None else None
        answer = own if own is not None else first
        if answer is None:
            return None
        elif outcome_of(answer) == INFRASTRUCTURE_ERROR:
            raise JudgeUnavailableError(
                f"{self.source_declaration.id} could not score the candidate in "
                f"{MAX_RUN_ATTEMPTS} runs: {answer.extra.get('error')}"
            )
        elif own is not None:
            return own
        else:
            return answer.model_copy(update={"is_cached": True})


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
