"""CommandWorker.run() stops a hung "check" after its timeout.

Runs the worker synchronously (run(), not start()) under the PyQt6 stand-in
from test_gui_status_display.py, so it needs no PyQt6 and runs in CI. The
child processes are tiny Python scripts; no backend is involved.
"""
import sys
import time

import pytest

from test_gui_status_display import gui  # noqa: F401  (fixture)


class _Recorder:
    def __init__(self):
        self.calls = []

    def emit(self, *args):
        self.calls.append(args)


def _run(gui_fixed, code, timeout):
    worker = gui_fixed.CommandWorker("kicad", [sys.executable, "-c", code], None, timeout)
    worker.finished, worker.progress = _Recorder(), _Recorder()
    t0 = time.monotonic()
    worker.run()
    return worker.finished.calls[-1][1], time.monotonic() - t0


HANG = "import time; print('[INFO] probing', flush=True); time.sleep(60)"


def test_a_hung_check_is_stopped_and_reported(gui):
    _, gui_fixed = gui
    output, took = _run(gui_fixed, HANG, timeout=1)

    assert took < 10                              # not the 60 s sleep
    assert output.splitlines()[0] == "[INFO] probing"
    assert output.splitlines()[-1] == "error|none|timed out after 1s"


def test_a_quick_check_is_unaffected(gui):
    _, gui_fixed = gui
    output, _ = _run(gui_fixed, "print('installed|9.0|latest')", timeout=5)

    assert output == "installed|9.0|latest"


def test_no_timeout_means_no_limit(gui):
    _, gui_fixed = gui
    output, took = _run(gui_fixed, "import time; time.sleep(1.5); print('installed|1|x')", None)

    assert took >= 1.5
    assert output == "installed|1|x"


def test_checks_use_the_timeout_and_installs_do_not(gui):
    _, gui_fixed = gui
    calls = []

    class FakeSelf:
        rows = {"kicad": {"checkbox": None, "combo": None}}

        def run_cmd(self, tool, cmd, needs_sudo=False, timeout=None):
            calls.append((cmd[2], timeout))

    gui_fixed.ToolManagerGUI.check_all(FakeSelf())
    assert calls == [("check", gui_fixed.CHECK_TIMEOUT)]
    assert gui_fixed.CHECK_TIMEOUT == 15
