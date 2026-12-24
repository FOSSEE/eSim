"""Design Lab as a dock: one per project, and nothing outlives its tab."""
import os
import shutil

import pytest
from PyQt6 import QtCore, sip

from frontEnd.DockArea import DockArea

pytest.importorskip('scipy')

_EXAMPLE = os.path.join(os.path.dirname(__file__), '..', '..', '..',
                        'Examples', 'Twin_T_Notch')


@pytest.fixture
def opened(qapp, tmp_path, monkeypatch):
    """A dock area with Design Lab open on a project whose folder is not
    named after its files."""
    project = str(tmp_path / 'renamed_folder')
    shutil.copytree(_EXAMPLE, project)
    area = DockArea()
    monkeypatch.setitem(area.obj_appconfig.current_project,
                        'ProjectName', project)
    area.designLabEditor(project, 'Twin_T_Notch')
    yield area, project
    area.closeDock()
    area.deleteLater()
    qapp.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)


def test_folder_name_may_differ_and_reopening_reuses_the_dock(opened):
    area, project = opened
    dock = area._live_tool_dock('design_lab', project)
    assert dock._tool_widget.deck is not None
    area.designLabEditor(project, 'Twin_T_Notch')
    assert area._live_tool_dock('design_lab', project) is dock
    assert sum(k.startswith('DesignLab-') for k in area._docks) == 1


def test_closing_the_project_closes_the_dock_and_stops_its_run(
        qapp, opened):
    area, project = opened
    dock = area._live_tool_dock('design_lab', project)
    cancel = dock._tool_widget._cancel
    cancel.clear()
    area.closeDock()
    qapp.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)
    assert sip.isdeleted(dock)
    assert cancel.is_set()
    assert area._live_tool_dock('design_lab', project) is None
