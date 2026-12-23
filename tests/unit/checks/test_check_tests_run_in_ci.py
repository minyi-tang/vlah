"""CI turns red when a job skips a test it should run, and when no job runs a test."""

from pathlib import Path

import pytest

from scripts.check_tests_run_in_ci import WORKFLOWS, main, read_expected_skips

pytest_plugins = ["pytester"]

CONFTEST = Path(__file__).resolve().parents[2] / "conftest.py"

SKIPPING_TESTS = """
import pytest

@pytest.mark.skipif(True, reason="macOS only")
def test_stated(): ...

@pytest.mark.skipif(True, reason="needs a key")
def test_not_stated(): ...

def test_without_a_marker():
    pytest.skip("macOS only")

@pytest.mark.xfail(strict=True)
def test_expected_failure():
    assert False

def test_passing(): ...
"""

PYTEST_SETTINGS = """
[pytest]
testpaths = tests
addopts = -m "not slow and not cluster"
markers =
    slow
    cluster
"""
TESTS = """
import pytest

def test_in_every_job(): ...

@pytest.mark.skipif(True, reason="macOS only")
def test_in_one_job(): ...

@pytest.mark.cluster
@pytest.mark.parametrize("node_count", [1, 2])
def test_at_night(node_count): ...

# It runs on this machine, but every job expects to skip it.
@pytest.mark.skipif(False, reason="needs a key")
def test_skipped_by_every_job(): ...

@pytest.mark.slow
@pytest.mark.parametrize("node_count", [1, 2])
def test_selected_by_no_job(node_count): ...
"""
CI_WORKFLOW = r"""
jobs:
  linux:
    env:
      EXPECTED_SKIPS: |
        macOS only: the macos job runs it
        needs a key: CI has none
    steps:
      - uses: actions/checkout@v4
      - run: uv run pytest --cov
  macos:
    steps:
      - env:
          EXPECTED_SKIPS: "needs a key: CI has none"
        run: |
          echo "It's the same selection again"  # not a pytest command
          .venv/bin/python -m pytest \
            tests
"""
NIGHTLY_WORKFLOW = """
jobs:
  kind:
    env:
      EXPECTED_SKIPS: none
    steps:
      - run: uv run pytest -m cluster
"""
SKIP_WITHOUT_A_CLUSTER = """
import pytest

def pytest_collection_modifyitems(config, items):
    if config.option.markexpr == "cluster":
        for item in items:
            item.add_marker(pytest.mark.skip(reason="no cluster"))
"""
SKIPPED_BY_EVERY_JOB = "tests/test_tools.py::test_skipped_by_every_job"
SELECTED_BY_NO_JOB = "tests/test_tools.py::test_selected_by_no_job"


@pytest.fixture
def repository(tmp_path: Path) -> Path:
    ci_workflow, nightly_workflow = (tmp_path / path for path in WORKFLOWS)
    ci_workflow.parent.mkdir(parents=True)
    ci_workflow.write_text(CI_WORKFLOW)
    nightly_workflow.write_text(NIGHTLY_WORKFLOW)
    (tmp_path / "pytest.ini").write_text(PYTEST_SETTINGS)
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "conftest.py").write_text(CONFTEST.read_text("utf-8"))
    (tmp_path / "tests" / "test_tools.py").write_text(TESTS)
    return tmp_path


