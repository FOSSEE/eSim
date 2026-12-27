"""Synthetic controls only; does not import Qt or run application/native tools."""
import json
import os
from pathlib import Path
import stat
import tempfile
import unittest
from unittest.mock import patch

from build8_release import control as c


class Controls(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='build8-release-controls-')
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.base = self.root / 'state'
        self.bundle = 'a' * 64;self.manifest = 'b' * 64

    def grant(self, mode='manual', tools=None, automatic=False):
        job = c.new_session(self.base)
        value = c.worker_grant(job,self.base,self.bundle,self.manifest,mode,tools,automatic,True)
        return job,value

    def claim(self, job):
        with patch.object(c.os,'getppid',return_value=os.getpid()):
            return c.claim_worker(job/'authorization.json',self.bundle,self.manifest)

    def test_private_persistent_state(self):
        c.state_root(self.base);first = (self.base/'.esim-development-sandbox').read_bytes()
        c.state_root(self.base)
        self.assertEqual((self.base/'.esim-development-sandbox').read_bytes(),first)
        self.assertEqual(stat.S_IMODE(self.base.stat().st_mode),0o700)

    def test_no_adopting_foreign_directory(self):
        self.base.mkdir(mode=0o700)
        with self.assertRaises(OSError):c.state_root(self.base)

    def test_wrong_state_marker(self):
        c.state_root(self.base)
        (self.base/'.esim-development-sandbox').write_text('{"profile":"foreign","schema":1}')
        with self.assertRaises(RuntimeError):c.state_root(self.base)

    def test_symlink_state(self):
        (self.root/'real').mkdir();self.base.symlink_to(self.root/'real')
        with self.assertRaises(RuntimeError):c.state_root(self.base)

    def test_claim_once(self):
        job,value=self.grant();grant,base,session=self.claim(job)
        self.assertEqual(grant['nonce'],value['nonce']);self.assertEqual(base,self.base)
        self.assertEqual(session,job)
        with self.assertRaises(FileExistsError):self.claim(job)

    def test_native_default_absent(self):
        job,g=self.grant();self.assertFalse(g['native_export']);self.assertFalse(g['native_simulation'])
        self.claim(job)

    def test_explicit_native_pair(self):
        job,g=self.grant(tools={'cli':'/synthetic/kicad-cli','editor':'/synthetic/eeschema'})
        self.assertTrue(g['native_export']);self.assertTrue(g['native_simulation']);self.claim(job)

    def test_reopen_zero_native(self):
        job,g=self.grant('reopen',None,True)
        self.assertFalse(g['native_export']);self.assertFalse(g['native_simulation']);self.claim(job)

    def test_wrong_bundle(self):
        job,g=self.grant()
        with patch.object(c.os,'getppid',return_value=os.getpid()):
            with self.assertRaises(RuntimeError):c.claim_worker(job/'authorization.json','c'*64,self.manifest)
        self.assertFalse((job/'worker-consumed.json').exists())

    def test_wrong_parent(self):
        job,g=self.grant()
        with patch.object(c.os,'getppid',return_value=-1):
            with self.assertRaises(RuntimeError):c.claim_worker(job/'authorization.json',self.bundle,self.manifest)

    def test_wrong_limits(self):
        job,g=self.grant();g['maximum_seconds']=301
        (job/'authorization.json').write_text(json.dumps(g))
        with self.assertRaises(RuntimeError):self.claim(job)

    def test_conflicting_native_flags(self):
        job,g=self.grant();g['native_export']=True
        (job/'authorization.json').write_text(json.dumps(g))
        with self.assertRaises(RuntimeError):self.claim(job)

    def test_bad_nonce(self):
        job,g=self.grant();g['nonce']='not-a-nonce';(job/'authorization.json').write_text(json.dumps(g))
        with self.assertRaises(RuntimeError):self.claim(job)

    def test_no_consent(self):
        job=c.new_session(self.base)
        with self.assertRaises(RuntimeError):c.worker_grant(job,self.base,self.bundle,self.manifest,'manual',None,False,False)

    def test_duplicate_json(self):
        p=self.root/'private.json';c.write_new(p,{})
        p.write_text('{"x":1,"x":2}')
        with self.assertRaises(RuntimeError):c.load(p)

    def test_permissions(self):
        p=self.root/'private.json';c.write_new(p,{});p.chmod(0o644)
        with self.assertRaises(RuntimeError):c.load(p)

    def test_inventory_symlink_escape(self):
        app=self.root/'app';app.mkdir();(app/'escape').symlink_to(self.root)
        with self.assertRaises(RuntimeError):c.inventory(app)

    def test_inventory_detects_changes(self):
        app=self.root/'app';app.mkdir();f=app/'file';f.write_bytes(b'a');first=c.inventory(app)
        f.write_bytes(b'b');self.assertNotEqual(first,c.inventory(app))

    def test_fixed_bundle_internal_native_link(self):
        contents=self.root/'Contents';resources=contents/'Resources';resources.mkdir(parents=True)
        native=contents/'Frameworks/native';(native/'ngspice47/bin').mkdir(parents=True)
        binary=native/'ngspice47/bin/ngspice';binary.write_bytes(b'synthetic non-executed bytes')
        (resources/'native').symlink_to(native,target_is_directory=True)
        self.assertEqual(c.bundled_native(resources,contents),binary)

    def test_bundle_native_link_escape(self):
        contents=self.root/'Contents';resources=contents/'Resources';resources.mkdir(parents=True)
        other=self.root/'outside';(other/'ngspice47/bin').mkdir(parents=True)
        (other/'ngspice47/bin/ngspice').write_bytes(b'not approved')
        (resources/'native').symlink_to(other,target_is_directory=True)
        with self.assertRaises(RuntimeError):c.bundled_native(resources,contents)

    def test_unexpected_native_anchor(self):
        with self.assertRaises(RuntimeError):c.bundled_native(self.root/'other',self.root/'Contents')

    def test_external_qualification_closed(self):
        p=self.root/'qualification.json';c.write_new(p,{'scope':'wrong'})
        with self.assertRaises(RuntimeError):c.claim_qualification(p,self.bundle,self.manifest)

    def test_external_qualification_once(self):
        p=self.root/'qualification.json'
        c.write_new(p,{'scope':c.QUALIFICATION,'inventory_sha256':self.bundle,'manifest_sha256':self.manifest,
            'base':str(self.base),'nonce':'d'*64,'maximum_seconds':300,'mode':'first',
            'explicit_gui_authorization':True,'tools':{'cli':'/synthetic','editor':'/synthetic'}})
        self.assertEqual(c.claim_qualification(p,self.bundle,self.manifest)['mode'],'first')
        with self.assertRaises(FileExistsError):c.claim_qualification(p,self.bundle,self.manifest)

    def test_action_checked_bool_does_not_override_method(self):
        from build8_release.actions import project_action
        from types import SimpleNamespace
        called=[]
        panel=SimpleNamespace(invoke=lambda callback:callback(),new_project=lambda:called.append('new'))
        window=SimpleNamespace(_managed_panel=panel)
        project_action('new_project')(window,False)
        project_action('new_project')(window,True)
        self.assertEqual(called,['new','new'])

    def test_action_close_cancel_return_preserved(self):
        from build8_release.actions import project_action
        from types import SimpleNamespace
        panel=SimpleNamespace(invoke=lambda callback:callback(),close_project=lambda:False)
        self.assertIs(project_action('close_project')(SimpleNamespace(_managed_panel=panel),False),False)

    def test_unknown_project_action_refused(self):
        from build8_release.actions import project_action
        with self.assertRaises(ValueError):project_action('external_tool')


if __name__=='__main__':unittest.main(verbosity=2)
