"""Portable actual-converter and managed-project tests; NO simulator execution."""
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest import mock

from MacOS.simulation_candidate.basic import (CircuitSession, Sweep, convert_xml,
    number, parse_ascii_raw, validated_xml, MAX_XML, MAX_RAW)
from MacOS.project_candidate.core import ProjectSession
from MacOS.project_candidate.managed_files import Store
from MacOS.project_candidate.runtime_paths import IsolationError, RuntimePaths

# Synthetic KiCad-format connectivity, not evidence of actual KiCad export.
DIVIDER_XML = b'''<?xml version="1.0" encoding="utf-8"?>
<export version="E"><components>
<comp ref="V1"><value>5</value></comp>
<comp ref="R1"><value>1k</value></comp>
<comp ref="R2"><value>1k</value></comp>
</components><nets>
<net code="1" name="in"><node ref="V1" pin="1"/><node ref="R1" pin="1"/></net>
<net code="2" name="out"><node ref="R1" pin="2"/><node ref="R2" pin="1"/></net>
<net code="3" name="GND"><node ref="R2" pin="2"/><node ref="V1" pin="2"/></net>
</nets></export>'''

# Synthetic numbers from a divider's analytic relationship, NOT ngspice output.
DIVIDER_RAW = b'''Title: SYNTHETIC divider fixture, not simulated
Date: deterministic fixture
Plotname: DC transfer characteristic
Flags: real
No. Variables: 3
No. Points: 3
Variables:
0 v-sweep voltage
1 v(in) voltage
2 v(out) voltage
Values:
0 0
0
0
1 2
2
1
2 4
4
2
'''


