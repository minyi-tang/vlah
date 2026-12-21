"""The boundary check reports an import that crosses a line AGENTS.md draws."""

from pathlib import Path

import pytest

from scripts.check_boundaries import find_violations

PACKAGES = (
    "vlah/core/queue/api.py",
    "vlah/core/queue/queue.py",
    "vlah/core/eval/api.py",
    "vlah/core/worker/loop.py",
    "vlah/adapters/executor/local/sessions.py",
    "vlah/adapters/executor/docker/executor.py",
    "vlah/adapters/harness/egress.py",
    "vlah/adapters/harness/copilot/harness.py",
    "vlah/adapters/harness/claude_code/harness.py",
    "vlah/tools/api.py",
    "vlah/tools/server.py",
    "vlah/runtime/herd.py",
    "testbed/integrator/core.py",
    "tests/unit/queue/test_queue.py",
)


@pytest.fixture
def repository(tmp_path: Path) -> Path:
    for path in PACKAGES:
        (tmp_path / path).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / path).touch()
    return tmp_path


def write_module(repository: Path, path: str, source: str) -> None:
    (repository / path).parent.mkdir(parents=True, exist_ok=True)
    (repository / path).write_text(source)


@pytest.mark.parametrize(
    ("path", "source", "reason"),
    [
        ("testbed/arms/runner.py", "import vlah.core.queue.api", "never imports vlah"),
        ("vlah/runtime/run.py", "from testbed.slow_eval import core", "over HTTP"),
        ("vlah/tools/server.py", "from tests.fixtures import herd", "its tests"),
        ("vlah/tools/server.py", "import vlah.cli", "only the command line"),
        (
            "vlah/tools/server.py",
            "from vlah.runtime.herd import Herd",
            "other way round",
        ),
        (
            "vlah/core/worker/start.py",
            "import vlah.adapters.store",
            "never on an adapter",
        ),
        ("vlah/core/queue/pool.py", "import openai", "no model calls"),
        ("vlah/core/eval/ladder.py", "import vlah.ports.model", "no model calls"),
        ("vlah/core/worker/start.py", "import time", "take a Clock"),
        ("vlah/core/eval/ladder.py", "import vlah.core.queue.queue", "queue.api"),
        # The name after import can be the module itself.
        ("vlah/core/eval/ladder.py", "from vlah.core.queue import queue", "queue.api"),
        ("vlah/core/eval/ladder.py", "from ..queue.queue import pop", "queue.api"),
        ("vlah/core/eval/ladder.py", "from ..queue import queue", "queue.api"),
        # The tools are a component too, though they live outside vlah/core/.
        ("vlah/core/worker/loop.py", "import vlah.tools.server", "vlah.tools.api"),
        # An import inside a function crosses the same line.
        (
            "vlah/tools/server.py",
            "def run():\n    import vlah.cli",
            "only the command line",
        ),
        (
            "vlah/adapters/harness/copilot/usage.py",
            "from vlah.adapters.harness.claude_code.harness import read_usage",
            "never imports its sibling",
        ),
        (
            "tests/unit/eval/test_eval.py",
            "from tests.unit.queue.test_queue import make_queue",
            "tests/fixtures/",
        ),
        (
            "tests/unit/queue/test_pool.py",
            "from . import test_queue",
            "tests/fixtures/",
        ),
    ],
)
def test_an_import_across_a_boundary_is_reported(
    repository: Path, path: str, source: str, reason: str
) -> None:
    write_module(repository, path, source)
    (violation,) = find_violations(repository, {})
    assert violation.startswith(f"{path}:")
    assert reason in violation


@pytest.mark.parametrize(
    ("path", "source"),
    [
        ("vlah/core/eval/ladder.py", "from vlah.core.queue import api"),
        ("vlah/core/eval/ladder.py", "from vlah.core.queue.api import TaskQueue"),
        ("vlah/core/queue/pool.py", "from vlah.core.queue.queue import claim_order"),
        ("vlah/core/queue/pool.py", "from .queue import claim_order"),
        ("vlah/runtime/run.py", "from vlah.core.queue.queue import KeyValueTaskQueue"),
        ("vlah/core/worker/loop.py", "from vlah.tools.api import ToolServer"),
        ("vlah/tools/recording.py", "from vlah.tools.server import McpToolServer"),
        ("vlah/runtime/demo.py", "from vlah.tools.server import McpToolServer"),
        # A component without an api.py has no inside to protect.
        ("vlah/adapters/harness/hook.py", "from vlah.core.worker.loop import run"),
        ("vlah/core/integrator/merge.py", "from testbed.integrator.core import merge"),
        ("vlah/core/types/clock.py", "import time"),
        ("vlah/adapters/executor/docker/wait.py", "import time"),
        (
            "vlah/adapters/executor/docker/run.py",
            "from vlah.adapters.executor.local.sessions import Session",
        ),
        (
            "vlah/adapters/harness/copilot/usage.py",
            "from vlah.adapters.harness.egress import hosts",
        ),
        (
            "tests/unit/eval/test_eval.py",
            "from testbed.arms import runner\nimport vlah.cli",
        ),
    ],
)
def test_an_import_inside_the_boundaries_passes(
    repository: Path, path: str, source: str
) -> None:
    write_module(repository, path, source)
    assert find_violations(repository, {}) == []


def test_an_exception_lets_one_import_through_until_nothing_needs_it(
    repository: Path,
) -> None:
    path = "vlah/core/worker/start.py"
    exceptions = {(path, "vlah.adapters.store"): "it builds the store"}
    write_module(repository, path, "import vlah.adapters.store")
    assert find_violations(repository, exceptions) == []
    write_module(repository, path, "")
    (violation,) = find_violations(repository, exceptions)
    assert "remove its entry" in violation
