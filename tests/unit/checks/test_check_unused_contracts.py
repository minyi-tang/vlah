"""The unused contract check reports what no production code reads, and nothing else."""

from pathlib import Path

import pytest

from scripts.check_unused_contracts import find_violations

CONTRACT_PATH = "vlah/ports/harness.py"
CONTRACT = "class Harness:\n    def export_state(self) -> bytes: ...\n"
REPORT = f"{CONTRACT_PATH}:2: nothing in production uses Harness.export_state"


def write_module(repository: Path, path: str, source: str) -> None:
    (repository / path).parent.mkdir(parents=True, exist_ok=True)
    (repository / path).write_text(source, encoding="utf-8")


@pytest.mark.parametrize(
    ("path", "source", "name"),
    [
        ("vlah/arms/config.py", "class Arm:\n    fork: bool", "Arm.fork"),
        ("vlah/core/types/params.py", "class Limits:\n    days: float", "Limits.days"),
        ("vlah/core/types/sources.py", "class Judge:\n    trust: float", "Judge.trust"),
        (
            "vlah/adapters/harness/copilot/harness.py",
            "class CopilotConfig:\n    model: str",
            "CopilotConfig.model",
        ),
        (CONTRACT_PATH, CONTRACT, "Harness.export_state"),
        (
            "vlah/core/eval/api.py",
            "class EvalService:\n    async def tick(self) -> None: ...",
            "EvalService.tick",
        ),
        # What a constructor sets on another object is no field of its own class.
        (
            "vlah/ports/errors.py",
            "class BusyError(Exception):\n"
            "    def __init__(self, job): job.is_late = True; self.retry_at = 1",
            "BusyError.retry_at",
        ),
        # A field that is annotated and set is still one field.
        (
            "vlah/ports/errors.py",
            "class BusyError(Exception):\n"
            "    retry_at: float\n"
            "    def __init__(self):\n"
            "        self.retry_at = 1",
            "BusyError.retry_at",
        ),
    ],
)
def test_an_unused_setting_or_contract_member_is_reported(
    tmp_path: Path, path: str, source: str, name: str
) -> None:
    write_module(tmp_path, path, source)
    assert find_violations(tmp_path, {}) == [
        f"{path}:2: nothing in production uses {name}"
    ]


@pytest.mark.parametrize(
    ("path", "source"),
    [
        ("tests/unit/harness/test_harness.py", "harness.export_state()"),
        ("vlah/testing/conformance.py", "harness.export_state()"),
        ("vlah/adapters/memory/harness.py", "harness.export_state()"),
        # An implementation of the method, and a wrapper that passes the call on.
        # Neither class is a contract, so its own members are not reported either.
        (
            "vlah/adapters/harness/copilot/harness.py",
            "class CopilotHarness:\n    def export_state(self):\n        return b''",
        ),
        (
            "vlah/observatory/harness.py",
            "class ObservedHarness:\n"
            "    def export_state(self):\n"
            "        return self.harness.export_state()",
        ),
        # A value that is only ever set.
        ("vlah/runtime/run.py", "HarnessState(export_state=b'')"),
        ("vlah/runtime/run.py", "state.export_state = b''"),
    ],
)
def test_code_that_connects_nothing_does_not_hide_an_unused_member(
    tmp_path: Path, path: str, source: str
) -> None:
    write_module(tmp_path, CONTRACT_PATH, CONTRACT)
    write_module(tmp_path, path, source)
    assert find_violations(tmp_path, {}) == [REPORT]


@pytest.mark.parametrize(
    ("path", "source"),
    [
        ("vlah/runtime/run.py", "harness.export_state()"),
        # A function is no wrapper: its callers name it without the harness.
        (
            "vlah/runtime/run.py",
            "def export_state(harness):\n    return harness.export_state()",
        ),
        # Another member of the same contract can be the one that uses it.
        (
            CONTRACT_PATH,
            f"{CONTRACT}    def __call__(self) -> bytes:\n"
            "        return self.export_state()",
        ),
    ],
)
def test_a_use_in_production_passes(tmp_path: Path, path: str, source: str) -> None:
    write_module(tmp_path, CONTRACT_PATH, CONTRACT)
    write_module(tmp_path, path, source)
    assert find_violations(tmp_path, {}) == []


def test_an_exception_lets_a_member_stay_unused_until_nothing_needs_it(
    tmp_path: Path,
) -> None:
    exceptions = {"Harness.export_state": "planned: checkpoints"}
    write_module(tmp_path, CONTRACT_PATH, CONTRACT)
    assert find_violations(tmp_path, exceptions) == []
    write_module(tmp_path, "vlah/runtime/run.py", "harness.export_state()")
    (used,) = find_violations(tmp_path, exceptions)
    assert "remove its entry" in used
    write_module(tmp_path, "vlah/runtime/run.py", "")
    write_module(tmp_path, CONTRACT_PATH, "")
    (gone,) = find_violations(tmp_path, exceptions)
    assert "remove its entry" in gone
