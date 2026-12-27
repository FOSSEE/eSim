"""Static pinned-source evidence analysis; no imports of application code or staging.

Only byte-verified local source files are parsed. All policy actions stay deferred.
"""
import argparse
import ast
from collections import Counter, defaultdict
from pathlib import Path, PurePosixPath
import posixpath

if __package__:
    from . import package_validation as package
    from . import resource_preflight as resource
    from . import source_stage as source
else:
    import package_validation as package
    import resource_preflight as resource
    import source_stage as source


MAX_PYTHON_FILES = 2048
MAX_SOURCE_BYTES = 2 * 1024 * 1024
MAX_TOTAL_BYTES = 32 * 1024 * 1024
MAX_REFERENCE_MATCHES = 64
# Stable advisory subset, not host-dependent sys.stdlib_module_names discovery.
STDLIB_CANDIDATES = frozenset(('abc argparse ast base64 binascii bisect builtins '
    'codecs collections configparser contextlib copy csv ctypes datetime decimal enum errno '
    'fnmatch functools glob gzip hashlib html http importlib inspect io itertools json '
    'logging math multiprocessing numbers operator os pathlib pickle platform pprint '
    'queue random re shutil signal socket sqlite3 stat string struct subprocess sys '
    'tempfile textwrap threading time traceback types typing unittest urllib uuid '
    'warnings weakref webbrowser xml zipfile zlib').split())
RESOURCE_SUFFIXES = ('.ui', '.qrc', '.png', '.jpg', '.jpeg', '.svg', '.ico', '.icns',
    '.json', '.ini', '.cfg', '.lib', '.sub', '.cir', '.sch', '.kicad_sch', '.pdf', '.txt')
PATH_CALLS = {'open', 'QIcon', 'QPixmap', 'loadUi', 'loadUiType', 'Path', 'resource_path',
              'get_resource_path', 'join', 'read_text', 'read_bytes'}


class AnalysisError(ValueError):
    """Unsupported/unsafe analysis input or attempted policy authorization."""


def require(condition, message):
    if not condition:
        raise AnalysisError(message)


def name_of(node):
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        prefix = name_of(node.value)
        return (prefix + '.' if prefix else '') + node.attr
    return ''


def literal_path(node):
    """Conservative string/Path algebra only; never eval or resolve variables."""
    if isinstance(node, ast.Constant) and type(node.value) is str:
        return node.value
    if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Add, ast.Div)):
        left, right = literal_path(node.left), literal_path(node.right)
        if left is not None and right is not None:
            return left + right if isinstance(node.op, ast.Add) else posixpath.join(left, right)
    if isinstance(node, ast.Call) and not node.keywords:
        name = name_of(node.func)
        if name in {'Path', 'pathlib.Path', 'os.path.join', 'posixpath.join'} and node.args:
            parts = [literal_path(arg) for arg in node.args]
            if all(part is not None for part in parts):
                return posixpath.join(*parts)
    return None


def module_index(entries):
    modules = defaultdict(list)
    for row in entries:
        path = row['path']
        if row['mode'] not in resource.REGULAR or not path.startswith('src/') or not path.endswith('.py'):
            continue
        parts = path[4:-3].split('/')
        if parts[-1] == '__init__':
            parts.pop()
        if parts and all(p.isidentifier() for p in parts):
            modules['.'.join(parts)].append(path)
    return {key: sorted(value) for key, value in sorted(modules.items())}


def resolve_import(module, level, caller, modules):
    if level:
        package_parts = caller[4:].split('/')[:-1] if caller.startswith('src/') else []
        if level > len(package_parts):
            return {'classification': 'unresolved_relative', 'candidate_paths': [], 'resolved_module': module}
        module = '.'.join(package_parts[:len(package_parts) - level + 1]
                          + ([module] if module else []))
    found = set(modules.get(module, []))
    # A sibling lookup is only a hypothesis: actual script/package sys.path differs.
    if not level and '.' not in module:
        parent = caller[4:].split('/')[:-1] if caller.startswith('src/') else []
        found.update(modules.get('.'.join(parent + [module]), []))
    if found:
        kind = 'internal_candidate' if len(found) == 1 else 'ambiguous_internal'
    elif module.split('.')[0] in STDLIB_CANDIDATES:
        kind = 'stdlib_candidate'
    else:
        kind = 'external_or_missing_internal'
    return {'classification': kind, 'candidate_paths': sorted(found), 'resolved_module': module}


