"""Bundle-bound consent and one-use worker claims; no import-time execution."""
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import stat
import tempfile

from MacOS.mentor_candidate.control import private_directory, write_new

SCOPE = 'esim26-build8-interactive-worker-v1'
QUALIFICATION = 'esim26-build8-frozen-qualification-v1'
IDENTIFIER = 'org.fossee.esim26.build8development'


def require(value, message):
    if not value:
        raise RuntimeError(message)


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def bundled_native(resources, contents):
    """Resolve only PyInstaller's fixed native link inside a verified bundle.

    Caller must first bind the complete bundle inventory/signature and still
    enforce the exact native executable hash/type/mode/architecture afterward.
    Existing Executable.check remains unchanged and receives the canonical path.
    """
    resources, contents = Path(resources), Path(contents)
    require(resources == contents / 'Resources', 'Fixed Contents/Resources anchor required')
    p = (resources / 'native/ngspice47/bin/ngspice').resolve(strict=True)
    require(p.is_relative_to(contents.resolve()) and p.is_file(), 'Bundled native target escapes or is not a file')
    return p


def load(path, limit=65536):
    p = Path(path)
    require(p.is_absolute() and '..' not in p.parts, 'Absolute control path required')
    for q in (p, *p.parents):
        require(not q.is_symlink(), 'Symlinked control refused')
    s = p.lstat()
    require(stat.S_ISREG(s.st_mode) and s.st_nlink == 1 and s.st_uid == os.getuid()
            and s.st_size <= limit and stat.S_IMODE(s.st_mode) == 0o600,
            'Bounded private owned control required')
    def unique(pairs):
        result = {}
        for key, value in pairs:
            require(key not in result, 'Duplicate control key')
            result[key] = value
        return result
    value = json.loads(p.read_text(), object_pairs_hook=unique)
    require(type(value) is dict, 'Control object required')
    return value


def inventory(app):
    rows = []
    for p in Path(app).rglob('*'):
        s = p.lstat()
        row = {'path': p.relative_to(app).as_posix(), 'mode': stat.S_IMODE(s.st_mode)}
        if p.is_symlink():
            require(p.exists() and p.resolve().is_relative_to(Path(app).resolve()), 'Bundle link escapes/dangles')
            row.update(type='symlink', target=os.readlink(p))
        elif p.is_dir():
            row.update(type='directory')
        elif p.is_file():
            row.update(type='file', size=s.st_size, sha256=digest(p))
        else:
            raise RuntimeError('Special bundle entry refused')
        rows.append(row)
    return hashlib.sha256((json.dumps(sorted(rows, key=lambda r: r['path']),
        sort_keys=True, separators=(',', ':')) + '\n').encode()).hexdigest()


def state_root(base):
    base = Path(base)
    require(base.is_absolute() and '..' not in base.parts, 'Explicit state boundary required')
    for q in (base, *base.parents):
        require(not q.is_symlink(), 'Symlinked state boundary')
    if not base.exists():
        base.mkdir(mode=0o700, parents=True)
        write_new(base / '.esim-development-sandbox', {'profile': IDENTIFIER, 'schema': 1})
    private_directory(base)
    require(load(base / '.esim-development-sandbox') == {'profile': IDENTIFIER, 'schema': 1},
            'Foreign development state refused')
    for name in ('controls', 'data'):
        p = base / name
        if not p.exists():
            p.mkdir(mode=0o700)
        private_directory(p)
    return base


def new_session(base):
    base = state_root(base)
    return private_directory(Path(tempfile.mkdtemp(prefix='session-', dir=base / 'controls')))


