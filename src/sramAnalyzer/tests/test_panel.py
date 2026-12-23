"""Tests for the window of the SRAM Stability Analyzer."""
from types import SimpleNamespace

import pytest
from PyQt6 import QtWidgets

from sramAnalyzer import panel


@pytest.fixture
def window(qapp):
    """A visible stand-in for the eSim main window with no open project."""
    main = QtWidgets.QMainWindow()
    main.obj_appconfig = SimpleNamespace(
        current_project={'ProjectName': None})
    main.show()
    yield main
    main.close()


def test_without_a_project_the_user_is_told_to_open_one(window, monkeypatch):
    shown = []
    monkeypatch.setattr(
        panel.Dialogs, 'information', lambda *args: shown.append(args))
    panel.open_analyzer(window)
    assert shown == [(window, 'SRAM Stability Analyzer',
                      'Open an eSim project first.')]
    assert not hasattr(window, '_sram_analyzers')


def test_each_project_has_one_window(window, tmp_path):
    window.obj_appconfig.current_project['ProjectName'] = str(tmp_path)
    panel.open_analyzer(window)
    panel.open_analyzer(window)
    dialog, = window._sram_analyzers.values()
    assert dialog.isVisible()
    assert tmp_path.name in dialog.windowTitle()
    dialog.close()
    QtWidgets.QApplication.sendPostedEvents(None, 0)
    assert not (tmp_path / 'SRAM_Analysis').exists()


def test_wrong_input_starts_no_process(window, tmp_path):
    dialog = panel.Analyzer(tmp_path, window)
    dialog.vdd.setCurrentText('5')
    dialog.start()
    assert dialog.process is None
    assert 'between 0.5 and 1.95 V' in dialog.details.toPlainText()
    dialog.close()
