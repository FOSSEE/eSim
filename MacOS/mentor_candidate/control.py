"""Pure private-session controls for a separate consent/supervision profile."""
import hashlib
import json
import os
from pathlib import Path
import secrets
import stat
import tempfile


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def private_directory(path):
    path = Path(path)
    require(path.is_absolute() and '..' not in path.parts, 'Absolute private path required')
    for parent in (path, *path.parents):
        require(not parent.is_symlink(), 'Symlinked session path refused')
    info = path.lstat()
    require(stat.S_ISDIR(info.st_mode) and info.st_uid == os.getuid()
            and stat.S_IMODE(info.st_mode) == 0o700, 'Private owned directory required')
    return path


def new_job(base):
    base = Path(base)
    if not base.exists():
        base.mkdir(mode=0o700)
    private_directory(base)
    return private_directory(Path(tempfile.mkdtemp(prefix='test-', dir=base)))


def write_new(path, value):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, 'w') as stream:
        json.dump(value, stream, indent=2)


def child_approval(job, manifest_bytes, inventory, automatic, consent):
    """Only affirmative local or separately verified qualification consent admits."""
    require(consent is True and type(automatic) is bool, 'Explicit one-session consent required')
    job = private_directory(job)
    session = job / 'session'
    session.mkdir(mode=0o700)  # Refuse replay/adoption, including prior failed state.
    (session / 'control').mkdir(mode=0o700)
    manifest = json.loads(manifest_bytes)
    grant = {'scope': 'esim26-primitive-divider-v1',
             'build_manifest_sha256': hashlib.sha256(manifest_bytes).hexdigest(),
             'bundle_inventory_sha256': inventory, 'session': str(session),
             'nonce': secrets.token_hex(32), 'maximum_seconds': 300,
             'explicit_gui_authorization': True, 'automation': automatic,
             'scenario_sha256': manifest['automation_driver_sha256'] if automatic else None,
             'native_divider_authorization': True}
    write_new(session / 'control/authorization.json', grant)
    return session


def supervise(process, *, clock, pause, events, terminate):
    """External backstop; caller supplies only the one child it just created."""
    start = clock()
    while process.poll() is None and clock() - start < 300:
        events()
        pause(0.05)
    timeout = process.poll() is None
    if timeout:
        terminate(process)
    code = process.wait()
    return {'os_exit_code': code, 'duration_seconds': round(clock() - start, 3),
            'maximum_seconds': 300, 'backstop_termination': timeout}
