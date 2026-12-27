"""Read-only draft bundle-input checks; no build, install, native execution or fetch."""
import argparse
import json
from pathlib import Path
import re
from urllib.parse import urlsplit

if __package__:
    from . import build_config_validate as configuration
    from . import package_validation as package
    from . import resource_preflight as resources
    from . import source_stage as source
else:
    import build_config_validate as configuration
    import package_validation as package
    import resource_preflight as resources
    import source_stage as source


SCHEMA = Path(__file__).with_name('build_config') / 'bundle-input.schema.json'
MAX_JSON_BYTES = 2 * 1024 * 1024
MAX_EVIDENCE_ITEMS = 256
MAX_SOURCE_BLOB_BYTES = 8 * 1024 * 1024
MAX_COLLECTED_BYTES = 64 * 1024 * 1024
MAX_TOTAL_EVIDENCE_BYTES = 4 * 1024 * 1024 * 1024
ROLE_NAMES = {'python': 'cpython', 'pyqt6': 'pyqt6', 'qt': 'pyqt6-qt6',
              'sip': 'pyqt6-sip', 'cocoa': 'qt-cocoa-plugin', 'pyinstaller': 'pyinstaller'}


class BundleInputError(ValueError):
    """Invalid or unsupported bundle input declaration/evidence."""


def require(condition, message):
    if not condition:
        raise BundleInputError(message)


def exact(record, keys, label):
    require(type(record) is dict and set(record) == set(keys), 'Unexpected fields in ' + label)


def relative(path):
    require(type(path) is str and package.safe_path(path) == path and path != '.',
            'Expected canonical relative file path')
    resources.path_parts(path)
    return path


def read_json(path):
    data, _, _ = package.read_regular(path, MAX_JSON_BYTES)
    return configuration.load_json(data)


def provenance(record):
    exact(record, {'url', 'method', 'notes'}, 'evidence provenance')
    require(all(resources.clean_text(record[k]) for k in ('method', 'notes')),
            'Evidence method/notes required')
    require(package.text(record['url']) and not any(c.isspace() for c in record['url']),
            'Invalid evidence URL')
    url = urlsplit(record['url'])
    require(url.scheme == 'https' and url.hostname and not url.username and not url.password
            and not url.query and not url.fragment, 'Evidence URL must be credential-free HTTPS')


class Evidence:
    """Hash explicit local inputs only; never inspect their declared install locations."""
    def __init__(self, root, entries):
        self.root = package.checked_path(root)
        require(self.root.is_dir(), 'Evidence root must be a directory')
        require(len(entries) <= MAX_EVIDENCE_ITEMS, 'Evidence count limit exceeded')
        self.entries, self.cache, self.stamps = {}, {}, {}
        self.collected = self.total = 0
        paths = set()
        for entry in entries:
            relative(entry['path'])
            key = entry['path'].casefold()
            require(entry['id'] not in self.entries and key not in paths,
                    'Duplicate evidence ID or case-colliding evidence file')
            paths.add(key)
            self.entries[entry['id']] = entry

    def get(self, identifier, kind):
        require(identifier in self.entries and self.entries[identifier]['kind'] == kind,
                'Missing or incorrect evidence reference: ' + identifier)
        if identifier in self.cache:
            return self.cache[identifier]
        entry = self.entries[identifier]
        collect = kind != 'artifact'
        limit = (package.MAX_MEMBER_BYTES if not collect else
                 MAX_SOURCE_BLOB_BYTES if kind == 'source_blob' else MAX_JSON_BYTES)
        data, checksum, stamp = package.read_regular(self.root / entry['path'], limit, collect)
        require(checksum == entry['sha256'], 'Evidence SHA-256 mismatch: ' + identifier)
        self.total += stamp[2]
        self.collected += len(data)
        require(self.total <= MAX_TOTAL_EVIDENCE_BYTES and self.collected <= MAX_COLLECTED_BYTES,
                'Aggregate evidence size limit exceeded')
        self.stamps[identifier] = stamp
        value = {'sha256': checksum, 'data': data}
        if kind in {'dependency_metadata', 'compatibility'}:
            value['record'] = configuration.load_json(data)
        self.cache[identifier] = value
        return value

    def finish(self):
        require(set(self.entries) == set(self.cache), 'Unreferenced/ambiguous evidence entries')
        for identifier, stamp in self.stamps.items():
            path = self.root / self.entries[identifier]['path']
            require(package._fingerprint(path.lstat()) == stamp, 'Evidence changed during validation')
        return [{'id': key, 'kind': self.entries[key]['kind'],
                 'sha256': self.entries[key]['sha256']} for key in sorted(self.entries)]


