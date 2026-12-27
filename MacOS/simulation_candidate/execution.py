"""One explicit, bounded divider run for a separately authorized new profile.

Never imported by build 5. This capability is NOT a general SPICE launcher:
the input must match the qualified divider bytes, the executable hash is fixed,
and only one launch is allowed. The enclosing profile must independently admit
this capability and retain its network/other-tool restrictions.
"""
import hashlib
import json
import os
from pathlib import Path
import signal
import subprocess
import tempfile
import uuid

from .basic import convert_xml, parse_ascii_raw
from ..project_candidate.runtime_paths import IsolationError

DIVIDER_XML_SHA256 = 'd86d959d1cf293770889792d8793d015aab20ba1087ee5150b4014fcd06cef99'


class NativeGate:
    """Audit exception for exactly one armed Popen; all other events stay denied."""
    def __init__(self, binary, expected_sha256, state):
        self.binary = Path(binary)
        self.sha256 = expected_sha256
        self.state = Path(state).resolve()
        self.armed = None
        self.used = False

    def arm(self, command, cwd, env):
        if self.used or self.armed is not None:
            raise IsolationError('Native launch capability already used')
        if (list(command) != [str(self.binary), '-n', '-b', 'divider.cir']
                or not Path(cwd).resolve().is_relative_to(self.state / 'outputs')
                or hashlib.sha256(self.binary.read_bytes()).hexdigest() != self.sha256):
            raise IsolationError('Native launch does not match the qualified engine/profile')
        self.armed = (list(command), str(cwd), dict(env))

    def admit(self, event, args):
        if event != 'subprocess.Popen' or self.used or self.armed is None:
            return False
        executable, command, cwd, env = args
        if (executable != str(self.binary) or list(command) != self.armed[0]
                or str(cwd) != self.armed[1] or env != self.armed[2]):
            return False
        self.used = True; self.armed = None
        return True


class DividerExecutor:
    def __init__(self, gate):
        self.gate = gate
        self.attempted = False
        self.last_job = None

    def __call__(self, circuits):
        project = circuits.project; project.check()
        if self.attempted:
            raise IsolationError('One simulation attempt already consumed; no retry')
        if project.current is None or project.dirty:
            raise IsolationError('Save the active project buffer before simulation')
        path = project.store.project_file(project.current, 'divider.xml')
        if path.stat().st_size > 1024 * 1024:
            raise IsolationError('Oversized divider input')
        raw = project.store.read(path)
        if hashlib.sha256(raw).hexdigest() != DIVIDER_XML_SHA256:
            raise IsolationError('Only the exact qualified divider fixture may run')
        output = project.store.project_file(project.current, 'simulation.raw')
        if output.exists():
            raise IsolationError('Existing simulation result will not be overwritten')
        self.attempted = True
        job = project.store.target('outputs', 'divider-' + uuid.uuid4().hex)
        job.mkdir(mode=0o700); self.last_job = job
        record = {'status': 'PREPARING', 'maximum_seconds': 20, 'automatic_retry': False}
        try:
            with tempfile.TemporaryDirectory(prefix='convert-', dir=job) as scratch:
                deck, _ = convert_xml(raw, scratch)
            project.store.write(job / 'divider.cir', deck)
            for leaf in ('home', 'tmp', 'init'):
                (job / leaf).mkdir(mode=0o700)
            # Explicit empty system-init file: no plugin loads or external source
            # commands. -n separately disables the personal .spiceinit lookup.
            project.store.write(job / 'init/spinit', b'')
            env = {'PATH': '/usr/bin:/bin', 'HOME': str(job / 'home'),
                   'CFFIXED_USER_HOME': str(job / 'home'), 'TMPDIR': str(job / 'tmp'),
                   'LANG': 'C', 'LC_ALL': 'C', 'SPICE_SCRIPTS': str(job / 'init'),
                   'SPICE_LIB_DIR': str(job / 'init'), 'SPICE_INPUT_DIR': str(job)}
            command = [str(self.gate.binary), '-n', '-b', 'divider.cir']
            self.gate.arm(command, job, env)
            with (job / 'stdout.log').open('xb') as out, (job / 'stderr.log').open('xb') as err:
                process = subprocess.Popen(command, cwd=str(job), env=env, stdout=out,
                                           stderr=err, start_new_session=True)
                try:
                    code = process.wait(timeout=20)
                except subprocess.TimeoutExpired:
                    os.killpg(process.pid, signal.SIGTERM)
                    try: process.wait(timeout=3)
                    except subprocess.TimeoutExpired:
                        os.killpg(process.pid, signal.SIGKILL); process.wait(timeout=3)
                    raise IsolationError('Simulation backstop reached; no retry')
            record['os_exit_code'] = code
            if code != 0:
                raise IsolationError('ngspice did not exit normally; preserve run logs')
            result_path = project.store.check(job / 'result.raw')
            if result_path.stat().st_size > 8 * 1024 * 1024:
                raise IsolationError('Simulation output exceeds result limit')
            result = project.store.read(result_path); trace = parse_ascii_raw(result)
            if (trace.names != ('v(v-sweep)', 'v(in)', 'v(out)') or len(trace.rows) != 6
                    or any(abs(row[0] - i) > 1e-6 or abs(row[1] - i) > 1e-6
                           or abs(row[2] - i / 2) > 1e-6 for i, row in enumerate(trace.rows))):
                raise IsolationError('Divider output failed the independent numerical oracle')
            if hashlib.sha256(self.gate.binary.read_bytes()).hexdigest() != self.gate.sha256:
                raise IsolationError('Engine identity changed during the run')
            project.store.write(output, result)
            record.update(status='PASS_REAL_DIVIDER', samples=6,
                          result_sha256=hashlib.sha256(result).hexdigest(),
                          stderr=project.store.read(job / 'stderr.log').decode('utf-8', 'replace'))
            return trace
        except BaseException as exc:
            project.stop_with_draft()
            record.update(status='FAIL_STOPPED', error=repr(exc))
            raise
        finally:
            self.gate.armed = None
            project.store.write(job / 'run.json', json.dumps(record, sort_keys=True).encode())
