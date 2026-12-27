"""Real managed workflow/converter with synthetic tool ports; no native tools."""
from dataclasses import replace
import hashlib
import json
from pathlib import Path
import types
import unittest
from unittest import mock
from MacOS.tests import test_basic_circuit as fixtures
from MacOS.tests import test_kicad_workflow as kicad_fixtures
from MacOS.tests.test_circuit_analyses import synthetic_raw
from MacOS.circuit_candidate.workflow import BasicCircuitWorkflow
from MacOS.circuit_candidate.analyses import OperatingPoint
from MacOS.project_candidate.runtime_paths import IsolationError


class WorkflowTests(unittest.TestCase):
    setUp=fixtures.ManagedCircuitTests.setUp

    def controller(self, simulator=None):
        def export(req):
            req.expected_output.write_bytes(fixtures.DIVIDER_XML)
            return types.SimpleNamespace(returncode=0)
        schematics,_=kicad_fixtures.KiCadWorkflowTests.workflow(self,export)
        return BasicCircuitWorkflow(self.project,schematics,simulator)

    def simulate(self,request):
        self.assertTrue(self.project.busy)
        self.assertEqual(request.timeout_seconds,20)
        with self.assertRaises(IsolationError):self.project.close()
        request.output.write_bytes(synthetic_raw('Operating Point',('v(in)','v(in)','v(out)'),('voltage',)*3,[(5,5,2.5)]))
        return types.SimpleNamespace(returncode=0)

    def test_controller_converts_publishes_then_project_close_reopen(self):
        c=self.controller(self.simulate);prepared=c.prepare(OperatingPoint())
        trace=c.run(prepared);self.assertEqual(trace.rows,((5.,5.,2.5),))
        self.assertEqual(json.loads((c.last_job/'workflow.json').read_text())['status'],'PASS')
        current=self.project.current;self.project.set_wrap(True);self.project.close();self.project.open(current)
        self.assertIn('\nop\n',self.project.open_file('analysis.cir'))
        self.assertEqual(c.analyses.result('analysis.raw',OperatingPoint()),trace)

    def test_no_native_capability_default(self):
        c=self.controller();prepared=c.prepare(OperatingPoint())
        with self.assertRaises(IsolationError):c.run(prepared)
        self.assertIsNone(c.last_job)

    def test_forged_but_hash_consistent_spice_deck_rejected(self):
        c=self.controller(lambda req:self.fail('must not launch'));prepared=c.prepare(OperatingPoint())
        prepared.deck.write_bytes(b'* hostile\n.control\nshell echo nope\n.endc\n.end\n')
        forged=replace(prepared,deck_sha256=hashlib.sha256(prepared.deck.read_bytes()).hexdigest())
        with self.assertRaises(IsolationError):c.run(forged)

    def test_deck_and_xml_mutations_rejected_before_launch(self):
        c=self.controller(lambda req:self.fail('must not launch'));prepared=c.prepare(OperatingPoint())
        prepared.xml.write_bytes(b'<changed/>')
        with self.assertRaises(IsolationError):c.run(prepared)

    def test_dirty_editor_retained_before_launch(self):
        c=self.controller(lambda req:self.fail('must not launch'));prepared=c.prepare(OperatingPoint())
        self.project.new_file('notes.txt');self.project.edit('retain this')
        with self.assertRaises(IsolationError):c.run(prepared)
        self.assertEqual(self.project.text,'retain this')

    def test_unexpected_signals_stop_without_publishing(self):
        def fake(req):
            req.output.write_bytes(synthetic_raw('Operating Point',('v(other)',),('voltage',),[(1,)]))
            return types.SimpleNamespace(returncode=0)
        c=self.controller(fake);prepared=c.prepare(OperatingPoint())
        with self.assertRaises(IsolationError):c.run(prepared)
        self.assertTrue(self.project.stopped);self.assertFalse((self.project.current/'analysis.raw').exists())

    def test_nonzero_process_exit_stops_and_releases_lease(self):
        c=self.controller(lambda req:types.SimpleNamespace(returncode=1));prepared=c.prepare(OperatingPoint())
        with self.assertRaises(IsolationError):c.run(prepared)
        self.assertTrue(self.project.stopped);self.assertFalse(self.project.busy)

    def test_native_input_mutation_stops(self):
        def fake(req):
            result=self.simulate(req);req.prepared.xml.write_bytes(b'<changed/>');return result
        c=self.controller(fake);prepared=c.prepare(OperatingPoint())
        with self.assertRaises(IsolationError):c.run(prepared)
        self.assertTrue(self.project.stopped)

    def test_result_save_failure_stops(self):
        c=self.controller(self.simulate);prepared=c.prepare(OperatingPoint());old=self.project.store.write
        def fail(path,*a,**kw):
            if Path(path).name=='analysis.raw':raise OSError('synthetic disk failure')
            return old(path,*a,**kw)
        with mock.patch.object(self.project.store,'write',side_effect=fail):
            with self.assertRaises(OSError):c.run(prepared)
        self.assertTrue(self.project.stopped);self.assertIsNotNone(self.project.current)

    def test_result_record_failure_stops_even_after_success(self):
        c=self.controller(self.simulate);prepared=c.prepare(OperatingPoint());old=self.project.store.write
        def fail(path,*a,**kw):
            if Path(path).name=='workflow.json':raise OSError('synthetic record failure')
            return old(path,*a,**kw)
        with mock.patch.object(self.project.store,'write',side_effect=fail):
            with self.assertRaises(OSError):c.run(prepared)
        self.assertTrue(self.project.stopped);self.assertFalse(self.project.busy)

    def test_existing_result_never_overwritten(self):
        c=self.controller(self.simulate);prepared=c.prepare(OperatingPoint());c.run(prepared)
        prior=(self.project.current/'analysis.raw').read_bytes()
        with self.assertRaises(IsolationError):c.run(prepared)
        self.assertEqual((self.project.current/'analysis.raw').read_bytes(),prior)


if __name__=='__main__':unittest.main()