class BasicCircuitTests(unittest.TestCase):
    def convert(self, raw=DIVIDER_XML, sweep=Sweep()):
        with tempfile.TemporaryDirectory() as work:
            return convert_xml(raw, work, sweep)

    def reject(self, raw):
        with self.assertRaises(IsolationError): self.convert(raw)

    def test_pinned_converter_and_license_identity(self):
        root = Path(__file__).resolve().parents[1] / 'simulation_candidate'
        provenance = json.loads((root / 'provenance.json').read_text())
        self.assertEqual(provenance['revision'], 'd86c1891b4e1aced7ce84b910d6fba17025bd87c')
        for item in provenance['resources']:
            raw = (root / item['destination']).read_bytes()
            self.assertEqual(hashlib.sha256(raw).hexdigest(), item['sha256'])
            self.assertEqual(hashlib.sha1(b'blob ' + str(len(raw)).encode() + b'\0' + raw).hexdigest(), item['git_blob'])

    def test_actual_upstream_converter_preserves_divider_connectivity(self):
        deck, vectors = self.convert()
        for line in [b'v1 in 0 5', b'r1 in out 1k', b'r2 out 0 1k', b'dc v1 0 5 1']:
            self.assertIn(line + b'\n', deck)
        self.assertEqual(vectors, ('v(in)', 'v(out)'))
        self.assertTrue(deck.endswith(b'.end\n'))

    def test_converter_never_executes_or_uses_model_libraries(self):
        with mock.patch('subprocess.run', side_effect=AssertionError('process forbidden')), \
             mock.patch('os.walk', side_effect=AssertionError('model scan forbidden')), \
             mock.patch('os.path.isfile', side_effect=AssertionError('subcircuit scan forbidden')):
            self.convert()

    def test_spice_number_semantics(self):
        self.assertEqual(number('1M'), 0.001); self.assertEqual(number('1Meg'), 1e6)
        self.assertAlmostEqual(number('2.2e-3'), 0.0022)

    def test_number_rejects_injection_nonfinite_and_expressions(self):
        for value in ['1k\nquit', 'NaN', 'inf', '1e999', '{1+2}', '1;echo', '10kohm']:
            with self.subTest(value=value), self.assertRaises(IsolationError): number(value)

    def test_malformed_and_oversized_xml(self):
        for raw in [b'', b'<export', b'x' * (MAX_XML + 1), '<export/>'.encode('utf-16')]: self.reject(raw)

    def test_dtd_entity_rejection(self):
        self.reject(b'<!DOCTYPE export [<!ENTITY x "5">]>' + DIVIDER_XML)

    def test_unsupported_device_is_not_silently_excluded(self):
        self.reject(DIVIDER_XML.replace(b'R2', b'X2'))

    def test_missing_ground(self):
        self.reject(DIVIDER_XML.replace(b'GND', b'floating'))

    def test_unknown_duplicate_or_unconnected_pins(self):
        for raw in [DIVIDER_XML.replace(b'ref="R2" pin="2"', b'ref="R9" pin="2"'),
                    DIVIDER_XML.replace(b'ref="R2" pin="2"', b'ref="R2" pin="1"'),
                    DIVIDER_XML.replace(b'<node ref="R2" pin="2"/>', b'')]: self.reject(raw)

    def test_duplicate_components_nets_and_codes(self):
        for raw in [DIVIDER_XML.replace(b'ref="R2"', b'ref="R1"'),
                    DIVIDER_XML.replace(b'name="out"', b'name="in"'),
                    DIVIDER_XML.replace(b'code="2"', b'code="1"')]: self.reject(raw)

    def test_simulation_model_and_node_sequence_fields_require_support(self):
        self.reject(DIVIDER_XML.replace(b'<value>1k</value>', b'<value>1k</value><fields><field name="Spice_Node_Sequence">1,0</field></fields>', 1))

    def test_values_and_node_labels_cannot_inject_spice(self):
        self.reject(DIVIDER_XML.replace(b'<value>1k</value>', b'<value>1k\n.include /etc/passwd</value>'))
        self.reject(DIVIDER_XML.replace(b'name="out"', b'name="out;quit"'))

    def test_passive_values_positive(self):
        for value in [b'0', b'-1']:
            self.reject(DIVIDER_XML.replace(b'<value>1k</value>', b'<value>' + value + b'</value>'))

    def test_sweep_is_bounded_and_source_is_real(self):
        for sweep in [Sweep(source='V9'), Sweep(step='0'), Sweep(stop='0'), Sweep(step='1p'), Sweep(source='R1')]:
            with self.subTest(sweep=sweep), self.assertRaises(IsolationError): self.convert(sweep=sweep)

    def test_ground_aliases_supported_without_changing_bytes_of_upstream(self):
        self.assertIn(b'v1 in 0 5', self.convert(DIVIDER_XML.replace(b'GND', b'eSim_GND'))[0])

    def test_temporary_converter_input_removed_even_on_failure(self):
        with tempfile.TemporaryDirectory() as work:
            with mock.patch('MacOS.simulation_candidate.basic._primitive_converter', side_effect=RuntimeError('synthetic')):
                with self.assertRaises(RuntimeError): convert_xml(DIVIDER_XML, work)
            self.assertEqual(list(Path(work).iterdir()), [])


class ResultsTests(unittest.TestCase):
    def test_ngspice47_voltage_scale_wrapping_from_rawfile_c(self):
        # Verified source rawfile.c lines 181-185 wrap voltage names in v().
        trace = parse_ascii_raw(DIVIDER_RAW.replace(b'0 v-sweep voltage', b'0 v(v-sweep) voltage'))
        self.assertEqual(trace.names[0], 'v(v-sweep)')
        self.assertEqual(trace.rows[-1], (4., 4., 2.))

    def test_synthetic_real_dc_result_values_are_exact(self):
        trace = parse_ascii_raw(DIVIDER_RAW)
        self.assertEqual(trace.names, ('v-sweep', 'v(in)', 'v(out)'))
        self.assertEqual(trace.rows, ((0., 0., 0.), (2., 2., 1.), (4., 4., 2.)))

    def test_malformed_binary_complex_and_truncated_output(self):
        for raw in [b'\xff', b'x' * (MAX_RAW + 1), DIVIDER_RAW.replace(b'Flags: real', b'Flags: complex'),
                    DIVIDER_RAW.replace(b'Values:', b'Binary:'), DIVIDER_RAW[:-3],
                    DIVIDER_RAW.replace(b'1 2\n2\n1', b'1 NaN\n2\n1'),
                    DIVIDER_RAW.replace(b'No. Points: 3', b'No. Points: 30000')]:
            with self.subTest(raw=raw[:40]), self.assertRaises(IsolationError): parse_ascii_raw(raw)

    def test_duplicate_variables_nonascending_and_trailing_values(self):
        for raw in [DIVIDER_RAW.replace(b'v(out)', b'v(in)'), DIVIDER_RAW + b'9\n',
                    DIVIDER_RAW.replace(b'2 4\n', b'2 0\n')]:
            with self.assertRaises(IsolationError): parse_ascii_raw(raw)


class ManagedCircuitTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name).resolve(); source = root / 'source'; source.mkdir()
        sandbox = root / 'sandbox'; sandbox.mkdir(); (sandbox / '.esim-development-sandbox').touch()
        runtime = RuntimePaths(source, sandbox / 'state', sandbox); runtime.prepare()
        self.project = ProjectSession(Store(runtime)); self.project.create('Divider')
        self.circuit = CircuitSession(self.project)
        self.xml = self.project.store.project_file(self.project.current, 'divider.xml')
        self.project.store.write(self.xml, DIVIDER_XML)

    def test_project_convert_save_close_reopen_and_parse_result(self):
        output, _ = self.circuit.prepare('divider.xml')
        self.assertIn(b'r1 in out 1k', output.read_bytes())
        raw_path = self.project.store.project_file(self.project.current, 'result.raw')
        self.project.store.write(raw_path, DIVIDER_RAW)
        project = self.project.current; self.project.close(); self.project.open(project)
        self.assertIn('dc v1', self.project.open_file('basic.cir'))
        self.assertEqual(self.circuit.result('result.raw').rows[-1][-1], 2.)
        self.assertEqual(list(self.project.store.target('tmp').iterdir()), [])

    def test_no_overwrite_of_existing_deck(self):
        output, _ = self.circuit.prepare('divider.xml'); before = output.read_bytes()
        with self.assertRaises(IsolationError): self.circuit.prepare('divider.xml')
        self.assertEqual(output.read_bytes(), before)

    def test_unsaved_buffer_prevents_conversion(self):
        self.project.new_file('notes.txt'); self.project.edit('do not discard')
        with self.assertRaises(IsolationError): self.circuit.prepare('divider.xml')
        self.assertEqual(self.project.text, 'do not discard')

    def test_traversal_absolute_symlink_and_unsupported_target_refused(self):
        for leaf in ['../divider.xml', str(self.xml), 'unknown.xml']:
            with self.assertRaises((IsolationError, OSError)): self.circuit.prepare(leaf)
        link = self.xml.parent / 'link.xml'; link.symlink_to(self.xml)
        with self.assertRaises(IsolationError): self.circuit.prepare('link.xml')
        with self.assertRaises(IsolationError): self.circuit.prepare('divider.xml', '../out.cir')
        with self.assertRaises(IsolationError): self.circuit.prepare('divider.xml', 'out.txt')

    def test_failure_does_not_publish_partial_output(self):
        with mock.patch('MacOS.simulation_candidate.basic._primitive_converter', return_value=['* empty', '.end']):
            with self.assertRaises(IsolationError): self.circuit.prepare('divider.xml')
        self.assertFalse((self.xml.parent / 'basic.cir').exists())

    def test_native_execution_is_unconditionally_closed(self):
        with mock.patch('subprocess.Popen', side_effect=AssertionError('external tool forbidden')):
            with self.assertRaises(IsolationError): self.circuit.simulate()

    def test_stopped_project_rejects_preparation_and_results(self):
        self.project.stopped = True
        with self.assertRaises(IsolationError): self.circuit.prepare('divider.xml')
        with self.assertRaises(IsolationError): self.circuit.result('result.raw')


if __name__ == '__main__':
    unittest.main()
