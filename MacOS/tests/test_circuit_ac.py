"""Synthetic AC preparation/complex-data tests; no native execution or GUI."""
import math
import tempfile
import unittest
from unittest import mock
from MacOS.circuit_candidate.ac import ACSweep, ComplexTrace, display_trace, frequencies
from MacOS.circuit_candidate.analyses import build_deck, parse_result
from MacOS.project_candidate.runtime_paths import IsolationError
from MacOS.tests.test_basic_circuit import DIVIDER_XML


def synthetic_ac(analysis=ACSweep(points=3, start='10', stop='1k')):
    # Analytic 1k/1u RC low-pass, explicitly synthetic rather than ngspice output.
    rows = []
    for i,f in enumerate(frequencies(analysis)):
        z = 1/(1+complex(0, 2*math.pi*f*.001))
        rows.append(f'{i} {f},0\n1,0\n{z.real},{z.imag}\n')
    return (f'Title: SYNTHETIC RC, not native output\nPlotname: AC Analysis\nFlags: complex\n'
            f'No. Variables: 3\nNo. Points: {analysis.points}\nVariables:\n'
            '0 frequency frequency\n1 v(in) voltage\n2 v(out) voltage\nValues:\n'
            + ''.join(rows)).encode()


class ACTests(unittest.TestCase):
    def deck(self, analysis=ACSweep(), xml=DIVIDER_XML):
        with tempfile.TemporaryDirectory() as scratch:
            return build_deck(xml,scratch,analysis)[0]

    def test_typed_ac_preserves_dc_bias_and_primitive_connectivity(self):
        deck = self.deck()
        self.assertIn(b'v1 in 0 DC 5 AC 1 0\n', deck)
        self.assertIn(b'r1 in out 1k\n',deck)
        self.assertIn(b'r2 out 0 1k\n',deck)
        self.assertIn(b'ac lin 101 10 100k\n',deck)
        self.assertIn(b'write result.raw v(in) v(out)\n',deck)

    def test_rc_and_rlc_are_prepared_without_native_execution(self):
        with mock.patch('subprocess.Popen',side_effect=AssertionError('No native execution')):
            for kind,value in [('C1','1u'),('L1','1m')]:
                xml=DIVIDER_XML.replace(b'R2',kind.encode()).replace(b'<value>1k</value>',
                    ('<value>'+value+'</value>').encode())
                self.assertIn((kind.lower()+' out 0 '+value).encode(),self.deck(xml=xml))

    def test_invalid_frequency_and_size_contracts_refused(self):
        for a in [ACSweep(start='0'),ACSweep(start='-1'),ACSweep(stop='1'),
                  ACSweep(stop='2g'),ACSweep(points=1),ACSweep(points=4097),
                  ACSweep(points=True),ACSweep(points=3.0),ACSweep(start='1;quit')]:
            with self.subTest(a=a),self.assertRaises(IsolationError):self.deck(a)

    def test_absent_or_injected_excitation_source_refused(self):
        for source in ['V9','R1','V1;quit','V1\nshell command',None]:
            with self.assertRaises(IsolationError):self.deck(ACSweep(source=source))

    def test_complex_values_retained_and_projection_matches_rc_theory(self):
        analysis=ACSweep(points=3,start='10',stop='1k')
        trace=parse_result(synthetic_ac(analysis),analysis)
        self.assertIsInstance(trace,ComplexTrace)
        self.assertLess(trace.rows[1][2].imag,0)
        projection=display_trace(trace)
        self.assertEqual(projection.names,('frequency','|v(in)|','phase(v(in))','|v(out)|','phase(v(out))'))
        self.assertEqual(projection.units,('Hz','V','degrees','V','degrees'))
        for row,raw in zip(projection.rows,trace.rows):
            self.assertAlmostEqual(row[3],1/math.sqrt(1+(2*math.pi*row[0]*.001)**2))
            self.assertAlmostEqual(row[4],-math.degrees(math.atan(2*math.pi*row[0]*.001)))
            self.assertEqual(row[3],abs(raw[2]))

    def test_wrong_plot_flags_dimensions_and_units_refused(self):
        raw=synthetic_ac();analysis=ACSweep(points=3,start='10',stop='1k')
        for altered in [raw.replace(b'AC Analysis',b'Transient Analysis'),
                        raw.replace(b'Flags: complex',b'Flags: real'),
                        raw.replace(b'No. Points: 3',b'No. Points: 4'),
                        raw.replace(b'v(out) voltage',b'v(out) current'),
                        raw.replace(b'frequency frequency',b'time time')]:
            with self.assertRaises(IsolationError):parse_result(altered,analysis)

    def test_duplicate_headers_vectors_and_trailing_samples_refused(self):
        raw=synthetic_ac();analysis=ACSweep(points=3,start='10',stop='1k')
        for altered in [raw.replace(b'Flags: complex',b'Flags: complex\nFlags: complex'),
                        raw.replace(b'v(out)',b'v(in)'),raw+b'3 1,0\n',
                        b'\n'.join(raw.splitlines()[:-1])+b'\n']:
            with self.assertRaises(IsolationError):parse_result(altered,analysis)

    def test_nonfinite_missing_imaginary_and_wrong_grid_refused(self):
        raw=synthetic_ac();analysis=ACSweep(points=3,start='10',stop='1k')
        for altered in [raw.replace(b'0 10.0,0',b'0 nan,0'),
                        raw.replace(b'0 10.0,0',b'0 10.0,nan'),
                        raw.replace(b'0 10.0,0',b'0 10.0'),
                        raw.replace(b'0 10.0,0',b'0 11.0,0'),
                        raw.replace(b'0 10.0,0',b'0 10.0,1')]:
            with self.assertRaises(IsolationError):parse_result(altered,analysis)

    def test_non_ascii_or_non_bytes_and_wrong_projection_refused(self):
        for raw in ['text',b'\xff',b'']:
            with self.assertRaises(IsolationError):parse_result(raw,ACSweep())
        with self.assertRaises(IsolationError):display_trace(None)


if __name__=='__main__':unittest.main()
