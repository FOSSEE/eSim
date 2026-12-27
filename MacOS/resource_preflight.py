"""Read-only, pinned Git-tree inventory and draft resource-selection preflight.

Never stages files, fetches objects, initializes gitlinks or imports application
code. Classification is a path-based assessment, not a dependency qualification.
"""
import argparse
from collections import Counter, defaultdict
import hashlib
import json
from pathlib import Path
import unicodedata

if __package__:
    from . import source_stage as source
else:
    import source_stage as source


SUPPORTED_MODES = {'40000', '100644', '100755', '120000', '160000'}
REGULAR = {'100644', '100755'}


class PreflightError(ValueError):
    """Invalid provenance, inventory or unsupported selection decision."""


def require(condition, message):
    if not condition:
        raise PreflightError(message)


def encoded(value):
    return (json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=True) + '\n').encode('ascii')


def digest(value):
    return hashlib.sha256(encoded(value)).hexdigest()


def exact(value, keys, label):
    require(type(value) is dict and set(value) == set(keys), 'Unexpected fields in ' + label)


def clean_text(value):
    return (type(value) is str and len(value.strip()) >= 8 and len(value) <= 4096
            and value == value.strip()
            and not any(unicodedata.category(c).startswith('C') for c in value))


def path_parts(path):
    require(type(path) is str, 'Invalid source inventory path')
    parts = path.split('/')
    require(len(parts) <= source.MAX_DEPTH + 1, 'Source path exceeds depth limit')
    for part in parts:
        source.component(part)
    return parts


def verified_object(read, oid, kind):
    """Retain the source stager's independent raw-object identity checks."""
    source.check_id(oid)
    data = read(oid, kind)
    require(type(data) is bytes and len(data) <= source.MAX_OBJECT_BYTES,
            'Invalid or oversized Git object')
    require(source.git_id(kind, data) == oid, 'Git object identity mismatch')
    return data


def inspect_local(repository):
    """Only local Git cat-file is used; no blob contents or gitlinks are read."""
    with source.objects(repository) as read:
        commit = verified_object(read, source.PINNED_REVISION, 'commit')
        root = source.commit_tree(commit, source.PINNED_REVISION)
        entries = []

        def walk(oid, parent, depth):
            require(depth <= source.MAX_DEPTH, 'Source tree exceeds depth limit')
            data = verified_object(read, oid, 'tree')
            position, names = 0, set()
            while position < len(data):
                end = data.find(b'\0', position)
                require(end >= 0 and end + 21 <= len(data), 'Truncated Git tree entry')
                metadata = data[position:end].split(b' ', 1)
                require(len(metadata) == 2, 'Malformed Git tree entry')
                mode, name = metadata[0].decode('ascii'), metadata[1].decode('utf-8')
                source.component(name)
                require(mode in SUPPORTED_MODES, 'Unsupported Git inventory mode')
                require(name not in names, 'Duplicate exact Git tree path')
                names.add(name)
                child = data[end + 1:end + 21].hex()
                path = parent + name
                entries.append({'path': path, 'mode': mode, 'git_oid': child})
                require(len(entries) <= source.MAX_ENTRIES, 'Source entry limit exceeded')
                if mode == '40000':
                    walk(child, path + '/', depth + 1)
                position = end + 21

        walk(root, '', 0)
    return {'schema_version': 1, 'revision': source.PINNED_REVISION,
            'root_tree': root, 'commit_hex': commit.hex(),
            'entries': sorted(entries, key=lambda r: r['path'])}


