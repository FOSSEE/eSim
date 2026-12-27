"""Synthetic oracle/analysis coverage; no native simulation or application launch."""
from dataclasses import replace
import math
import tempfile
import unittest
from unittest import mock
from MacOS.build8_candidate.circuits import cases,divider_xml,expected_voltages,check_result
from MacOS.circuit_candidate.ac import ACSweep,frequencies
from MacOS.circuit_candidate.analyses import (OperatingPoint,Transient,RLCTransient,
    DCSweep,build_deck,parse_result)
from MacOS.project_candidate.runtime_paths import IsolationError,RuntimePaths
from MacOS.project_candidate.managed_files import Store
from MacOS.project_candidate.core import ProjectSession
from MacOS.tests.test_circuit_analyses import synthetic_raw
from MacOS.tests import test_basic_circuit as fixtures


def analytic_raw(case):
    # Explicitly synthetic values; never saved as native qualification evidence.
    names=tuple(sorted(expected_voltages(case,0)))
    if type(case.analysis) is OperatingPoint:
        return synthetic_raw('Operating Point',names,('voltage',)*len(names),
                             [tuple(expected_voltages(case,0)[n] for n in names)])
    if type(case.analysis) is ACSweep:
        rows=[]
        for i,f in enumerate(frequencies(case.analysis)):
            values=expected_voltages(case,f)
            rows.append(f'{i} {f},0\n'+''.join(f'{complex(values[n]).real},{complex(values[n]).imag}\n' for n in names))
        return (f'Title: SYNTHETIC, not ngspice output\nPlotname: AC Analysis\nFlags: complex\n'
                f'No. Variables: {len(names)+1}\nNo. Points: {len(rows)}\nVariables:\n'
                '0 frequency frequency\n'+''.join(f'{i+1} {n} voltage\n' for i,n in enumerate(names))
                +'Values:\n'+''.join(rows)).encode()
    if type(case.analysis) is DCSweep:
        grid=range(7);plot='DC transfer characteristic';scale='v-sweep';unit='voltage'
    else:
        grid=[0,.0002,.0004,.001,.002] if type(case.analysis) is RLCTransient else [0,.001,.003,.005]
        plot='Transient Analysis';scale='time';unit='time'
    rows=[(float(t),)+tuple(expected_voltages(case,t)[n] for n in names) for t in grid]
    return synthetic_raw(plot,(scale,)+names,(unit,)+('voltage',)*len(names),rows)


