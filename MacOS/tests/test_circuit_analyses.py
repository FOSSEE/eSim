"""Portable synthetic analysis tests; no native engine or GUI execution."""
import math
from pathlib import Path
import tempfile
import unittest
from MacOS.tests import test_basic_circuit as fixtures
from MacOS.circuit_candidate.analyses import (OperatingPoint, DCSweep, Transient,
    AnalysisSession, build_deck, parse_result)
from MacOS.project_candidate.runtime_paths import IsolationError

RC_XML = fixtures.DIVIDER_XML.replace(b'R2',b'C1').replace(b'<value>1k</value></comp>\n</components>',b'<value>1u</value></comp>\n</components>')


def synthetic_raw(plot, names, units, rows):
    headers = f'Title: SYNTHETIC fixture, not native output\nPlotname: {plot}\nFlags: real\nNo. Variables: {len(names)}\nNo. Points: {len(rows)}\nVariables:\n'
    variables = ''.join(f'{i} {name} {unit}\n' for i,(name,unit) in enumerate(zip(names,units)))
    values = ''.join(str(i)+' '+str(row[0])+'\n'+''.join(str(v)+'\n' for v in row[1:]) for i,row in enumerate(rows))
    return (headers+variables+'Values:\n'+values).encode()


class AnalysisTests(unittest.TestCase):
    def deck(self, analysis, xml=fixtures.DIVIDER_XML):
        with tempfile.TemporaryDirectory() as scratch: return build_deck(xml,scratch,analysis)[0]

    def test_operating_point_reuses_exact_primitive_connectivity(self):
        deck=self.deck(OperatingPoint())
        self.assertIn(b'r1 in out 1k\n',deck);self.assertIn(b'\nop\n',deck)
        self.assertNotIn(b'\ndc ',deck)

    def test_parameterized_resistive_network_sweep(self):
        deck=self.deck(DCSweep(stop='10',step='2'),fixtures.DIVIDER_XML.replace(b'<value>1k</value>',b'<value>2k</value>',1))
        self.assertIn(b'r1 in out 2k',deck);self.assertIn(b'dc v1 0 10 2',deck)

    def test_rc_initially_uncharged_transient(self):
        deck=self.deck(Transient(),RC_XML)
        self.assertIn(b'c1 out 0 1u',deck);self.assertIn(b'tran 10u 5m uic',deck)

    def test_unsupported_analysis_and_command_injection(self):
        for analysis in ['.control\nshell command',None,Transient(step='1u\nquit'),DCSweep(source='V1;quit')]:
            with self.subTest(analysis=analysis),self.assertRaises(IsolationError):self.deck(analysis,RC_XML)

    def test_transient_scope_and_size_limits(self):
        for analysis in [Transient(step='0'),Transient(step='1p'),Transient(stop='2'),Transient(initial_zero=False),Transient(initial_zero=1)]:
            with self.assertRaises(IsolationError):self.deck(analysis,RC_XML)
        with self.assertRaises(IsolationError):self.deck(Transient())
        with self.assertRaises(IsolationError):self.deck(Transient(),RC_XML.replace(b'ref="R1"',b'ref="L1"'))

    def test_floating_dc_nodes_rejected(self):
        xml=RC_XML.replace(b'R1',b'C2')
        with self.assertRaises(IsolationError):self.deck(OperatingPoint(),xml)

    def test_source_and_sweep_constraints(self):
        for a in [DCSweep(source='V9'),DCSweep(step='0'),DCSweep(step='1n'),DCSweep(stop='0')]:
            with self.assertRaises(IsolationError):self.deck(a)
        with self.assertRaises(IsolationError):self.deck(OperatingPoint(),fixtures.DIVIDER_XML.replace(b'V1',b'R3'))

    def test_parse_single_operating_point(self):
        raw=synthetic_raw('Operating Point',('v(in)','v(out)'),('voltage','voltage'),[(5,2.5)])
        self.assertEqual(parse_result(raw,OperatingPoint()).rows,((5.,2.5),))

    def test_native_op_scale_duplicate_preserved_with_explicit_role(self):
        raw=synthetic_raw('Operating Point',('v(in)','v(in)','v(out)'),('voltage',)*3,[(5,5,2.5)])
        trace=parse_result(raw,OperatingPoint())
        self.assertEqual(trace.names,('v(in) [scale]','v(in)','v(out)'))
        self.assertEqual(trace.rows,((5.,5.,2.5),))

    def test_other_duplicates_or_inconsistent_op_scale_rejected(self):
        for names,rows in [(('v(in)','v(in)','v(out)'),[(4,5,2.5)]),
                           (('v(in)','v(out)','v(out)'),[(5,2.5,2.5)]),
                           (('v(in)','v(in)','v(in)'),[(5,5,5)])]:
            with self.assertRaises(IsolationError):parse_result(synthetic_raw('Operating Point',names,('voltage',)*3,rows),OperatingPoint())

    def test_parse_rc_transient(self):
        rows=[(t,5,5*(1-math.exp(-t/.001))) for t in (0,.001,.005)]
        raw=synthetic_raw('Transient Analysis',('time','v(in)','v(out)'),('time','voltage','voltage'),rows)
        trace=parse_result(raw,Transient());self.assertEqual(trace.rows[-1],rows[-1])

    def test_wrong_plot_missing_time_and_nonfinite_refused(self):
        raw=synthetic_raw('Transient Analysis',('time','v(out)'),('time','voltage'),[(0,0),(.001,3)])
        for altered in [raw.replace(b'time time',b'frequency frequency'),raw.replace(b'Flags: real',b'Flags: complex'),raw.replace(b'0.001',b'nan'),raw.replace(b'Transient Analysis',b'AC Analysis')]:
            with self.assertRaises(IsolationError):parse_result(altered,Transient())
        with self.assertRaises(IsolationError):parse_result(raw,OperatingPoint())

    def test_transient_time_bounds_and_order(self):
        for rows in [[(0,0),(.006,4)],[(.001,3),(0,0)],[(0,0),(0,1)]]:
            with self.assertRaises(IsolationError):parse_result(synthetic_raw('Transient Analysis',('time','v(out)'),('time','voltage'),rows),Transient())

    def test_wrong_operating_point_count_and_extra_values_refused(self):
        raw=synthetic_raw('Operating Point',('v(out)',),('voltage',),[(2.5,)])
        for altered in [raw+b'1\n',raw.replace(b'No. Points: 1',b'No. Points: 2'),raw.replace(b'voltage',b'current')]:
            with self.assertRaises(IsolationError):parse_result(altered,OperatingPoint())

    def test_dc_sweep_requires_declared_sample_scale(self):
        raw=fixtures.DIVIDER_RAW
        self.assertEqual(len(parse_result(raw,DCSweep(stop='4',step='2')).rows),3)
        with self.assertRaises(IsolationError):parse_result(raw,DCSweep())


class ManagedAnalysisTests(unittest.TestCase):
    setUp=fixtures.ManagedCircuitTests.setUp

    def test_prepare_close_reopen_saved_operating_point_deck(self):
        a=AnalysisSession(self.project);path,_=a.prepare('divider.xml','op.cir',OperatingPoint())
        original=self.project.current;self.project.close();self.project.open(original)
        self.assertEqual(self.project.open_file('op.cir').encode(),path.read_bytes())
        self.assertIn(b'\nop\n',path.read_bytes())

    def test_overwrite_and_paths_and_unsaved_changes_refused(self):
        a=AnalysisSession(self.project);a.prepare('divider.xml','op.cir',OperatingPoint())
        for source,target in [('divider.xml','op.cir'),('../divider.xml','new.cir'),('divider.xml','../new.cir'),('divider.xml','new.txt')]:
            with self.assertRaises((OSError,IsolationError)):a.prepare(source,target,OperatingPoint())
        self.project.new_file('notes.txt');self.project.edit('retain')
        with self.assertRaises(IsolationError):a.prepare('divider.xml','new.cir',OperatingPoint())
        self.assertEqual(self.project.text,'retain')


if __name__=='__main__':unittest.main()
