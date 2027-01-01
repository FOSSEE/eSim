"""A successful run's console is kept as <project>/ngspice_console.log.

The Simulation Doctor reads it for warnings ngspice recovered from (gmin
stepping, dropped model parameters, "timestep too small"). Like
test_ngspice_error_log, these avoid constructing the widget.
"""

from unittest.mock import MagicMock

import pytest
from PyQt6 import QtCore

from ngspiceSimulation.NgspiceWidget import NgspiceWidget


def _widget(tmp_path, console="", cancelled=False, succeeded=True):
    widget = MagicMock()
    widget.project_dir = str(tmp_path)
    widget.terminal_ui.simulationConsole.toPlainText.return_value = console
    widget.terminal_ui.simulationCancelled = cancelled
    widget._run_state = {"finished": False}
    widget.uses_dcosim = False
    widget.process.error.return_value = (
        QtCore.QProcess.ProcessError.UnknownError
    )
    widget._is_simulation_successful.return_value = succeeded
    widget._console_log_path.side_effect = (
        lambda: NgspiceWidget._console_log_path(widget)
    )
    return widget


def test_console_log_lives_in_the_project_directory(tmp_path):
    assert NgspiceWidget._console_log_path(_widget(tmp_path)) == str(
        tmp_path / "ngspice_console.log"
    )


def test_successful_run_console_is_saved_without_esim_lines(tmp_path):
    console = (
        "[eSim] Starting ngspice ...\n"
        "Note: Starting dynamic gmin stepping\n"
        "Warning: singular matrix:  check node mid\n"
    )
    NgspiceWidget._write_console_log(_widget(tmp_path, console=console))

    written = (tmp_path / "ngspice_console.log").read_text()
    assert written == (
        "Note: Starting dynamic gmin stepping\n"
        "Warning: singular matrix:  check node mid\n"
    )


def test_unwritable_project_does_not_break_the_run(tmp_path):
    NgspiceWidget._write_console_log(
        _widget(tmp_path / "missing", console="x")
    )


def test_run_start_removes_the_previous_console_log(tmp_path):
    log = tmp_path / "ngspice_console.log"
    log.write_text("old run")
    widget = _widget(tmp_path)

    NgspiceWidget._clear_console_log(widget)
    NgspiceWidget._clear_console_log(widget)  # already gone: still fine

    assert not log.exists()


def test_every_run_start_clears_both_logs(tmp_path):
    widget = _widget(tmp_path)

    NgspiceWidget._on_process_started(widget)

    widget._clear_console_log.assert_called_once()
    widget._clear_error_log.assert_called_once()


@pytest.mark.parametrize(
    "succeeded, cancelled, saved",
    [
        (True, False, True),  # clean run: kept for the Doctor
        (False, False, False),  # failed: ngspice_error.log covers it
        (True, True, False),  # user cancelled
    ],
)
def test_console_is_saved_only_for_successful_runs(
    tmp_path, succeeded, cancelled, saved
):
    widget = _widget(tmp_path, succeeded=succeeded, cancelled=cancelled)

    NgspiceWidget.finish_simulation(
        widget, 0, QtCore.QProcess.ExitStatus.NormalExit, MagicMock(), False
    )

    assert widget._write_console_log.called is saved
