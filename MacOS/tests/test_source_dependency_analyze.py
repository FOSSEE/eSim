"""Static analysis of inert byte fixtures; never import or execute those bytes."""
from contextlib import redirect_stdout, redirect_stderr
import copy
import io
from pathlib import Path
import tempfile
import unittest
from unittest import mock

from MacOS import source_dependency_analyze as analyze
from MacOS import resource_preflight as resource
from MacOS import source_stage as source


class SourceDependencyTests(unittest.TestCase):
    def setUp(self):
        parent = Path(__file__).resolve().parents[1] / '.migration-work'
        self.temp = tempfile.TemporaryDirectory(prefix='dependency-synthetic-', dir=parent)
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.content = {
            'src/frontEnd/Application.py': b'''import os
import numpy as np
from pkg import helper
from missing_package import optional
from importlib import import_module as load
load("pkg.helper")
__import__(module_name)
os.path.join(root, "images", name)
sys.path.append(plugin_root)
icon = os.path.join("images", "logo.png")
if __name__ == "__main__":
    main()
''',
            'src/pkg/__init__.py': b'from . import helper\n',
            'src/pkg/helper.py': b'import json\n',
            'images/logo.png': b'inert image fixture',
            'docs/README.md': b'inert notice fixture',
            'cache/__pycache__/x.pyc': b'inert cache fixture',
            'library/SubcircuitLibrary/model.lib': b'inert model A',
            'library/subcircuitLibrary/model.lib': b'inert model B'}
        self.build_proof()

    def build_proof(self):
        tree = {}
        rows = []
        for path, data in self.content.items():
            parts = path.split('/')
            directory = tree
            for part in parts[:-1]:
                directory = directory.setdefault(part, {})
            directory[parts[-1]] = ('100644', source.git_id('blob', data))
            target = self.root / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
        tree['component'] = ('160000', 'a' * 40)

        def encode(directory, parent=''):
            members = []
            for name, value in directory.items():
                mode, oid = ('40000', encode(value, parent + name + '/')) if isinstance(value, dict) else value
                rows.append({'path': parent + name, 'mode': mode, 'git_oid': oid})
                members.append((name, mode, oid))
            members.sort(key=lambda r: r[0].encode() + (b'/' if r[1] == '40000' else b''))
            raw = b''.join(mode.encode() + b' ' + name.encode() + b'\0' + bytes.fromhex(oid)
                           for name, mode, oid in members)
            return source.git_id('tree', raw)

        root = encode(tree)
        commit = ('tree ' + root + '\n\nsynthetic commit\n').encode()
        revision = source.git_id('commit', commit)
        patch = mock.patch.object(source, 'PINNED_REVISION', revision)
        patch.start()
        self.addCleanup(patch.stop)
        self.proof = {'schema_version': 1, 'revision': revision, 'root_tree': root,
                      'commit_hex': commit.hex(), 'entries': rows}

    def report(self):
        return analyze.analyze(self.proof, self.root)

    def static(self, text, path='src/frontEnd/Application.py'):
        entries = {r['path']: r for r in self.proof['entries']}
        return analyze.static_file(path, text.encode(), entries,
                                   analyze.module_index(self.proof['entries']))

    def test_pinned_bytes_parse_without_application_execution(self):
        report = self.report()
        self.assertEqual(report['coverage'], {'parsed': 3})
        self.assertFalse(report['closure_complete'])
        self.assertFalse(report['selection_approved'])
        self.assertFalse(report['staging_allowed'])

    def test_main_guard_and_inventory_candidate_are_distinguished(self):
        candidates = self.report()['candidate_entry_points']
        self.assertEqual({r['confidence'] for r in candidates}, {'inventory_only', 'verified_syntax_only'})

    def test_internal_external_and_stdlib_imports(self):
        report = self.report()
        self.assertIn('src/pkg/__init__.py', report['internal_module_candidates'])
        self.assertIn('numpy', report['external_or_missing_internal_modules'])
        self.assertIn('missing_package', report['external_or_missing_internal_modules'])
        self.assertTrue(any(r['resolution']['classification'] == 'stdlib_candidate'
                            for r in report['imports'] if r['module'] == 'os'))

    def test_codecs_is_a_stable_stdlib_candidate(self):
        result = self.static('import codecs\n')
        self.assertEqual(result['imports'][0]['resolution']['classification'], 'stdlib_candidate')

    def test_relative_from_import_submodule(self):
        result = self.static('from . import helper\n', 'src/pkg/__init__.py')
        self.assertEqual(result['imports'][0]['possible_from_submodules'], ['src/pkg/helper.py'])

    def test_deep_relative_import_is_unresolved(self):
        result = self.static('from ....unknown import x\n')
        self.assertEqual(result['imports'][0]['resolution']['classification'], 'unresolved_relative')

    def test_conditional_lazy_and_wildcard_imports(self):
        result = self.static('try:\n import maybe\nexcept ImportError:\n pass\ndef f():\n from pkg import *\n')
        self.assertTrue(any('Try' in r['context'] for r in result['imports']))
        self.assertTrue(any('FunctionDef' in r['context'] for r in result['imports']))
        self.assertTrue(any(r['kind'] == 'wildcard_import' for r in result['dynamic']))

    def test_dynamic_import_alias_and_nonliteral_name(self):
        events = self.report()['dynamic_uncertainties']
        imports = [r for r in events if r['kind'] == 'dynamic_import']
        self.assertEqual(len(imports), 2)
        self.assertTrue(any(r['detail'] == 'pkg.helper' for r in imports))
        self.assertTrue(any('Nonliteral' in r['detail'] for r in imports))

    def test_runtime_code_discovery_and_native_references(self):
        result = self.static('exec(code)\nimport glob, ctypes, subprocess\nglob.glob(pattern)\nctypes.CDLL(lib)\nsubprocess.run(args)\n')
        kinds = {r['kind'] for r in result['dynamic']}
        self.assertTrue({'runtime_code', 'runtime_discovery', 'native_or_process_reference'} <= kinds)

    def test_search_root_and_formatted_path_uncertainty(self):
        result = self.static('import sys\nsys.path.insert(0, plugins)\nx=f"{root}/images/{name}.png"\n')
        kinds = {r['kind'] for r in result['dynamic']}
        self.assertTrue({'search_path_mutation', 'formatted_runtime_string'} <= kinds)

    def test_literal_resource_path_extraction(self):
        refs = self.report()['resource_references']
        self.assertTrue(any('images/logo.png' in r['matches'] for r in refs))

    def test_literal_path_algebra_does_not_evaluate_variables(self):
        self.assertEqual(analyze.literal_path(__import__('ast').parse('Path("images") / "logo.png"', mode='eval').body),
                         'images/logo.png')
        self.assertIsNone(analyze.literal_path(__import__('ast').parse('root / filename', mode='eval').body))

    def test_normalization_is_lexical_with_explicit_anchor_hypotheses(self):
        entries = {r['path']: r for r in self.proof['entries']}
        result = analyze.reference_paths('../../images/logo.png', 'src/frontEnd/Application.py', entries)
        self.assertEqual(result['matches'], ['images/logo.png'])
        self.assertEqual(result['status'], 'lexical_anchor_candidate')

    def test_absolute_traversal_and_unsafe_literal_never_read(self):
        entries = {r['path']: r for r in self.proof['entries']}
        for path in ('/outside/logo.png', '../../../../outside/logo.png', 'x\\logo.png', 'x:logo.png'):
            result = analyze.reference_paths(path, 'src/frontEnd/Application.py', entries)
            self.assertFalse(result['matches'])

    def test_absent_resource_is_not_proven_unnecessary(self):
        refs = self.static('x="images/missing.png"')['resources']
        self.assertTrue(any(r['status'] == 'unresolved_literal' for r in refs))
        self.assertFalse(self.report()['closure_complete'])

    def test_reference_candidate_limit_is_explicit(self):
        entries = {f'folder{i}/logo.png': {} for i in range(100)}
        result = analyze.reference_paths('logo.png', 'src/example.py', entries)
        self.assertTrue(result['truncated'])
        self.assertEqual(len(result['matches']), analyze.MAX_REFERENCE_MATCHES)

    def test_unavailable_source_bytes_are_reported(self):
        (self.root / 'src/pkg/helper.py').unlink()
        report = self.report()
        self.assertEqual(report['coverage']['not_present'], 1)

    def test_wrong_revision_bytes_are_never_parsed(self):
        (self.root / 'src/frontEnd/Application.py').write_text('import forbidden_wrong_revision\n')
        report = self.report()
        self.assertEqual(report['coverage']['different_revision_bytes'], 1)
        self.assertNotIn('forbidden_wrong_revision', report['external_or_missing_internal_modules'])

    def test_internal_module_bytes_missing_are_reported(self):
        (self.root / 'src/pkg/__init__.py').unlink()
        self.assertIn('src/pkg/__init__.py', self.report()['internal_module_bytes_unavailable'])

    def test_unsupported_syntax_is_uncertainty_not_executed(self):
        self.assertEqual(self.static('not valid python $$$')['state'], 'syntax_unresolved')

    def test_ambiguous_module_file_and_package(self):
        entries = [{'path': p, 'mode': '100644'} for p in ('src/x.py', 'src/x/__init__.py')]
        result = analyze.resolve_import('x', 0, 'src/main.py', analyze.module_index(entries))
        self.assertEqual(result['classification'], 'ambiguous_internal')

    def test_collision_groups_remain_unexcludable(self):
        report = self.report()
        self.assertEqual(len(report['collision_impact']), 2)
        self.assertTrue(all(not r['safe_to_exclude'] for r in report['collision_impact']))
        self.assertTrue(all(r['required_evidence'] for r in report['collision_impact']))

    def test_gitlink_impact_preserves_exact_object(self):
        link = self.report()['gitlink_impact'][0]
        self.assertEqual(link['git_oid'], 'a' * 40)
        self.assertFalse(link['safe_to_exclude'])

    def test_proposal_has_identity_reason_evidence_and_confidence(self):
        policy = analyze.proposal(self.report())
        for row in policy['decisions']:
            self.assertEqual(row['proposed_action'], 'defer')
            self.assertTrue(row['reason'] and row['evidence'] and row['confidence'])
            self.assertEqual(len(row['git_oid']), 40)
        self.assertTrue({'inclusion_candidate', 'exclusion_candidate', 'collision_affected',
                         'external_component_review', 'unresolved_resource'} <= set(policy['category_counts']))

    def test_no_recursive_collision_exclusions_in_proposal(self):
        rows = analyze.proposal(self.report())['decisions']
        target = next(r for r in rows if r['path'] == 'library/SubcircuitLibrary/model.lib')
        self.assertEqual(target['category'], 'collision_affected')
        self.assertEqual(target['proposed_action'], 'defer')

    def test_unsupported_include_exclude_approval_and_omission_rejected(self):
        report = self.report()
        original = analyze.proposal(report)
        for mutation in (lambda p: p['decisions'][0].update(proposed_action='include'),
                         lambda p: p['decisions'][0].update(proposed_action='exclude'),
                         lambda p: p.update(selection_approved=True),
                         lambda p: p['decisions'].pop()):
            proposal = copy.deepcopy(original)
            mutation(proposal)
            with self.assertRaises(analyze.AnalysisError):
                analyze.validate_proposal(proposal, report)

    def test_full_stager_and_resource_policy_remain_closed(self):
        report = self.report()
        with self.assertRaises(ValueError):
            resource.assess_policy(resource.preflight(self.proof), analyze.proposal(report))

    def test_deterministic_report_and_proposal(self):
        first = self.report()
        self.proof['entries'].reverse()
        second = self.report()
        self.assertEqual(resource.encoded(first), resource.encoded(second))
        self.assertEqual(resource.encoded(analyze.proposal(first)), resource.encoded(analyze.proposal(second)))

    def test_wrong_proof_identity_rejected(self):
        self.proof['root_tree'] = '0' * 40
        with self.assertRaises(ValueError):
            self.report()

    def test_symlinked_root_and_source_are_rejected(self):
        alias = self.root / 'alias'
        alias.symlink_to(self.root, target_is_directory=True)
        with self.assertRaises(ValueError):
            analyze.analyze(self.proof, alias)
        path = self.root / 'src/pkg/helper.py'
        path.unlink()
        path.symlink_to(self.root / 'src/pkg/__init__.py')
        with self.assertRaises(ValueError):
            self.report()

    def test_source_limits(self):
        with mock.patch.object(analyze, 'MAX_PYTHON_FILES', 1):
            with self.assertRaises(ValueError):
                self.report()
        with mock.patch.object(analyze, 'MAX_TOTAL_BYTES', 1):
            with self.assertRaises(ValueError):
                self.report()

    def test_source_bytes_preserved(self):
        before = {p: (self.root / p).read_bytes() for p in self.content}
        self.report()
        self.assertEqual(before, {p: (self.root / p).read_bytes() for p in self.content})

    def test_cli_report_and_proposal_are_blocked(self):
        proof = self.root / 'proof.json'
        proof.write_bytes(resource.encoded(self.proof))
        for kind in ('analysis', 'proposal'):
            output = io.StringIO()
            with redirect_stdout(output):
                code = analyze.main(['--inventory-proof', str(proof), '--source-root', str(self.root), '--output-kind', kind])
            self.assertEqual(code, 3)
            self.assertIn('false', output.getvalue())

    def test_cli_bad_input_and_usage_fail(self):
        output = io.StringIO()
        with redirect_stdout(output):
            self.assertEqual(analyze.main(['--inventory-proof', str(self.root / 'absent'),
                                           '--source-root', str(self.root)]), 1)
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as error:
            analyze.main([])
        self.assertEqual(error.exception.code, 2)

    def test_no_application_execution_staging_fetch_or_write_calls(self):
        import ast
        tree = ast.parse(Path(analyze.__file__).read_text())
        calls = {n.func.attr if isinstance(n.func, ast.Attribute) else n.func.id
                 for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, (ast.Attribute, ast.Name))}
        self.assertFalse(calls & {'eval', 'exec', 'compile', 'import_module', '__import__',
                                 'stage_source', 'run', 'Popen', 'urlopen', 'write_bytes', 'write_text', 'unlink'})


if __name__ == '__main__':
    unittest.main()