def source_reference(ref, inventory, decisions, evidence, entry_point=False):
    path = relative(ref['path'])
    require(path in inventory and inventory[path]['mode'] in resources.REGULAR
            and inventory[path]['git_oid'] == ref['git_oid'], 'Source reference identity mismatch')
    require(path in decisions and decisions[path]['decision'] == 'include',
            'Required source reference lacks an explicit draft inclusion')
    if entry_point:
        require(path.startswith('src/') and path.endswith('.py'), 'Unsupported application entry point')
    data = evidence.get(ref['evidence'], 'source_blob')
    require(data['sha256'] == ref['sha256']
            and source.git_id('blob', data['data']) == ref['git_oid'],
            'Source blob bytes do not match declared SHA-256/Git identity')
    return {'path': path, 'git_oid': ref['git_oid'], 'sha256': ref['sha256']}


def dependency(declaration, role, target, evidence):
    name = configuration.normalized(declaration['name'])
    if role in ROLE_NAMES:
        require(name == ROLE_NAMES[role], 'Incorrect dependency name for role: ' + role)
    require(declaration['architecture'] == target['architecture']
            or role == 'pyinstaller' and declaration['architecture'] == 'any',
            'Dependency architecture unsupported: ' + role)
    require(configuration.os_version(declaration['minimum_macos'])
            <= configuration.os_version(target['minimum_macos']),
            'Dependency minimum macOS exceeds target: ' + role)
    location = declaration['location']
    relative(location['path'])
    expected = {'build'} if role == 'pyinstaller' else {'runtime'} if role in ROLE_NAMES else {'bundle', 'prerequisite'}
    require(location['root'] in expected, 'Incorrect dependency location root: ' + role)
    metadata = evidence.get(declaration['evidence'], 'dependency_metadata')['record']
    exact(metadata, {'schema_version', 'kind', 'claims', 'provenance'}, 'dependency evidence')
    require(type(metadata['schema_version']) is int and metadata['schema_version'] == 1
            and metadata['kind'] == 'dependency', 'Unsupported dependency evidence version/kind')
    claims = {k: v for k, v in declaration.items() if k not in {'evidence', 'artifact'}}
    require(metadata['claims'] == claims, 'Dependency evidence claims differ: ' + role)
    provenance(metadata['provenance'])
    artifact = evidence.get(declaration['artifact'], 'artifact')
    require(artifact['sha256'] == declaration['artifact_sha256'], 'Dependency artifact hash differs: ' + role)
    return {'role': role, **claims, 'artifact_bytes_verified': True,
            'version_architecture_independently_verified': False}


def version(value):
    require(type(value) is str and re.fullmatch(r'(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)', value),
            'Exact three-part numeric version required')
    return tuple(int(p) for p in value.split('.'))


def satisfies(actual, clauses):
    require(type(clauses) is list and 1 <= len(clauses) <= 8, 'Explicit version constraints required')
    for clause in clauses:
        require(type(clause) is str, 'Invalid version constraint')
        match = re.fullmatch(r'(>=|<=|==|<|>)([0-9]+\.[0-9]+\.[0-9]+)', clause)
        require(match is not None, 'Unsupported version constraint syntax')
        bound = version(match[2])
        left = version(actual)
        require({'>=': left >= bound, '<=': left <= bound, '==': left == bound,
                 '<': left < bound, '>': left > bound}[match[1]], 'Dependency version constraint not satisfied')


