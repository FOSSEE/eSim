"""AC results keep both columns of every node.

Ngspice prints an AC node as a "real,<tab>imag" pair.  The reader used to
keep the real column only, which is not the response: for an RC low-pass at
ten times its corner the real part is about 0.01 while the magnitude is
about 0.1.  These tests pin the behaviour on text laid out the way
Ngspice 45.2 prints an AC result (header, index, frequency, then a
"real,<tab>imag" pair per node), with values from the RC formula for a
1 kOhm, 10 uF low-pass driven by 10 V, so they need no simulator.
"""
import os

import numpy as np
import pytest

from ngspiceSimulation.data_extraction import DataExtraction

_HEADER = (
    "                                      * rc\n"
    "                                      AC Analysis  Mon Dec 14 2026\n"
    "-----------------------------------------------------------------\n"
    "Index   frequency       in                              \n"
    "-----------------------------------------------------------------\n"
)
_HEADER_OUT = _HEADER.replace("in     ", "out    ")

_FREQS = [1.0, 10.0, 100.0, 1000.0]
_R, _C, _VIN = 1e3, 10e-6, 10.0


def _exact(freq):
    return _VIN / (1 + 1j * 2 * np.pi * freq * _R * _C)


def _rows(values):
    return "".join(
        "%d\t%.6e\t%.6e,\t%.6e\t\n" % (k, f, v.real, v.imag)
        for k, (f, v) in enumerate(zip(_FREQS, values)))


@pytest.fixture
def ac_project(tmp_path):
    """A project folder holding an AC print-out for nodes `in` and `out`."""
    v_in = [complex(_VIN, 0.0)] * len(_FREQS)
    v_out = [_exact(f) for f in _FREQS]
    text = _HEADER + _rows(v_in) + "\n" + _HEADER_OUT + _rows(v_out)
    (tmp_path / "plot_data_v.txt").write_text(text)
    (tmp_path / "plot_data_i.txt").write_text("")
    (tmp_path / "analysis").write_text(".ac dec 1 1Hz 1kHz\n")
    return str(tmp_path)


def test_real_parts_are_unchanged(ac_project):
    """`y` still holds the real column, so existing callers see no change."""
    data = DataExtraction()
    kind, _dec = data.openFile(ac_project)
    assert kind == DataExtraction.AC_ANALYSIS
    out = data.NBList.index("out")
    expected = np.array([_exact(f).real for f in _FREQS])
    np.testing.assert_allclose(data.y[out], expected, rtol=1e-6)


def test_complex_values_match_the_rc_formula(ac_project):
    data = DataExtraction()
    data.openFile(ac_project)
    out = data.NBList.index("out")
    expected = np.array([_exact(f) for f in _FREQS])
    np.testing.assert_allclose(
        data.complex_values(out), expected, rtol=1e-6)
    np.testing.assert_allclose(
        data.magnitude(out), np.abs(expected), rtol=1e-6)
    np.testing.assert_allclose(
        data.phase_degrees(out), np.degrees(np.angle(expected)), atol=1e-4)


def test_real_part_alone_is_not_the_magnitude(ac_project):
    """The reason for the fix, as a number: at 100 Hz the two differ 6x."""
    data = DataExtraction()
    data.openFile(ac_project)
    out = data.NBList.index("out")
    at_100 = _FREQS.index(100.0)
    assert data.magnitude(out)[at_100] > 5 * abs(data.y[out][at_100])


def test_y_imag_is_aligned_with_y(ac_project):
    data = DataExtraction()
    data.openFile(ac_project)
    assert len(data.y_imag) == len(data.y)
    for real, imag in zip(data.y, data.y_imag):
        assert real.shape == imag.shape


def test_negative_index_works_like_a_list_index(ac_project):
    data = DataExtraction()
    data.openFile(ac_project)
    last = len(data.y) - 1
    np.testing.assert_array_equal(data.complex_values(-1),
                                  data.complex_values(last))


def test_transient_runs_have_no_imaginary_part(tmp_path):
    text = (
        "Index   time            out             \n"
        "-----------------------------------------\n"
        "0\t0.000000e+00\t0.000000e+00\t\n"
        "1\t1.000000e-03\t5.000000e-01\t\n")
    (tmp_path / "plot_data_v.txt").write_text(text)
    (tmp_path / "plot_data_i.txt").write_text("")
    (tmp_path / "analysis").write_text(".tran 1e-3 2e-3 0\n")
    data = DataExtraction()
    kind, _dec = data.openFile(os.fspath(tmp_path))
    assert kind == DataExtraction.TRANSIENT_ANALYSIS
    assert data.y_imag == []
    out = data.NBList.index("out")
    np.testing.assert_allclose(
        data.complex_values(out), np.array([0.0, 0.5], dtype=complex))
    np.testing.assert_allclose(
        data.complex_values(-1), data.complex_values(len(data.y) - 1))
