"""No native program is executed by these admission/error-path tests."""
import hashlib
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest import mock

from MacOS.tests import test_basic_circuit as fixtures
from MacOS.simulation_candidate.execution import NativeGate, DividerExecutor, DIVIDER_XML_SHA256
from MacOS.project_candidate.runtime_paths import IsolationError


class ExecutionTests(unittest.TestCase):
    setUp = fixtures.ManagedCircuitTests.setUp

    def executor(self):
        # Relabel the synthetic input; it is the exact qualified divider bytes.
        self.xml.rename(self.xml.with_name('divider.xml')) if self.xml.name != 'divider.xml' else None
        binary = Path(self.tmp.name).resolve() / 'SYNTHETIC-NOT-EXECUTABLE'
        binary.write_bytes(b'not native code')
        gate = NativeGate(binary, hashlib.sha256(binary.read_bytes()).hexdigest(), self.project.store.runtime.state)
        return DividerExecutor(gate)

    def test_fixture_is_exactly_bound(self):
        self.assertEqual(hashlib.sha256(fixtures.DIVIDER_XML).hexdigest(), DIVIDER_XML_SHA256)

    def test_absent_or_changed_binary_refused(self):
        executor = self.executor(); executor.gate.binary.write_bytes(b'changed')
        with mock.patch('subprocess.Popen', side_effect=AssertionError('must not launch')):
            with self.assertRaises(IsolationError): executor(self.circuit)
        self.assertTrue(self.project.stopped)

    def test_modified_divider_never_launches(self):
        executor = self.executor()
        self.xml.write_bytes(fixtures.DIVIDER_XML.replace(b'1k', b'2k', 1))
        with mock.patch('subprocess.Popen', side_effect=AssertionError('must not launch')):
            with self.assertRaises(IsolationError): executor(self.circuit)

    def test_gate_rejects_unarmed_and_other_events(self):
        executor = self.executor(); gate = executor.gate
        self.assertFalse(gate.admit('subprocess.Popen', ('/bin/sh', ['/bin/sh'], '/', {})))
        self.assertFalse(gate.admit('os.system', ('anything',)))

    def test_gate_exact_arguments_environment_and_once_only(self):
        executor = self.executor(); gate = executor.gate
        job = self.project.store.target('outputs', 'synthetic'); job.mkdir()
        command = [str(gate.binary), '-n', '-b', 'divider.cir']; env = {'HOME': str(job)}
        gate.arm(command, job, env)
        self.assertFalse(gate.admit('subprocess.Popen', (str(gate.binary), command, str(job), {})))
        self.assertTrue(gate.admit('subprocess.Popen', (str(gate.binary), command, str(job), env)))
        self.assertFalse(gate.admit('subprocess.Popen', (str(gate.binary), command, str(job), env)))
        with self.assertRaises(IsolationError): gate.arm(command, job, env)

    def test_gate_outside_output_workspace_and_wrong_args_refused(self):
        gate = self.executor().gate
        with self.assertRaises(IsolationError): gate.arm([str(gate.binary), '-n', '-b', 'divider.cir'], '/', {})
        with self.assertRaises(IsolationError): gate.arm(['/bin/sh'], self.project.store.target('outputs'), {})

    def test_unsaved_editor_preserved_before_attempt(self):
        executor = self.executor(); self.project.new_file('notes.txt'); self.project.edit('retain this')
        with self.assertRaises(IsolationError): executor(self.circuit)
        self.assertFalse(executor.attempted); self.assertEqual(self.project.text, 'retain this')

    def test_nonzero_exit_stops_project_and_refuses_retry(self):
        executor = self.executor()
        process = mock.Mock(); process.wait.return_value = 1; process.pid = 12345
        with mock.patch('subprocess.Popen', return_value=process) as launch:
            with self.assertRaises(IsolationError): executor(self.circuit)
            with self.assertRaises(IsolationError): executor(self.circuit)
            self.assertEqual(launch.call_count, 1)
        self.assertTrue(self.project.stopped)
        self.assertTrue((executor.last_job / 'run.json').is_file())

    def test_timeout_kills_only_owned_process_group_and_stops(self):
        executor = self.executor(); process = mock.Mock(); process.pid = 12345
        process.wait.side_effect = [subprocess.TimeoutExpired('synthetic', 20), -15]
        with mock.patch('subprocess.Popen', return_value=process), mock.patch('os.killpg') as kill:
            with self.assertRaises(IsolationError): executor(self.circuit)
        kill.assert_called_once(); self.assertEqual(kill.call_args.args[0], 12345)
        self.assertTrue(self.project.stopped)

    def test_profile_old_scope_and_no_grant_refused_without_execution(self):
        from MacOS import esim26_circuit_entry as entry
        self.assertNotEqual(entry.SCOPE, 'esim26-managed-projects-v2')
        with self.assertRaises(RuntimeError): entry.claim_session(Path('/unused'), None)

    def fake_success(self, executor, wrong=False):
        # Synthetic process adapter, not execution of any real native code.
        def fake(command, *, cwd, env, stdout, stderr, start_new_session):
            self.assertTrue(executor.gate.admit('subprocess.Popen', (command[0], command, cwd, env)))
            prefix = fixtures.DIVIDER_RAW.split(b'Values:')[0].replace(b'No. Points: 3', b'No. Points: 6')
            prefix = prefix.replace(b'0 v-sweep voltage', b'0 v(v-sweep) voltage')
            rows = ''.join(f'{i} {i}\n{i}\n{i if wrong else i/2}\n\n' for i in range(6)).encode()
            (Path(cwd) / 'result.raw').write_bytes(prefix + b'Values:\n' + rows)
            process = mock.Mock(); process.wait.return_value = 0
            return process
        return fake

    def test_success_publishes_verified_bytes_once(self):
        executor = self.executor()
        with mock.patch('subprocess.Popen', side_effect=self.fake_success(executor)) as launch:
            trace = executor(self.circuit)
            self.assertEqual(trace.rows[-1], (5., 5., 2.5))
            self.assertEqual(self.circuit.result('simulation.raw'), trace)
            with self.assertRaises(IsolationError): executor(self.circuit)
            self.assertEqual(launch.call_count, 1)
        self.assertEqual((executor.last_job / 'init/spinit').read_bytes(), b'')
        self.assertFalse(self.project.stopped)

    def test_zero_exit_with_incorrect_numerical_result_fails_closed(self):
        executor = self.executor()
        with mock.patch('subprocess.Popen', side_effect=self.fake_success(executor, wrong=True)):
            with self.assertRaises(IsolationError): executor(self.circuit)
        self.assertTrue(self.project.stopped)
        self.assertFalse((self.project.current / 'simulation.raw').exists())


