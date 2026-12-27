"""Read-only verification of available pinned Git objects; never fetch or stage."""
import argparse
from collections import Counter
import hashlib

if __package__:
    from . import resource_preflight as resource
    from . import source_stage as source
else:
    import resource_preflight as resource
    import source_stage as source


def expected_objects(proof):
    entries = resource.validate_proof(proof)
    expected = {source.PINNED_REVISION: 'commit', proof['root_tree']: 'tree'}
    for row in entries:
        if row['mode'] == '160000':
            continue  # Identity retained in the tree, never fetch/inspect target.
        kind = 'tree' if row['mode'] == '40000' else 'blob'
        if row['git_oid'] in expected and expected[row['git_oid']] != kind:
            raise resource.PreflightError('Conflicting object types in proof')
        expected[row['git_oid']] = kind
    return expected


def inspect_repository(repository, proof):
    expected = expected_objects(proof)
    verified, unavailable = [], []
    with source.objects(repository) as read:
        for oid, kind in sorted(expected.items()):
            try:
                data = resource.verified_object(read, oid, kind)
            except source.StagingError as error:
                # The existing reader uses this exact response for missing/wrong type.
                # Corrupt bytes, malformed protocol and every other error are fatal.
                if str(error) != 'Missing object or unexpected Git object type: ' + oid:
                    raise
                unavailable.append({'git_oid': oid, 'kind': kind})
                continue
            verified.append({'git_oid': oid, 'kind': kind, 'size': len(data),
                             'sha256': hashlib.sha256(data).hexdigest()})
    report = resource.preflight(proof)
    return {'schema_version': 1, 'revision': source.PINNED_REVISION,
            'root_tree': proof['root_tree'], 'inventory_sha256': report['inventory_sha256'],
            'status': 'PINNED_OBJECTS_INCOMPLETE' if unavailable else 'PINNED_SOURCE_OBJECTS_VERIFIED',
            'expected_count': len(expected), 'verified': verified, 'unavailable': unavailable,
            'verified_counts': dict(sorted(Counter(r['kind'] for r in verified).items())),
            'unavailable_counts': dict(sorted(Counter(r['kind'] for r in unavailable).items())),
            'collision_groups': report['counts']['collision_groups'], 'gitlinks': report['gitlinks'],
            'external_gitlink_contents_verified': False,
            'resource_selection_approved': False, 'staging_allowed': False}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--inventory-proof', required=True)
    parser.add_argument('--source-repository', required=True)
    args = parser.parse_args(argv)
    try:
        result = inspect_repository(args.source_repository, resource.read_record(args.inventory_proof))
        code = 3 if result['unavailable'] else 0
    except (ValueError, OSError, TypeError, KeyError, RecursionError) as error:
        result = {'status': 'PINNED_OBJECT_VERIFICATION_REFUSED',
                  'error': str(error) if isinstance(error, source.StagingError) else 'Invalid object/proof inputs',
                  'resource_selection_approved': False, 'staging_allowed': False}
        code = 1
    print(resource.encoded(result).decode('ascii'), end='')
    return code


if __name__ == '__main__':
    raise SystemExit(main())
