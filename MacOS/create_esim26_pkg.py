"""Build an unsigned, hook-free development pkg from an explicitly selected app.

No installer/application execution or signing. No source staging or dependencies.
The app must already exist; this is not a bundle builder or qualification claim.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import plistlib
import re
import shutil
import stat
import struct
import subprocess
import sys

if __package__:
    from . import package_validation as checks
    from . import source_stage as custody
else:
    import package_validation as checks
    import source_stage as custody

MACOS_ROOT = Path(__file__).resolve().parent


def require(value, message):
    if not value:
        raise ValueError(message)


def inventory(app):
    result = {}
    def walk(parent):
        for path in sorted(parent.iterdir()):
            relative = path.relative_to(app).as_posix()
            info = path.lstat()
            if path.is_symlink():
                require(path.exists() and path.resolve().is_relative_to(app), 'Bundle link escapes or dangles')
                result[relative] = {'type': 'link', 'target': os.readlink(path)}
            elif stat.S_ISDIR(info.st_mode):
                result[relative] = {'type': 'directory', 'mode': stat.S_IMODE(info.st_mode)}
                walk(path)
            elif stat.S_ISREG(info.st_mode):
                _, digest, _ = checks.read_regular(path, checks.MAX_MEMBER_BYTES, collect=False)
                result[relative] = {'type': 'file', 'mode': stat.S_IMODE(info.st_mode), 'sha256': digest}
            else:
                raise ValueError('Special bundle file prohibited')
    walk(app)
    return result


def build(app, run_id, expected_name, expected_bundle_id, package_id, runner=None):
    require(re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_-]{0,63}', run_id), 'Invalid run ID')
    for identifier in (expected_bundle_id, package_id):
        require(re.fullmatch(r'[A-Za-z][A-Za-z0-9-]*(\.[A-Za-z0-9-]+)+', identifier), 'Explicit reverse-DNS identifier required')
    require(package_id != 'esim.fossee.in', 'Legacy eSim 2.5 receipt identifier refused')
    app = checks.checked_path(app)
    custody.directory(app)
    require(app.stat().st_uid == os.getuid() and app.name == expected_name
            and app.name.endswith('.app') and app.name != 'eSim.app',
            'Explicit, user-owned development app name required; legacy eSim.app refused')
    data, _, _ = checks.read_regular(app / 'Contents/Info.plist', 1024 * 1024)
    info = plistlib.loads(data)
    require(type(info) is dict, 'Info.plist must be a dictionary')
    require(info.get('CFBundleIdentifier') == expected_bundle_id, 'Bundle identifier mismatch')
    version = info.get('CFBundleShortVersionString', '')
    require(type(version) is str and re.fullmatch(r'2\.6(?:\.[0-9]+)?', version), 'Expected an eSim 2.6 bundle version')
    executable = info.get('CFBundleExecutable', '')
    require(type(executable) is str and re.fullmatch(r'[A-Za-z0-9_-]+', executable), 'Invalid bundle executable')
    minimum = info.get('LSMinimumSystemVersion', '')
    require(type(minimum) is str and re.fullmatch(r'[0-9]+\.[0-9]+(?:\.[0-9]+)?', minimum), 'Explicit minimum macOS required')
    before = inventory(app)
    binary = app / 'Contents/MacOS' / executable
    require(not binary.is_symlink() and binary.is_file() and binary.stat().st_mode & 0o111,
            'Regular executable bootloader required')
    with binary.open('rb') as stream:
        header = stream.read(8)
    require(len(header) == 8 and struct.unpack('<II', header) == (0xfeedfacf, 0x0100000c),
            'Thin ARM64 Mach-O bootloader required')
    if runner is None:
        require(sys.platform == 'darwin', 'Native package construction requires macOS')
        runner = subprocess.run
    root = custody.directory(MACOS_ROOT)
    for leaf in ('.migration-work', 'esim26-packages'):
        root /= leaf
        root.mkdir(mode=0o700, exist_ok=True)
        custody.directory(root, private=True)
    run = root / run_id
    run.mkdir(mode=0o700)  # Refuse reuse, including a failed run.
    try:
        # The private run protects preparation data; the payload root describes
        # the destination directory and must not carry private-session mode 0700.
        payload = run / 'payload';payload.mkdir(mode=0o755);payload.chmod(0o755)
        shutil.copytree(app, payload / app.name, symlinks=True)
        require(inventory(payload / app.name) == before and inventory(app) == before,
                'Bundle changed or payload copy differs')
        components = [{'RootRelativeBundlePath': app.name, 'BundleIsRelocatable': False,
                       'BundleIsVersionChecked': True, 'BundleHasStrictIdentifier': True,
                       'BundleOverwriteAction': 'upgrade'}]
        component_file = run / 'components.plist'
        with component_file.open('xb') as stream:plistlib.dump(components, stream)
        output = run / 'eSim26-development-UNSIGNED.pkg'
        command = ['/usr/bin/pkgbuild', '--root', str(payload), '--component-plist', str(component_file),
                   '--install-location', '/Applications', '--identifier', package_id,
                   '--ownership', 'recommended', '--compression', 'legacy',
                   '--version', version, str(output)]
        result = runner(command, check=True, timeout=120, capture_output=True)
        require(result.returncode == 0, 'pkgbuild failed')
        _, digest, _ = checks.read_regular(output, checks.MAX_MEMBER_BYTES, collect=False)
        require(inventory(app) == before and inventory(payload / app.name) == before,
                'Bundle changed during packaging')
        receipt = {'status': 'UNQUALIFIED_UNSIGNED_PACKAGE_CANDIDATE', 'package_sha256': digest,
                   'application_inventory_sha256': hashlib.sha256(checks.canonical_json(before).encode()).hexdigest(),
                   'bundle_identifier': expected_bundle_id, 'package_identifier': package_id,
                   'version': version, 'app_name': app.name, 'minimum_macos': minimum,
                   'bootloader_architecture': 'arm64', 'all_native_linkage_qualified': False,
                   'installer_hooks': [], 'signing_requested': False, 'installed': False,
                   'release_ready': False}
        (run / 'receipt.json').write_text(checks.canonical_json(receipt) + '\n')
        return receipt
    except BaseException:
        (run / 'FAILED.json').write_text('{"status":"FAILED","reuse_prohibited":true}\n')
        raise


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    for flag in ('app', 'run-id', 'expected-name', 'expected-bundle-id', 'package-id'):
        parser.add_argument('--' + flag, required=True)
    args = parser.parse_args(argv)
    try:
        receipt = build(args.app, args.run_id, args.expected_name, args.expected_bundle_id, args.package_id)
        print(json.dumps(receipt, sort_keys=True));return 0
    except (ValueError, OSError, subprocess.SubprocessError) as error:
        print(json.dumps({'status': 'PACKAGE_BUILD_REFUSED', 'error': str(error)}));return 1


if __name__ == '__main__':
    raise SystemExit(main())