class CircuitAdmissionTests(unittest.TestCase):
    def setUp(self):
        from MacOS import esim26_circuit_entry
        self.entry = esim26_circuit_entry
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        root = Path(tmp.name).resolve()
        self.resources = root / 'Candidate.app/Contents/Resources'
        self.resources.mkdir(parents=True)
        (self.resources / 'development-build.json').write_text('{}')
        self.session = root / 'session'; self.session.mkdir(mode=0o700)
        control = self.session / 'control'; control.mkdir(mode=0o700)
        self.approval = control / 'authorization.json'
        self.record = {'scope': self.entry.SCOPE, 'build_manifest_sha256': hashlib.sha256(b'{}').hexdigest(),
            'bundle_inventory_sha256': self.entry.bundle_inventory_digest(self.resources.parent.parent),
            'session': str(self.session), 'nonce': 'a' * 64, 'maximum_seconds': 300,
            'explicit_gui_authorization': True, 'automation': False, 'scenario_sha256': None,
            'native_divider_authorization': True}

    def save(self):
        self.approval.write_text(json.dumps(self.record)); self.approval.chmod(0o600)

    def test_fresh_combined_grant_consumed_once_and_replay_refused(self):
        self.save()
        self.assertEqual(self.entry.claim_session(self.resources, str(self.approval)), self.session)
        with self.assertRaises(FileExistsError): self.entry.claim_session(self.resources, str(self.approval))

    def test_old_project_scope_rejected_before_consumption(self):
        self.record['scope'] = 'esim26-managed-projects-v2'; self.save()
        with self.assertRaises(RuntimeError): self.entry.claim_session(self.resources, str(self.approval))
        self.assertFalse(self.approval.with_name('attempt.json').exists())

    def test_native_authorization_must_be_literal_true(self):
        for flag in (False, 1, 'yes', None):
            self.record['native_divider_authorization'] = flag; self.save()
            with self.assertRaises(RuntimeError): self.entry.claim_session(self.resources, str(self.approval))
            self.assertFalse(self.approval.with_name('attempt.json').exists())

    def test_manifest_tamper_and_timeout_expansion_refused(self):
        self.record['maximum_seconds'] = 301; self.save()
        with self.assertRaises(RuntimeError): self.entry.claim_session(self.resources, str(self.approval))
        self.record['maximum_seconds'] = 300; self.save()
        (self.resources / 'development-build.json').write_text('{"tampered":true}')
        with self.assertRaises(RuntimeError): self.entry.claim_session(self.resources, str(self.approval))

    def test_original_restrictions_and_cleanup_are_preserved(self):
        source = Path(self.entry.__file__).read_text()
        for term in ('socket.', 'os.system', 'QProcess', 'openUrl', 'getExistingDirectory',
                     'setNativeMenuBar(False)', 'qInstallMessageHandler(None)', 'os.O_EXCL',
                     'load_last_project = lambda self: None', 'ESIM26_CIRCUIT_APPROVAL'):
            self.assertIn(term, source)


if __name__ == '__main__': unittest.main()