def test_a_test_that_no_job_runs_fails_the_check(
    repository: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(repository, {}) == 1
    *problems, _ = capsys.readouterr().err.splitlines()
    assert problems == [
        f"{SKIPPED_BY_EVERY_JOB}: every job that selects it expects to skip it: "
        "linux, macos",
        f"{SELECTED_BY_NO_JOB}[1]: no job selects it",
        f"{SELECTED_BY_NO_JOB}[2]: no job selects it",
    ]


def test_a_listed_test_passes_until_a_job_runs_it(
    repository: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    run_by_no_job = {SKIPPED_BY_EVERY_JOB: "no key", SELECTED_BY_NO_JOB: "too slow"}
    assert main(repository, run_by_no_job) == 0
    ci_workflow = repository / WORKFLOWS[0]
    ci_workflow.write_text(CI_WORKFLOW.replace("pytest --cov", "pytest -m slow"))
    assert main(repository, run_by_no_job) == 1
    assert f"{SELECTED_BY_NO_JOB}: remove it" in capsys.readouterr().err


def test_a_job_that_does_not_state_its_skips_fails_the_check(
    repository: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    nightly_workflow = repository / WORKFLOWS[1]
    nightly_workflow.write_text(NIGHTLY_WORKFLOW.replace("EXPECTED_SKIPS", "OTHER"))
    assert main(repository, {"tests/test_tools.py": "only the statement is wrong"}) == 1
    problem, _ = capsys.readouterr().err.splitlines()
    assert problem.startswith("job kind: EXPECTED_SKIPS has to be none")


def test_a_test_that_the_pytest_settings_leave_out_fails_the_check(
    repository: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (repository / "tests" / "test_left_out.py").write_text("def test_left_out(): ...")
    settings = PYTEST_SETTINGS.replace("= tests", "= tests/test_tools.py")
    settings = settings.replace(
        "addopts =", "addopts = --ignore=tests/test_left_out.py"
    )
    (repository / "pytest.ini").write_text(settings)
    assert main(repository, {"tests/test_tools.py": "not what this is about"}) == 1
    problem, _ = capsys.readouterr().err.splitlines()
    assert problem == "tests/test_left_out.py::test_left_out: no job selects it"


def test_pytest_addopts_counts_only_if_the_workflow_sets_it(
    repository: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("PYTEST_ADDOPTS", "-k test_in_every_job")
    nightly_workflow = repository / WORKFLOWS[1]
    nightly_workflow.write_text("env:\n  PYTEST_ADDOPTS: -k 1" + NIGHTLY_WORKFLOW)
    run_by_no_job = {SKIPPED_BY_EVERY_JOB: "no key", SELECTED_BY_NO_JOB: "too slow"}
    assert main(repository, run_by_no_job) == 1
    problem, _ = capsys.readouterr().err.splitlines()
    assert problem == "tests/test_tools.py::test_at_night[2]: no job selects it"


def test_a_skip_that_depends_on_the_selection_counts(
    repository: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (repository / "conftest.py").write_text(SKIP_WITHOUT_A_CLUSTER)
    nightly_workflow = repository / WORKFLOWS[1]
    nightly_workflow.write_text(
        NIGHTLY_WORKFLOW.replace("none", '"no cluster: there is none"')
    )
    assert main(repository, {}) == 1
    assert (
        "tests/test_tools.py::test_at_night[1]: every job that selects it expects to "
        "skip it: kind\n"
    ) in capsys.readouterr().err


@pytest.mark.parametrize(
    "file_text",
    [
        "import no_such_module",
        'import pytest\npytest.skip("no_such_module", allow_module_level=True)',
    ],
)
def test_a_file_that_hides_its_tests_stops_the_check(
    repository: Path, file_text: str
) -> None:
    """Without its tests the check would find nothing wrong."""
    (repository / "tests" / "test_hidden.py").write_text(file_text)
    with pytest.raises(RuntimeError, match="no_such_module"):
        main(repository, {})


@pytest.mark.parametrize(
    "command",
    [
        "echo pytest -m cluster",
        "uv run pytest -m cluster --collect-only",
        "uv run pytest -m cluster --co",
        "uv run pytest -m cluster --setup-only",
        "uv run pytest -m cluster --setup-plan",
        "time uv run pytest -m cluster",
    ],
)
def test_a_command_that_may_not_run_tests_stops_the_check(
    repository: Path, command: str
) -> None:
    nightly_workflow = repository / WORKFLOWS[1]
    nightly_workflow.write_text(
        NIGHTLY_WORKFLOW.replace("uv run pytest -m cluster", command)
    )
    with pytest.raises(ValueError, match=f"job kind: .*{command}"):
        main(repository, {})


@pytest.mark.parametrize(
    "statement", ["", "needs a key", "needs a key:", "needs a key: CI has: none"]
)
def test_an_expected_skip_needs_a_reason_and_a_why(statement: str) -> None:
    with pytest.raises(ValueError, match="EXPECTED_SKIPS"):
        read_expected_skips(statement)


def test_a_ci_job_fails_on_a_skip_it_does_not_state(
    pytester: pytest.Pytester, monkeypatch: pytest.MonkeyPatch
) -> None:
    pytester.makeconftest(CONFTEST.read_text(encoding="utf-8"))
    pytester.makepyfile(test_tools=SKIPPING_TESTS)
    monkeypatch.setenv("EXPECTED_SKIPS", "macOS only: another job runs it")
    in_ci = pytester.runpytest()
    in_ci.assert_outcomes(passed=1, skipped=1, xfailed=1, errors=1, failed=1)
    in_ci.stdout.fnmatch_lines(
        [
            "*ERROR at setup of test_not_stated*",
            "*does not expect the skip: needs a key.*",
            "*test_without_a_marker*",
            "*does not expect the skip: macOS only.*",
        ]
    )
    assert in_ci.ret == pytest.ExitCode.TESTS_FAILED

    monkeypatch.delenv("EXPECTED_SKIPS")
    pytester.runpytest().assert_outcomes(passed=1, skipped=3, xfailed=1)


def test_a_ci_job_fails_on_a_skipped_file(
    pytester: pytest.Pytester, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Its tests are never collected, so the check of all jobs cannot miss them."""
    pytester.makeconftest(CONFTEST.read_text(encoding="utf-8"))
    pytester.makepyfile(
        test_tools='import pytest\npytest.skip("macOS only", allow_module_level=True)'
    )
    monkeypatch.setenv("EXPECTED_SKIPS", "macOS only: another job runs it")
    in_ci = pytester.runpytest()
    in_ci.assert_outcomes(errors=1)
    in_ci.stdout.fnmatch_lines(
        ["*ERROR collecting test_tools.py*", "*does not expect the skip: macOS only.*"]
    )
