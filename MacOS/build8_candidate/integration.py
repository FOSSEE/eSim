"""Scoped next-candidate GUI wiring. Importing this module launches nothing.

Install only inside the separately authorized restricted development bootstrap.
Build 7 profiles/artifacts are not patched. All native capabilities default absent.
"""
from contextlib import contextmanager
import hashlib
from pathlib import Path
from ..circuit_candidate.kicad import SchematicWorkflow
from ..circuit_candidate.workflow import BasicCircuitWorkflow
from ..project_candidate.runtime_paths import IsolationError
from .kicad_xml import review_divider_export

FIXTURE_SHA256='7a35cf7caf845c98d3bc23ce591d0ff30da3a5e5d019cd433cb9b500b28c71f3'


def reviewed_fixture():
    path=Path(__file__).parent/'fixtures/corrected/Divider.kicad_sch'
    if path.is_symlink():raise IsolationError('Symlinked fixture refused')
    data=path.read_bytes()
    if hashlib.sha256(data).hexdigest()!=FIXTURE_SHA256:
        raise IsolationError('Reviewed Build 8 schematic identity changed')
    return data


def primitive_xml(raw):
    return review_divider_export(raw).primitive_xml


def make_workflow(project,tools=None,launcher=None,simulator=None):
    reviewed_fixture()
    schematic=SchematicWorkflow(project,tools,[FIXTURE_SHA256],launcher,
                                 xml_validator=review_divider_export)
    return BasicCircuitWorkflow(project,schematic,simulator,xml_transform=primitive_xml)


def provision_divider(workflow):
    # Embedded instance metadata is reviewed for this project name only.
    if workflow.project.current is None or workflow.project.current.name!='Divider':
        raise IsolationError('Create/open the isolated Divider project before provisioning')
    return workflow.schematics.provision(reviewed_fixture())


def _panel(window,workflow):
    from PyQt6 import QtCore,QtWidgets
    from ..circuit_candidate.gui import BasicCircuitPanel
    panel=BasicCircuitPanel(window,workflow)
    button=QtWidgets.QPushButton('Prepare reviewed Divider schematic',panel)
    panel.widget().layout().insertWidget(1,button)
    def provision():
        panel.prepared=None
        panel._start('provision',lambda:provision_divider(workflow))
    button.clicked.connect(provision)
    panel.operation.busy_changed.connect(lambda busy:button.setEnabled(not busy and not panel.stopped))
    window.addDockWidget(QtCore.Qt.DockWidgetArea.LeftDockWidgetArea,panel)
    return panel


@contextmanager
def application_adapter(application_class,workflow_factory=make_workflow,panel_factory=_panel):
    """Wrap project-only qualified UI with guarded KiCad/analysis dock, then restore.

    Requires an existing isolated _managed_panel. Refuses a second native circuit
    panel. Original non-native menus, restricted actions and save/cancel flow stay
    under their existing development profile. No action is enabled here.
    """
    names=('__init__','closeEvent','new_project','open_project','close_project','change_workspace')
    originals={name:getattr(application_class,name) for name in names}
    wrappers={}
    def busy(window):
        panel=getattr(window,'_build8_circuit_panel',None)
        return panel is not None and (panel.operation.running or panel.workflow.project.busy)
    def initialize(window,*args,**kwargs):
        originals['__init__'](window,*args,**kwargs)
        if hasattr(window,'_circuit_panel') or hasattr(window,'_build8_circuit_panel'):
            raise IsolationError('A circuit capability is already installed')
        project_panel=window._managed_panel
        workflow=workflow_factory(project_panel.session)
        panel=panel_factory(window,workflow);window._build8_circuit_panel=panel
        def update_project_panel(active):
            project_panel.setEnabled(not active)
            # Publish newly saved XML/deck/result files to the existing explorer.
            # A stopped session must retain its visible buffer without refresh.
            if not active and not workflow.project.stopped:project_panel.refresh()
        panel.operation.busy_changed.connect(update_project_panel)
    wrappers['__init__']=initialize
    def close(window,event):
        if busy(window):
            window._build8_circuit_panel.status.setText('Finish the active circuit/editor operation before exiting')
            event.ignore();return
        return originals['closeEvent'](window,event)
    wrappers['closeEvent']=close
    def project_call(name):
        def guarded(window,*args,**kwargs):
            if busy(window):raise IsolationError('Project transition refused during active circuit operation')
            return originals[name](window,*args,**kwargs)
        return guarded
    for name in names[2:]:wrappers[name]=project_call(name)
    try:
        for name,value in wrappers.items():setattr(application_class,name,value)
        yield
    finally:
        # Restore even on initialization, export, or UI errors. This scope owns
        # the application class; concurrent mutation is an explicit stop condition.
        conflict=any(getattr(application_class,name) is not value for name,value in wrappers.items())
        for name,value in originals.items():setattr(application_class,name,value)
        if conflict:raise IsolationError('Application adapter bindings changed unexpectedly')
