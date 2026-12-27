"""Synthetic Git objects and temporary records only; no source checkout/build."""
from contextlib import contextmanager, redirect_stdout, redirect_stderr
import copy
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest import mock

from MacOS import resource_preflight as preflight
from MacOS import source_stage as source


class ResourcePreflightTests(unittest.TestCase):
    def setUp(self):
        parent = Path(__file__).resolve().parents[1] / '.migration-work'
        parent.mkdir(mode=0o700, exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(prefix='resource-synthetic-', dir=parent)
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.pool = {}
        self.rows = []
        blob = self.object('blob', b'raise RuntimeError("inert synthetic source: never execute")\n')
        self.blob = blob
        entries = {
            'src/main.py': ('100755', blob),
            'images/icon.png': ('100644', blob),
            'docs/README.md': ('100644', blob),
            'Examples/circuit.cir.out': ('100644', blob),
            'nghdl/tool.py': ('100644', blob),
            'VERSION': ('100644', blob),
            'library/SubcircuitLibrary/MC1496/model.sub': ('100644', blob),
            'library/SubcircuitLibrary/mc1496/model.sub': ('100644', blob),
            'library/subcircuitLibrary/model.sub': ('100644', blob),
            'external/link-a': ('160000', 'd' * 40),
            'external/link-b': ('160000', 'd' * 40),
            'external/alias': ('120000', blob)}
        directories = {}
        for path, value in entries.items():
            parts = path.split('/')
            current = directories
            for part in parts[:-1]:
                current = current.setdefault(part, {})
            current[parts[-1]] = value

        def tree(items, parent=''):
            records = []
            for name, value in items.items():
                if isinstance(value, dict):
                    mode, oid = '40000', tree(value, parent + name + '/')
                else:
                    mode, oid = value
                self.rows.append({'path': parent + name, 'mode': mode, 'git_oid': oid})
                records.append((name, mode, oid))
            records.sort(key=lambda r: r[0].encode() + (b'/' if r[1] == '40000' else b''))
            return self.object('tree', b''.join(mode.encode() + b' ' + name.encode()
                               + b'\0' + bytes.fromhex(oid) for name, mode, oid in records))

        self.tree = tree(directories)
        self.commit = ('tree ' + self.tree + '\nauthor Synthetic <fixture@example.invalid> 0 +0000\n'
                       'committer Synthetic <fixture@example.invalid> 0 +0000\n\nfixture\n').encode()
        self.revision = self.object('commit', self.commit)
        patch = mock.patch.object(source, 'PINNED_REVISION', self.revision)
        patch.start()
        self.addCleanup(patch.stop)
        self.proof = {'schema_version': 1, 'revision': self.revision,
                      'root_tree': self.tree, 'commit_hex': self.commit.hex(),
                      'entries': copy.deepcopy(self.rows)}

    def object(self, kind, data):
        oid = source.git_id(kind, data)
        self.pool[oid] = (kind, data)
        return oid

    def report(self):
        return preflight.preflight(self.proof)

    def policy(self, path='src/main.py', decision='include'):
        report = self.report()
        by_path = {r['path']: r for r in report['entries']}
        return {'schema_version': 1, 'status': 'draft', 'revision': self.revision,
                'root_tree': self.tree, 'inventory_sha256': report['inventory_sha256'],
                'decisions': [{'path': path, 'git_oid': by_path[path]['git_oid'],
                               'decision': decision,
                               'justification': 'Proposed initial GUI scope, subject to dependency review',
                               'evidence': [{'path': 'docs/README.md', 'git_oid': self.blob,
                                             'reason': 'Pinned documentation proposed as review evidence'}]}]}

    def test_complete_tree_provenance_is_verified(self):
        report = self.report()
        self.assertTrue(report['provenance']['commit_and_complete_tree_verified'])
        self.assertFalse(report['provenance']['blob_contents_verified'])
        self.assertEqual(report['root_tree'], self.tree)
        self.assertEqual(len(report['entries']), len(self.rows))

    def test_all_collisions_retained_without_resolution(self):
        report = self.report()
        self.assertEqual(report['counts']['collision_groups'], 3)
        paths = {r['path'] for r in report['entries']}
        self.assertIn('library/SubcircuitLibrary/MC1496/model.sub', paths)
        self.assertIn('library/SubcircuitLibrary/mc1496/model.sub', paths)
        self.assertIn('library/subcircuitLibrary/model.sub', paths)

    def test_gitlinks_keep_their_exact_identities(self):
        report = self.report()
        self.assertEqual(report['counts']['gitlinks'], 2)
        self.assertEqual({r['git_oid'] for r in report['gitlinks']}, {'d' * 40})
        self.assertFalse(report['provenance']['external_components_fetched'])

    def test_symlink_is_reported_as_unsupported(self):
        report = self.report()
        self.assertEqual(report['counts']['symlinks'], 1)
        self.assertIn('Unsupported source symlinks', report['blockers'])

    def test_unicode_normalization_collision_is_reported(self):
        rows = [('caf\u00e9', '100644', self.blob), ('cafe\u0301', '100644', self.blob)]
        rows.sort(key=lambda r: r[0].encode())
        raw = b''.join(mode.encode() + b' ' + name.encode() + b'\0' + bytes.fromhex(oid)
                       for name, mode, oid in rows)
        root = self.object('tree', raw)
        commit = ('tree ' + root + '\n\nfixture').encode()
        revision = self.object('commit', commit)
        proof = {'schema_version': 1, 'revision': revision, 'root_tree': root,
                 'commit_hex': commit.hex(), 'entries': [
                     {'path': name, 'mode': mode, 'git_oid': oid} for name, mode, oid in rows]}
        with mock.patch.object(source, 'PINNED_REVISION', revision):
            self.assertEqual(preflight.preflight(proof)['counts']['collision_groups'], 1)

    def test_every_classification_has_explicit_basis(self):
        report = self.report()
        categories = {r['classification']['category'] for r in report['entries']}
        self.assertEqual(categories, {'directory', 'application_code', 'resource_candidate',
                                    'generated_candidate', 'documentation',
                                    'external_component', 'unresolved'})
        self.assertTrue(all(r['classification']['basis'] for r in report['entries']))

    def test_deterministic_report_independent_of_entry_order(self):
        first = preflight.encoded(self.report())
        self.proof['entries'].reverse()
        self.assertEqual(first, preflight.encoded(self.report()))

    def test_proof_inputs_are_not_mutated(self):
        before = copy.deepcopy(self.proof)
        self.report()
        self.assertEqual(self.proof, before)

    def test_no_policy_never_authorizes_any_staging(self):
        report = self.report()
        self.assertEqual(report['selection']['status'], 'ABSENT')
        for key in ('full_source_staging_allowed', 'scoped_staging_allowed',
                    'application_packaging_allowed'):
            self.assertFalse(report[key])

    def test_wrong_revision_commit_and_root_fail(self):
        for key, value in [('revision', '0' * 40), ('commit_hex', (self.commit + b'x').hex()),
                           ('root_tree', '0' * 40)]:
            proof = copy.deepcopy(self.proof)
            proof[key] = value
            with self.subTest(key=key), self.assertRaises((preflight.PreflightError, source.StagingError)):
                preflight.preflight(proof)

    def test_omitted_added_or_tampered_entries_fail(self):
        for change in ('remove', 'add', 'oid', 'mode', 'rename'):
            proof = copy.deepcopy(self.proof)
            if change == 'remove':
                proof['entries'].pop()
            elif change == 'add':
                proof['entries'].append({'path': 'extra', 'mode': '100644', 'git_oid': self.blob})
            elif change == 'oid':
                proof['entries'][0]['git_oid'] = '0' * 40
            elif change == 'mode':
                original = proof['entries'][0]['mode']
                proof['entries'][0]['mode'] = '100644' if original == '100755' else '100755'
                self.assertNotEqual(proof['entries'][0]['mode'], original)
            else:
                proof['entries'][0]['path'] += 'renamed'
            with self.subTest(change=change), self.assertRaises((preflight.PreflightError, source.StagingError)):
                preflight.preflight(proof)

    def test_duplicate_exact_paths_are_not_collision_groups(self):
        self.proof['entries'].append(copy.deepcopy(self.rows[0]))
        with self.assertRaisesRegex(preflight.PreflightError, 'Duplicate exact'):
            self.report()

    def test_unsafe_paths_refused(self):
        for path in ('../escape', '/absolute', 'a//b', 'a/./b', '.git/config',
                     'x:bad', 'x\\bad', 'trailing.', 'bad\nname'):
            proof = copy.deepcopy(self.proof)
            proof['entries'][0]['path'] = path
            with self.subTest(path=path), self.assertRaises((preflight.PreflightError, source.StagingError)):
                preflight.preflight(proof)

    def test_unknown_modes_and_invalid_object_ids_fail(self):
        for field, value in [('mode', '100600'), ('git_oid', 'not-an-object'),
                             ('mode', 100644)]:
            proof = copy.deepcopy(self.proof)
            proof['entries'][0][field] = value
            with self.assertRaises((preflight.PreflightError, source.StagingError)):
                preflight.preflight(proof)

    def test_missing_tree_parent_refused(self):
        self.proof['entries'] = [r for r in self.rows if r['path'] != 'src']
        with self.assertRaisesRegex(preflight.PreflightError, 'Missing directory'):
            self.report()

    def test_entry_and_depth_limits(self):
        with mock.patch.object(source, 'MAX_ENTRIES', 2):
            with self.assertRaises(preflight.PreflightError):
                self.report()
        with mock.patch.object(source, 'MAX_DEPTH', 0):
            with self.assertRaises(preflight.PreflightError):
                self.report()

    def test_duplicate_json_and_nonfinite_values_fail(self):
        p = self.root / 'proof.json'
        for data in ('{"x":1,"x":2}', '{"x":NaN}'):
            p.write_text(data)
            with self.assertRaises(source.StagingError):
                preflight.read_record(p)

    def test_proof_unknown_fields_and_boolean_version_fail(self):
        for mutation in (lambda p: p.update(extra=True), lambda p: p.update(schema_version=True),
                         lambda p: p.update(commit_hex='not-hex')):
            proof = copy.deepcopy(self.proof)
            mutation(proof)
            with self.assertRaises(preflight.PreflightError):
                preflight.preflight(proof)

    def test_explicit_draft_include_and_exclude_are_unapproved(self):
        for decision in ('include', 'exclude'):
            report = preflight.preflight(self.proof, self.policy(decision=decision))
            self.assertEqual(report['selection']['status'], 'DRAFT_STRUCTURALLY_VALID_UNAPPROVED')
            self.assertFalse(report['selection']['evidence_content_reviewed_by_tool'])
            self.assertFalse(report['scoped_staging_allowed'])

    def test_include_requires_provenance_and_explicit_justification(self):
        for mutation in (lambda p: p.update(inventory_sha256='0' * 64),
                         lambda p: p.update(revision='0' * 40),
                         lambda p: p['decisions'][0].update(git_oid='0' * 40),
                         lambda p: p['decisions'][0].update(justification=''),
                         lambda p: p['decisions'][0].update(evidence=[])):
            policy = self.policy()
            mutation(policy)
            with self.assertRaises(preflight.PreflightError):
                preflight.preflight(self.proof, policy)

    def test_exclude_has_same_provenance_requirements(self):
        policy = self.policy(decision='exclude')
        policy['decisions'][0]['evidence'][0]['git_oid'] = '0' * 40
        with self.assertRaises(preflight.PreflightError):
            preflight.preflight(self.proof, policy)

    def test_generated_and_external_inclusion_requires_further_qualification(self):
        for path in ('Examples/circuit.cir.out', 'nghdl/tool.py'):
            with self.assertRaisesRegex(preflight.PreflightError, 'inclusion unsupported'):
                preflight.preflight(self.proof, self.policy(path))
            # Exclusion is only a justified draft, never an applied omission.
            report = preflight.preflight(self.proof, self.policy(path, 'exclude'))
            self.assertFalse(report['scoped_staging_allowed'])

    def test_absent_evidence_reason_and_extra_decision_fields_fail(self):
        for mutation in (lambda d: d['evidence'][0].update(reason=''),
                         lambda d: d.update(rename_to='new-name'),
                         lambda d: d.update(justification='unsupported\nmultiline')):
            policy = self.policy()
            mutation(policy['decisions'][0])
            with self.assertRaises(preflight.PreflightError):
                preflight.preflight(self.proof, policy)

    def test_collision_descendants_cannot_be_included_or_excluded(self):
        for path in ('library/SubcircuitLibrary/MC1496/model.sub',
                     'library/subcircuitLibrary/model.sub'):
            for decision in ('include', 'exclude'):
                with self.assertRaisesRegex(preflight.PreflightError, 'must be deferred'):
                    preflight.preflight(self.proof, self.policy(path, decision))

    def test_links_directories_and_unknowns_must_be_deferred(self):
        for path in ('external/link-a', 'external/alias', 'src', 'VERSION'):
            with self.subTest(path=path):
                with self.assertRaises(preflight.PreflightError):
                    preflight.preflight(self.proof, self.policy(path))
                result = preflight.preflight(self.proof, self.policy(path, 'defer'))
                self.assertEqual(result['selection']['status'], 'DRAFT_STRUCTURALLY_VALID_UNAPPROVED')

    def test_globs_renames_duplicate_decisions_and_approval_flags_refused(self):
        for mutation in (lambda p: p['decisions'][0].update(path='src/*'),
                         lambda p: p['decisions'][0].update(decision='rename'),
                         lambda p: p['decisions'].append(copy.deepcopy(p['decisions'][0])),
                         lambda p: p.update(status='approved'),
                         lambda p: p.update(staging_authorized=True)):
            policy = self.policy()
            mutation(policy)
            with self.assertRaises(preflight.PreflightError):
                preflight.preflight(self.proof, policy)

    def test_unsupported_or_duplicate_evidence_refused(self):
        for path in ('does-not-exist', 'src', 'external/link-a'):
            policy = self.policy()
            policy['decisions'][0]['evidence'][0]['path'] = path
            with self.assertRaises(preflight.PreflightError):
                preflight.preflight(self.proof, policy)
        policy = self.policy()
        refs = policy['decisions'][0]['evidence']
        refs.append(copy.deepcopy(refs[0]))
        with self.assertRaises(preflight.PreflightError):
            preflight.preflight(self.proof, policy)

    def test_existing_full_stager_still_rejects_same_tree(self):
        def read(oid, kind):
            self.assertEqual(self.pool[oid][0], kind)
            return self.pool[oid][1]
        with self.assertRaises(source.StagingError):
            source.inventory(read, self.tree)
        self.assertEqual(self.report()['counts']['collision_groups'], 3)

    def test_local_reader_reads_only_commit_and_trees(self):
        seen = []

        @contextmanager
        def objects(_):
            def read(oid, kind):
                seen.append((oid, kind))
                self.assertNotEqual(kind, 'blob')
                self.assertEqual(self.pool[oid][0], kind)
                return self.pool[oid][1]
            yield read

        with mock.patch.object(source, 'objects', objects):
            proof = preflight.inspect_local(self.root)
        self.assertEqual(preflight.preflight(proof), self.report())
        self.assertTrue(all(kind in {'commit', 'tree'} for _, kind in seen))
        self.assertNotIn('d' * 40, {oid for oid, _ in seen})

    def test_local_object_corruption_is_independently_detected(self):
        with self.assertRaisesRegex(preflight.PreflightError, 'identity mismatch'):
            preflight.verified_object(lambda *_: b'corrupt', self.tree, 'tree')

    def test_local_object_size_limit(self):
        with mock.patch.object(source, 'MAX_OBJECT_BYTES', 1):
            with self.assertRaisesRegex(preflight.PreflightError, 'oversized'):
                preflight.verified_object(lambda *_: self.commit, self.revision, 'commit')

    def test_local_malformed_tree_fails(self):
        bad = b'100644 missing-null'
        oid = self.object('tree', bad)
        commit = ('tree ' + oid + '\n\nfixture').encode()
        revision = self.object('commit', commit)

        @contextmanager
        def objects(_):
            yield lambda oid, kind: self.pool[oid][1]

        with mock.patch.object(source, 'PINNED_REVISION', revision), mock.patch.object(source, 'objects', objects):
            with self.assertRaisesRegex(preflight.PreflightError, 'Truncated'):
                preflight.inspect_local(self.root)

    def test_cli_inventory_is_blocked_and_deterministic(self):
        path = self.root / 'proof.json'
        path.write_bytes(preflight.encoded(self.proof))
        outputs = []
        with mock.patch.object(source, 'stage_source') as stage:
            for _ in range(2):
                output = io.StringIO()
                with redirect_stdout(output):
                    self.assertEqual(preflight.main(['--inventory-proof', str(path)]), 3)
                outputs.append(output.getvalue())
            stage.assert_not_called()
        self.assertEqual(outputs[0], outputs[1])
        self.assertEqual(json.loads(outputs[0])['status'], 'INVENTORY_VERIFIED_SELECTION_BLOCKED')

    def test_cli_invalid_evidence_and_missing_inputs_refused(self):
        path = self.root / 'proof.json'
        path.write_text('{}')
        for target in (path, self.root / 'missing'):
            output = io.StringIO()
            with redirect_stdout(output):
                self.assertEqual(preflight.main(['--inventory-proof', str(target)]), 1)
            self.assertEqual(json.loads(output.getvalue())['status'], 'PREFLIGHT_REFUSED')

    def test_symlinked_proof_refused(self):
        path = self.root / 'proof.json'
        path.write_bytes(preflight.encoded(self.proof))
        alias = self.root / 'alias.json'
        alias.symlink_to(path)
        with self.assertRaises((source.StagingError, OSError)):
            preflight.read_record(alias)

    def test_cli_usage_is_nonzero(self):
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as error:
            preflight.main([])
        self.assertEqual(error.exception.code, 2)

    def test_no_write_staging_or_network_calls_in_tool(self):
        import ast
        tree = ast.parse(Path(preflight.__file__).read_text())
        calls = {n.func.attr for n in ast.walk(tree)
                 if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)}
        self.assertFalse(calls & {'stage_source', 'stage_base', 'exclusive', 'mkdir',
                                 'write_bytes', 'write_text', 'unlink', 'rename',
                                 'replace', 'urlopen', 'run', 'Popen'})


if __name__ == '__main__':
    unittest.main()
