#!/usr/bin/env python3
"""Check that at least one CI job runs every test in tests/.

A job runs a test when one of its pytest commands selects the test and the job does not
expect to skip it. The skips a job expects are in its EXPECTED_SKIPS, each by the reason
on the skip marker. tests/conftest.py fails any other skip while the job runs. A test
that no job can run is listed in RUN_BY_NO_JOB. The check does not see that an if:
condition switches a job off. That is left to the reviewer.

It needs the project's environment:

    uv run python -m scripts.check_tests_run_in_ci
"""

import contextlib
import io
import multiprocessing
import os
import shlex
import sys
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
from itertools import repeat
from pathlib import Path

import pytest
import yaml

REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
# release.yml runs tests too, but only for a release tag, so it does not count.
WORKFLOWS = (".github/workflows/ci.yml", ".github/workflows/nightly-kind.yml")
# All of tests/, without the filters that the pytest settings apply by default.
SELECT_EVERY_TEST = ["tests", "-o", "addopts=--import-mode=importlib"]
# With one of these flags pytest ends without running a test.
RUNS_NO_TEST = {"--collect-only", "--co", "--setup-only", "--setup-plan"}
EXPECTED_SKIPS_VARIABLE = "EXPECTED_SKIPS"
NO_SKIP_EXPECTED = "none"

HIDDEN_MATERIAL = "needs the hidden testbed material, which is never committed (#10)"
MODEL_SESSION = "starts a real model session"
# An entry is one test, or a file for all of its tests.
RUN_BY_NO_JOB = {
    "tests/testbed/test_fast_tier.py::"
    "test_fast_on_problem_a_matches_the_local_fast_tier_without_mechanisms": HIDDEN_MATERIAL,
    "tests/testbed/test_precheck_sched.py": HIDDEN_MATERIAL,
    "tests/testbed/test_sched.py::test_probes_reference_and_baseline": HIDDEN_MATERIAL,
    "tests/unit/harness/test_copilot_end_to_end.py": MODEL_SESSION,
    "tests/unit/harness/test_prompt_conformance_live.py": MODEL_SESSION,
}


@dataclass(frozen=True, kw_only=True)
class PytestCommand:
    """One pytest command of a CI job. The statement is the job's EXPECTED_SKIPS."""

    job: str
    arguments: list[str]
    statement: str


class SelectionRecorder:
    """A pytest plugin that keeps the selected tests, each with its skip reasons."""

    def __init__(self) -> None:
        self.selection: dict[str, frozenset[str]] = {}

    def pytest_collection_finish(self, session: pytest.Session) -> None:
        self.selection = {
            item.nodeid: declared_skip_reasons(item) for item in session.items
        }


def declared_skip_reasons(item: pytest.Item) -> frozenset[str]:
    """The reasons on a test's skip markers, whether or not they apply on this machine."""
    return frozenset(
        marker.kwargs["reason"]
        for marker in item.iter_markers()
        if marker.name in ("skip", "skipif") and "reason" in marker.kwargs
    )


def read_expected_skips(statement: str) -> dict[str, str]:
    """Read EXPECTED_SKIPS: the word none, or a line "reason: why" for each skip."""
    try:
        expected_skips = yaml.safe_load(statement)
    except yaml.YAMLError as error:
        raise ValueError(f"{EXPECTED_SKIPS_VARIABLE} is not YAML: {error}") from error
    if expected_skips == NO_SKIP_EXPECTED:
        return {}
    elif isinstance(expected_skips, dict) and all(
        isinstance(text, str) and text
        for text in (*expected_skips.keys(), *expected_skips.values())
    ):
        return expected_skips
    else:
        raise ValueError(
            f"{EXPECTED_SKIPS_VARIABLE} has to be {NO_SKIP_EXPECTED}, or a line "
            f'"reason: why" for each skip, not {statement!r}'
        )


def starts_pytest(words: list[str]) -> bool:
    """Whether the command is "uv run pytest ..." or "<python> -m pytest ..."."""
    return words[:3] == ["uv", "run", "pytest"] or words[1:3] == ["-m", "pytest"]