def claim_qualification(path, bundle_digest, manifest_digest):
    p = Path(path)
    record = load(p)
    keys = {'scope', 'inventory_sha256', 'manifest_sha256', 'base', 'nonce',
            'maximum_seconds', 'mode', 'explicit_gui_authorization', 'tools'}
    require(set(record) == keys and record['scope'] == QUALIFICATION
            and record['inventory_sha256'] == bundle_digest
            and record['manifest_sha256'] == manifest_digest
            and type(record['maximum_seconds']) is int and record['maximum_seconds'] == 300
            and record['explicit_gui_authorization'] is True
            and record['mode'] in ('first', 'reopen')
            and isinstance(record['nonce'], str) and re.fullmatch('[0-9a-f]{64}', record['nonce']),
            'Fresh exact-artifact qualification approval required')
    require(type(record['base']) is str and Path(record['base']).is_absolute(), 'Explicit qualification state required')
    if record['mode'] == 'first':
        require(not Path(record['base']).exists(), 'First qualification needs fresh state')
        require(type(record['tools']) is dict, 'First qualification needs reviewed KiCad binding')
    else:
        base = state_root(record['base'])
        previous = load(base / 'first-qualification-pass.json')
        require(previous['inventory_sha256'] == bundle_digest and previous['manifest_sha256'] == manifest_digest
                and previous['status'] == 'PASS', 'Reopen needs same-artifact successful first qualification')
        require(record['tools'] is None, 'Reopen has no native capabilities')
    write_new(p.with_name(p.name + '.consumed.json'), {'scope': QUALIFICATION, 'nonce': record['nonce']})
    return record


def worker_grant(session, base, inventory_sha, manifest_sha, mode, tools, automatic, consent):
    require(consent is True and type(automatic) is bool and mode in ('manual', 'first', 'reopen'),
            'Explicit one-session local or qualified consent required')
    session = private_directory(session)
    base = state_root(base)
    require(session.parent == base / 'controls', 'Dedicated session under own state required')
    native = tools is not None and mode != 'reopen'
    grant = {'scope': SCOPE, 'inventory_sha256': inventory_sha, 'manifest_sha256': manifest_sha,
             'base': str(base), 'session': str(session), 'parent_pid': os.getpid(),
             'nonce': secrets.token_hex(32), 'maximum_seconds': 300, 'mode': mode,
             'automation': automatic, 'native_export': native, 'native_simulation': native,
             'tools': tools, 'explicit_gui_authorization': True}
    write_new(session / 'authorization.json', grant)
    return grant


def claim_worker(path, bundle_digest, manifest_digest):
    p = Path(path)
    grant = load(p)
    keys = {'scope', 'inventory_sha256', 'manifest_sha256', 'base', 'session', 'parent_pid',
            'nonce', 'maximum_seconds', 'mode', 'automation', 'native_export',
            'native_simulation', 'tools', 'explicit_gui_authorization'}
    require(set(grant) == keys and grant['scope'] == SCOPE
            and grant['inventory_sha256'] == bundle_digest and grant['manifest_sha256'] == manifest_digest
            and grant['parent_pid'] == os.getppid() and type(grant['parent_pid']) is int
            and grant['maximum_seconds'] == 300 and type(grant['maximum_seconds']) is int
            and grant['explicit_gui_authorization'] is True
            and type(grant['automation']) is bool and grant['mode'] in ('manual', 'first', 'reopen')
            and isinstance(grant['nonce'], str) and re.fullmatch('[0-9a-f]{64}', grant['nonce']),
            'Worker needs fresh exact-artifact parent-bound consent')
    base = state_root(grant['base']);session = private_directory(grant['session'])
    require(p == session / 'authorization.json' and session.parent == base / 'controls', 'Unexpected worker controls')
    native = grant['tools'] is not None and grant['mode'] != 'reopen'
    require(grant['native_export'] is native and grant['native_simulation'] is native,
            'Native roles differ from consent')
    require(not grant['automation'] or grant['mode'] in ('first', 'reopen'), 'Unsupported automatic lane')
    write_new(session / 'worker-consumed.json', {'scope': SCOPE, 'nonce': grant['nonce']})
    return grant, base, session
