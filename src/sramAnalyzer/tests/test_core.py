"""Tests for the measurement code of the SRAM Stability Analyzer."""
import hashlib
from pathlib import Path

import pytest

from sramAnalyzer.core import assessment, butterfly_geometry, measure
from sramAnalyzer.core.butterfly_geometry import (
    GeometryError, VTC, extract_vtcs)
from sramAnalyzer.core.cell_adapter import SourceError, read_reference
from sramAnalyzer.core.curve_checks import diagnostics
from sramAnalyzer.core.grid_summary import caption, summarize
from sramAnalyzer.core.native_data import (
    DataError, IncompleteData, parse_ascii)
from sramAnalyzer.core.process_runner import atomic_json

SETTINGS = dict(
    mode='read', variant='reference', vdd=1.8, temperature=27, step_uv=250)
CELL = """* 6T cell
.subckt vsdsram_sky130 vdd wl bl blbar q qbar gnd
xm1 q qbar gnd gnd sky130_fd_pr__nfet_01v8 w=0.42 l=0.21
xm2 q qbar vdd vdd sky130_fd_pr__pfet_01v8 w=0.84 l=0.21
xm3 qbar q gnd gnd sky130_fd_pr__nfet_01v8 w=0.42 l=0.21
xm4 qbar q vdd vdd sky130_fd_pr__pfet_01v8 w=0.84 l=0.21
xm5 bl wl q gnd sky130_fd_pr__nfet_01v8 w=0.42 l=0.21
xm6 blbar wl qbar gnd sky130_fd_pr__nfet_01v8 w=0.42 l=0.21
.ends vsdsram_sky130
"""
RAW = """Title: read q clamp
Date: today
Plotname: DC transfer characteristic
Flags: real
No. Variables: 2
No. Points: 2
Variables:
\t0\tv(v-sweep)\tvoltage
\t1\tv(qb)\tvoltage
Values:
0\t0.0
\t1.8
1\t0.9
\t0.1
"""


def curve(run_id, start, stop, points=101, conditions=None):
    """Return an inverter curve that falls from 1 V to 0 V."""
    sweep = [i / (points - 1) for i in range(points)]
    output = [min(1, max(0, (stop - x) / (stop - start))) for x in sweep]
    return VTC(sweep, output, run_id, conditions or {'vdd': 1},
               0, 1 / (points - 1), points)


# -- largest square ----------------------------------------------------------

def test_symmetric_curves_give_the_hand_calculated_square():
    result = extract_vtcs(curve('qb', .4, .6), curve('q', .4, .6))
    for lobe in result['lobes']:
        assert lobe['side_lower_v'] == pytest.approx(.4, abs=1e-6)
        assert lobe['side_lower_v'] <= lobe['side_upper_v']
        assert lobe['boundary_contained']


def test_a_shifted_inverter_gives_two_different_squares():
    result = extract_vtcs(curve('qb', .3, .5), curve('q', .4, .6))
    sides = {r['state_side']: r['side_lower_v'] for r in result['lobes']}
    assert sides['q_high'] == pytest.approx(1.9 / 6, abs=1e-6)
    assert sides['q_low'] == pytest.approx(.5 / 1.2, abs=1e-6)
    assert result['limiting_lower_v'] == sides['q_high']
    assert result['limiting_state_candidates'] == ['q_high']


def test_a_cell_that_cannot_hold_a_zero_is_rejected():
    weak = curve('qb', .4, .6)
    weak.output = [max(.7, y) for y in weak.output]
    with pytest.raises(GeometryError, match='three isolated intersections'):
        extract_vtcs(weak, curve('q', .4, .6))


def test_incomplete_or_mixed_curves_are_rejected():
    good, short = curve('qb', .4, .6), curve('q', .4, .6)
    short.output = short.output[:-1]
    with pytest.raises(GeometryError, match='Incomplete'):
        extract_vtcs(good, short)
    with pytest.raises(GeometryError, match='identical conditions'):
        extract_vtcs(good, curve('q', .4, .6, conditions={'vdd': 1.2}))
    with pytest.raises(GeometryError, match='Independent runs'):
        extract_vtcs(good, curve('qb', .4, .6))


def test_geometry_file_matches_the_stored_evidence():
    """core/electrical_catalog.json identifies runs by this checksum.

    If butterfly_geometry.py is changed, the identities in the catalog have
    to be calculated again, and then the checksum below.
    """
    source = Path(butterfly_geometry.__file__).read_bytes()
    assert hashlib.sha256(source).hexdigest() == (
        'b9911ab1b996bfea3ec4aa54c30b851af500f8708d2f98c68ec6edeae6e17774')


# -- settings and cell -------------------------------------------------------

def test_valid_settings_give_the_number_of_sweep_points():
    assert measure.inputs(SETTINGS) == 7201


