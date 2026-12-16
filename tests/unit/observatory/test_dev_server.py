"""The dev UI's server: what vlah run does when the page cannot be served, and one real start."""

import io
import json
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from vlah.cli import main
from vlah.observatory.dev_server import (
    RECORDING_FILE_NAME,
    UI_DIRECTORY,
    start_dev_server,
    unavailable_reason,
)
from vlah.runtime.command import RUNS_DIRECTORY, start_ui


def test_a_run_without_the_page_keeps_going_and_a_resume_keeps_the_earlier_recording(
    tmp_path: Path,
) -> None:
    """An installed package has no ui/ folder: the run is told so in one line and
    still records. A resumed run's new recording does not replace the earlier one."""
    run_root = tmp_path / "r-1"
    run_root.mkdir()
    (run_root / RECORDING_FILE_NAME).write_text("the earlier process's recording")
    output = io.StringIO()
    server = start_ui(run_root, tmp_path / "no-ui-here", True, False, output)
    assert server is None
    assert "no dev UI" in output.getvalue()
    assert "source checkout" in output.getvalue()
    assert str(run_root / RECORDING_FILE_NAME) in output.getvalue()
    kept = [path for path in run_root.glob("recording-*.json")]
    assert [path.read_text() for path in kept] == ["the earlier process's recording"]
    assert not (run_root / RECORDING_FILE_NAME).exists()


def test_vlah_ui_names_a_run_that_was_not_recorded(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / RUNS_DIRECTORY / "r-1").mkdir(parents=True)
    assert main(["ui", str(tmp_path)]) == 2
    error = capsys.readouterr().err
    assert "r-1" in error
    assert "--no-ui" in error


@pytest.mark.skipif(
    unavailable_reason(UI_DIRECTORY) is not None,
    reason="needs Node.js and the page's dependencies (npm --prefix ui ci)",
)
def test_the_dev_server_serves_the_runs_own_recording(tmp_path: Path) -> None:
    """The page asks for /recording.json: it must get the run's file, never the
    recording bundled in ui/public, and a run that has published nothing is a 404."""
    recording_path = tmp_path / RECORDING_FILE_NAME
    server = start_dev_server(recording_path, tmp_path / "dev-ui.log", UI_DIRECTORY)
    try:
        with pytest.raises(urllib.error.HTTPError) as not_published:
            urllib.request.urlopen(f"{server.url}{RECORDING_FILE_NAME}")
        assert not_published.value.code == 404
        recording_path.write_text(json.dumps({"name": "this run"}))
        with urllib.request.urlopen(f"{server.url}{RECORDING_FILE_NAME}") as response:
            assert json.load(response) == {"name": "this run"}
    finally:
        server.close()
    assert server.process.poll() is not None
