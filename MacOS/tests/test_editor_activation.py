"""Portable regressions for the demonstrated focus/selection and new grant scope."""
import ast
import hashlib
import json
from pathlib import Path
import tempfile
import types
import unittest
from unittest import mock
from MacOS import esim26_project_v5_entry as entry


class EditorActivationTests(unittest.TestCase):
    def test_clicking_current_file_does_not_reload_or_discard_dirty_text(self):
        path=Path(__file__).resolve().parents[1]/'project_candidate/panel.py'
        cls=next(n for n in ast.parse(path.read_text()).body if isinstance(n,ast.ClassDef))
        method=next(n for n in cls.body if isinstance(n,ast.FunctionDef) and n.name=='open_file')
        qt=types.SimpleNamespace(Qt=types.SimpleNamespace(FocusReason=types.SimpleNamespace(OtherFocusReason=1)))
        ns={'QtCore':qt};exec(compile(ast.Module(body=[method],type_ignores=[]),str(path),'exec'),ns)
        session=types.SimpleNamespace(document=types.SimpleNamespace(path=Path('/synthetic/review.txt')),text='unsaved',open_file=mock.Mock())
        panel=types.SimpleNamespace(session=session,editor=mock.Mock(),refresh=mock.Mock())
        ns['open_file'](panel,'review.txt');session.open_file.assert_not_called();panel.refresh.assert_not_called()
        panel.editor.setFocus.assert_called_once();self.assertEqual(session.text,'unsaved')


class AutomationGrantTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parents[1]/'.migration-work');self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name);self.resources=self.root/'Fixture.app/Contents/Resources';self.resources.mkdir(parents=True)
        manifest=json.dumps({'automation_driver_sha256':'a'*64}).encode();(self.resources/'development-build.json').write_bytes(manifest)
        self.session=self.root/'session';self.session.mkdir(mode=0o700);(self.session/'control').mkdir(mode=0o700)
        self.path=self.session/'control/authorization.json'
        self.record={'scope':entry.SCOPE,'build_manifest_sha256':hashlib.sha256(manifest).hexdigest(),
          'bundle_inventory_sha256':entry.bundle_inventory_digest(self.resources.parent.parent),'session':str(self.session),
          'nonce':'b'*64,'maximum_seconds':300,'explicit_gui_authorization':True,'automation':True,'scenario_sha256':'a'*64}
    def write(self):self.path.write_text(json.dumps(self.record));self.path.chmod(0o600)
    def test_exact_automation_grant_claims_once(self):
        self.write();self.assertEqual(entry.claim_session(self.resources,str(self.path)),self.session)
        with self.assertRaises(FileExistsError):entry.claim_session(self.resources,str(self.path))
    def test_old_manual_scope_cannot_authorize_automation(self):
        self.record['scope']='esim26-managed-projects-v1';self.write()
        with self.assertRaises(RuntimeError):entry.claim_session(self.resources,str(self.path))
        self.assertFalse(self.path.with_name('attempt.json').exists())
    def test_missing_mode_wrong_driver_and_nonboolean_mode_rejected(self):
        for key,value in [('scenario_sha256','c'*64),('automation',1),('scenario_sha256',None)]:
            original=self.record[key];self.record[key]=value;self.write()
            with self.assertRaises(RuntimeError):entry.claim_session(self.resources,str(self.path))
            self.record[key]=original
        self.record.pop('automation');self.write()
        with self.assertRaises(RuntimeError):entry.claim_session(self.resources,str(self.path))
    def test_manual_mode_does_not_authorize_scenario(self):
        self.record['automation']=False;self.write()
        with self.assertRaises(RuntimeError):entry.claim_session(self.resources,str(self.path))
        self.record['scenario_sha256']=None;self.write()
        self.assertEqual(entry.claim_session(self.resources,str(self.path)),self.session)


if __name__=='__main__':unittest.main()
