"""Separate primitive-divider candidate. Old GUI/project approvals are invalid."""
import hashlib
import importlib.abc
import json
import os
from pathlib import Path
import re
import stat
import sys
import threading

SCOPE = 'esim26-primitive-divider-v1'
BLOCKED = ('maker', 'modelEditor', 'ngspiceSimulation', 'kicadtoNgspice',
           'ngspicetoModelica', 'converter', 'subcircuit', 'PyQt6.Qsci',
           'codeEditor.CodeEditor', 'configuration.Sky130Prepare')


def bundle_inventory_digest(app):
    rows = []
    for path in app.rglob('*'):
        info = path.lstat();relative = path.relative_to(app).as_posix()
        row = {'path': relative, 'mode': stat.S_IMODE(info.st_mode)}
        if path.is_symlink():
            if not path.exists() or not path.resolve().is_relative_to(app):
                raise RuntimeError('Bundle link escapes or dangles')
            row.update(type='symlink', target=os.readlink(path))
        elif path.is_dir():row.update(type='directory')
        elif path.is_file():
            row.update(type='file', size=info.st_size, sha256=hashlib.sha256(path.read_bytes()).hexdigest())
        else:raise RuntimeError('Unexpected bundle file type')
        rows.append(row)
    return hashlib.sha256((json.dumps(sorted(rows, key=lambda row: row['path']),
        sort_keys=True, separators=(',', ':'))+'\n').encode()).hexdigest()


def claim_session(resources, approval_path):
    if not approval_path:
        raise RuntimeError('A separate explicit frozen-GUI qualification approval is required')
    approval = Path(approval_path)
    if not approval.is_absolute() or '..' in approval.parts:
        raise RuntimeError('Absolute private approval path required')
    session = approval.parent.parent
    if approval.name != 'authorization.json' or approval.parent.name != 'control':
        raise RuntimeError('Dedicated qualification control record required')
    if session.resolve().is_relative_to(resources.parent.resolve()) or resources.parent.resolve().is_relative_to(session.resolve()):
        raise RuntimeError('Session and application resources must be disjoint')
    if {p.name for p in session.iterdir()} != {'control'}:
        raise RuntimeError('Fresh empty qualification session required')
    for path in (session, approval.parent):
        info = path.lstat()
        if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != 0o700:
            raise RuntimeError('Private session/control directories required')
    for path in (approval, *approval.parents):
        if path.is_symlink():raise RuntimeError('Symlinked approval path refused')
    info = approval.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != 0o600 or info.st_size > 8192:
        raise RuntimeError('Unsafe approval record')
    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:raise RuntimeError('Duplicate approval key')
            result[key] = value
        return result
    record = json.loads(approval.read_text(), object_pairs_hook=unique)
    if type(record) is not dict:raise RuntimeError('Approval must be an object')
    expected = {'scope', 'build_manifest_sha256', 'bundle_inventory_sha256', 'session', 'nonce', 'maximum_seconds', 'explicit_gui_authorization', 'automation', 'scenario_sha256', 'native_divider_authorization'}
    manifest = (resources / 'development-build.json').read_bytes()
    if (set(record) != expected or record['scope'] != SCOPE or record['session'] != str(session)
            or record['build_manifest_sha256'] != hashlib.sha256(manifest).hexdigest()
            or record['bundle_inventory_sha256'] != bundle_inventory_digest(resources.parent.parent)
            or type(record['maximum_seconds']) is not int or record['maximum_seconds'] != 300
            or record['explicit_gui_authorization'] is not True
            or record['native_divider_authorization'] is not True
            or type(record['automation']) is not bool
            or (record['automation'] and record['scenario_sha256'] != json.loads(manifest).get('automation_driver_sha256'))
            or (record['automation'] and not isinstance(record['scenario_sha256'], str))
            or (record['automation'] and isinstance(record['scenario_sha256'], str) and not re.fullmatch('[0-9a-f]{64}', record['scenario_sha256']))
            or (not record['automation'] and record['scenario_sha256'] is not None)
            or not isinstance(record['nonce'], str) or not re.fullmatch('[0-9a-f]{64}', record['nonce'])):
        raise RuntimeError('Approval does not match this build/session/scope')
    attempt = approval.parent / 'attempt.json'
    fd = os.open(attempt, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, 'w') as stream:json.dump({'scope': SCOPE, 'nonce': record['nonce']}, stream)
    return session


