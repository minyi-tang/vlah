"""In a CI job, a test fails if it skips for a reason that EXPECTED_SKIPS does not state."""

import os
from collections.abc import Generator

import pytest

from scripts.check_tests_run_in_ci import (
    EXPECTED_SKIPS_VARIABLE,
    declared_skip_reasons,
    read_expected_skips,
)


def fail_unexpected_skip(
    report: pytest.TestReport | pytest.CollectReport, declared_reasons: frozenset[str]
) -> None:
    """Accept only reasons on a skip marker: check_tests_run_in_ci.py sees no others."""
    statement = os.environ.get(EXPECTED_SKIPS_VARIABLE)
    # An expected failure counts as skipped too, but only a skip is reported as a tuple.
    if statement is not None and report.skipped and isinstance(report.longrepr, tuple):
        reason = report.longrepr[2].removeprefix("Skipped: ")
        if reason in declared_reasons and reason in read_expected_skips(statement):
            pass
        else:
            report.outcome = "failed"
            report.longrepr = (
                f"this CI job does not expect the skip: {reason}. Make the test run "
                "here, or put the reason on a skipif marker and state it in the job's "
                f"{EXPECTED_SKIPS_VARIABLE}."
            )
    else:
        pass


@pytest.hookimpl(wrapper=True)
def pytest_runtest_makereport(
    item: pytest.Item,
) -> Generator[None, pytest.TestReport, pytest.TestReport]:
    report = yield
    fail_unexpected_skip(report, declared_skip_reasons(item))
    return report


@pytest.hookimpl(wrapper=True)
def pytest_make_collect_report() -> (
    Generator[None, pytest.CollectReport, pytest.CollectReport]
):
    report = yield
    # A skipped file hides its tests, so no reason is good enough.
    fail_unexpected_skip(report, frozenset())
    return report
