"""The observatory page on one run's recording, served by a source checkout's dev server.

The page's source is the checkout's ui/ folder; the installed package does not
carry it. vlah run and vlah ui start its Vite dev server on a free loopback port
with VLAH_RECORDING set to the run's recording file, so the page follows that run
from the start (ui/vite.config.ts). The server is a child process in its own
session: Ctrl-C in the terminal reaches vlah alone, so the page stays up while the
Integrator closes out. It is stopped by close(), and it exits by itself when the
process that started it is gone.
"""

import os
import shutil
import socket
import subprocess
import time
import webbrowser
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO, TextIO

from vlah.runtime.local_assembly import free_port

UI_DIRECTORY = Path(__file__).resolve().parents[2] / "ui"
VITE_PROGRAM = Path("node_modules") / "vite" / "bin" / "vite.js"
RECORDING_FILE_NAME = "recording.json"
DEV_SERVER_LOG_FILE_NAME = "dev-ui.log"
RECORDING_VARIABLE = "VLAH_RECORDING"
PARENT_VARIABLE = "VLAH_PARENT_PID"
DEV_SERVER_HOST = "127.0.0.1"
START_TIMEOUT_SECONDS = 30.0
STOP_TIMEOUT_SECONDS = 5.0
CONNECT_TIMEOUT_SECONDS = 0.2


def unavailable_reason(ui_directory: Path) -> str | None:
    """Why the dev server cannot start from ui_directory; None when it can."""
    if not (ui_directory / "package.json").is_file():
        return (
            f"the page's source is not at {ui_directory}; it comes with a source "
            "checkout of vlah, not with the installed package"
        )
    elif shutil.which("node") is None:
        return "Node.js is not on PATH"
    elif not (ui_directory / VITE_PROGRAM).is_file():
        return (
            f"the page's dependencies are not installed; run "
            f"npm --prefix {ui_directory} ci once"
        )
    else:
        return None


def is_listening(port: int) -> bool:
    try:
        with socket.create_connection(
            (DEV_SERVER_HOST, port), timeout=CONNECT_TIMEOUT_SECONDS
        ):
            return True
    except OSError:
        return False


@dataclass(kw_only=True)
class DevServer:
    url: str
    process: subprocess.Popen[bytes]
    log: BinaryIO

    def close(self) -> None:
        self.process.terminate()
        try:
            self.process.wait(STOP_TIMEOUT_SECONDS)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.wait()
        self.log.close()

    def announce(self, stream: TextIO, should_open_browser: bool) -> None:
        print(f"dev UI: {self.url}", file=stream, flush=True)
        if should_open_browser:
            webbrowser.open(self.url)
        else:
            pass


def start_dev_server(
    recording_path: Path, log_path: Path, ui_directory: Path
) -> DevServer:
    """Serve the page on recording_path; the file may not exist yet.

    Raises RuntimeError when the server cannot start here, with the reason.
    """
    reason = unavailable_reason(ui_directory)
    if reason is not None:
        raise RuntimeError(reason)
    else:
        pass
    port = free_port()
    log = log_path.open("ab")
    process = subprocess.Popen(
        [
            "node",
            str(VITE_PROGRAM),
            "--host",
            DEV_SERVER_HOST,
            "--port",
            str(port),
            "--strictPort",
        ],
        cwd=ui_directory,
        env={
            **os.environ,
            RECORDING_VARIABLE: str(recording_path.resolve()),
            PARENT_VARIABLE: str(os.getpid()),
        },
        stdin=subprocess.DEVNULL,
        stdout=log,
        stderr=subprocess.STDOUT,
        start_new_session=True,
    )
    server = DevServer(
        url=f"http://{DEV_SERVER_HOST}:{port}/", process=process, log=log
    )
    deadline = time.monotonic() + START_TIMEOUT_SECONDS
    while (
        process.poll() is None
        and not is_listening(port)
        and time.monotonic() < deadline
    ):
        time.sleep(CONNECT_TIMEOUT_SECONDS)
    if process.poll() is None and is_listening(port):
        return server
    else:
        status = process.poll()
        server.close()
        raise RuntimeError(
            f"the dev server exited with status {status}; see {log_path}"
            if status is not None
            else f"the dev server did not answer on {server.url} within "
            f"{START_TIMEOUT_SECONDS:.0f} s; see {log_path}"
        )


def serve_recording(
    recording_path: Path, ui_directory: Path, stream: TextIO, should_open_browser: bool
) -> None:
    """vlah ui: the page on a recording that exists, until Ctrl-C."""
    if not recording_path.is_file():
        raise FileNotFoundError(
            f"{recording_path} is missing: that run was started without the dev UI "
            "(vlah run --no-ui, or a version of vlah from before it recorded runs)"
        )
    else:
        pass
    server = start_dev_server(
        recording_path, recording_path.with_name(DEV_SERVER_LOG_FILE_NAME), ui_directory
    )
    try:
        server.announce(stream, should_open_browser)
        print("Ctrl-C stops the page; the recording stays.", file=stream, flush=True)
        server.process.wait()
    except KeyboardInterrupt:
        print("stopped the page", file=stream, flush=True)
    finally:
        server.close()