def compatibility(contract, evidence):
    record = evidence.get(contract['compatibility'], 'compatibility')['record']
    exact(record, {'schema_version', 'kind', 'versions', 'qt_compile_version',
                   'constraints', 'provenance'}, 'compatibility evidence')
    require(type(record['schema_version']) is int and record['schema_version'] == 1
            and record['kind'] == 'compatibility', 'Unsupported compatibility evidence')
    deps = {**contract['runtime'], **contract['build_tools']}
    require(record['versions'] == {k: d['version'] for k, d in deps.items()},
            'Compatibility evidence versions differ from contract')
    provenance(record['provenance'])
    require(version(deps['python']['version'])[0] == 3, 'Only Python 3 input declarations supported')
    require(version(deps['pyqt6']['version'])[0] == 6 and version(deps['qt']['version'])[0] == 6,
            'PyQt6 and Qt 6 declarations required')
    compiled = version(record['qt_compile_version'])
    require(compiled[0] == 6 and version(deps['qt']['version']) >= compiled,
            'Qt runtime older than declared binding compile Qt')
    require(deps['cocoa']['version'] == deps['qt']['version'], 'Cocoa plugin/Qt runtime version mismatch')
    relationships = {'pyqt6_python': 'python', 'pyqt6_qt': 'qt',
                     'pyqt6_sip': 'sip', 'pyinstaller_python': 'python'}
    exact(record['constraints'], relationships, 'compatibility constraints')
    for key, role in relationships.items():
        satisfies(deps[role]['version'], record['constraints'][key])
    return {'declared_relationships_satisfied': True,
            'native_runtime_tested': False, 'qt_compile_version': record['qt_compile_version']}


def source_summary(report):
    return {key: report[key] for key in ('revision', 'root_tree', 'inventory_sha256',
            'counts', 'case_unicode_collisions', 'gitlinks', 'symlinks')}


def validate_inputs(contract, proof, policy, evidence_directory):
    try:
        configuration.check_schema(contract, read_json(SCHEMA))
    except ValueError as error:
        raise BundleInputError('Bundle contract schema: ' + str(error)) from error
    require(len(contract['resources']) <= 4096 and len(contract['native_dependencies']) <= 64,
            'Bundle declaration count limit exceeded')
    resource_report = resources.preflight(proof, policy)
    require(policy is not None, 'Explicit draft resource policy required')
    require(contract['source'] == {k: resource_report[k] for k in contract['source']},
            'Bundle source provenance differs from verified inventory')
    inventory = {r['path']: r for r in resource_report['entries']}
    decisions = {r['path']: r for r in resource_report['selection']['decisions']}
    evidence = Evidence(evidence_directory, contract['evidence'])
    entry = source_reference(contract['entry_point'], inventory, decisions, evidence, True)
    selected, paths, destinations = [], {entry['path']}, set()
    for ref in contract['resources']:
        require(resources.clean_text(ref['justification']), 'Resource justification required')
        require(ref['path'] not in paths, 'Duplicate source/resource declaration')
        paths.add(ref['path'])
        destination = relative(ref['destination'])
        require(destination.startswith('Contents/Resources/'), 'Resource destination outside bundle resources')
        require(destination.casefold() not in destinations, 'Duplicate/case-colliding bundle destination')
        destinations.add(destination.casefold())
        selected.append({**source_reference(ref, inventory, decisions, evidence), 'destination': destination})
    require({p for p, d in decisions.items() if d['decision'] == 'include'} == paths,
            'Draft inclusions and declared source/resource inventory differ')
    deps = [dependency(d, role, contract['target'], evidence)
            for role, d in sorted({**contract['runtime'], **contract['build_tools']}.items())]
    relationship_result = compatibility(contract, evidence)
    native_names, unresolved = set(), []
    for native in contract['native_dependencies']:
        name = configuration.normalized(native['name'])
        require(name not in native_names and re.fullmatch(r'[a-z][a-z0-9-]*', name),
                'Duplicate/invalid native dependency name')
        native_names.add(name)
        require(resources.clean_text(native['reason']), 'Native dependency reason required')
        if native['status'] == 'unresolved':
            require('declaration' not in native, 'Unresolved native dependency has contradictory declaration')
            unresolved.append({'name': name, 'reason': native['reason']})
        else:
            require('declaration' in native and configuration.normalized(native['declaration']['name']) == name,
                    'Missing/inconsistent native dependency declaration')
            deps.append(dependency(native['declaration'], name, contract['target'], evidence))
    require({'kicad', 'ngspice'} <= native_names, 'Explicit KiCad and ngspice declarations required')
    locations = set()
    for dep in deps:
        location = dep['location']
        identity = (location['root'], location['path'].casefold())
        require(identity not in locations, 'Ambiguous duplicate dependency location')
        locations.add(identity)
    all_destinations = sorted(destinations | {p for root, p in locations if root == 'bundle'})
    require(len(all_destinations) == len(destinations) + sum(root == 'bundle' for root, _ in locations),
            'Dependency/resource destination collision')
    for i, path in enumerate(all_destinations):
        require(not any(p.startswith(path + '/') for p in all_destinations[i + 1:]),
                'Bundle file destination used as parent')
    for root in ('runtime', 'build', 'prerequisite'):
        located = sorted(p for where, p in locations if where == root)
        for i, path in enumerate(located):
            require(not any(p.startswith(path + '/') for p in located[i + 1:]),
                    'Dependency file location used as parent')
    verified_evidence = evidence.finish()
    blockers = list(resource_report['blockers']) + [
        'Complete application import/resource dependency closure not qualified',
        'Artifact version/architecture claims are receipt-bound, not independently inspected',
        'Build toolchain, bundle recipe and native/frozen runtime qualification incomplete']
    blockers += ['Unresolved native dependency: ' + d['name'] for d in sorted(unresolved, key=lambda r: r['name'])]
    return {'schema_version': 1, 'status': 'DRAFT_INPUTS_CONSISTENT_BLOCKED',
            'bundle_ready': False, 'build_authorized': False, 'installation_authorized': False,
            'contract_sha256': resources.digest(contract), 'source': source_summary(resource_report),
            'entry_point': entry, 'resources': sorted(selected, key=lambda r: r['path']),
            'dependencies': sorted(deps, key=lambda r: r['role']),
            'unresolved_native_dependencies': sorted(unresolved, key=lambda r: r['name']),
            'compatibility': relationship_result, 'verified_evidence': verified_evidence,
            'blockers': blockers}