class CircuitBatchTests(unittest.TestCase):
    def test_six_explicit_cases_have_bounded_decks_without_execution(self):
        self.assertEqual(len(cases()),6)
        with mock.patch('subprocess.Popen',side_effect=AssertionError('native execution forbidden')):
            for case in cases():
                with tempfile.TemporaryDirectory() as scratch:
                    deck,_=build_deck(case.xml,scratch,case.analysis)
                self.assertIn(b'write result.raw ',deck)
                self.assertNotIn(b'.include',deck);self.assertNotIn(b'shell ',deck)

    def test_generated_decks_are_reproducible_across_directories(self):
        for case in cases():
            with tempfile.TemporaryDirectory() as a,tempfile.TemporaryDirectory() as b:
                self.assertEqual(build_deck(case.xml,a,case.analysis),build_deck(case.xml,b,case.analysis))

    def test_all_synthetic_analytic_results_pass_their_contract(self):
        for case in cases():
            with self.subTest(case=case.name):
                trace,error,tolerance=check_result(case,analytic_raw(case))
                self.assertEqual(error,0);self.assertGreater(tolerance,0);self.assertTrue(trace.rows)

    def test_wrong_numbers_are_rejected_without_dropping_complex_parts(self):
        for case in cases():
            raw=analytic_raw(case)
            # Alter one actual sample token, preserving raw structure.
            head,body=raw.split(b'Values:\n');lines=body.splitlines()
            lines[-1]=b'99,99' if type(case.analysis) is ACSweep else b'99'
            with self.subTest(case=case.name),self.assertRaises(IsolationError):
                check_result(case,head+b'Values:\n'+b'\n'.join(lines)+b'\n')

    def test_case_mutation_does_not_acquire_oracle_or_native_authority(self):
        case=cases()[0]
        for changed in [replace(case,name='unreviewed'),replace(case,xml=b'<other/>'),
                        replace(case,analysis=DCSweep())]:
            with self.assertRaises(IsolationError):check_result(changed,analytic_raw(case))

    def test_rlc_transient_preserves_four_device_topology(self):
        case=next(c for c in cases() if c.name=='rlc-transient')
        with tempfile.TemporaryDirectory() as scratch:deck,vectors=build_deck(case.xml,scratch,case.analysis)
        for line in [b'v1 in 0 5',b'r1 in mid 100',b'l1 mid out 10m',b'c1 out 0 1u',b'tran 1u 2m uic']:
            self.assertIn(line+b'\n',deck)
        self.assertEqual(vectors,('v(in)','v(mid)','v(out)'))

    def test_old_rc_contract_does_not_silently_allow_inductors(self):
        case=next(c for c in cases() if c.name=='rlc-transient')
        with tempfile.TemporaryDirectory() as scratch,self.assertRaises(IsolationError):
            build_deck(case.xml,scratch,Transient())

    def test_rlc_requires_resistor_inductor_capacitor_and_zero_initial_state(self):
        for xml in [divider_xml(),next(c.xml for c in cases() if c.name=='rc-transient')]:
            with tempfile.TemporaryDirectory() as scratch,self.assertRaises(IsolationError):
                build_deck(xml,scratch,RLCTransient())
        xml=next(c.xml for c in cases() if c.name=='rlc-transient')
        for a in [RLCTransient(initial_zero=False),RLCTransient(step='1p'),RLCTransient(stop='2')]:
            with tempfile.TemporaryDirectory() as scratch,self.assertRaises(IsolationError):build_deck(xml,scratch,a)

    def test_rlc_theory_boundary_conditions_and_resonance(self):
        transient=next(c for c in cases() if c.name=='rlc-transient')
        self.assertEqual(expected_voltages(transient,0),{'v(in)':5.,'v(out)':0.,'v(mid)':5.})
        self.assertAlmostEqual(expected_voltages(transient,.1)['v(out)'],5.)
        ac=next(c for c in cases() if c.name=='rlc-ac')
        f=1/(2*math.pi*math.sqrt(1e-8));out=expected_voltages(ac,f)['v(out)']
        self.assertAlmostEqual(out.real,0.);self.assertAlmostEqual(out.imag,-1.)


class Build8ReloadTests(unittest.TestCase):
    setUp=fixtures.ManagedCircuitTests.setUp

    def test_recreated_runtime_reopens_saved_project_and_results_without_auto_restore(self):
        self.project.new_file('review.txt');self.project.edit('persistent Build8 fixture\n');self.project.save()
        self.project.set_wrap(True)
        current=self.project.current;store=self.project.store
        store.write(current/'qualified-divider.xml',divider_xml())
        for case in cases():
            with tempfile.TemporaryDirectory() as scratch:deck,_=build_deck(case.xml,scratch,case.analysis)
            store.write(current/(case.name+'.cir'),deck)
        self.assertTrue(self.project.close())
        # Distinct runtime/store/session objects, same explicitly permitted state.
        old=store.runtime;runtime=RuntimePaths(old.resources,old.state,old.sandbox);runtime.prepare()
        restarted=ProjectSession(Store(runtime))
        self.assertIsNone(restarted.current);self.assertEqual(restarted.recent,[str(current)])
        self.assertTrue(restarted.wrap);restarted.open(current)
        self.assertEqual(restarted.open_file('review.txt'),'persistent Build8 fixture\n')
        self.assertEqual(restarted.store.read(current/'qualified-divider.xml'),divider_xml())
        self.assertIn(b'tran 1u 2m uic',restarted.store.read(current/'rlc-transient.cir'))


if __name__=='__main__':unittest.main()