def read_pytest_commands(workflow: str) -> list[PytestCommand]:
    """Find the pytest commands in the text of a workflow file."""
    commands: list[PytestCommand] = []
    definition = yaml.safe_load(workflow)
    for job_name, job in definition["jobs"].items():
        for step in job.get("steps", []):
            environment = {
                **definition.get("env", {}),
                **job.get("env", {}),
                **step.get("env", {}),
            }
            # pytest itself puts these in front of the arguments of the command.
            addopts = shlex.split(environment.get("PYTEST_ADDOPTS", ""))
            for line in step.get("run", "").replace("\\\n", " ").splitlines():
                words = shlex.split(line, comments=True) if "pytest" in line else []
                arguments = [*addopts, *words[3:]]
                if starts_pytest(words) and RUNS_NO_TEST.isdisjoint(arguments):
                    commands.append(
                        PytestCommand(
                            job=job_name,
                            arguments=arguments,
                            statement=environment.get(EXPECTED_SKIPS_VARIABLE, ""),
                        )
                    )
                elif "pytest" in words:
                    raise ValueError(
                        f"job {job_name}: this may not run any tests: {line.strip()}. "
                        "Start it with uv run pytest or python -m pytest, without "
                        f"{', '.join(sorted(RUNS_NO_TEST))}."
                    )
                else:
                    pass
    return commands


def select_tests(
    repository_root: Path, arguments: list[str]
) -> dict[str, frozenset[str]]:
    """The tests that pytest selects with these arguments, each with its skip reasons."""
    os.chdir(repository_root)
    # The arguments hold what the workflow sets. This is from the caller's shell.
    os.environ.pop("PYTEST_ADDOPTS", None)
    # A skipped file hides its tests, so tests/conftest.py has to fail it here too.
    os.environ[EXPECTED_SKIPS_VARIABLE] = NO_SKIP_EXPECTED
    recorder = SelectionRecorder()
    output = io.StringIO()
    with contextlib.redirect_stdout(output):
        exit_code = pytest.main(
            [*arguments, "--collect-only", "-qq", "--no-cov"], plugins=[recorder]
        )
    if exit_code == pytest.ExitCode.OK:
        return recorder.selection
    else:
        raise RuntimeError(
            f"Collecting the tests of pytest {shlex.join(arguments)} ended with "
            f"{pytest.ExitCode(exit_code).name}:\n{output.getvalue()}"
        )


def is_listed(test: str, entry: str) -> bool:
    return test == entry or test.startswith((f"{entry}::", f"{entry}["))


def find_problems(repository_root: Path, run_by_no_job: dict[str, str]) -> list[str]:
    """Name every test that no job runs, and every statement or entry that is wrong."""
    problems: list[str] = []
    commands = [
        command
        for path in WORKFLOWS
        for command in read_pytest_commands((repository_root / path).read_text("utf-8"))
    ]
    expected_skips: list[dict[str, str]] = []
    for command in commands:
        try:
            expected_skips.append(read_expected_skips(command.statement))
        except ValueError as error:
            problems.append(f"job {command.job}: {error}")
            expected_skips.append({})
    # Collecting imports the whole repository, so it happens in a process of its own.
    # One process does it all, because only its first collection is slow.
    with ProcessPoolExecutor(
        max_workers=1, mp_context=multiprocessing.get_context("spawn")
    ) as process:
        every_test, *selections = process.map(
            select_tests,
            repeat(repository_root),
            [SELECT_EVERY_TEST, *(command.arguments for command in commands)],
        )
    unused_entries = set(run_by_no_job)
    for test in every_test:
        selecting = [
            index for index, selection in enumerate(selections) if test in selection
        ]
        entries = {entry for entry in run_by_no_job if is_listed(test, entry)}
        if any(
            selections[index][test].isdisjoint(expected_skips[index])
            for index in selecting
        ):
            pass
        elif entries:
            unused_entries -= entries
        elif selecting:
            jobs = ", ".join(sorted({commands[index].job for index in selecting}))
            problems.append(
                f"{test}: every job that selects it expects to skip it: {jobs}"
            )
        else:
            problems.append(f"{test}: no job selects it")
    problems.extend(
        f"{entry}: remove it from RUN_BY_NO_JOB, a job runs it or it is gone"
        for entry in sorted(unused_entries)
    )
    return problems


def main(repository_root: Path, run_by_no_job: dict[str, str]) -> int:
    problems = find_problems(repository_root, run_by_no_job)
    for problem in problems:
        print(problem, file=sys.stderr)
    if problems:
        print(
            f"{len(problems)} problem(s) with the tests that CI runs. Let a job in "
            f"{' or '.join(WORKFLOWS)} run the test, or list it with the reason in "
            "RUN_BY_NO_JOB in scripts/check_tests_run_in_ci.py.",
            file=sys.stderr,
        )
        return 1
    else:
        print("A CI job runs every test, except those listed in RUN_BY_NO_JOB.")
        return 0


if __name__ == "__main__":
    raise SystemExit(main(REPOSITORY_ROOT, RUN_BY_NO_JOB))
else:
    pass