def run():
    if not getattr(sys, 'frozen', False) or sys.platform != 'darwin':
        raise RuntimeError('This entry is only for the frozen macOS development bundle')
    resources = Path(sys.executable).parent.parent / 'Resources'
    session = claim_session(resources, os.environ.get('ESIM26_CIRCUIT_APPROVAL'))
    automation = json.loads(Path(os.environ['ESIM26_CIRCUIT_APPROVAL']).read_text())['automation']
    for leaf in ('home', 'tmp', 'config', 'cache', 'projects'):
        (session / leaf).mkdir(mode=0o700)  # Refuse reused state, never adopt existing projects.
    for key in ('HOME', 'CFFIXED_USER_HOME'):
        os.environ[key] = str(session / 'home')
    for key, leaf in [('TMPDIR', 'tmp'), ('XDG_CONFIG_HOME', 'config'), ('XDG_CACHE_HOME', 'cache')]:
        os.environ[key] = str(session / leaf)
    os.chdir(session)
    marker = session.parent / '.esim-development-sandbox'
    fd = os.open(marker, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
    os.close(fd)
    bundle = Path(sys.executable).parent.parent.resolve()
    def contained(path, root):
        return path.resolve().is_relative_to(root)
    native_gate = [None]
    def audit(event, args):
        if event.startswith(('subprocess.', 'socket.', 'os.exec', 'os.spawn', 'os.posix_spawn', 'os.system', 'pty.')):
            if native_gate[0] is not None and native_gate[0].admit(event, args):return
            raise RuntimeError('Native/network operation refused outside the one divider capability')
        if event == 'open' and args and not isinstance(args[0], int):
            path = Path(os.fsdecode(args[0]))
            if not path.is_absolute():path = Path.cwd() / path
            mode = args[1] or '';flags = args[2] or 0
            writing = any(c in str(mode) for c in 'wax+') or flags & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND)
            if writing and not contained(path, session):raise RuntimeError('Write outside private session refused')
            if not writing and not any(contained(path, root) for root in (session, bundle, Path('/System'), Path('/usr/lib'), Path('/dev'))):
                raise RuntimeError('Read outside approved runtime/session refused')
        if event in {'os.remove', 'os.rmdir', 'os.mkdir', 'os.rename', 'os.link', 'os.symlink'}:
            for path in args[:2] if event in {'os.rename','os.link','os.symlink'} else args[:1]:
                if isinstance(path, (str, bytes, os.PathLike)) and not contained(Path(os.fsdecode(path)), session):
                    raise RuntimeError('Filesystem mutation outside session refused')
    sys.addaudithook(audit)
    class ImportBoundary(importlib.abc.MetaPathFinder):
        def find_spec(self, fullname, path=None, target=None):
            if any(fullname == name or fullname.startswith(name + '.') for name in BLOCKED):
                raise ImportError('Feature unavailable in GUI-only development build: ' + fullname)
    sys.meta_path.insert(0, ImportBoundary())
    from PyQt6 import QtCore, QtGui, QtWidgets
    if QtCore.qVersion() != '6.11.2':raise RuntimeError('Qualified corrected Qt runtime required')
    def denied(*args, **kwargs):raise RuntimeError('Operation disabled in GUI-only development profile')
    for name in ('start', 'startCommand', 'startDetached', 'execute', 'open'):
        setattr(QtCore.QProcess, name, denied)
    QtGui.QDesktopServices.openUrl = denied
    for name in ('getOpenFileName','getOpenFileNames','getSaveFileName','getExistingDirectory'):
        setattr(QtWidgets.QFileDialog, name, denied)
    OriginalSettings = QtCore.QSettings
    class PrivateSettings(OriginalSettings):
        def __init__(self, *args, **kwargs):
            super().__init__(str(session / 'config/settings.ini'), OriginalSettings.Format.IniFormat)
            self.setFallbacksEnabled(False)
    QtCore.QSettings = PrivateSettings
    from configuration import paths
    paths.user_home = lambda: str(session / 'home')
    paths.read_workspace = lambda *a, **k: ('2', str(session / 'projects'))
    from configuration.Appconfig import Appconfig
    original_workspace = Appconfig.load_workspace.__func__
    def private_workspace(cls):
        original_workspace(cls)
        cls.dictPath['path'] = str(session / 'home/.esim/legacy-project-registry.json')
    Appconfig.load_workspace = classmethod(private_workspace)
    Appconfig.load_last_project = lambda self: None
    Appconfig.load_project_explorer = classmethod(lambda cls: cls.project_explorer.clear())
    from frontEnd.SnapshotStore import SnapshotStore
    SnapshotStore.list_projects = lambda *a, **k: []
    from frontEnd.TimeExplorer import TimeExplorer
    TimeExplorer.load_last_snapshots = lambda *a, **k: None
    from frontEnd import theme_utils
    theme_utils.system_is_dark = lambda *a, **k: False
    from frontEnd import Application
    from configuration.project_runtime.runtime_paths import RuntimePaths
    from configuration.project_runtime.managed_files import Store
    from configuration.project_runtime.core import ProjectSession
    from configuration.project_runtime.panel import ProjectPanel
    from configuration.circuit_runtime.execution import NativeGate, DividerExecutor
    from configuration.circuit_runtime.panel import CircuitPanel
    runtime = RuntimePaths(resources, session, session.parent)
    runtime.prepare()
    projects = ProjectSession(Store(runtime))
    manifest = json.loads((resources / 'development-build.json').read_text())
    native_gate[0] = NativeGate(resources / 'native/ngspice47/bin/ngspice', manifest['ngspice_sha256'], session)
    executor = DividerExecutor(native_gate[0])
    Application.Application._refresh_recent_projects_menu = lambda self: None
    def operation(method):
        def call(window, *args):
            return window._managed_panel.invoke(getattr(window._managed_panel, method))
        return call
    for name, method in [('new_project','new_project'), ('open_project','open_project'),
                         ('close_project','close_project'), ('change_workspace','workspace')]:
        setattr(Application.Application,name,operation(method))
    def close_application(window, event):
        B = QtWidgets.QMessageBox.StandardButton
        reply = QtWidgets.QMessageBox.question(window, 'Exit', 'Exit eSim development?', B.Yes|B.No, B.No)
        if reply == B.Yes and window._managed_panel.invoke(window._managed_panel.close_project):
            event.accept()
        else:event.ignore()
    Application.Application.closeEvent = close_application
    original = Application.Application._build_menu_bar
    def menu(window, *args, **kwargs):
        bar = window.menuBar()
        if bar.actions() or bar.parentWidget() is not window:raise RuntimeError('Unexpected menu ownership')
        bar.setNativeMenuBar(False)
        result = original(window, *args, **kwargs)
        if bar.isNativeMenuBar() or tuple(a.text().replace('&','') for a in bar.actions()) != ('File','Edit','View','Tools','Help'):
            raise RuntimeError('Non-native menu qualification assumptions changed')
        for action in window.findChildren(QtGui.QAction):
            if action.menu() is None and action.text().replace('&','').strip() not in {'Exit','Quit'}:
                action.setEnabled(False)
        return result
    Application.Application._build_menu_bar = menu
    original_init = Application.Application.__init__
    def initialize(window, *args, **kwargs):
        original_init(window, *args, **kwargs)
        for button in window.findChildren(QtWidgets.QAbstractButton):button.setEnabled(False)
        for widget in window.findChildren(QtWidgets.QLabel):widget.setOpenExternalLinks(False)
        for widget in window.findChildren(QtWidgets.QTreeWidget):widget.setEnabled(False)
        window._managed_panel = ProjectPanel(window, projects)
        window.addDockWidget(QtCore.Qt.DockWidgetArea.RightDockWidgetArea, window._managed_panel)
        window._circuit_panel = CircuitPanel(window, projects, executor)
        window.addDockWidget(QtCore.Qt.DockWidgetArea.LeftDockWidgetArea, window._circuit_panel)
        for action in (window.newproj, window.openproj, window.closeproj, window.wrkspce):
            action.setEnabled(True)
        file_menu = window.menuBar().actions()[0].menu()
        save_action = QtGui.QAction('Save managed text', window)
        save_action.setShortcut(QtGui.QKeySequence.StandardKey.Save)
        save_action.triggered.connect(lambda: window._managed_panel.invoke(window._managed_panel.save))
        file_menu.addAction(save_action)
        new_file_action = QtGui.QAction('New managed text file', window)
        new_file_action.triggered.connect(lambda: window._managed_panel.invoke(window._managed_panel.new_file))
        file_menu.addAction(new_file_action)
        window.setWindowTitle('eSim 2.6 — unqualified primitive-divider development candidate')

        if automation:
            from configuration.circuit_runtime.gui_frozen_scenario import run as run_gui_scenario
            output = session / 'automation';output.mkdir(mode=0o700)
            polls = [0]
            def when_ready():
                polls[0] += 1
                startup = session / 'home/.esim/startup.log'
                ready = window.isVisible() and startup.exists() and 'startup complete, entering event loop' in startup.read_text()
                if not ready:
                    if polls[0] >= 200:
                        (output / 'scenario.json').write_text(json.dumps({'status':'FAIL_STARTUP_READINESS'}))
                        QtWidgets.QApplication.exit(1)
                    else:QtCore.QTimer.singleShot(50,when_ready)
                    return
                run_gui_scenario(window,window._managed_panel,QtWidgets.QApplication.instance(),output)
            QtCore.QTimer.singleShot(50,when_ready)

    Application.Application.__init__ = initialize
    watchdog = threading.Timer(300, lambda: os._exit(124));watchdog.daemon = True;watchdog.start()
    messages = []
    def message(kind, context, text):
        if len(messages) < 1024:
            messages.append({'kind': kind.name, 'text': text})
            (session / 'qt-messages.json').write_text(json.dumps(messages))
    QtCore.qInstallMessageHandler(message)
    try:
        Application.main(['eSim26CircuitDevelopment'])
    except SystemExit as ended:
        (session / 'qt-exit.json').write_text(json.dumps({'event_loop_exit_code': ended.code, 'source':'Application.main sys.exit(app.exec())'}))
        raise
    finally:
        watchdog.cancel()
        QtCore.qInstallMessageHandler(None)  # M4C callback lifetime correction.
        (session / 'qt-cleanup.json').write_text(json.dumps({'handler_unregistered':True}))


if __name__ == '__main__':
    try:run()
    except Exception as error:
        print('eSim26 development launch refused:', error, file=sys.stderr)
        raise SystemExit(1)