def assess_inventory(proof):
    report = resources.preflight(proof)
    return {'schema_version': 1, 'status': 'BUNDLE_INPUTS_INCOMPLETE',
            'bundle_ready': False, 'build_authorized': False, 'installation_authorized': False,
            'source': source_summary(report),
            'missing_inputs': ['Draft bundle-input contract', 'Explicit draft resource policy',
                               'Runtime/build/native artifact and metadata evidence',
                               'Verified entry-point/resource blob evidence', 'Compatibility evidence'],
            'missing_dependency_roles': sorted(ROLE_NAMES),
            'unresolved_native_dependencies': ['kicad', 'ngspice'],
            'blockers': list(report['blockers'])}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--inventory-proof', required=True)
    parser.add_argument('--contract')
    parser.add_argument('--draft-policy')
    parser.add_argument('--evidence-dir')
    args = parser.parse_args(argv)
    try:
        proof = resources.read_record(args.inventory_proof)
        if args.contract:
            require(args.draft_policy and args.evidence_dir, 'Contract requires draft policy and evidence directory')
            result = validate_inputs(read_json(args.contract), proof,
                                     resources.read_record(args.draft_policy), args.evidence_dir)
        else:
            require(not args.draft_policy and not args.evidence_dir, 'Ambiguous evidence/policy without contract')
            result = assess_inventory(proof)
        code = 3
    except (ValueError, OSError, TypeError, KeyError, RecursionError) as error:
        reason = str(error) if isinstance(error, (BundleInputError, package.VerificationError,
                         resources.PreflightError, source.StagingError)) else 'Malformed or unreadable bundle inputs'
        result = {'status': 'BUNDLE_INPUTS_REFUSED', 'error': reason,
                  'bundle_ready': False, 'build_authorized': False, 'installation_authorized': False}
        code = 1
    print(resources.encoded(result).decode('ascii'), end='')
    return code


if __name__ == '__main__':
    raise SystemExit(main())
