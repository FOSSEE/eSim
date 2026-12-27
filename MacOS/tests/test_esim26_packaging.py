"""Mock pkgbuild and pure resource-root function tests; no native build or GUI."""
import ast
import hashlib
import json
import os
from pathlib import Path
import plistlib
import struct
import tempfile
import types
import unittest
from unittest import mock

from MacOS import create_esim26_pkg as recipe


class PackagingRecipeTests(unittest.TestCase):
    def setUp(self):
        parent=Path(recipe.__file__).parent/'.migration-work'
        self.temp=tempfile.TemporaryDirectory(prefix='packaging-synthetic-',dir=parent)
        self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        self.app=self.root/'eSim26Development.app'
        (self.app/'Contents/MacOS').mkdir(parents=True)
        self.info={'CFBundleIdentifier':'org.example.esim26.dev','CFBundleShortVersionString':'2.6.0',
                   'CFBundleExecutable':'eSim26','LSMinimumSystemVersion':'13.0'}
        self.write_info()
        binary=self.app/'Contents/MacOS/eSim26'
        binary.write_bytes(struct.pack('<II',0xfeedfacf,0x0100000c)+b'\0'*24)
        binary.chmod(0o755)
        self.calls=[]
        patch=mock.patch.object(recipe,'MACOS_ROOT',self.root);patch.start();self.addCleanup(patch.stop)

    def write_info(self):
        (self.app/'Contents/Info.plist').write_bytes(plistlib.dumps(self.info))

    def runner(self,command,**kwargs):
        self.calls.append(command)
        Path(command[-1]).write_bytes(b'inert synthetic package sentinel; not installable')
        return types.SimpleNamespace(returncode=0)

    def build(self,run='one'):
        return recipe.build(self.app,run,self.app.name,'org.example.esim26.dev','org.example.esim26.pkg',self.runner)

    def test_unsigned_hook_free_recipe_and_preserved_app(self):
        before=recipe.inventory(self.app);result=self.build()
        self.assertEqual(recipe.inventory(self.app),before)
        self.assertFalse(result['installed']);self.assertFalse(result['release_ready'])
        self.assertNotIn('--scripts',self.calls[0]);self.assertNotIn('--sign',self.calls[0])
        self.assertEqual(self.calls[0][0],'/usr/bin/pkgbuild')
        self.assertEqual(self.calls[0][self.calls[0].index('--ownership')+1],'recommended')
        self.assertEqual(self.calls[0][self.calls[0].index('--compression')+1],'legacy')
        payload=Path(self.calls[0][self.calls[0].index('--root')+1])
        self.assertEqual(payload.stat().st_mode & 0o7777,0o755)
        self.assertEqual(payload.parent.stat().st_mode & 0o7777,0o700)
        component=Path(self.calls[0][self.calls[0].index('--component-plist')+1])
        self.assertFalse(plistlib.loads(component.read_bytes())[0]['BundleIsRelocatable'])

    def test_run_reuse_and_traversal_refused(self):
        self.build()
        with self.assertRaises(FileExistsError):self.build()
        with self.assertRaises(ValueError):self.build('../escape')
        self.assertEqual(len(self.calls),1)

    def test_legacy_app_and_version_refused(self):
        self.info['CFBundleShortVersionString']='2.5';self.write_info()
        with self.assertRaises(ValueError):self.build()
        self.assertFalse(self.calls)

    def test_wrong_identity_or_missing_metadata_refused(self):
        self.info['CFBundleIdentifier']='org.example.other';self.write_info()
        with self.assertRaises(ValueError):self.build()
        self.info['CFBundleIdentifier']='org.example.esim26.dev';self.info.pop('LSMinimumSystemVersion');self.write_info()
        with self.assertRaises(ValueError):self.build()

    def test_non_arm_bootloader_refused(self):
        (self.app/'Contents/MacOS/eSim26').write_bytes(b'not a Mach-O file')
        with self.assertRaises(ValueError):self.build()

    def test_legacy_app_name_and_receipt_identifier_refused(self):
        with self.assertRaises(ValueError):
            recipe.build(self.app,'legacy',self.app.name,'org.example.esim26.dev','esim.fossee.in',self.runner)
        renamed=self.app.with_name('eSim.app');self.app.rename(renamed);self.app=renamed
        with self.assertRaises(ValueError):self.build()
        self.assertFalse(self.calls)

    def test_malformed_metadata_refused(self):
        (self.app/'Contents/Info.plist').write_bytes(plistlib.dumps([]))
        with self.assertRaises(ValueError):self.build()

    def test_escaping_bundle_link_refused(self):
        (self.app/'Contents/outside').symlink_to(self.root)
        with self.assertRaises(ValueError):self.build()

    def test_internal_bundle_links_preserved(self):
        (self.app/'Contents/alias').symlink_to('MacOS/eSim26')
        self.build()
        self.assertTrue((self.root/'.migration-work/esim26-packages/one/payload'/self.app.name/'Contents/alias').is_symlink())

    def test_native_failure_retains_evidence_and_prevents_reuse(self):
        def fail(*args,**kwargs):raise OSError('synthetic failure')
        with self.assertRaises(OSError):
            recipe.build(self.app,'bad',self.app.name,'org.example.esim26.dev','org.example.esim26.pkg',fail)
        self.assertTrue((self.root/'.migration-work/esim26-packages/bad/FAILED.json').is_file())
        with self.assertRaises(FileExistsError):self.build('bad')


class ResourcePatchTests(unittest.TestCase):
    def setUp(self):
        root=Path(recipe.__file__).parent/'patches/esim-2.6'
        patch=(root/'0001-frozen-macos-resource-root.patch').read_text()
        self.receipt=json.loads((root/'0001-frozen-macos-resource-root.json').read_text())
        self.assertEqual(hashlib.sha256(patch.encode()).hexdigest(),self.receipt['patch_sha256'])
        # Reconstruct the single changed hunk, then test only repo_root, never
        # execute/import Application or any GUI code.
        lines=patch.splitlines(True);body=[]
        for line in lines:
            if line.startswith(('+++','---','@@')):continue
            if line.startswith((' ','+')):body.append(line[1:])
        candidate=''.join(body)
        candidate=candidate[candidate.index('def repo_root():'):]
        if '\ndef ' in candidate:
            candidate=candidate.split('\ndef ',1)[0]
        tree=ast.parse(candidate)
        function=next(node for node in tree.body if isinstance(node,ast.FunctionDef) and node.name=='repo_root')
        self.code=compile(ast.Module(body=[function],type_ignores=[]),'<synthetic-resource-root>','exec')

    def root(self,frozen=False,platform='darwin',executable='/Applications/Fixture.app/Contents/MacOS/Fixture'):
        namespace={'os':os,'sys':types.SimpleNamespace(frozen=frozen,platform=platform,executable=executable),
                   '__file__':'/fixture/source/src/configuration/paths.py'}
        exec(self.code,namespace)
        return namespace['repo_root']()

    def test_source_layout_preserved(self):self.assertEqual(self.root(),'/fixture/source')
    def test_frozen_macos_resources(self):self.assertEqual(self.root(True),'/Applications/Fixture.app/Contents/Resources')
    def test_non_macos_behavior_preserved(self):self.assertEqual(self.root(True,'linux'),'/fixture/source')
    def test_invalid_frozen_layout_fails(self):
        for path in ('relative/app','/tmp/unstructured/app'):
            with self.assertRaises(RuntimeError):self.root(True,executable=path)


if __name__=='__main__':unittest.main()
