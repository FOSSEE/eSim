"""Read-only CLI for already-separated package members; no extraction/execution."""
import argparse
import json

if __package__:
    from . import package_validation as validation
else:
    import package_validation as validation


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--members-dir', required=True,
                        help='Directory containing exactly Bom, Payload, Scripts, PackageInfo')
    parser.add_argument('--contract', required=True, help='Explicit trusted v1 JSON contract')
    args = parser.parse_args(argv)
    try:
        result = validation.verify_contents(args.members_dir, args.contract)
        code = 0
    except (validation.VerificationError, OSError, RecursionError, UnicodeError) as error:
        # Do not disclose machine-specific paths through OS exception messages.
        message = str(error) if isinstance(error, validation.VerificationError) else 'Unable to read verification inputs'
        result = {'status': 'VERIFICATION_FAILED', 'error': message,
                  'whole_package_verified': False, 'installation_authorized': False}
        code = 1
    print(json.dumps(result, sort_keys=True, separators=(',', ':'), ensure_ascii=True))
    return code


if __name__ == '__main__':
    raise SystemExit(main())
