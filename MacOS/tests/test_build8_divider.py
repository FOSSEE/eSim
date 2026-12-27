"""Synthetic Build 8 topology/oracle tests; no native or GUI execution."""
import hashlib
import tempfile
import unittest
from unittest import mock
from MacOS.build8_candidate.divider import inspect_divider, prepare_divider, verify_divider_result
from MacOS.project_candidate.runtime_paths import IsolationError
from MacOS.tests.test_basic_circuit import DIVIDER_XML


def synthetic_raw(wrong=False):
    lines = ['Title: SYNTHETIC, not a simulation', 'Date: synthetic',
             'Plotname: DC transfer characteristic', 'Flags: real',
             'No. Variables: 3', 'No. Points: 6', 'Variables:',
             '0 v-sweep voltage', '1 v(in) voltage', '2 v(out) voltage', 'Values:']
    for i in range(6):
        lines.extend([str(i) + ' ' + str(i), str(i), str(i / 2 + (1 if wrong else 0))])
    return ('\n'.join(lines) + '\n').encode()


class Build8DividerTests(unittest.TestCase):
    def prepare(self, xml=DIVIDER_XML):
        with tempfile.TemporaryDirectory() as scratch:
            return prepare_divider(xml, scratch)

    def reject(self, xml):
        with self.assertRaises(IsolationError): self.prepare(xml)

    def test_real_pinned_converter_preserves_all_three_devices(self):
        prepared = self.prepare()
        for line in [b'v1 in 0 5\n', b'r1 in out 1k\n', b'r2 out 0 1k\n']:
            self.assertIn(line, prepared.deck)
        self.assertEqual(prepared.xml_sha256, hashlib.sha256(DIVIDER_XML).hexdigest())
        self.assertEqual(prepared.expected_samples[-1], (5., 5., 2.5))

    def test_equivalent_literal_values_are_preserved(self):
        prepared = self.prepare(DIVIDER_XML.replace(b'<value>1k</value>', b'<value>1000</value>'))
        self.assertIn(b'r1 in out 1000\n', prepared.deck)

    def test_changed_resistor_ratio_rejected(self):
        self.reject(DIVIDER_XML.replace(b'<value>1k</value>', b'<value>2k</value>', 1))

    def test_changed_supply_rejected(self):
        self.reject(DIVIDER_XML.replace(b'<value>5</value>', b'<value>10</value>'))

    def test_source_polarity_reversal_rejected(self):
        self.reject(DIVIDER_XML.replace(b'ref="V1" pin="1"', b'ref="V1" pin="TEMP"')
                    .replace(b'ref="V1" pin="2"', b'ref="V1" pin="1"')
                    .replace(b'ref="V1" pin="TEMP"', b'ref="V1" pin="2"'))

    def test_swapped_resistor_terminals_require_fixture_review(self):
        self.reject(DIVIDER_XML.replace(b'ref="R1" pin="1"', b'ref="R1" pin="TEMP"')
                    .replace(b'ref="R1" pin="2"', b'ref="R1" pin="1"')
                    .replace(b'ref="R1" pin="TEMP"', b'ref="R1" pin="2"'))

    def test_unknown_node_mapping_rejected(self):
        self.reject(DIVIDER_XML.replace(b'name="out"', b'name="other"'))

    def test_unsafe_node_name_is_not_sanitized(self):
        self.reject(DIVIDER_XML.replace(b'name="out"', b'name="/out"'))

    def test_simulation_fields_not_dropped(self):
        self.reject(DIVIDER_XML.replace(b'<value>5</value>', b'<value>5</value><fields><field name="Sim.Device">V</field></fields>'))

    def test_additional_device_not_silently_dropped(self):
        xml = DIVIDER_XML.replace(b'</components>', b'<comp ref="R3"><value>1k</value></comp></components>')
        xml = xml.replace(b'name="in">', b'name="in"><node ref="R3" pin="1"/>')
        xml = xml.replace(b'name="out">', b'name="out"><node ref="R3" pin="2"/>')
        self.reject(xml)

    def test_model_or_command_values_refused(self):
        self.reject(DIVIDER_XML.replace(b'<value>5</value>', b'<value>DC 5; shell command</value>'))

    def test_entities_and_malformed_xml_rejected(self):
        for raw in [b'<!DOCTYPE export><export/>', b'<broken']:
            self.reject(raw)

    def test_successful_process_empty_kicad_export_is_not_a_circuit(self):
        # Regression for the actual 10 December export: OS 0, empty inventory.
        self.reject(b'<export version="E"><design><tool>Eeschema 10.0.8</tool>'
                    b'</design><components/><libparts/><libraries/><nets/></export>')

    def test_preparation_never_starts_native_tools(self):
        with mock.patch('subprocess.Popen', side_effect=AssertionError('No execution')):
            self.prepare()

    def test_synthetic_oracle_accepts_exact_samples(self):
        trace, error = verify_divider_result(synthetic_raw())
        self.assertEqual(error, 0); self.assertEqual(len(trace.rows), 6)

    def test_synthetic_wrong_numerical_output_rejected(self):
        with self.assertRaises(IsolationError): verify_divider_result(synthetic_raw(True))

    def test_wrong_signal_names_rejected(self):
        with self.assertRaises(IsolationError):
            verify_divider_result(synthetic_raw().replace(b'v(out)', b'v(other)'))

    def test_wrong_units_rejected(self):
        with self.assertRaises(IsolationError):
            verify_divider_result(synthetic_raw().replace(b'2 v(out) voltage', b'2 v(out) current'))


if __name__ == '__main__': unittest.main()
