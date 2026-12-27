"""Synthetic consent, custody and supervisor tests; no app/native execution."""
import json
import os
from pathlib import Path
import tempfile
import unittest
from MacOS.mentor_candidate.control import child_approval, new_job, private_directory, supervise


class MentorControlTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name).resolve() / 'private'
        self.job = new_job(self.base)
        self.manifest = json.dumps({'automation_driver_sha256': 'b' * 64}).encode()

    def grant(self, automatic=True, consent=True):
        return child_approval(self.job, self.manifest, 'a' * 64, automatic, consent)

    def test_fresh_private_job(self):
        self.assertNotEqual(new_job(self.base), self.job)
        self.assertEqual(self.job.stat().st_mode & 0o777, 0o700)

    def test_no_consent_means_no_authority(self):
        with self.assertRaises(RuntimeError): self.grant(consent=False)
        self.assertFalse((self.job / 'session').exists())

    def test_nonboolean_consent_refused(self):
        with self.assertRaises(RuntimeError): self.grant(consent=1)

    def test_automatic_grant_bound_to_one_scope(self):
        session = self.grant()
        path = session / 'control/authorization.json'
        value = json.loads(path.read_text())
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        self.assertEqual(value['maximum_seconds'], 300)
        self.assertEqual(value['scope'], 'esim26-primitive-divider-v1')
        self.assertEqual(value['bundle_inventory_sha256'], 'a' * 64)
        self.assertEqual(value['scenario_sha256'], 'b' * 64)
        self.assertEqual(len(value['nonce']), 64)

    def test_replay_does_not_replace_record(self):
        p = self.grant() / 'control/authorization.json'
        before = p.read_bytes()
        with self.assertRaises(FileExistsError): self.grant()
        self.assertEqual(p.read_bytes(), before)

    def test_manual_has_no_automation_driver(self):
        p = self.grant(automatic=False) / 'control/authorization.json'
        self.assertIsNone(json.loads(p.read_text())['scenario_sha256'])

    def test_private_directory_symlink_rejected(self):
        p = self.base / 'link'; p.symlink_to(self.job, target_is_directory=True)
        with self.assertRaises(RuntimeError): private_directory(p)

    def test_nonprivate_directory_rejected(self):
        self.job.chmod(0o755)
        with self.assertRaises(RuntimeError): private_directory(self.job)

    def test_unknown_boolean_mode_rejected(self):
        with self.assertRaises(RuntimeError): self.grant(automatic='yes')

    def model(self, complete):
        clock = [0]; killed = []
        class Process:
            code = None
            def poll(self): return self.code
            def wait(self): return self.code
        p = Process()
        def pause(n):
            clock[0] += n
            if complete and clock[0] >= .2: p.code = 0
        def terminate(process):
            self.assertIs(process, p); killed.append(True); p.code = -15
        r = supervise(p, clock=lambda:clock[0], pause=pause, events=lambda:None, terminate=terminate)
        return r, clock, killed

    def test_normal_exit_does_not_terminate(self):
        result, _, killed = self.model(True)
        self.assertEqual(result['os_exit_code'], 0)
        self.assertFalse(result['backstop_termination']); self.assertFalse(killed)

    def test_exact_external_backstop(self):
        result, clock, killed = self.model(False)
        self.assertTrue(result['backstop_termination']); self.assertEqual(killed, [True])
        self.assertGreaterEqual(clock[0], 300); self.assertLess(clock[0], 300.1)

if __name__ == '__main__': unittest.main()
