"""Actual managed lifecycle with temporary fixtures; fake UI port, no Qt/app launch."""
import ast
import hashlib
import json
import os
from pathlib import Path
import tempfile
import types
import unittest
from unittest import mock

from MacOS.project_candidate.core import ProjectSession
from MacOS.project_candidate.managed_files import Store, ConflictError
from MacOS.project_candidate.runtime_paths import RuntimePaths, IsolationError
from MacOS import esim26_project_entry as entry


class ProjectCandidateTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parents[1]/'.migration-work')
        self.addCleanup(self.temp.cleanup);self.root=Path(self.temp.name)
        self.resources=self.root/'resources';self.resources.mkdir()
        self.sandbox=self.root/'sandbox';self.sandbox.mkdir()
        (self.sandbox/'.esim-development-sandbox').write_text('synthetic')
        self.runtime=RuntimePaths(self.resources,self.sandbox/'state',self.sandbox);self.runtime.prepare()
        self.store=Store(self.runtime);self.model=ProjectSession(self.store)

    def edited(self):
        self.model.create('Fixture');self.model.new_file('review.txt');self.model.edit('edited synthetic text\n')

    def test_create_save_close_reopen_and_manual_configuration_reload(self):
        self.model.choose_workspace(self.runtime.writable('projects'));self.edited()
        self.model.save();self.model.set_wrap(True);project=self.model.current
        self.assertTrue(self.model.close());self.model.open(project)
        self.assertEqual(self.model.open_file('review.txt'),'edited synthetic text\n')
        restart=ProjectSession(self.store)
        self.assertIsNone(restart.current)  # Never restore a project automatically.
        self.assertTrue(restart.wrap);self.assertEqual(restart.recent,[str(project)])
        restart.open(project);self.assertEqual(restart.open_file('review.txt'),'edited synthetic text\n')

    def test_cancel_keeps_project_buffer_and_history(self):
        self.edited();before=self.store.read(self.model.history);document=self.model.document
        self.assertFalse(self.model.close('cancel'))
        self.assertTrue(self.model.dirty);self.assertIs(self.model.document,document)
        self.assertEqual(self.store.read(self.model.history),before)

    def test_save_failure_keeps_unsaved_data(self):
        self.edited();document=self.model.document
        with mock.patch.object(document,'save',side_effect=OSError('synthetic disk full')):
            with self.assertRaises(OSError):self.model.close('save')
        self.assertIs(self.model.document,document);self.assertTrue(self.model.dirty)
        self.assertIsNotNone(self.model.current)

    def test_history_failure_before_discard_does_not_clear_or_hide_editor(self):
        self.edited();document=self.model.document;current=self.model.current;old=self.store.write
        def fail(path,*a,**kw):
            if Path(path)==self.model.history:raise OSError('synthetic history failure')
            return old(path,*a,**kw)
        with mock.patch.object(self.store,'write',side_effect=fail):
            with self.assertRaises(OSError):self.model.close('discard')
        self.assertEqual(self.model.current,current);self.assertIs(self.model.document,document)
        self.assertTrue(self.model.dirty);self.assertTrue(self.model.stopped)
        self.assertIsNotNone(self.model.recovery_path)
        self.assertEqual(json.loads(self.store.read(self.model.recovery_path))['text'],'edited synthetic text\n')
        with self.assertRaises(IsolationError):self.model.save()

    def test_history_failure_after_save_retains_visible_coherent_project(self):
        self.edited();old=self.store.write
        def fail(path,*a,**kw):
            if Path(path)==self.model.history:raise OSError('history unavailable')
            return old(path,*a,**kw)
        with mock.patch.object(self.store,'write',side_effect=fail):
            with self.assertRaises(OSError):self.model.close('save')
        self.assertIsNotNone(self.model.document);self.assertIsNotNone(self.model.current)
        self.assertFalse(self.model.dirty)
        self.assertEqual(self.store.read(self.model.document.path),b'edited synthetic text\n')

    def test_ui_close_callback_does_not_clear_buffer_after_failed_history(self):
        self.edited()
        path=Path(__file__).resolve().parents[1]/'project_candidate/panel.py'
        cls=next(n for n in ast.parse(path.read_text()).body if isinstance(n,ast.ClassDef))
        method=next(n for n in cls.body if isinstance(n,ast.FunctionDef) and n.name=='close_project')
        box=types.SimpleNamespace(StandardButton=types.SimpleNamespace(Save=1,Discard=2,Cancel=4),question=lambda *a:2)
        ns={'QtWidgets':types.SimpleNamespace(QMessageBox=box)}
        exec(compile(ast.Module(body=[method],type_ignores=[]),str(path),'exec'),ns)
        panel=types.SimpleNamespace(session=self.model,refresh=mock.Mock())
        with mock.patch.object(self.model,'_persist',side_effect=OSError('synthetic history failure')):
            with self.assertRaises(OSError):ns['close_project'](panel)
        panel.refresh.assert_not_called();self.assertTrue(self.model.dirty)

    def test_discard_commits_close_without_saving_text(self):
        self.edited();project=self.model.current
        self.assertTrue(self.model.close('discard'));self.assertIsNone(self.model.document)
        self.model.open(project);self.assertEqual(self.model.open_file('review.txt'),'')

    def test_external_modification_conflict_preserves_both_versions(self):
        self.edited();path=self.model.document.path;path.write_bytes(b'external modification')
        with self.assertRaises(ConflictError):self.model.save()
        self.assertEqual(path.read_bytes(),b'external modification');self.assertTrue(self.model.dirty)

    def test_project_switch_and_open_buffer_cannot_strand_unsaved_text(self):
        self.edited()
        for fn in [lambda:self.model.create('Other'),lambda:self.model.open(self.model.current),
                   lambda:self.model.open_file('review.txt'),lambda:self.model.new_file('other.txt')]:
            with self.assertRaises(IsolationError):fn()
        self.assertTrue(self.model.dirty)

    def test_unsafe_names_paths_and_workspace_changes_rejected(self):
        for value in ('../outside','/absolute','a/b','a\\b','.hidden'):
            with self.assertRaises(IsolationError):self.model.create(value)
        with self.assertRaises(IsolationError):self.model.choose_workspace(self.root)
        self.model.create('Fixture')
        for leaf in ('../review.txt','/outside.txt','Fixture.proj','circuit.kicad_sch','model.so'):
            with self.assertRaises(IsolationError):self.model.new_file(leaf)

    def test_symlink_and_hardlink_escapes_rejected(self):
        self.model.create('Fixture');outside=self.root/'outside';outside.write_text('private')
        (self.model.current/'linked.txt').symlink_to(outside)
        with self.assertRaises(IsolationError):self.model.open_file('linked.txt')
        os.link(outside,self.model.current/'hard.txt')
        with self.assertRaises(IsolationError):self.model.open_file('hard.txt')
        self.assertEqual(outside.read_text(),'private')

    def test_foreign_project_and_invalid_anchor_rejected(self):
        foreign=self.runtime.state/'projects/Foreign';foreign.mkdir();(foreign/'Foreign.proj').write_text('foreign')
        with self.assertRaises(IsolationError):self.model.open(foreign)
        self.model.create('Fixture');project=self.model.current;self.model.close()
        (project/'Fixture.proj').write_text('schematicFile ../../outside\n')
        with self.assertRaises(IsolationError):self.model.open(project)

    def test_foreign_recent_configuration_rejected_without_access(self):
        self.model.create('Fixture');raw=json.loads(self.store.read(self.model.history))
        raw['recent']=[str(self.root/'outside')]
        self.model.history.write_text(json.dumps(raw))
        with self.assertRaises(IsolationError):ProjectSession(self.store)

    def test_history_conflict_stops_without_clearing_project(self):
        self.model.create('Fixture');project=self.model.current
        self.model.history.write_bytes(b'changed elsewhere')
        with self.assertRaises(ConflictError):self.model.close()
        self.assertEqual(self.model.current,project);self.assertTrue(self.model.stopped)

    def test_failed_create_does_not_remove_existing_project(self):
        self.model.create('Fixture');project=self.model.current;self.model.close()
        before={p.name:p.read_bytes() for p in project.iterdir()}
        with self.assertRaises(FileExistsError):self.model.create('Fixture')
        self.assertEqual(before,{p.name:p.read_bytes() for p in project.iterdir()})

    def test_spice_text_is_editable_without_executing_tools(self):
        self.model.create('Fixture');self.model.new_file('input.cir')
        self.model.edit('* synthetic netlist; not executed\n.end\n');self.model.save()
        self.assertEqual(self.model.document.path.read_bytes(),b'* synthetic netlist; not executed\n.end\n')

    def test_store_requires_explicit_runtime_and_qt_not_imported(self):
        with self.assertRaises(IsolationError):Store()
        import sys
        self.assertNotIn('PyQt6.QtWidgets',sys.modules)

    def test_atomic_save_failure_preserves_original_and_cleans_temporary_file(self):
        self.edited();path=self.model.document.path;before=path.read_bytes()
        with mock.patch('MacOS.project_candidate.managed_files.os.replace',side_effect=OSError('synthetic replace failure')):
            with self.assertRaises(OSError):self.model.save()
        self.assertEqual(path.read_bytes(),before);self.assertTrue(self.model.dirty)
        self.assertEqual(list(path.parent.glob('.esim-write-*')),[])

    def test_foreign_ownership_rejected(self):
        self.model.create('Fixture')
        with mock.patch('MacOS.project_candidate.managed_files.os.getuid',return_value=os.getuid()+1):
            with self.assertRaises(IsolationError):self.model.new_file('review.txt')

    def test_create_history_failure_preserves_complete_owned_project_and_stops(self):
        old=self.store.write
        def fail(path,*a,**kw):
            if Path(path)==self.model.history:raise OSError('history failure')
            return old(path,*a,**kw)
        with mock.patch.object(self.store,'write',side_effect=fail):
            with self.assertRaises(OSError):self.model.create('Fixture')
        self.assertIsNone(self.model.current);self.assertTrue(self.model.stopped)
        self.assertEqual(self.store.project(self.model.workspace/'Fixture'),self.model.workspace/'Fixture')

    def test_missing_authorization_refused_before_qt_import(self):
        with self.assertRaises(RuntimeError):entry.claim_session(self.resources,None)

    def test_new_scope_one_claim_and_replay_refusal(self):
        resources=self.root/'Candidate.app/Contents/Resources';resources.mkdir(parents=True)
        (resources/'development-build.json').write_text('synthetic')
        session=self.root/'fresh-claim';session.mkdir(mode=0o700);control=session/'control';control.mkdir(mode=0o700)
        approval=control/'authorization.json'
        record={'scope':entry.SCOPE,'build_manifest_sha256':hashlib.sha256(b'synthetic').hexdigest(),
                'bundle_inventory_sha256':entry.bundle_inventory_digest(resources.parent.parent),'session':str(session),
                'nonce':'c'*64,'maximum_seconds':300,'explicit_gui_authorization':True}
        approval.write_text(json.dumps(record));approval.chmod(0o600)
        self.assertEqual(entry.claim_session(resources,str(approval)),session)
        with self.assertRaises(FileExistsError):entry.claim_session(resources,str(approval))

    def test_new_scope_refuses_old_approval_without_consumption(self):
        resources=self.root/'Fixture.app/Contents/Resources';resources.mkdir(parents=True)
        (resources/'development-build.json').write_text('synthetic')
        session=self.root/'approval';session.mkdir(mode=0o700);(session/'control').mkdir(mode=0o700)
        approval=session/'control/authorization.json'
        record={'scope':'esim26-frozen-gui-only-v1','build_manifest_sha256':hashlib.sha256(b'synthetic').hexdigest(),
                'bundle_inventory_sha256':entry.bundle_inventory_digest(resources.parent.parent),'session':str(session),
                'nonce':'b'*64,'maximum_seconds':300,'explicit_gui_authorization':True}
        approval.write_text(json.dumps(record));approval.chmod(0o600)
        with self.assertRaises(RuntimeError):entry.claim_session(resources,str(approval))
        self.assertFalse(approval.with_name('attempt.json').exists())

    def test_profile_retains_tool_and_network_guards(self):
        source=Path(entry.__file__).read_text()
        for text in ('subprocess.','socket.','os.posix_spawn','QProcess','openUrl','getExistingDirectory',
                     'setNativeMenuBar(False)','qInstallMessageHandler(None)','os.O_EXCL','ESIM26_PROJECT_APPROVAL'):
            self.assertIn(text,source)
        self.assertIn("SCOPE = 'esim26-managed-projects-v1'",source)


if __name__=='__main__':unittest.main()
