"""Synthetic object inspection and in-memory source analysis; never fetch/checkout."""
from contextlib import contextmanager, redirect_stdout
import copy
import io
from pathlib import Path
import unittest
from unittest import mock

from MacOS import pinned_source_verify as verify
from MacOS import source_dependency_analyze as analyzer
from MacOS import resource_preflight as resource
from MacOS import source_stage as source
from MacOS.tests import test_resource_preflight as fixtures


class PinnedSourceTests(unittest.TestCase):
    def setUp(self):
        self.fixture = fixtures.ResourcePreflightTests()
        self.fixture.setUp()
        self.addCleanup(self.fixture.doCleanups)
        self.proof = self.fixture.proof
        self.pool = self.fixture.pool

    @contextmanager
    def objects(self, repository):
        def read(oid, kind):
            if oid not in self.pool:
                raise source.StagingError('Missing object or unexpected Git object type: ' + oid)
            actual, data = self.pool[oid]
            self.assertEqual(actual, kind)
            return data
        yield read

    def inspect(self):
        with mock.patch.object(source, 'objects', self.objects):
            return verify.inspect_repository(self.fixture.root, self.proof)

    def test_expected_objects_bind_to_complete_proof(self):
        expected = verify.expected_objects(self.proof)
        self.assertEqual(expected[self.fixture.revision], 'commit')
        self.assertEqual(expected[self.fixture.tree], 'tree')
        self.assertEqual(expected[self.fixture.blob], 'blob')

    def test_gitlink_targets_are_never_requested(self):
        self.assertNotIn('d' * 40, verify.expected_objects(self.proof))
        report = self.inspect()
        self.assertEqual(len(report['gitlinks']), 2)
        self.assertFalse(report['external_gitlink_contents_verified'])

    def test_complete_objects_verified_without_selection_approval(self):
        report = self.inspect()
        self.assertEqual(report['status'], 'PINNED_SOURCE_OBJECTS_VERIFIED')
        self.assertEqual(len(report['verified']), report['expected_count'])
        self.assertFalse(report['staging_allowed'])

    def test_missing_commit_is_explicit(self):
        del self.pool[self.fixture.revision]
        report = self.inspect()
        self.assertEqual(report['status'], 'PINNED_OBJECTS_INCOMPLETE')
        self.assertEqual(report['unavailable_counts']['commit'], 1)

    def test_missing_blob_and_tree_are_explicit(self):
        del self.pool[self.fixture.blob]
        del self.pool[self.fixture.tree]
        report = self.inspect()
        self.assertEqual(report['unavailable_counts']['blob'], 1)
        self.assertEqual(report['unavailable_counts']['tree'], 1)

    def test_corrupt_objects_fail_instead_of_becoming_missing(self):
        kind, data = self.pool[self.fixture.blob]
        self.pool[self.fixture.blob] = (kind, data + b'changed')
        with self.assertRaisesRegex(resource.PreflightError, 'identity mismatch'):
            self.inspect()

    def test_corrupt_protocol_is_fatal(self):
        @contextmanager
        def bad(_):
            def read(*args):
                raise source.StagingError('Malformed Git object length')
            yield read
        with mock.patch.object(source, 'objects', bad), self.assertRaises(source.StagingError):
            verify.inspect_repository(self.fixture.root, self.proof)

    def test_proof_tampering_is_rejected_before_read(self):
        proof = copy.deepcopy(self.proof)
        proof['entries'].pop()
        with mock.patch.object(source, 'objects') as objects, self.assertRaises(ValueError):
            verify.inspect_repository(self.fixture.root, proof)
        objects.assert_not_called()

    def test_object_report_is_deterministic(self):
        first = self.inspect()
        self.proof['entries'].reverse()
        self.assertEqual(resource.encoded(first), resource.encoded(self.inspect()))

    def test_git_blob_analysis_parses_all_python_paths_without_files(self):
        before = list(self.fixture.root.iterdir())
        with self.objects(None) as read:
            report = analyzer.analyze(self.proof, blob_reader=read)
        count = sum(r['path'].endswith('.py') and r['mode'] in resource.REGULAR
                    for r in self.proof['entries'])
        self.assertEqual(report['coverage'], {'parsed': count})
        self.assertEqual(list(self.fixture.root.iterdir()), before)

    def test_wrong_blob_identity_is_rejected(self):
        with self.assertRaisesRegex(ValueError, 'identity mismatch'):
            analyzer.analyze(self.proof, blob_reader=lambda oid, kind: b'wrong bytes')

    def test_analysis_refuses_ambiguous_input_modes(self):
        with self.assertRaises(ValueError):
            analyzer.analyze(self.proof)
        with self.assertRaises(ValueError):
            analyzer.analyze(self.proof, self.fixture.root, blob_reader=lambda *args: b'')

    def test_object_blob_size_limit(self):
        with self.objects(None) as read, mock.patch.object(analyzer, 'MAX_SOURCE_BYTES', 1):
            with self.assertRaisesRegex(ValueError, 'size limit'):
                analyzer.analyze(self.proof, blob_reader=read)

    def test_cli_complete_and_incomplete_status(self):
        path = self.fixture.root / 'proof.json'
        path.write_bytes(resource.encoded(self.proof))
        with mock.patch.object(source, 'objects', self.objects), redirect_stdout(io.StringIO()):
            self.assertEqual(verify.main(['--inventory-proof', str(path), '--source-repository', 'fixture']), 0)
        del self.pool[self.fixture.revision]
        with mock.patch.object(source, 'objects', self.objects), redirect_stdout(io.StringIO()):
            self.assertEqual(verify.main(['--inventory-proof', str(path), '--source-repository', 'fixture']), 3)

    def test_analysis_cli_uses_object_mode_without_local_fallback(self):
        path = self.fixture.root / 'proof.json'
        path.write_bytes(resource.encoded(self.proof))
        with mock.patch.object(source, 'objects', self.objects), redirect_stdout(io.StringIO()):
            self.assertEqual(analyzer.main(['--inventory-proof', str(path), '--source-repository', 'fixture']), 3)

    def test_no_fetch_checkout_write_or_application_execution_in_verifier(self):
        import ast
        tree = ast.parse(Path(verify.__file__).read_text())
        calls = {n.func.attr for n in ast.walk(tree)
                 if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)}
        self.assertFalse(calls & {'run', 'Popen', 'stage_source', 'write_bytes', 'write_text',
                                 'mkdir', 'urlopen', 'system', 'exec', 'extractall'})


if __name__ == '__main__':
    unittest.main()