def validate_proof(proof):
    """Reconstruct *every* tree, retaining collision/link entries as evidence.

    This differs deliberately from source.manifest_tree: an inventory must expose
    unsupported staging entries, rather than omit or materialize them. The full
    source stager's strict rejection is unchanged and is never called to stage.
    """
    exact(proof, {'schema_version', 'revision', 'root_tree', 'commit_hex', 'entries'}, 'inventory proof')
    require(type(proof['schema_version']) is int and proof['schema_version'] == 1,
            'Unsupported inventory proof version')
    require(proof['revision'] == source.PINNED_REVISION, 'Inventory revision is not pinned')
    require(type(proof['commit_hex']) is str and len(proof['commit_hex']) <= 4 * 1024 * 1024,
            'Invalid commit evidence')
    try:
        commit = bytes.fromhex(proof['commit_hex'])
    except ValueError as error:
        raise PreflightError('Malformed commit evidence') from error
    root = source.commit_tree(commit, source.PINNED_REVISION)
    require(proof['root_tree'] == root, 'Root tree does not match pinned commit')
    entries = proof['entries']
    require(type(entries) is list and len(entries) <= source.MAX_ENTRIES,
            'Invalid inventory entry count')
    children, directories, paths = {'': []}, {}, set()
    for row in entries:
        exact(row, {'path', 'mode', 'git_oid'}, 'inventory entry')
        parts = path_parts(row['path'])
        require(row['path'] not in paths, 'Duplicate exact inventory path')
        paths.add(row['path'])
        require(type(row['mode']) is str and row['mode'] in SUPPORTED_MODES,
                'Unsupported Git inventory mode')
        source.check_id(row['git_oid'])
        parent = '/'.join(parts[:-1])
        children.setdefault(parent, []).append(row)
        if row['mode'] == '40000':
            directories[row['path']] = row['git_oid']
            children.setdefault(row['path'], [])
    require(set(children) == {'', *directories}, 'Missing directory or non-directory parent')
    for parent, rows in children.items():
        rows = sorted(rows, key=lambda r: r['path'].rsplit('/', 1)[-1].encode('utf-8')
                      + (b'/' if r['mode'] == '40000' else b''))
        raw = b''.join(r['mode'].encode('ascii') + b' ' + r['path'].rsplit('/', 1)[-1].encode('utf-8')
                       + b'\0' + bytes.fromhex(r['git_oid']) for r in rows)
        require(source.git_id('tree', raw) == (root if parent == '' else directories[parent]),
                'Inventory does not reconstruct pinned Git tree')
    return sorted(entries, key=lambda r: r['path'])


def classify(row):
    """Conservative path evidence only; no automatic resource requirement claims."""
    path, mode = row['path'], row['mode']
    lower = path.lower()
    if mode in {'120000', '160000'}:
        return {'category': 'unresolved', 'basis': 'Git link mode; target not inspected'}
    if mode == '40000':
        return {'category': 'directory', 'basis': 'Git tree; not a recursive selection'}
    if lower.startswith(('nghdl/', 'ihp/')):
        return {'category': 'external_component', 'basis': 'Optional integration directory; dependencies unqualified'}
    if lower.endswith(('.pyc', '.pyo', '.log', '.cir.out', '.raw')) or '/__pycache__/' in lower:
        return {'category': 'generated_candidate', 'basis': 'Output/cache filename convention only'}
    if lower.startswith(('doc/', 'docs/')) or lower.endswith(('.md', '.rst')) or lower in {
            'license', 'copying', 'install', 'contributing'}:
        return {'category': 'documentation', 'basis': 'Documentation/license path convention; notices may be required'}
    if lower.startswith('src/') and lower.endswith('.py'):
        return {'category': 'application_code', 'basis': 'Python file under src; imports not analyzed'}
    if lower.startswith(('images/', 'library/', 'examples/')) or (
            lower.startswith('src/') and lower.endswith(('.ui', '.qrc', '.json', '.ini', '.png', '.svg'))):
        return {'category': 'resource_candidate', 'basis': 'Resource path convention; runtime necessity unverified'}
    return {'category': 'unresolved', 'basis': 'No supported path-based classification rule'}


def inventory_report(proof):
    rows = validate_proof(proof)
    groups = defaultdict(list)
    for row in rows:
        groups[unicodedata.normalize('NFD', row['path']).casefold()].append(row['path'])
    collisions = sorted((sorted(paths) for paths in groups.values() if len(paths) > 1),
                        key=lambda paths: paths[0])
    gitlinks = [dict(row) for row in rows if row['mode'] == '160000']
    symlinks = [dict(row) for row in rows if row['mode'] == '120000']
    entries = [{**row, 'classification': classify(row)} for row in rows]
    return {'schema_version': 1, 'revision': source.PINNED_REVISION,
            'root_tree': proof['root_tree'], 'inventory_sha256': digest(rows),
            'provenance': {'commit_and_complete_tree_verified': True,
                           'blob_contents_verified': False,
                           'external_components_fetched': False,
                           'publisher_signature_verified': False},
            'entries': entries, 'case_unicode_collisions': collisions,
            'gitlinks': gitlinks, 'symlinks': symlinks,
            'counts': {'entries': len(rows), 'collision_groups': len(collisions),
                       'gitlinks': len(gitlinks), 'symlinks': len(symlinks),
                       'classifications': dict(sorted(Counter(
                           r['classification']['category'] for r in entries).items()))}}


