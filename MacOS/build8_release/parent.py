"""Finder consent and external 300-second worker supervisor; no development tools."""
import hashlib
import json
import os
from pathlib import Path
import platform
import plistlib
import pwd
import signal
import subprocess
import sys
import time

from .control import (IDENTIFIER, claim_qualification, inventory, load,
                      new_session, require, state_root, worker_grant)
from MacOS.mentor_candidate.control import supervise, write_new

CLI_SHA = '91c839356ea59f531a61bcfeb21cec23afa3361cb6471ed42cebb2d85aa24c4d'
EDITOR_SHA = 'a7c464ae544f1d572287aca808eae72c65f6973e8dc308d8514c67a63fe3f8d4'


def inspect_application():
    require(getattr(sys, 'frozen', False) and sys.platform == 'darwin', 'Frozen macOS application required')
    require(os.uname().machine == 'arm64' and sys.version_info[:3] == (3, 11, 18),
            'Qualified ARM64 Python 3.11.18 runtime required')
    require(platform.mac_ver()[0] == '27.2', 'This development candidate is qualified only for macOS 27.2')
    app = Path(sys.executable).parent.parent.parent
    info = plistlib.loads((app / 'Contents/Info.plist').read_bytes())
    require(info['CFBundleIdentifier'] == IDENTIFIER and info['CFBundleVersion'] == '8'
            and app.name == 'eSim26Build8Development.app', 'Unexpected Build8 artifact')
    subprocess.run(['/usr/bin/codesign', '--verify', '--deep', '--strict', str(app)],
                   capture_output=True, check=True, timeout=60)
    resources = app / 'Contents/Resources'
    raw = (resources / 'development-build.json').read_bytes()
    metadata = json.loads(raw)
    require(metadata['build'] == '8' and metadata['scope'] == 'reviewed-divider-core-spice'
            and metadata['schematic_editing_enabled'] is False, 'Unsupported frozen scope')
    return app, resources, hashlib.sha256(raw).hexdigest(), inventory(app)


def validate_tools(value):
    require(type(value) is dict and set(value) == {'cli', 'editor'}, 'Explicit KiCad tool pair required')
    from MacOS.circuit_candidate.kicad import Executable, Toolset
    cli, editor = value['cli'], value['editor']
    require(type(cli) is str and type(editor) is str, 'Absolute tool paths required')
    c, e = Path(cli), Path(editor)
    require(c.name == 'kicad-cli' and c.parent.name == 'MacOS' and c.parent.parent.name == 'Contents',
            'KiCad.app CLI layout required')
    app = c.parent.parent.parent
    require(app.name == 'KiCad.app' and e == app / 'Contents/Applications/eeschema.app/Contents/MacOS/eeschema',
            'Tools must belong to the same explicit KiCad.app')
    tools = Toolset((10, 0, 8), Executable(c, CLI_SHA), Executable(e, EDITOR_SHA))
    tools.check()
    return {'cli': str(c), 'editor': str(e)}


