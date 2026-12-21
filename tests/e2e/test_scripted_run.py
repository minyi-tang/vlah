"""A whole run through `vlah run`, the way a user's dry run goes: scripted workers,
the local executor and this machine's own sandbox, and no model.

The problem is the prompt-optimization example with a judge that reads each scripted
candidate's own scores. Four workers submit, the judge scores them, candidates merge,
and the run ends at its time limit. The Docker and stack tests in tests/infra build
the herd in test code; this one goes through the command line, where the first real
runs broke (docs/field-notes.md).
"""

import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
import yaml

from vlah.adapters.executor.sandbox.sandbox import LAYER_NONE, detect_layer_two

pytestmark = [
    pytest.mark.slow,
    pytest.mark.cli,
    pytest.mark.runtime,
    pytest.mark.timeout(600),
]

REPO_ROOT = Path(__file__).resolve().parents[2]
SETUP = REPO_ROOT / "examples" / "prompt_optimization" / "setup.py"
RUN_ID = "r-scripted-run"
WORKERS = ("worker-01", "worker-02", "worker-03", "worker-04")
# 144 seconds. A run ends only at its limit; on a laptop the first merge lands about
# 15 seconds in, so this leaves a slow runner room.
RUN_HOURS = "0.04"
COMMAND_TIMEOUT_SECONDS = 400.0
# The scripted worker's candidate carries its own per-seed scores for a fake judge;
# baseline@0 has none and scores zero on every seed.
FAKE_SCORE_JUDGE = '''\
"""A judge for the scripted worker's candidates: the scores in fake_score.json."""
import json
import sys
from pathlib import Path

score_file = Path(sys.argv[1]) / "fake_score.json"
if score_file.is_file():
    per_seed = json.loads(score_file.read_text())["per_seed"]
else:
    per_seed = [0.0] * 5
print(json.dumps({"score": sum(per_seed) / len(per_seed), "per_seed": per_seed}))
'''


def vlah(*arguments: str) -> subprocess.CompletedProcess[str]:
    """Run the vlah command line to its end and keep what it printed."""
    return subprocess.run(
        [
            sys.executable,
            "-c",
            "from vlah.cli import main; raise SystemExit(main())",
            *arguments,
        ],
        capture_output=True,
        text=True,
        timeout=COMMAND_TIMEOUT_SECONDS,
        check=False,
    )


def scripted_problem(tmp_path: Path) -> Path:
    """The prompt-optimization example with the fake-score judge and scripted workers."""
    root = tmp_path / "prompt-opt"
    subprocess.run([sys.executable, str(SETUP), str(root)], check=True)
    (root / "private" / "judge.py").write_text(FAKE_SCORE_JUDGE, encoding="utf-8")
    herd_path = root / "herd.yaml"
    config: Any = yaml.safe_load(herd_path.read_text(encoding="utf-8"))
    assert config["executor"]["kind"] == "local"
    config["harness"] = {"kind": "scripted", "settings": {"script": "submit_one"}}
    herd_path.write_text(yaml.safe_dump(config), encoding="utf-8")
    return root


def test_a_scripted_herd_runs_from_the_command_line_to_a_merged_deliverable(
    tmp_path: Path,
) -> None:
    root = scripted_problem(tmp_path)
    # A host that cannot enforce the sandbox still runs everything else.
    sandbox_flags = ["--unsafe-no-sandbox"] if detect_layer_two() == LAYER_NONE else []

    run = vlah(
        "run",
        str(root),
        "--arm",
        "S2",
        "--workers",
        str(len(WORKERS)),
        "--hours",
        RUN_HOURS,
        "--run-id",
        RUN_ID,
        "--no-ui",
        *sandbox_flags,
    )
    assert run.returncode == 0, run.stdout[-3000:] + run.stderr[-3000:]
    assert f"run {RUN_ID} (S2) finished" in run.stdout

    listed = vlah("events", str(root), "--run-id", RUN_ID, "--json")
    assert listed.returncode == 0, listed.stderr[-3000:]
    events: list[dict[str, Any]] = [
        json.loads(line) for line in listed.stdout.splitlines() if line.strip()
    ]
    assert [event["seq"] for event in events] == list(range(1, len(events) + 1))
    submitters = {
        event["data"]["submitter"]
        for event in events
        if event["type"] == "result_ready"
    }
    assert submitters == set(WORKERS), "every worker's candidate was judged"
    assert any(event["type"] == "baseline_advanced" for event in events)
    stops = [event["data"]["reason"] for event in events if event["type"] == "stopped"]
    assert stops == ["time"]

    reported = vlah("report", str(root), "--run-id", RUN_ID, "--json")
    assert reported.returncode == 0, reported.stderr[-3000:]
    report: dict[str, Any] = json.loads(reported.stdout)
    deliverable = report["deliverable"]
    assert report["run_id"] == RUN_ID
    assert deliverable["k"] >= 1 and deliverable["candidates"]
    assert sum(deliverable["per_seed"]) > 0, "baseline@0 scores zero on every seed"
