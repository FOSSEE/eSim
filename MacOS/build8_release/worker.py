"""Separate frozen worker. Historical source bootstrap remains unchanged.

Adapted from exact Correction03 workflow after its 77-check qualification.
Bundle-bound worker consent replaces the source-only manifest/runtime-prefix
contract; this is a different profile with its own independent qualification.
"""
import hashlib
import importlib.abc
import importlib.metadata
import json
import os
from pathlib import Path
import sys
import threading

from .control import bundled_native, claim_worker, inventory
from MacOS.mentor_candidate.control import write_new
from MacOS.project_candidate.runtime_paths import RuntimePaths, IsolationError
from MacOS.project_candidate.managed_files import Store
from MacOS.project_candidate.core import ProjectSession

BLOCKED=('maker','modelEditor','ngspiceSimulation','kicadtoNgspice','ngspicetoModelica',
         'converter','subcircuit','PyQt6.Qsci','codeEditor.CodeEditor','configuration.Sky130Prepare')


def run():
    if (not getattr(sys,'frozen',False) or sys.platform!='darwin'
            or sys.version_info[:3]!=(3,11,18) or os.uname().machine!='arm64'):
        raise IsolationError('Separate frozen ARM64 Build8 profile required')
    app=Path(sys.executable).parent.parent.parent;contents=app/'Contents'
    resources=contents/'Resources';raw=(resources/'development-build.json').read_bytes()
    manifest=json.loads(raw)
    if manifest['build']!='8' or manifest['schematic_editing_enabled'] is not False:
        raise IsolationError('Unexpected frozen development scope')
    approval=os.environ.pop('ESIM26_BUILD8_WORKER_APPROVAL',None)
    if not approval:raise IsolationError('Launch through Finder consent/supervisor')
    grant,base,control=claim_worker(approval,inventory(app),hashlib.sha256(raw).hexdigest())
    runtime=RuntimePaths(resources,base/'data',base)
    runtime.prepare();resources=runtime.resources;state=runtime.state
    for p in [state,state/'home',state/'config']:
        p.mkdir(mode=0o700,exist_ok=True);p.chmod(0o700)
    for key,p in [('HOME',state/'home'),('CFFIXED_USER_HOME',state/'home'),
                  ('TMPDIR',state/'tmp'),('XDG_CONFIG_HOME',state/'config'),('XDG_CACHE_HOME',state/'cache')]:
        os.environ[key]=str(p)
    os.environ['PYTHONNOUSERSITE']='1';os.chdir(state)
    # Compile verified source rather than adopting mutable repository caches.
    sys.pycache_prefix=str(state/'cache/pyc')
    sys.path[:0]=[str(resources/'src'),str(resources/'src/frontEnd')]
    from MacOS.build8_candidate.native import GuiNativePorts
    from MacOS.build8_candidate.integration import application_adapter,make_workflow,_panel as build_panel
    from MacOS.circuit_candidate.kicad import Executable,Toolset
    store=Store(runtime);project=ProjectSession(store)
    from .parent import CLI_SHA, EDITOR_SHA
    tools=None
    if grant['tools'] is not None:
        tool=grant['tools']
        tools=Toolset((10,0,8), Executable(Path(tool['cli']),CLI_SHA),
                      Executable(Path(tool['editor']),EDITOR_SHA))
    native=Executable(bundled_native(resources,contents),manifest['ngspice_sha256'])
    ports=None
    if grant['native_export']:
        if tools is None:raise IsolationError('Missing explicit KiCad capability')
        tools.check();native.check();ports=GuiNativePorts(store,tools,native,control,claimed=True)
    def contained(path,root):return path.resolve().is_relative_to(root)
    read_roots=[contents,state,control,Path('/System'),Path('/usr/lib'),Path('/dev')]
    if tools is not None:read_roots += [tools.cli.path,tools.editor.path]
    def audit(event,args):
        if event.startswith(('subprocess.','socket.','os.exec','os.spawn','os.posix_spawn','os.system','pty.')):
            if ports is not None and ports.admit(event,args):return
            raise IsolationError('Unapproved native/network operation')
        if event=='open' and args and not isinstance(args[0],int):
            p=Path(os.fsdecode(args[0]));p=p if p.is_absolute() else Path.cwd()/p
            writing=any(c in str(args[1] or '') for c in 'wax+') or (args[2] or 0)&(os.O_WRONLY|os.O_RDWR|os.O_CREAT|os.O_TRUNC|os.O_APPEND)
            if writing and not any(contained(p,r) for r in (state,control)):raise IsolationError('Write outside GUI state/control')
            if not writing and not any(contained(p,r) for r in read_roots):raise IsolationError('Read outside reviewed source/runtime')
        if event in {'os.remove','os.rmdir','os.mkdir','os.rename','os.link','os.symlink'}:
            for value in args[:2] if event in {'os.rename','os.link','os.symlink'} else args[:1]:
                if isinstance(value,(str,bytes,os.PathLike)):
                    p=Path(os.fsdecode(value));p=p if p.is_absolute() else Path.cwd()/p
                    if not any(contained(p,r) for r in (state,control)):raise IsolationError('Mutation outside GUI state/control')
    sys.addaudithook(audit)
    class Boundary(importlib.abc.MetaPathFinder):
        def find_spec(self,fullname,path=None,target=None):
            if any(fullname==n or fullname.startswith(n+'.') for n in BLOCKED):raise ImportError('Unqualified feature blocked: '+fullname)
    sys.meta_path.insert(0,Boundary())
    from PyQt6 import QtCore,QtGui,QtWidgets
    from PyQt6 import sip
    if (QtCore.qVersion()!='6.11.2' or QtCore.PYQT_VERSION_STR!='6.11.0'
            or importlib.metadata.version('PyQt6-sip')!='13.13.0'):
        raise IsolationError('Qualified corrected PyQt/Qt/SIP distribution required')
    for module in (QtCore,sip):
        if not Path(module.__file__).resolve().is_relative_to(contents.resolve()):
            raise IsolationError('Qt/SIP loaded from outside the verified bundle')
    write_new(control/'runtime-versions.json',{'python':'.'.join(map(str,sys.version_info[:3])),
        'architecture':os.uname().machine,'qt_runtime':QtCore.qVersion(),
        'pyqt_binding':QtCore.PYQT_VERSION_STR,'PyQt6_sip_distribution':'13.13.0',
        'sip_build_tool_version':sip.SIP_VERSION_STR,'modules_inside_bundle':True})
    def denied(*a,**k):raise IsolationError('Unqualified GUI operation disabled')
    for name in ('start','startCommand','startDetached','execute','open'):setattr(QtCore.QProcess,name,denied)
    QtGui.QDesktopServices.openUrl=denied
    for name in ('getOpenFileName','getOpenFileNames','getSaveFileName','getExistingDirectory'):setattr(QtWidgets.QFileDialog,name,denied)
    OriginalSettings=QtCore.QSettings
    class PrivateSettings(OriginalSettings):
        def __init__(self,*a,**k):
            super().__init__(str(state/'config/settings.ini'),OriginalSettings.Format.IniFormat);self.setFallbacksEnabled(False)
    QtCore.QSettings=PrivateSettings
    from configuration import paths
    paths.user_home=lambda:str(state/'home');paths.read_workspace=lambda *a,**k:('2',str(state/'projects'))
    from configuration.Appconfig import Appconfig
    old_workspace=Appconfig.load_workspace.__func__
    def workspace(cls):
        old_workspace(cls);cls.dictPath['path']=str(state/'home/.esim/legacy-project-registry.json')
    Appconfig.load_workspace=classmethod(workspace);Appconfig.load_last_project=lambda self:None
    Appconfig.load_project_explorer=classmethod(lambda cls:cls.project_explorer.clear())
    from frontEnd.SnapshotStore import SnapshotStore
    SnapshotStore.list_projects=lambda *a,**k:[]
    from frontEnd.TimeExplorer import TimeExplorer
    TimeExplorer.load_last_snapshots=lambda *a,**k:None
    from frontEnd import theme_utils
    theme_utils.system_is_dark=lambda *a,**k:False
    from frontEnd import Application
    from MacOS.project_candidate.panel import ProjectPanel
    from .actions import project_action
    Application.Application._refresh_recent_projects_menu=lambda self:None
    for name,method in [('new_project','new_project'),('open_project','open_project'),('close_project','close_project'),('change_workspace','workspace')]:
        setattr(Application.Application,name,project_action(method))
    def close(window,event):
        B=QtWidgets.QMessageBox.StandardButton
        if QtWidgets.QMessageBox.question(window,'Exit','Exit Build 8 development preview?',B.Yes|B.No,B.No)==B.Yes and window._managed_panel.invoke(window._managed_panel.close_project):event.accept()
        else:event.ignore()
    Application.Application.closeEvent=close
    menu_original=Application.Application._build_menu_bar
    def menu(window,*a,**k):
        bar=window.menuBar()
        if bar.actions() or bar.parentWidget() is not window:raise IsolationError('Unexpected menu ownership')
        bar.setNativeMenuBar(False);result=menu_original(window,*a,**k)
        if bar.isNativeMenuBar():raise IsolationError('In-window menu safeguard failed')
        for action in window.findChildren(QtGui.QAction):
            if action.menu() is None and action.text().replace('&','').strip() not in {'Exit','Quit'}:action.setEnabled(False)
        return result
    Application.Application._build_menu_bar=menu
    init=Application.Application.__init__
    def initialize(window,*a,**k):
        init(window,*a,**k)
        for b in window.findChildren(QtWidgets.QAbstractButton):b.setEnabled(False)
        for w in window.findChildren(QtWidgets.QLabel):w.setOpenExternalLinks(False)
        for w in window.findChildren(QtWidgets.QTreeWidget):w.setEnabled(False)
        window._managed_panel=ProjectPanel(window,project)
        window.addDockWidget(QtCore.Qt.DockWidgetArea.RightDockWidgetArea,window._managed_panel)
        for action in (window.newproj,window.openproj,window.closeproj,window.wrkspce):action.setEnabled(True)
        window.setWindowTitle('eSim 2.6 — Build 8 Core SPICE development preview')
        if grant['automation']:
            polls=[0]
            def ready():
                polls[0]+=1;startup=state/'home/.esim/startup.log'
                if not (window.isVisible() and startup.exists() and 'startup complete, entering event loop' in startup.read_text()):
                    if polls[0]>=200:
                        write_new(control/'scenario.json',{'status':'FAIL_STARTUP_READINESS','checks':{},'errors':['Startup did not become ready']})
                        QtWidgets.QApplication.exit(1)
                    else:QtCore.QTimer.singleShot(50,ready)
                    return
                from build8_release.scenario import run as scenario
                scenario(window,QtWidgets.QApplication.instance(),control,reopen_only=grant['mode']=='reopen')
            QtCore.QTimer.singleShot(100,ready)
    Application.Application.__init__=initialize
    messages=[];exit_code=None
    def message(kind,context,text):
        if len(messages)<1024:messages.append({'kind':kind.name,'text':text})
    QtCore.qInstallMessageHandler(message)
    def factory(p):
        workflow=make_workflow(p,tools if ports else None,ports.export if ports else None,ports.simulate if ports else None)
        workflow.schematics.editor_enabled=False
        return workflow
    def panel_factory(window,workflow):
        panel=build_panel(window,workflow)
        from .preview import extend_panel
        extend_panel(window,panel)
        # This GUI grant qualifies the known divider sweep route only. Numerical
        # qualification of other analyses does not authorize their GUI execution.
        for i in range(panel.analysis.count()):
            panel.analysis.model().item(i).setEnabled(i==1)
        panel.analysis.setCurrentIndex(1)
        if grant['automation'] and grant['mode']=='reopen':
            for button in panel.findChildren(QtWidgets.QPushButton):button.setEnabled(False)
            # Read-only views remain available without either native role.
            panel.saved_results_button.setEnabled(True)
            panel.preview_button.setEnabled(True)
            for button in window._managed_panel.findChildren(QtWidgets.QPushButton):
                if button.text() not in {'Open project','Close project'}:button.setEnabled(False)
            window.newproj.setEnabled(False);window.wrkspce.setEnabled(False)
        return panel
    watchdog=threading.Timer(300,lambda:os._exit(124));watchdog.daemon=True;watchdog.start()
    try:
        with application_adapter(Application.Application,workflow_factory=factory,panel_factory=panel_factory):
            try:Application.main(['eSim26Build8Development'])
            except SystemExit as exc:exit_code=exc.code;raise
    finally:
        watchdog.cancel()
        QtCore.qInstallMessageHandler(None)
        write_new(control/'qt-exit.json',{'event_loop_exit_code':exit_code})
        write_new(control/'qt-cleanup.json',{'handler_unregistered':True,'messages':messages})
