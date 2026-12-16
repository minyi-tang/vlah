"""A run with the recorder attached: vlah run uses it unless told --no-ui.

The recorder only reads: the blackboard and the Indexer through their public
interfaces, and the Executor port through a wrapper that forwards every call.
A recording that cannot be written is logged; it never changes the run's result.
"""

import logging
import threading
from collections.abc import Iterator
from dataclasses import dataclass, field, replace
from pathlib import Path

import yaml

from vlah.core.types.events import Event
from vlah.observatory.executor import ObservedExecutor
from vlah.observatory.recording import TraceRecorder
from vlah.runtime.api import Report, RunStatus
from vlah.runtime.assembly import Assembly, RunComponents, RunContext
from vlah.runtime.compose import COMPOSE_AGENT
from vlah.runtime.herd import HerdRun, LocalHerd
from vlah.runtime.status import read_status

logger = logging.getLogger(__name__)


@dataclass
class RecordingAssembly:
    assembly: Assembly
    recorders: dict[str, TraceRecorder] = field(default_factory=dict)

    def build(self, context: RunContext) -> RunComponents:
        components = self.assembly.build(context)
        recorder = TraceRecorder(
            components.blackboard,
            components.indexer,
            context.clock,
            name=context.run_id,
            provenance=f"Observed VLAH run {context.run_id}: public snapshot, merged artifacts, and executor lifecycle observations. Positions are illustrative.",
        )
        self.recorders[context.run_id] = recorder
        return replace(
            components, executor=ObservedExecutor(components.executor, recorder)
        )


@dataclass
class RecordedRun:
    run: HerdRun
    recorder: TraceRecorder

    @property
    def context(self) -> RunContext:
        return self.run.context

    def events(self) -> Iterator[Event]:
        return self.run.events()

    def status(self) -> RunStatus:
        status = self.run.status()
        try:
            self.recorder.record_status(status)
            if self.run.status_path.is_file():
                self.recorder.record_status_file(read_status(self.run.status_path))
            else:
                pass
        except (OSError, TypeError, ValueError):
            logger.exception(
                "could not publish RunStatus; the runtime result is unchanged"
            )
        return status

    def watch(self) -> None:
        """Record the status after every supervisor poll, until the run has stopped.

        It publishes each time, so a quiet run's recording still moves with the clock.
        """
        while not self.run.wait(self.run.poll_seconds):
            self.status()
            try:
                with self.recorder.lock:
                    self.recorder.publish()
            except (OSError, TypeError, ValueError):
                logger.exception(
                    "could not publish the recording; the runtime is unchanged"
                )

    def record_finished(self) -> None:
        self.status()
        try:
            self.report()
        except RuntimeError as error:
            with self.recorder.lock:
                self.recorder.report_error = str(error)
        else:
            pass
        try:
            self.recorder.stop()
        except (OSError, TypeError, ValueError):
            logger.exception(
                "could not publish the final recording; the runtime has stopped"
            )

    def stop(self) -> None:
        self.run.stop()
        self.record_finished()

    def report(self) -> Report:
        report = self.run.report()
        try:
            self.recorder.record_report(report)
        except (OSError, TypeError, ValueError):
            logger.exception(
                "could not publish Report; the runtime result is unchanged"
            )
        return report

    def wait(self, timeout_seconds: float | None) -> bool:
        finished = self.run.wait(timeout_seconds)
        if finished:
            self.record_finished()
        else:
            pass
        return finished


def start_recorded(herd: LocalHerd, output_path: Path) -> RecordedRun:
    """Start the herd with its recorder attached; a recorder that cannot attach is
    logged and the run starts all the same."""
    if not isinstance(herd.assembly, RecordingAssembly):
        raise ValueError("Build this herd with RecordingAssembly before starting it.")
    else:
        run = herd.prepare()
        recorder = herd.assembly.recorders[run.context.run_id]
        try:
            recorder.start(
                output_path,
                tuple(slot.agent for slot in run.supervisor.slots),
                COMPOSE_AGENT,
            )
        except (OSError, ValueError, RuntimeError, yaml.YAMLError):
            logger.exception(
                f"could not start recording to {output_path}; the run starts "
                "without a recording"
            )
        run.thread.start()
        observed = RecordedRun(run, recorder)
        observed.status()
        threading.Thread(
            target=observed.watch,
            name=f"observatory-{run.context.run_id}",
            daemon=True,
        ).start()
        return observed