def reference_paths(raw, caller, entries):
    """Resolve lexical hypotheses only, never filesystem paths or variable values."""
    if (not raw or raw.startswith('/') or '\\' in raw or ':' in raw
            or any(ord(c) < 32 or ord(c) == 127 for c in raw)):
        return {'status': 'unsafe_or_external_literal', 'matches': [], 'truncated': False}
    candidates, safe_anchor = set(), False
    for anchor in ('', str(PurePosixPath(caller).parent)):
        candidate = posixpath.normpath(posixpath.join(anchor, raw))
        if candidate in {'.', '..'} or candidate.startswith('../'):
            continue
        try:
            resource.path_parts(candidate)
        except (ValueError, UnicodeError):
            continue
        safe_anchor = True
        if candidate in entries:
            candidates.add(candidate)
    status = 'lexical_anchor_candidate'
    if not safe_anchor:
        return {'status': 'outside_declared_anchors', 'matches': [], 'truncated': False}
    if not candidates:
        basename = PurePosixPath(raw).name
        candidates = {p for p in entries if PurePosixPath(p).name == basename}
        status = 'basename_only_candidate' if candidates else 'unresolved_literal'
    ordered = sorted(candidates)
    return {'status': status, 'matches': ordered[:MAX_REFERENCE_MATCHES],
            'truncated': len(ordered) > MAX_REFERENCE_MATCHES}


