"""Pure approval/profile tests only; no Qt imports or application launch."""
import hashlib
import json
import os
from pathlib import Path
import tempfile
import unittest

from MacOS import esim26_development_entry as entry


class FrozenProfileTests(unittest.TestCase):
    def setUp(self):
        parent=Path(__file__).resolve().parents[1]/'.migration-work'
        self.temp=tempfile.TemporaryDirectory(prefix='frozen-profile-synthetic-',dir=parent)
        self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        self.resources=self.root/'Fixture.app/Contents/Resources';self.resources.mkdir(parents=True)
        (self.resources/'development-build.json').write_bytes(b'synthetic build identity')
        self.session=self.root/'session';self.session.mkdir(mode=0o700)
        control=self.session/'control';control.mkdir(mode=0o700)
        self.approval=control/'authorization.json'
        self.record={'scope':entry.SCOPE,'build_manifest_sha256':hashlib.sha256(b'synthetic build identity').hexdigest(),
          'bundle_inventory_sha256':entry.bundle_inventory_digest(self.resources.parent.parent),
          'session':str(self.session),'nonce':'a'*64,'maximum_seconds':300,'explicit_gui_authorization':True}

    def write(self):
        self.approval.write_text(json.dumps(self.record));self.approval.chmod(0o600)

    def test_no_implicit_approval(self):
        with self.assertRaises(RuntimeError):entry.claim_session(self.resources,None)

    def test_one_claim_and_replay_refusal(self):
        self.write();self.assertEqual(entry.claim_session(self.resources,str(self.approval)),self.session)
        with self.assertRaises(FileExistsError):entry.claim_session(self.resources,str(self.approval))

    def test_wrong_scope_and_build_refused(self):
        for key,value in [('scope','old-consumed-gui-profile'),('build_manifest_sha256','0'*64),('maximum_seconds',True),('explicit_gui_authorization',1)]:
            old=self.record[key];self.record[key]=value;self.write()
            with self.assertRaises(RuntimeError):entry.claim_session(self.resources,str(self.approval))
            self.record[key]=old

    def test_nonempty_session_is_not_adopted(self):
        self.write();(self.session/'personal-project').mkdir()
        with self.assertRaises(RuntimeError):entry.claim_session(self.resources,str(self.approval))

    def test_changed_bundle_refused(self):
        self.write();(self.resources/'unexpected').write_bytes(b'changed artifact')
        with self.assertRaises(RuntimeError):entry.claim_session(self.resources,str(self.approval))

    def test_duplicate_approval_keys_refused(self):
        self.write();text=self.approval.read_text()
        self.approval.write_text(text[:-1]+',"scope":"'+entry.SCOPE+'"}')
        with self.assertRaises(RuntimeError):entry.claim_session(self.resources,str(self.approval))

    def test_unsafe_permissions_and_links_refused(self):
        self.write();self.approval.chmod(0o644)
        with self.assertRaises(RuntimeError):entry.claim_session(self.resources,str(self.approval))
        self.approval.chmod(0o600);alias=self.root/'alias';alias.symlink_to(self.session,target_is_directory=True)
        with self.assertRaises(RuntimeError):entry.claim_session(self.resources,str(alias/'control/authorization.json'))

    def test_profile_import_does_not_import_qt(self):
        import sys
        self.assertNotIn('PyQt6.QtWidgets',sys.modules)


if __name__=='__main__':unittest.main()
