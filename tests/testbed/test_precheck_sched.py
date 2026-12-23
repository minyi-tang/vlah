"""Spec 11.6 precheck (day 3): slow (~10-20 min). Run with:  pytest -m slow tests/test_precheck_sched.py -s"""

from typing import Any

import pytest

from testbed.problem_api import load_problem

PROBLEM: Any = load_problem("sched")


@pytest.mark.slow
@pytest.mark.skipif(
    PROBLEM.hidden is None, reason="hidden material (private/testbed/sched) is not here"
)
@pytest.mark.timeout(7200)
def test_precheck_sched():
    precheck = PROBLEM.hidden_module("reference.precheck")
    report = precheck.run(PROBLEM, n_seeds=20, probes=True)
    precheck.print_report(report)
    assert report["ok"], {
        name: (check["value"], check["target"])
        for name, check in report["checks"].items()
        if not check["ok"]
    }
    assert report["probes"]["reference"] == [
        "admission",
        "backfill",
        "est_order",
        "locality",
        "packing",
    ]
    assert report["probes"]["baseline"] == []
