"""Closed source-GUI bootstrap for isolated Build8 qualification, not production.

Separate fresh controls can refer to one explicitly bound persistent test-data
directory. No authorization is generated here; no old grant is accepted/reused.
"""
import hashlib
import importlib.abc
import importlib.metadata
import json
import os
from pathlib import Path
import re
import sys

from ..mentor_candidate.control import private_directory,write_new
from ..project_candidate.runtime_paths import IsolationError,RuntimePaths
from ..project_candidate.managed_files import Store
from ..project_candidate.core import ProjectSession

SCOPE='esim26-build8-gui-qualification-v1'
BLOCKED=('maker','modelEditor','ngspiceSimulation','kicadtoNgspice','ngspicetoModelica',
         'converter','subcircuit','PyQt6.Qsci','codeEditor.CodeEditor','configuration.Sky130Prepare')


def digest(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def load_json(path):
    def unique(pairs):
        result={}
        for key,value in pairs:
            if key in result:raise IsolationError('Duplicate configuration/authorization key')
            result[key]=value
        return result
    p=Path(path)
    if p.is_symlink() or not p.is_file() or p.stat().st_size>1024*1024:
        raise IsolationError('Bounded regular configuration required')
    return json.loads(p.read_text(),object_pairs_hook=unique)


def verify_sources(config):
    manifest=Path(config['source_manifest'])
    if digest(manifest)!=config['source_manifest_sha256']:raise IsolationError('Source manifest changed')
    entries=load_json(manifest)
    for path,sha in entries.items():
        p=Path(path)
        if not p.is_absolute() or '..' in p.parts or any(q.is_symlink() for q in (p,*p.parents)):
            raise IsolationError('Unsafe source identity path')
        if digest(p)!=sha:raise IsolationError('Source bytes changed: '+p.name)
    roots=[Path(config['resources'])]+[Path(config['code_root'])/'MacOS'/name for name in
        ('build8_candidate','circuit_candidate','project_candidate','simulation_candidate','mentor_candidate')]
    for root in roots:
        for p in root.rglob('*'):
            if '__pycache__' in p.parts or p.suffix=='.pyc':continue
            if p.is_symlink():raise IsolationError('Unexpected source/resource symlink')
            if p.is_file() and str(p) not in entries:raise IsolationError('Unexpected source/resource file: '+p.name)


def claim(config_path,authorization_path,*,consume=True):
    config_path=Path(config_path);authorization_path=Path(authorization_path)
    config=load_json(config_path);grant=load_json(authorization_path)
    if set(config)!={'schema','resources','sandbox','data','controls','source_manifest',
                     'source_manifest_sha256','code_root','python_prefix','tools','ngspice'} or config['schema']!=1:
        raise IsolationError('Unexpected Build8 configuration')
    sandbox=private_directory(Path(config['sandbox']));controls=private_directory(Path(config['controls']))
    if controls.parent!=sandbox:raise IsolationError('Controls must be a direct private sandbox child')
    session=private_directory(authorization_path.parent)
    if session.parent!=controls or session.name not in {'gui-01','gui-02'} or authorization_path.name!='authorization.json':
        raise IsolationError('Dedicated fresh GUI controls required')
    if (session/'consumed.json').exists():raise IsolationError('GUI authorization already consumed')
    info=authorization_path.stat()
    if info.st_uid!=os.getuid() or info.st_nlink!=1 or info.st_mode&0o777!=0o600 or info.st_size>8192:
        raise IsolationError('Unsafe GUI authorization ownership/permissions')
    keys={'scope','configuration_sha256','source_manifest_sha256','session','mode','nonce',
          'maximum_seconds','explicit_gui_authorization','native_export','native_simulation'}
    if (set(grant)!=keys or grant['scope']!=SCOPE or grant['configuration_sha256']!=digest(config_path)
            or grant['source_manifest_sha256']!=config['source_manifest_sha256']
            or grant['session']!=str(session) or grant['mode'] not in {'first','reopen'}
            or grant['maximum_seconds']!=300 or type(grant['maximum_seconds']) is not int
            or grant['explicit_gui_authorization'] is not True
            or not isinstance(grant['nonce'],str) or not re.fullmatch('[0-9a-f]{64}',grant['nonce'])):
        raise IsolationError('GUI approval does not match exact source/configuration/session')
    first=grant['mode']=='first'
    if (session.name!=('gui-01' if first else 'gui-02')
            or grant['native_export'] is not first or grant['native_simulation'] is not first):
        raise IsolationError('GUI mode/native budgets differ from reviewed plan')
    state=Path(config['data'])
    if state!=sandbox/'data' or controls==state:raise IsolationError('Unexpected shared data root')
    runtime=RuntimePaths(Path(config['resources']),state,sandbox)
    if first and state.exists():raise IsolationError('First GUI run requires fresh disposable data')
    if not first:
        private_directory(state)
        result=load_json(controls/'gui-01/qualification.json')
        if (result.get('status')!='PASS' or result.get('data')!=str(state)
                or result.get('configuration_sha256')!=digest(config_path)):
            raise IsolationError('Reopen requires successful first GUI session evidence')
    verify_sources(config)
    if consume:write_new(session/'consumed.json',{'scope':SCOPE,'nonce':grant['nonce'],'mode':grant['mode']})
    return config,grant,runtime,session


def run(config_path,authorization_path):
    # Deliberately no source-vs-frozen bypass of an existing entry point.
    # This independent development profile owns its own manifest and grants.
    if sys.platform!='darwin' or sys.version_info[:3]!=(3,11,18) or os.uname().machine!='arm64':
        raise IsolationError('Qualified Python 3.11 ARM64 macOS environment required')
    config,grant,runtime,control=claim(config_path,authorization_path,consume=False)
    from .runtime_contract import verify_runtime
    verify_runtime(Path(config['python_prefix']),Path(__file__).with_name('runtime-contract.json'))
    outer=load_json(control/'supervisor-consumed.json')
    if (outer.get('parent_pid')!=os.getppid() or outer.get('maximum_seconds')!=300
            or outer.get('configuration_sha256')!=digest(config_path)):
        raise IsolationError('Launch through the prepared external 300-second supervisor')
    config,grant,runtime,control=claim(config_path,authorization_path)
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
    from .native import GuiNativePorts
    from .integration import application_adapter,make_workflow,_panel as build_panel
    from ..circuit_candidate.kicad import Executable,Toolset
    store=Store(runtime);project=ProjectSession(store)
    tool=config['tools'];tools=Toolset((10,0,8),Executable(Path(tool['cli']),tool['cli_sha256']),
        Executable(Path(tool['editor']),tool['editor_sha256']))
    native=Executable(Path(config['ngspice']['path']),config['ngspice']['sha256'])
    ports=None
    if grant['mode']=='first':
        tools.check();native.check();ports=GuiNativePorts(store,tools,native,control,claimed=True)
    def contained(path,root):return path.resolve().is_relative_to(root)
    read_roots=[resources,state,control,Path(config['python_prefix']),Path(sys.base_prefix),
                Path('/System'),Path('/usr/lib'),Path('/dev'),Path(config['code_root'])/'MacOS/build8_candidate',
                Path(config['code_root'])/'MacOS/circuit_candidate',Path(config['code_root'])/'MacOS/project_candidate',
                Path(config['code_root'])/'MacOS/simulation_candidate',Path(config['code_root'])/'MacOS/mentor_candidate',
                Path(config['code_root'])/'MacOS/tests/gui_build8_scenario.py',tools.cli.path,tools.editor.path,native.path]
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
    from .runtime_contract import verify_loaded_runtime
    versions=verify_loaded_runtime(Path(config['python_prefix']),QtCore,sip,
        importlib.metadata.version('PyQt6-sip'))
    write_new(control/'runtime-versions.json',versions)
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
    from ..project_candidate.panel import ProjectPanel
    Application.Application._refresh_recent_projects_menu=lambda self:None
    for name,method in [('new_project','new_project'),('open_project','open_project'),('close_project','close_project'),('change_workspace','workspace')]:
        def operation(window,method=method):return window._managed_panel.invoke(getattr(window._managed_panel,method))
        setattr(Application.Application,name,operation)
    def close(window,event):
        B=QtWidgets.QMessageBox.StandardButton
        if QtWidgets.QMessageBox.question(window,'Exit','Exit Build8 qualification?',B.Yes|B.No,B.No)==B.Yes and window._managed_panel.invoke(window._managed_panel.close_project):event.accept()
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
        window.setWindowTitle('eSim 2.6 — Build8 isolated qualification')
        polls=[0]
        def ready():
            polls[0]+=1;startup=state/'home/.esim/startup.log'
            if not (window.isVisible() and startup.exists() and 'startup complete, entering event loop' in startup.read_text()):
                if polls[0]>=200:
                    write_new(control/'scenario.json',{'status':'FAIL_STARTUP_READINESS','checks':{},'errors':['Startup did not become ready']})
                    QtWidgets.QApplication.exit(1)
                else:QtCore.QTimer.singleShot(50,ready)
                return
            from ..tests.gui_build8_scenario import run as scenario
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
        # This GUI grant qualifies the known divider sweep route only. Numerical
        # qualification of other analyses does not authorize their GUI execution.
        for i in range(panel.analysis.count()):
            panel.analysis.model().item(i).setEnabled(i==1)
        panel.analysis.setCurrentIndex(1)
        if grant['mode']=='reopen':
            for button in panel.findChildren(QtWidgets.QPushButton):button.setEnabled(False)
            for button in window._managed_panel.findChildren(QtWidgets.QPushButton):
                if button.text() not in {'Open project','Close project'}:button.setEnabled(False)
            window.newproj.setEnabled(False);window.wrkspce.setEnabled(False)
        return panel
    try:
        with application_adapter(Application.Application,workflow_factory=factory,panel_factory=panel_factory):
            try:Application.main(['eSim26Build8Qualification'])
            except SystemExit as exc:exit_code=exc.code;raise
    finally:
        QtCore.qInstallMessageHandler(None)
        write_new(control/'qt-exit.json',{'event_loop_exit_code':exit_code})
        write_new(control/'qt-cleanup.json',{'handler_unregistered':True,'messages':messages})


if __name__=='__main__':
    if len(sys.argv)!=3:raise SystemExit('Refused: explicit reviewed configuration and fresh GUI authorization required')
    run(sys.argv[1],sys.argv[2])