def run():
    app, resources, manifest_sha, bundle_sha = inspect_application()
    outer = os.environ.pop('ESIM26_BUILD8_QUALIFICATION', None)
    qualification = claim_qualification(outer, bundle_sha, manifest_sha) if outer else None
    base = Path(qualification['base']) if qualification else (
        Path(pwd.getpwuid(os.getuid()).pw_dir) / 'Library/Application Support/eSim26Build8Development')
    base = state_root(base);job = new_session(base)
    for leaf in ('parent-home', 'parent-tmp', 'parent-config', 'parent-cache'):
        (job / leaf).mkdir(mode=0o700)
    for key, leaf in [('HOME', 'parent-home'), ('CFFIXED_USER_HOME', 'parent-home'),
                      ('TMPDIR', 'parent-tmp'), ('XDG_CONFIG_HOME', 'parent-config'), ('XDG_CACHE_HOME', 'parent-cache')]:
        os.environ[key] = str(job / leaf)
    from PyQt6 import QtCore, QtWidgets
    application = QtWidgets.QApplication(['eSim Build8 consent'])
    application.setQuitOnLastWindowClosed(False)
    messages = []
    def handler(kind, context, text):
        if len(messages) < 1024:
            messages.append({'kind': kind.name, 'text': text})
    QtCore.qInstallMessageHandler(handler)
    lock = base / 'active-session.json';locked = False
    try:
        selected_tools = None
        if qualification:
            if qualification['tools'] is not None:
                selected_tools = validate_tools(qualification['tools'])
        elif (base / 'kicad-tools.json').exists():
            try:
                selected_tools = validate_tools(load(base / 'kicad-tools.json'))
            except (OSError, ValueError, RuntimeError):
                selected_tools = None
        elif Path('/Applications/KiCad/KiCad.app').is_dir():
            candidate = Path('/Applications/KiCad/KiCad.app')
            try:
                selected_tools = validate_tools({'cli': str(candidate / 'Contents/MacOS/kicad-cli'),
                    'editor': str(candidate / 'Contents/Applications/eeschema.app/Contents/MacOS/eeschema')})
            except (OSError, ValueError, RuntimeError):
                selected_tools = None
        dialog = QtWidgets.QDialog();dialog.setWindowTitle('eSim 2.6 — Build 8 development preview')
        layout = QtWidgets.QVBoxLayout(dialog)
        label = QtWidgets.QLabel('Restricted ARM64 / macOS 27.2 preview.\n\n'
            'Project and text files persist in this application’s private workspace.\n'
            'No automatic project restoration or access to personal projects.\n'
            'Schematic viewing is a read-only preview of the reviewed Divider.\n'
            'KiCad editor, schematic editing and Save As are disabled.\n\n'
            'One session lasts at most 300 seconds: exit normally before the limit.\n'
            'With verified external KiCad 10.0.8, consent permits one Divider XML export\n'
            '(60 seconds) and one bundled ngspice simulation (20 seconds).\n'
            'Other native tools, arbitrary circuits, libraries, HDL and network actions stay disabled.')
        layout.addWidget(label)
        tool_label = QtWidgets.QLabel();layout.addWidget(tool_label)
        def describe():
            tool_label.setText('KiCad 10.0.8 verified — managed Divider export available' if selected_tools
                               else 'KiCad unavailable — project/text work only; export remains disabled')
        describe()
        locate = QtWidgets.QPushButton('Locate external KiCad 10.0.8…');layout.addWidget(locate)
        def choose_tool():
            nonlocal selected_tools
            value, ok = QtWidgets.QInputDialog.getText(dialog, 'External prerequisite', 'Exact path to KiCad.app:')
            if not ok:
                return
            try:
                candidate = Path(value)
                selected_tools = validate_tools({'cli': str(candidate / 'Contents/MacOS/kicad-cli'),
                    'editor': str(candidate / 'Contents/Applications/eeschema.app/Contents/MacOS/eeschema')})
                pending = base / ('tools-' + job.name + '.json');write_new(pending, selected_tools)
                os.replace(pending, base / 'kicad-tools.json');describe()
            except (OSError, ValueError, RuntimeError) as exc:
                QtWidgets.QMessageBox.warning(dialog, 'KiCad remains disabled', str(exc))
        locate.clicked.connect(choose_tool)
        selection = []
        start = QtWidgets.QPushButton('Start supervised session');layout.addWidget(start)
        start.clicked.connect(lambda: (selection.append(True), dialog.accept()))
        cancel = QtWidgets.QPushButton('Cancel');layout.addWidget(cancel);cancel.clicked.connect(dialog.reject)
        if qualification:
            locate.setEnabled(False)
            from PyQt6 import QtTest
            def approve_exact():
                require(dialog.isVisible(), 'Consent window not visible')
                dialog.grab().save(str(job / 'consent.png'))
                QtTest.QTest.mouseClick(start, QtCore.Qt.MouseButton.LeftButton)
            QtCore.QTimer.singleShot(100, approve_exact)
        if dialog.exec() != QtWidgets.QDialog.DialogCode.Accepted:
            write_new(job / 'cancelled.json', {'worker_launched': False});return 0
        require(selection == [True], 'Affirmative session consent required')
        mode = qualification['mode'] if qualification else 'manual'
        if selected_tools is not None:
            # Verify the complete containing bundle: nested KiCad executables
            # intentionally use cross-bundle framework links.
            tool_app = Path(selected_tools['cli']).parent.parent.parent
            check = subprocess.run(['/usr/bin/codesign','--verify','--deep','--strict',str(tool_app)],
                                   capture_output=True,text=True,timeout=120)
            write_new(job/'kicad-signature.json',{'os_exit_code':check.returncode,
                'stderr':check.stderr,'maximum_seconds':120})
            require(check.returncode==0,'External KiCad signature integrity failed')
        grant = worker_grant(job, base, bundle_sha, manifest_sha, mode, selected_tools,
                             automatic=bool(qualification), consent=True)
        write_new(lock, {'session': str(job), 'nonce': grant['nonce']});locked = True
        write_new(job / 'consent.json', {'mode': mode, 'native_tools': selected_tools is not None,
            'maximum_seconds': 300, 'inventory_sha256': bundle_sha, 'automatic_retries': False})
        env = {k: v for k, v in os.environ.items() if not k.startswith(('PYTHON', 'QT_', 'QML_', 'DYLD_', 'ESIM'))}
        env.update(ESIM26_BUILD8_WORKER_APPROVAL=str(job / 'authorization.json'),
                   PYTHONNOUSERSITE='1', PYTHONDONTWRITEBYTECODE='1')
        with (job / 'stdout.log').open('xb') as out, (job / 'stderr.log').open('xb') as err:
            child = subprocess.Popen([sys.executable, '--build8-worker'], cwd=job, env=env,
                                     stdout=out, stderr=err, start_new_session=True)
            def terminate(process):
                os.killpg(process.pid, signal.SIGTERM)
                try:
                    process.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    os.killpg(process.pid, signal.SIGKILL)
            result = supervise(child, clock=time.monotonic, pause=time.sleep,
                               events=application.processEvents, terminate=terminate)
        write_new(job / 'process-result.json', result)
        require(result['os_exit_code'] == 0 and not result['backstop_termination'], 'Worker did not exit normally; no retry')
        require(load(job / 'qt-exit.json')['event_loop_exit_code'] == 0
                and load(job / 'qt-cleanup.json')['handler_unregistered'] is True, 'Qt lifecycle incomplete')
        if qualification:
            scenario = json.loads((job / 'scenario.json').read_text())
            require(scenario['status'] == 'PASS' and not scenario['errors']
                    and all(v is True for v in scenario['checks'].values()), 'Functional qualification failed')
            result['checks_passed'] = len(scenario['checks'])
        require(inventory(app) == bundle_sha, 'Application inventory changed')
        result.update(status='PASS' if qualification else 'NORMAL_EXIT_MANUAL_OBSERVATIONS_REQUIRED',
                      inventory_sha256=bundle_sha, manifest_sha256=manifest_sha)
        write_new(job / 'result.json', result)
        if qualification and mode == 'first':
            write_new(base / 'first-qualification-pass.json', result)
        if not qualification:
            QtWidgets.QMessageBox.information(None, 'Session finished', 'The application exited normally.\n'
                'Your managed projects remain available next launch.\nPrivate diagnostics: ' + str(job))
        return 0
    except Exception as exc:
        write_new(job / 'FAILED.json', {'error': repr(exc), 'automatic_retry': False})
        if not qualification:
            QtWidgets.QMessageBox.critical(None, 'Session stopped', str(exc) + '\nEvidence: ' + str(job))
        return 1
    finally:
        if locked:
            current = load(lock)
            if current['session'] == str(job):
                lock.unlink()
        QtCore.qInstallMessageHandler(None)
        write_new(job / 'parent-qt-cleanup.json', {'handler_unregistered': True, 'messages': messages})
        application.quit()