def assess_policy(report, policy):
    """Accept only explicit draft proposals; never approve or stage a selection."""
    if policy is None:
        return {'status': 'ABSENT', 'decisions': [], 'undecided_regular_files': sum(
            r['mode'] in REGULAR for r in report['entries'])}
    exact(policy, {'schema_version', 'status', 'revision', 'root_tree',
                   'inventory_sha256', 'decisions'}, 'draft policy')
    require(type(policy['schema_version']) is int and policy['schema_version'] == 1
            and policy['status'] == 'draft', 'Only draft policies are supported; no approval mechanism')
    for name in ('revision', 'root_tree', 'inventory_sha256'):
        require(policy[name] == report[name], 'Policy provenance mismatch: ' + name)
    rows = {r['path']: r for r in report['entries']}
    conflicted = {p for group in report['case_unicode_collisions'] for p in group}
    decisions = policy['decisions']
    require(type(decisions) is list and len(decisions) <= source.MAX_ENTRIES,
            'Invalid decision count')
    seen = set()
    for decision in decisions:
        exact(decision, {'path', 'git_oid', 'decision', 'justification', 'evidence'}, 'decision')
        path = decision['path']
        parts = path_parts(path)
        require(path in rows and path not in seen, 'Unknown or duplicate selection path')
        seen.add(path)
        row = rows[path]
        require(decision['git_oid'] == row['git_oid'], 'Decision object identity mismatch')
        require(decision['decision'] in ('include', 'exclude', 'defer'), 'Unsupported decision')
        require(clean_text(decision['justification']), 'Explicit justification required')
        evidence = decision['evidence']
        require(type(evidence) is list and 1 <= len(evidence) <= 32, 'Explicit source evidence required')
        refs = set()
        for ref in evidence:
            exact(ref, {'path', 'git_oid', 'reason'}, 'evidence reference')
            path_parts(ref['path'])
            require(ref['path'] in rows and rows[ref['path']]['mode'] in REGULAR
                    and ref['git_oid'] == rows[ref['path']]['git_oid']
                    and ref['path'] not in refs and clean_text(ref['reason']),
                    'Invalid, duplicate or unsupported evidence reference')
            refs.add(ref['path'])
        blocked_path = any('/'.join(parts[:length]) in conflicted
                           for length in range(1, len(parts) + 1))
        if decision['decision'] != 'defer':
            require(row['mode'] in REGULAR and not blocked_path
                    and row['classification']['category'] != 'unresolved',
                    'Unresolved/link/directory selections must be deferred')
        if decision['decision'] == 'include':
            require(row['classification']['category'] not in {
                'generated_candidate', 'external_component'},
                'Generated/external inclusion unsupported without further qualification')
    return {'status': 'DRAFT_STRUCTURALLY_VALID_UNAPPROVED',
            'policy_sha256': digest(policy),
            'evidence_content_reviewed_by_tool': False,
            'decisions': sorted(decisions, key=lambda r: r['path']),
            'undecided_regular_files': sum(r['mode'] in REGULAR and r['path'] not in seen
                                           for r in report['entries'])}


def preflight(proof, policy=None):
    report = inventory_report(proof)
    report['selection'] = assess_policy(report, policy)
    report.update(status='INVENTORY_VERIFIED_SELECTION_BLOCKED',
                  full_source_staging_allowed=False, scoped_staging_allowed=False,
                  application_packaging_allowed=False,
                  blockers=['No approved resource policy or staging authorization',
                            'Blob contents/dependencies not verified for packaging'])
    if report['case_unicode_collisions']:
        report['blockers'].append('Unresolved case/Unicode collisions')
    if report['gitlinks']:
        report['blockers'].append('Unresolved pinned gitlinks; no components fetched')
    if report['symlinks']:
        report['blockers'].append('Unsupported source symlinks')
    return report


def read_record(path):
    path = Path(path).absolute()
    source.directory(path.parent)
    data, _ = source.read_file(path, source.MAX_MANIFEST_BYTES)
    return source.json_record(data)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    inputs = parser.add_mutually_exclusive_group(required=True)
    inputs.add_argument('--source-repository', type=Path, help='Already available local Git objects')
    inputs.add_argument('--inventory-proof', type=Path, help='Offline pinned commit/complete tree proof JSON')
    parser.add_argument('--draft-policy', type=Path, help='Optional explicit draft decisions only')
    args = parser.parse_args(argv)
    try:
        proof = read_record(args.inventory_proof) if args.inventory_proof else inspect_local(args.source_repository)
        report = preflight(proof, read_record(args.draft_policy) if args.draft_policy else None)
        code = 3  # Valid inventory, but no policy approval/staging capability exists.
    except (PreflightError, source.StagingError, OSError, UnicodeError,
            ValueError, TypeError, KeyError, RecursionError) as error:
        message = str(error) if isinstance(error, (PreflightError, source.StagingError)) else 'Invalid or unreadable preflight inputs'
        report = {'status': 'PREFLIGHT_REFUSED', 'error': message,
                  'full_source_staging_allowed': False, 'scoped_staging_allowed': False,
                  'application_packaging_allowed': False}
        code = 1
    print(encoded(report).decode('ascii'), end='')
    return code


if __name__ == '__main__':
    raise SystemExit(main())
