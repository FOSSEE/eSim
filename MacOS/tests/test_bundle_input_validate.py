"""Portable draft bundle fixtures: inert bytes only, no application/native tools."""
from contextlib import redirect_stdout, redirect_stderr
import copy
import hashlib
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest import mock

from MacOS import bundle_input_validate as bundle
from MacOS import resource_preflight as resources
from MacOS.tests import test_resource_preflight as inventory_fixtures


class BundleInputTests(unittest.TestCase):
    def setUp(self):
        # Reuse the reviewed synthetic object fixture, never real source objects.
        self.inventory = inventory_fixtures.ResourcePreflightTests()
        self.inventory.setUp()
        self.addCleanup(self.inventory.doCleanups)
        self.proof = copy.deepcopy(self.inventory.proof)
        self.policy = self.inventory.policy()
        ref = copy.deepcopy(self.policy['decisions'][0])
        ref.update(path='images/icon.png', justification='Explicit synthetic GUI image declaration for test scope')
        self.policy['decisions'].append(ref)
        parent = Path(__file__).resolve().parents[1] / '.migration-work'
        self.temp = tempfile.TemporaryDirectory(prefix='bundle-synthetic-', dir=parent)
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.evidence = self.root / 'evidence'
        self.evidence.mkdir()
        report = resources.preflight(self.proof, self.policy)
        self.contract = {'schema_version': 1, 'status': 'draft',
            'target': {'architecture': 'arm64', 'minimum_macos': '13.0'},
            'source': {k: report[k] for k in ('revision', 'root_tree', 'inventory_sha256')},
            'runtime': {}, 'build_tools': {}, 'resources': [],
            'compatibility': 'compatibility', 'evidence': [],
            'native_dependencies': [{'name': name, 'status': 'unresolved',
                                     'reason': 'Native integration is deliberately unresolved in synthetic fixture'}
                                    for name in ('KiCad', 'ngspice')]}
        raw = self.inventory.pool[self.inventory.blob][1]
        checksum = self.add_evidence('main-source', 'source_blob', raw)
        self.contract['entry_point'] = {'path': 'src/main.py', 'git_oid': self.inventory.blob,
                                        'sha256': checksum, 'evidence': 'main-source'}
        self.add_evidence('image-source', 'source_blob', raw)
        self.contract['resources'] = [{'path': 'images/icon.png', 'git_oid': self.inventory.blob,
            'sha256': checksum, 'evidence': 'image-source',
            'destination': 'Contents/Resources/images/icon.png',
            'justification': 'Explicit synthetic GUI image; byte identity only is tested'}]
        versions = {'python': '3.11.18', 'pyqt6': '6.11.0', 'qt': '6.11.2',
                    'sip': '13.13.0', 'cocoa': '6.11.2', 'pyinstaller': '6.17.0'}
        names = {'python': 'CPython', 'pyqt6': 'PyQt6', 'qt': 'PyQt6-Qt6',
                 'sip': 'PyQt6-sip', 'cocoa': 'Qt-Cocoa-Plugin', 'pyinstaller': 'PyInstaller'}
        paths = {'python': 'bin/python3.11', 'pyqt6': 'lib/PyQt6/QtCore.abi3.so',
                 'qt': 'lib/QtCore.framework/QtCore', 'sip': 'lib/PyQt6/sip.so',
                 'cocoa': 'plugins/platforms/libqcocoa.dylib', 'pyinstaller': 'bin/pyinstaller'}
        for role, ver in versions.items():
            declaration = self.declaration(role, names[role], ver,
                                          'build' if role == 'pyinstaller' else 'runtime', paths[role])
            self.contract['build_tools' if role == 'pyinstaller' else 'runtime'][role] = declaration
        self.compatibility = {'schema_version': 1, 'kind': 'compatibility', 'versions': versions,
            'qt_compile_version': '6.11.0',
            'constraints': {'pyqt6_python': ['>=3.10.0', '<4.0.0'],
                            'pyqt6_qt': ['>=6.11.0', '<6.12.0'],
                            'pyqt6_sip': ['>=13.8.0', '<14.0.0'],
                            'pyinstaller_python': ['>=3.8.0', '<4.0.0']},
            'provenance': self.provenance()}
        self.add_evidence('compatibility', 'compatibility', resources.encoded(self.compatibility))

    @staticmethod
    def provenance():
        return {'url': 'https://example.invalid/synthetic-evidence',
                'method': 'Synthetic metadata fixture, not native artifact inspection',
                'notes': 'No fixture artifact is executable or claimed to be a genuine runtime'}

    def add_evidence(self, identifier, kind, data):
        filename = identifier + '.data'
        (self.evidence / filename).write_bytes(data)
        checksum = hashlib.sha256(data).hexdigest()
        self.contract['evidence'].append({'id': identifier, 'path': filename,
                                          'kind': kind, 'sha256': checksum})
        return checksum

    def replace_evidence(self, identifier, data):
        entry = next(e for e in self.contract['evidence'] if e['id'] == identifier)
        (self.evidence / entry['path']).write_bytes(data)
        entry['sha256'] = hashlib.sha256(data).hexdigest()

    def declaration(self, role, name, version, root, path):
        checksum = self.add_evidence(role + '-artifact', 'artifact',
                                     ('inert artifact bytes for ' + role).encode())
        declaration = {'name': name, 'version': version, 'architecture': 'arm64',
                       'minimum_macos': '11.0', 'location': {'root': root, 'path': path},
                       'artifact_sha256': checksum, 'evidence': role + '-metadata',
                       'artifact': role + '-artifact'}
        record = {'schema_version': 1, 'kind': 'dependency',
                  'claims': {k: v for k, v in declaration.items() if k not in {'evidence', 'artifact'}},
                  'provenance': self.provenance()}
        self.add_evidence(role + '-metadata', 'dependency_metadata', resources.encoded(record))
        return declaration

    def sync_metadata(self, role):
        declaration = {**self.contract['runtime'], **self.contract['build_tools']}[role]
        record = {'schema_version': 1, 'kind': 'dependency',
                  'claims': {k: v for k, v in declaration.items() if k not in {'evidence', 'artifact'}},
                  'provenance': self.provenance()}
        self.replace_evidence(role + '-metadata', resources.encoded(record))

    def sync_compatibility(self):
        self.compatibility['versions'] = {k: v['version'] for k, v in
            {**self.contract['runtime'], **self.contract['build_tools']}.items()}
        self.replace_evidence('compatibility', resources.encoded(self.compatibility))

    def validate(self):
        return bundle.validate_inputs(self.contract, self.proof, self.policy, self.evidence)

    def rejected(self):
        with self.assertRaises(ValueError):
            self.validate()

    def test_consistent_draft_is_explicitly_not_bundle_ready(self):
        report = self.validate()
        self.assertEqual(report['status'], 'DRAFT_INPUTS_CONSISTENT_BLOCKED')
        self.assertFalse(report['bundle_ready'])
        self.assertFalse(report['build_authorized'])
        self.assertFalse(report['installation_authorized'])
        self.assertTrue(report['compatibility']['declared_relationships_satisfied'])

    def test_source_bytes_are_verified_without_execution(self):
        report = self.validate()
        self.assertEqual(report['entry_point']['git_oid'], self.inventory.blob)
        self.assertTrue(all(d['artifact_bytes_verified'] for d in report['dependencies']))
        self.assertTrue(all(not d['version_architecture_independently_verified']
                            for d in report['dependencies']))

    def test_missing_core_runtime_roles_rejected(self):
        for role in list(self.contract['runtime']):
            original = self.contract['runtime'].pop(role)
            self.rejected()
            self.contract['runtime'][role] = original

    def test_missing_pyinstaller_declaration_rejected(self):
        self.contract['build_tools'].clear()
        self.rejected()

    def test_python_pyqt6_qt_and_sip_relationships(self):
        for role, version in [('python', '3.9.0'), ('pyqt6', '5.15.0'),
                              ('qt', '6.10.0'), ('sip', '13.7.0')]:
            original = self.contract['runtime'][role]['version']
            self.contract['runtime'][role]['version'] = version
            self.sync_metadata(role)
            self.sync_compatibility()
            self.rejected()
            self.contract['runtime'][role]['version'] = original
            self.sync_metadata(role)
            self.sync_compatibility()

    def test_qt_runtime_patch_need_not_equal_pyqt_binding_version(self):
        self.assertEqual(self.validate()['compatibility']['qt_compile_version'], '6.11.0')
        self.assertEqual(self.contract['runtime']['qt']['version'], '6.11.2')

    def test_qt_compile_version_and_cocoa_version_checked(self):
        self.compatibility['qt_compile_version'] = '6.12.0'
        self.sync_compatibility()
        self.rejected()
        self.compatibility['qt_compile_version'] = '6.11.0'
        self.contract['runtime']['cocoa']['version'] = '6.11.1'
        self.sync_metadata('cocoa')
        self.sync_compatibility()
        self.rejected()

    def test_unsupported_architectures_rejected(self):
        self.contract['target']['architecture'] = 'universal2'
        self.rejected()
        self.contract['target']['architecture'] = 'arm64'
        self.contract['runtime']['python']['architecture'] = 'any'
        self.sync_metadata('python')
        self.rejected()

    def test_minimum_macos_consistency(self):
        self.contract['runtime']['qt']['minimum_macos'] = '14.0'
        self.sync_metadata('qt')
        self.rejected()

    def test_missing_entry_point_provenance(self):
        self.contract['entry_point'].pop('git_oid')
        self.rejected()

    def test_wrong_entry_point_identity(self):
        self.contract['entry_point']['git_oid'] = '0' * 40
        self.rejected()

    def test_blob_hash_and_git_identity_must_both_match(self):
        self.replace_evidence('main-source', b'changed source fixture only')
        checksum = next(e['sha256'] for e in self.contract['evidence'] if e['id'] == 'main-source')
        self.contract['entry_point']['sha256'] = checksum
        self.rejected()

    def test_invalid_resource_identity_and_missing_draft_inclusion(self):
        original = self.contract['resources'][0]['git_oid']
        self.contract['resources'][0]['git_oid'] = '0' * 40
        self.rejected()
        self.contract['resources'][0]['git_oid'] = original
        self.policy['decisions'].pop()
        self.rejected()

    def test_extra_draft_inclusions_are_not_silently_ignored(self):
        decision = copy.deepcopy(self.policy['decisions'][0])
        decision['path'] = 'docs/README.md'
        self.policy['decisions'].append(decision)
        self.rejected()

    def test_unsafe_source_and_destination_paths(self):
        for destination in ('../escape', '/Applications/escape', './Contents/Resources/x',
                             'Contents/Resources/../escape', 'Contents/MacOS/x'):
            self.contract['resources'][0]['destination'] = destination
            self.rejected()

    def test_duplicate_resources_rejected(self):
        self.contract['resources'].append(copy.deepcopy(self.contract['resources'][0]))
        self.rejected()

    def test_duplicate_dependency_locations_rejected(self):
        self.contract['runtime']['sip']['location'] = copy.deepcopy(self.contract['runtime']['pyqt6']['location'])
        self.sync_metadata('sip')
        self.rejected()

    def test_dependency_file_cannot_be_location_parent(self):
        self.contract['runtime']['sip']['location']['path'] = 'lib/PyQt6/QtCore.abi3.so/child'
        self.sync_metadata('sip')
        self.rejected()

    def test_wrong_location_root_rejected(self):
        self.contract['runtime']['python']['location']['root'] = 'prerequisite'
        self.sync_metadata('python')
        self.rejected()

    def test_unresolved_natives_are_named_blockers(self):
        report = self.validate()
        self.assertEqual([d['name'] for d in report['unresolved_native_dependencies']], ['kicad', 'ngspice'])
        self.assertIn('Unresolved native dependency: ngspice', report['blockers'])

    def test_missing_kicad_and_ngspice_declarations_rejected(self):
        self.contract['native_dependencies'][1]['name'] = 'some-other-tool'
        self.rejected()

    def test_declared_native_requires_evidence_and_matching_name(self):
        native = self.contract['native_dependencies'][0]
        native['status'] = 'declared'
        self.rejected()
        native['declaration'] = self.declaration('kicad', 'KiCad', '9.0.1', 'prerequisite',
                                                'KiCad.app/Contents/MacOS/eeschema')
        self.assertFalse(self.validate()['bundle_ready'])

    def test_unresolved_native_cannot_have_resolved_declaration(self):
        self.contract['native_dependencies'][0]['declaration'] = copy.deepcopy(self.contract['runtime']['python'])
        self.rejected()

    def test_missing_and_incorrect_evidence_references(self):
        self.contract['runtime']['qt']['evidence'] = 'missing-reference'
        self.rejected()
        self.contract['runtime']['qt']['evidence'] = 'qt-artifact'
        self.rejected()

    def test_tampered_evidence_bytes(self):
        (self.evidence / 'python-metadata.data').write_bytes(b'changed')
        self.rejected()

    def test_dependency_metadata_claim_mismatch(self):
        self.contract['runtime']['python']['version'] = '3.12.0'
        self.rejected()

    def test_artifact_content_hash_mismatch(self):
        self.replace_evidence('qt-artifact', b'changed fixture artifact')
        self.rejected()

    def test_missing_or_untrusted_provenance_rejected(self):
        self.compatibility['provenance']['url'] = 'https://user:password@example.invalid/evidence'
        self.sync_compatibility()
        self.rejected()
        self.compatibility['provenance']['url'] = 'http://example.invalid/evidence'
        self.sync_compatibility()
        self.rejected()

    def test_missing_or_unsupported_constraints_rejected(self):
        original = copy.deepcopy(self.compatibility['constraints'])
        for value in ([], ['~=6.11.0'], ['>=6.11']):
            self.compatibility['constraints']['pyqt6_qt'] = value
            self.sync_compatibility()
            self.rejected()
        self.compatibility['constraints'] = original
        self.compatibility['constraints'].pop('pyqt6_sip')
        self.sync_compatibility()
        self.rejected()

    def test_duplicate_and_unused_evidence_rejected(self):
        self.contract['evidence'].append(copy.deepcopy(self.contract['evidence'][0]))
        self.rejected()
        self.contract['evidence'].pop()
        self.add_evidence('unused', 'artifact', b'unreferenced fixture')
        self.rejected()

    def test_symlink_and_evidence_traversal_rejected(self):
        entry = self.contract['evidence'][0]
        original = entry['path']
        entry['path'] = '../outside'
        self.rejected()
        entry['path'] = original
        path = self.evidence / original
        path.unlink()
        path.symlink_to(self.evidence / 'image-source.data')
        self.rejected()

    def test_schema_versions_status_and_unknown_fields(self):
        for key, value in [('schema_version', True), ('schema_version', 2),
                           ('status', 'approved'), ('build_authorized', True)]:
            original = copy.deepcopy(self.contract)
            self.contract[key] = value
            self.rejected()
            self.contract = original

    def test_inventory_and_source_digest_mismatch(self):
        self.contract['source']['inventory_sha256'] = '0' * 64
        self.rejected()

    def test_resource_conflicts_remain_blockers(self):
        report = self.validate()
        self.assertEqual(report['source']['counts']['collision_groups'], 3)
        self.assertEqual(len(report['source']['gitlinks']), 2)
        self.assertIn('Unresolved case/Unicode collisions', report['blockers'])

    def test_missing_contract_assessment_is_incomplete(self):
        report = bundle.assess_inventory(self.proof)
        self.assertEqual(report['status'], 'BUNDLE_INPUTS_INCOMPLETE')
        self.assertEqual(report['unresolved_native_dependencies'], ['kicad', 'ngspice'])
        self.assertFalse(report['bundle_ready'])

    def test_deterministic_reports_and_inputs_unchanged(self):
        before = copy.deepcopy(self.contract)
        files = {p.name: p.read_bytes() for p in self.evidence.iterdir()}
        first = resources.encoded(self.validate())
        self.proof['entries'].reverse()
        self.assertEqual(first, resources.encoded(self.validate()))
        self.assertEqual(before, self.contract)
        self.assertEqual(files, {p.name: p.read_bytes() for p in self.evidence.iterdir()})

    def test_evidence_limits(self):
        with mock.patch.object(bundle, 'MAX_EVIDENCE_ITEMS', 2):
            self.rejected()
        with mock.patch.object(bundle, 'MAX_COLLECTED_BYTES', 2):
            self.rejected()
        with mock.patch.object(bundle, 'MAX_TOTAL_EVIDENCE_BYTES', 2):
            self.rejected()

    def write_cli_inputs(self):
        for name, record in [('contract', self.contract), ('proof', self.proof), ('policy', self.policy)]:
            (self.root / (name + '.json')).write_bytes(resources.encoded(record))
        return ['--inventory-proof', str(self.root / 'proof.json'),
                '--contract', str(self.root / 'contract.json'),
                '--draft-policy', str(self.root / 'policy.json'), '--evidence-dir', str(self.evidence)]

    def test_cli_consistent_draft_and_invalid_inputs(self):
        args = self.write_cli_inputs()
        output = io.StringIO()
        with redirect_stdout(output):
            self.assertEqual(bundle.main(args), 3)
        self.assertEqual(json.loads(output.getvalue())['status'], 'DRAFT_INPUTS_CONSISTENT_BLOCKED')
        (self.root / 'contract.json').write_text('{')
        output = io.StringIO()
        with redirect_stdout(output):
            self.assertEqual(bundle.main(args), 1)
        self.assertEqual(json.loads(output.getvalue())['status'], 'BUNDLE_INPUTS_REFUSED')

    def test_cli_dangling_inputs_and_missing_options_refused(self):
        args = self.write_cli_inputs()
        for call in (args[:2] + ['--evidence-dir', str(self.evidence)], args[:4]):
            with redirect_stdout(io.StringIO()):
                self.assertEqual(bundle.main(call), 1)
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as error:
            bundle.main([])
        self.assertEqual(error.exception.code, 2)

    def test_no_build_write_network_or_native_execution_calls(self):
        import ast
        tree = ast.parse(Path(bundle.__file__).read_text())
        calls = {n.func.attr for n in ast.walk(tree)
                 if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)}
        self.assertFalse(calls & {'stage_source', 'stage_base', 'mkdir', 'write_text', 'write_bytes',
                                 'unlink', 'run', 'Popen', 'urlopen', 'system', 'extract'})


if __name__ == '__main__':
    unittest.main()