def static_file(path, data, entries, modules):
    """Parse with a portable conservative grammar; inspect syntax, never execute."""
    try:
        tree = ast.parse(data, filename=path, feature_version=(3, 9))
    except (SyntaxError, UnicodeError, ValueError, RecursionError) as error:
        return {'path': path, 'state': 'syntax_unresolved', 'line': getattr(error, 'lineno', None),
                'imports': [], 'dynamic': [], 'resources': [], 'entry_guards': []}
    parents = {child: parent for parent in ast.walk(tree) for child in ast.iter_child_nodes(parent)}
    imports, dynamic, references, guards = [], [], [], []
    aliases = {}
    # Alias bindings are candidates, not control-flow/scope proofs. Record that limit.
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                aliases[alias.asname or alias.name.split('.')[0]] = alias.name if alias.asname else alias.name.split('.')[0]
        elif isinstance(node, ast.ImportFrom) and not node.level:
            for alias in node.names:
                aliases[alias.asname or alias.name] = (node.module + '.' if node.module else '') + alias.name

    def call_name(node):
        value = name_of(node)
        first, dot, rest = value.partition('.')
        return aliases.get(first, first) + (dot + rest if dot else '')

    def context(node):
        kinds = []
        while node in parents:
            node = parents[node]
            if isinstance(node, (ast.If, ast.Try, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                kinds.append(type(node).__name__)
        return sorted(set(kinds))

    def uncertain(node, kind, detail):
        dynamic.append({'line': node.lineno, 'kind': kind, 'detail': detail})

    for node in ast.walk(tree):
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            pairs = [(a.name, [], 0) for a in node.names] if isinstance(node, ast.Import) else [
                (node.module or '', [a.name for a in node.names], node.level)]
            for module, names, level in pairs:
                resolution = resolve_import(module, level, path, modules)
                submodules = []
                for name in names:
                    qualified = resolution['resolved_module'] + '.' + name
                    if name != '*' and qualified in modules:
                        submodules.extend(modules[qualified])
                imports.append({'line': node.lineno, 'module': module, 'level': level,
                                'names': names, 'context': context(node), 'resolution': resolution,
                                'possible_from_submodules': sorted(set(submodules))})
                if '*' in names:
                    uncertain(node, 'wildcard_import', 'Imported names and side effects are unresolved')
        if isinstance(node, ast.If) and isinstance(node.test, ast.Compare):
            test = node.test
            if len(test.ops) == len(test.comparators) == 1 and isinstance(test.ops[0], ast.Eq):
                a, b = test.left, test.comparators[0]
                if ((isinstance(a, ast.Name) and a.id == '__name__' and literal_path(b) == '__main__')
                        or (isinstance(b, ast.Name) and b.id == '__name__' and literal_path(a) == '__main__')):
                    guards.append({'line': node.lineno, 'basis': 'Verified syntax __main__ guard; runtime untested'})
        if isinstance(node, ast.Call):
            name = call_name(node.func)
            tail = name.rsplit('.', 1)[-1]
            if name in {'__import__', 'importlib.import_module'}:
                value = literal_path(node.args[0]) if node.args else None
                event = {'line': node.lineno, 'kind': 'dynamic_import',
                         'detail': value if value is not None else 'Nonliteral module name unresolved'}
                if value:
                    event['resolution'] = resolve_import(value, 0, path, modules)
                dynamic.append(event)
            if name in {'eval', 'exec'}:
                uncertain(node, 'runtime_code', 'Runtime code cannot be resolved statically')
            if name.startswith('sys.path.'):
                uncertain(node, 'search_path_mutation', 'Actual import search roots remain unqualified')
            if tail in {'glob', 'rglob', 'listdir', 'walk'}:
                uncertain(node, 'runtime_discovery', 'Filesystem-dependent resource set unresolved')
            if name.startswith(('subprocess.', 'ctypes.')) or name in {'os.system', 'os.popen'}:
                uncertain(node, 'native_or_process_reference', 'Execution target/version not qualified')
            if tail in PATH_CALLS and node.args and literal_path(node.args[0]) is None:
                uncertain(node, 'runtime_path', 'Nonliteral root/path; no variable or environment evaluation')
        if isinstance(node, ast.JoinedStr) and any(isinstance(v, ast.FormattedValue) for v in node.values):
            uncertain(node, 'formatted_runtime_string', 'Formatted resource/import names may be unresolved')
        value = literal_path(node)
        if value and (value.lower().endswith(RESOURCE_SUFFIXES)
                      or any(p in value.lower() for p in ('images/', 'library/', 'examples/'))
                      or value.lower() in {'images', 'library', 'examples'}):
            references.append({'line': node.lineno, 'literal': value,
                               'context': type(parents.get(node)).__name__,
                               **reference_paths(value, path, entries)})
    unique = lambda rows: sorted({resource.encoded(row): row for row in rows}.values(),
                                 key=lambda row: resource.encoded(row))
    return {'path': path, 'state': 'parsed', 'imports': unique(imports),
            'dynamic': unique(dynamic), 'resources': unique(references), 'entry_guards': unique(guards)}


def analyze(proof, source_root=None, *, blob_reader=None):
    inventory = resource.preflight(proof)
    entries = {r['path']: r for r in inventory['entries']}
    modules = module_index(inventory['entries'])
    require((source_root is None) != (blob_reader is None),
            'Choose exactly one source root or verified object reader')
    root = package.checked_path(source_root) if source_root is not None else None
    if root is not None:
        require(root.is_dir(), 'Source evidence root must be a directory')
    python = [r for r in inventory['entries'] if r['mode'] in resource.REGULAR and r['path'].endswith('.py')]
    require(len(python) <= MAX_PYTHON_FILES, 'Python file-count limit exceeded')
    files, total = [], 0
    for row in python:
        try:
            if blob_reader is None:
                data, checksum, _ = package.read_regular(root / row['path'], MAX_SOURCE_BYTES)
            else:
                data = resource.verified_object(blob_reader, row['git_oid'], 'blob')
                require(len(data) <= MAX_SOURCE_BYTES, 'Source blob exceeds analysis size limit')
                checksum = package.sha256(data)
        except FileNotFoundError:
            files.append({'path': row['path'], 'git_oid': row['git_oid'], 'state': 'not_present'})
            continue
        total += len(data)
        require(total <= MAX_TOTAL_BYTES, 'Total source inspection size limit exceeded')
        if source.git_id('blob', data) != row['git_oid']:
            files.append({'path': row['path'], 'git_oid': row['git_oid'], 'state': 'different_revision_bytes'})
            continue
        result = static_file(row['path'], data, entries, modules)
        result.update(git_oid=row['git_oid'], sha256=checksum, byte_identity_verified=True)
        files.append(result)
    by_path = {r['path']: r for r in files}
    entry_points, imports, references, dynamic = [], [], [], []
    for row in files:
        for guard in row.get('entry_guards', []):
            entry_points.append({'path': row['path'], 'git_oid': row['git_oid'], **guard,
                                 'confidence': 'verified_syntax_only'})
        if PurePosixPath(row['path']).name in {'Application.py', '__main__.py'}:
            entry_points.append({'path': row['path'], 'git_oid': row['git_oid'],
                                 'basis': 'Inventory filename candidate; launch role unqualified',
                                 'confidence': 'inventory_only', 'byte_state': row['state']})
        for name, output in [('imports', imports), ('resources', references), ('dynamic', dynamic)]:
            output.extend({'path': row['path'], 'git_oid': row['git_oid'], **event}
                          for event in row.get(name, []))
    def evidence_for(scope):
        return [{'path': r['path'], 'git_oid': r['git_oid'], 'line': r['line'],
                 'literal': r['literal']} for r in references
                if any(m == scope or m.startswith(scope + '/') or scope.startswith(m + '/') for m in r['matches'])]
    impacts = []
    for group in inventory['case_unicode_collisions']:
        impacts.append({'paths': group, 'identities': [entries[p]['git_oid'] for p in group],
                        'potential_runtime_resource': any(p.lower().startswith('library/') for p in group),
                        'safe_to_exclude': False, 'reference_evidence': [e for p in group for e in evidence_for(p)],
                        'required_evidence': ['Verified application resource resolver and dynamic lookup behavior',
                            'Consumer/model/include dependency graph for both spellings',
                            'Maintainer-approved canonical policy and complete content/notice review']})
    gitlinks = [{**r, 'reference_evidence': evidence_for(r['path']), 'safe_to_exclude': False,
                 'required_evidence': ['Component origin, exact commit contents and licensing',
                                       'Verified resource consumers and include/reference closure',
                                       'Maintainer-approved disposition; do not fetch implicitly']}
                for r in inventory['gitlinks']]
    internal = sorted({p for r in imports for p in r['resolution']['candidate_paths']})
    external = sorted({r['module'] for r in imports if r['resolution']['classification'] == 'external_or_missing_internal'})
    return {'schema_version': 1, 'status': 'STATIC_ANALYSIS_PARTIAL_NOT_SELECTION_APPROVAL',
            'revision': inventory['revision'], 'root_tree': inventory['root_tree'],
            'inventory_sha256': inventory['inventory_sha256'], 'inventory_entries': inventory['entries'],
            'coverage': dict(sorted(Counter(r['state'] for r in files).items())),
            'python_inventory_count': len(python), 'files': files,
            'candidate_entry_points': sorted(entry_points, key=lambda r: resource.encoded(r)),
            'imports': imports, 'internal_module_candidates': internal,
            'internal_module_bytes_unavailable': [p for p in internal if by_path[p]['state'] != 'parsed'],
            'external_or_missing_internal_modules': external,
            'resource_references': references, 'dynamic_uncertainties': dynamic,
            'collision_impact': impacts, 'gitlink_impact': gitlinks,
            'closure_complete': False, 'selection_approved': False, 'staging_allowed': False,
            'limitations': ['Only byte-verified local Python source parsed; no import/resource execution',
                'Python 3.9 parser grammar; unsupported syntax remains unresolved',
                'Alias, sibling and lexical path hypotheses are not runtime binding proofs',
                'Unresolved external names may also be missing internal search-root dependencies',
                'Non-Python references, native/library/model includes and dynamic resource discovery not closed',
                'No resource is proven unnecessary by absence of a static reference']}


def proposal(report):
    refs = defaultdict(list)
    for entry in report['candidate_entry_points']:
        if entry['confidence'] == 'verified_syntax_only':
            refs[entry['path']].append({'kind': 'verified_ast', 'path': entry['path'],
                'git_oid': entry['git_oid'], 'line': entry['line'],
                'finding': 'Executable-guard candidate; application launch role unqualified'})
    for event in report['imports']:
        for path in event['resolution']['candidate_paths'] + event['possible_from_submodules']:
            refs[path].append({'kind': 'verified_ast', 'path': event['path'], 'git_oid': event['git_oid'],
                               'line': event['line'], 'finding': 'Import candidate; runtime search path unqualified'})
    for event in report['resource_references']:
        for path in event['matches']:
            refs[path].append({'kind': 'verified_ast', 'path': event['path'], 'git_oid': event['git_oid'],
                               'line': event['line'], 'finding': 'Resource literal candidate; runtime anchor unqualified'})
    collisions = {p for g in report['collision_impact'] for p in g['paths']}
    decisions = []
    for row in report['inventory_entries']:
        path = row['path']
        parts = path.split('/')
        affected = any('/'.join(parts[:n]) in collisions for n in range(1, len(parts) + 1))
        category, reason = 'unresolved_resource', 'No complete runtime dependency proof; preserve pending review'
        confidence = 'inventory_only'
        if affected:
            category, reason = 'collision_affected', 'Conflicting path or descendant; no omission/remapping permitted'
        elif row['mode'] in {'120000', '160000'} or row['classification']['category'] == 'external_component':
            category, reason = 'external_component_review', 'External/link component requires origin, content and consumer review'
        elif path in refs and row['mode'] in resource.REGULAR:
            category, reason = 'inclusion_candidate', 'Verified source syntax references this candidate; necessity remains unqualified'
            confidence = 'static_reference_only'
        elif '/__pycache__/' in '/' + path or path.endswith(('.pyc', '.pyo')):
            category, reason = 'exclusion_candidate', 'Cache-path convention only; exclusion needs explicit runtime/build review'
        evidence = [{'kind': 'inventory', 'path': path, 'git_oid': row['git_oid'],
                     'finding': 'Identity bound to complete pinned tree; not proof of necessity'}]
        evidence += refs.get(path, [])
        decisions.append({'path': path, 'git_oid': row['git_oid'], 'mode': row['mode'],
                          'category': category, 'proposed_action': 'defer', 'reason': reason,
                          'confidence': confidence, 'collision_affected': affected,
                          'external_component': row['mode'] == '160000', 'evidence': evidence})
    return {'schema_version': 1, 'status': 'ANALYSIS_PROPOSAL_NOT_RESOURCE_POLICY',
            'revision': report['revision'], 'inventory_sha256': report['inventory_sha256'],
            'analysis_sha256': resource.digest(report), 'decisions': decisions,
            'category_counts': dict(sorted(Counter(d['category'] for d in decisions).items())),
            'selection_approved': False, 'staging_allowed': False}


def validate_proposal(candidate, report):
    require(candidate == proposal(report),
            'Proposal differs from verified analysis; include/exclude/approval or omission unsupported')


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--inventory-proof', required=True)
    inputs = parser.add_mutually_exclusive_group(required=True)
    inputs.add_argument('--source-root', help='Existing local evidence root; no files copied')
    inputs.add_argument('--source-repository', help='Already-acquired Git objects; no fetch or checkout')
    parser.add_argument('--output-kind', choices=['analysis', 'proposal'], default='analysis')
    parser.add_argument('--check-proposal', help='Optional exact non-actionable proposal to recheck')
    args = parser.parse_args(argv)
    try:
        proof = resource.read_record(args.inventory_proof)
        if args.source_repository:
            with source.objects(args.source_repository) as read:
                report = analyze(proof, blob_reader=read)
        else:
            report = analyze(proof, args.source_root)
        if args.check_proposal:
            validate_proposal(resource.read_record(args.check_proposal), report)
        output = proposal(report) if args.output_kind == 'proposal' else report
        code = 3
    except (ValueError, OSError, TypeError, KeyError, RecursionError) as error:
        output = {'status': 'STATIC_ANALYSIS_REFUSED',
                  'error': str(error) if isinstance(error, (AnalysisError, source.StagingError,
                      package.VerificationError, resource.PreflightError)) else 'Invalid or unreadable analysis inputs',
                  'selection_approved': False, 'staging_allowed': False}
        code = 1
    print(resource.encoded(output).decode('ascii'), end='')
    return code


if __name__ == '__main__':
    raise SystemExit(main())