@pytest.mark.parametrize('change', [
    dict(vdd=2.5), dict(vdd=1.72555), dict(vdd=float('nan')),
    dict(temperature=130), dict(temperature=27.5), dict(step_uv=100),
    dict(mode='write'), dict(variant='other')])
def test_unsupported_settings_are_rejected(change):
    with pytest.raises(ValueError):
        measure.inputs(dict(SETTINGS, **change))


def test_grid_text_is_read_and_checked():
    assert measure.grid_inputs('1.65, 1.8', '0,27', SETTINGS) == (
        [1.65, 1.8], [0, 27])
    for volts, temps in (('1.8,1.8', '27'), ('1.8', 'warm'), ('3.3', '27'),
                         ('1.8', ','.join(map(str, range(26))))):
        with pytest.raises(ValueError):
            measure.grid_inputs(volts, temps, SETTINGS)


def test_only_the_reference_cell_is_accepted(tmp_path):
    assert [d.name for d in read_reference(CELL)] == [
        'xm1', 'xm2', 'xm3', 'xm4', 'xm5', 'xm6']
    for wrong in (CELL.replace('w=0.84', 'w=1.0'),
                  CELL.replace('xm6 blbar', 'xm6 bl'),
                  CELL.replace('.ends vsdsram_sky130', '')):
        with pytest.raises(SourceError):
            read_reference(wrong)


def test_the_asymmetric_cell_changes_one_width_only(tmp_path):
    source = tmp_path / 'source.sub'
    source.write_text(CELL)
    reference = measure.write_cell(source, tmp_path / 'a.sub', 'reference')
    wide = measure.write_cell(source, tmp_path / 'b.sub', 'wide_q')
    assert wide == dict(reference, xm1=.48)


# -- simulator output --------------------------------------------------------

def test_ascii_raw_data_is_read():
    plot = parse_ascii(RAW)
    assert plot.column('v(qb)') == [1.8, .1]
    assert plot.units == ['voltage', 'voltage']


def test_damaged_raw_data_is_rejected():
    with pytest.raises(IncompleteData):
        parse_ascii(RAW.replace('1\t0.9\n\t0.1\n', ''))
    with pytest.raises(DataError):
        parse_ascii(RAW.replace('Flags: real', 'Flags: complex'))
    with pytest.raises(DataError):
        parse_ascii(RAW.replace('\t0.1\n', '\tnan\n'))


def test_simulator_errors_and_warnings_are_reported():
    output = ('SRAM_RUN_BEGIN_q\nNo. of Data Rows : 7201\n'
              'SRAM_RUN_END_q\n')
    clean = diagnostics(output, '', 'q')
    assert clean['clear_for_automatic_continuation']
    assert clean['analysis_data_row_counts'] == [7201]
    assert diagnostics(output, 'Error: no such vector', 'q')['fatal_lines']
    assert diagnostics(output, 'Warning: check', 'q')['review_lines']


# -- summaries ---------------------------------------------------------------

@pytest.mark.parametrize('lower, upper, target, expected', [
    (.34, .3401, 300, 'Meets geometric target'),
    (.34, .3401, 350, 'Below geometric target'),
    (.34, .3401, 340.05, 'Unresolved at target'),
    (.34, .3401, 0, 'Set a margin target'),
    (.0002, .0003, 300, 'Unresolved near zero')])
def test_the_assessment_follows_the_target(lower, upper, target, expected):
    result = dict(limiting_lower_v=lower, limiting_upper_v=upper,
                  model_domain_status='within_documented_terminal_ranges')
    assert assessment.verdict(result, SETTINGS, target) == expected
    result['model_domain_status'] = 'outside_documented_range'
    assert assessment.verdict(result, SETTINGS, target) == 'Diagnostic only'


def test_the_grid_summary_uses_completed_cases_only(tmp_path):
    rows = [dict(case='a', label='1.65 V', execution='succeeded'),
            dict(case='b', label='1.8 V', execution='succeeded'),
            dict(case='c', label='1.95 V', execution='failed')]
    for case, lower in (('a', .31), ('b', .34)):
        (tmp_path / case).mkdir()
        atomic_json(tmp_path / case / 'result.json', dict(
            limiting_lower_v=lower, limiting_upper_v=lower + 1e-7,
            limiting_state_candidates=['q_high']))
    summary = summarize(tmp_path, rows)
    assert (summary['completed'], summary['total']) == (2, 3)
    assert summary['minimum_lower_v'] == .31
    assert caption(summary) == (
        'Lowest butterfly square: 310.000 mV (1.65 V). 2/3 cases completed.')
    with pytest.raises(ValueError):
        summarize(tmp_path, [dict(rows[0], case='../a')])
