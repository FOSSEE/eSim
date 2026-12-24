"""Measurements, specs and the standard-value tables."""
import numpy as np
import pytest

from designLab.catalog import (MANTISSAS, nearest_index, series_names,
                               series_values, snap)
from designLab.engine import Batch
from designLab.measure import (Spec, apply_specs, band_max_db, band_min_db,
                               band_ripple_db, frequencies_needed,
                               level_db)

# IEC 60063 E96, typed from the standard's table and reviewed by eye.
_E96 = """
1.00 1.02 1.05 1.07 1.10 1.13 1.15 1.18 1.21 1.24 1.27 1.30 1.33 1.37
1.40 1.43 1.47 1.50 1.54 1.58 1.62 1.65 1.69 1.74 1.78 1.82 1.87 1.91
1.96 2.00 2.05 2.10 2.15 2.21 2.26 2.32 2.37 2.43 2.49 2.55 2.61 2.67
2.74 2.80 2.87 2.94 3.01 3.09 3.16 3.24 3.32 3.40 3.48 3.57 3.65 3.74
3.83 3.92 4.02 4.12 4.22 4.32 4.42 4.53 4.64 4.75 4.87 4.99 5.11 5.23
5.36 5.49 5.62 5.76 5.90 6.04 6.19 6.34 6.49 6.65 6.81 6.98 7.15 7.32
7.50 7.68 7.87 8.06 8.25 8.45 8.66 8.87 9.09 9.31 9.53 9.76
""".split()
_E12 = "1.0 1.2 1.5 1.8 2.2 2.7 3.3 3.9 4.7 5.6 6.8 8.2".split()


def _batch(levels_db, freq):
    """A batch whose single output has the given levels (n, f) in dB."""
    response = (10.0 ** (np.asarray(levels_db, dtype=float) / 20.0)
                ).astype(complex)[:, None, :]
    ok = np.all(np.isfinite(response), axis=(1, 2))
    return Batch(freq=np.asarray(freq, dtype=float), response=response,
                 ok=ok, outputs=["out"])


# -- catalogue ----------------------------------------------------------
def test_generated_e96_matches_the_reviewed_table():
    assert MANTISSAS["E96"] == _E96
    assert MANTISSAS["E48"] == _E96[::2]


def test_e12_and_e6_are_subsets_of_e24():
    assert MANTISSAS["E12"] == _E12
    assert MANTISSAS["E6"] == _E12[::2]
    assert [len(MANTISSAS[name]) for name in series_names()] == [
        6, 12, 24, 48, 96]


def test_series_values_cover_decades_exactly():
    values = series_values("E12", 1e3, 1e5)
    assert values[0] == 1000.0 and values[-1] == 100000.0
    assert 4700.0 in values and 47000.0 in values     # exact floats
    assert len(values) == 2 * 12 + 1
    assert np.all(np.diff(values) > 0)
    small = series_values("E24", 1e-9, 1e-6)
    assert small[0] == 1e-9 and 4.7e-8 in small


def test_series_values_refuse_nonsense():
    with pytest.raises(ValueError, match="unknown series"):
        series_values("E13", 1, 10)
    with pytest.raises(ValueError, match="low <= high"):
        series_values("E12", 10, 1)


def test_nearest_is_by_ratio_and_ties_go_low():
    values = series_values("E12", 1e-7, 1e-6)
    # 200 nF: 220 is closer than 180 as a ratio (1.100 against 1.111).
    assert values[nearest_index(values, 200e-9)] == pytest.approx(220e-9)
    # A value at the geometric mean of two neighbours goes to the lower.
    tie = np.sqrt(180e-9 * 220e-9)
    assert values[nearest_index(values, tie)] == pytest.approx(180e-9)
    assert snap("E24", 31830.0) == 33000.0
    assert snap("E96", 31830.0) == 31600.0


# -- measurements -------------------------------------------------------
_FREQ = [1.0, 10.0, 40.0, 49.5, 50.0, 50.5]
_LEVELS = [[0.0, -0.5, -2.0, -22.0, -60.0, -21.0],
           [0.2, -1.0, -3.5, -12.0, -15.0, -9.0]]


def test_measurements_read_the_grid():
    batch = _batch(_LEVELS, _FREQ)
    np.testing.assert_allclose(level_db(50.0)(batch), [-60.0, -15.0])
    np.testing.assert_allclose(band_max_db(49.5, 50.5)(batch),
                               [-21.0, -9.0])
    np.testing.assert_allclose(band_min_db(1.0, 40.0)(batch),
                               [-2.0, -3.5])
    np.testing.assert_allclose(band_ripple_db(1.0, 40.0)(batch),
                               [2.0, 3.7])


def test_band_edges_must_be_simulated_frequencies():
    batch = _batch(_LEVELS, _FREQ)
    with pytest.raises(ValueError, match="not one of the simulated"):
        band_max_db(49.0, 50.5)(batch)
    with pytest.raises(ValueError, match="not one of the simulated"):
        level_db(45.0)(batch)


def test_a_level_never_snaps_to_a_neighbouring_grid_point():
    """At 1 GHz a relative tolerance of 1e-9 is a whole hertz.  On a
    grid stepped by 0.25 Hz that must not make +0.1 Hz read as +0."""
    freq = 1e9 + np.array([0.0, 0.25, 0.5])
    batch = _batch([[0.0, -1.0, -2.0]], freq)
    np.testing.assert_allclose(level_db(1e9 + 0.25)(batch), [-1.0])
    with pytest.raises(ValueError, match="not one of the simulated"):
        level_db(1e9 + 0.1)(batch)


def test_measurement_construction_is_checked():
    with pytest.raises(ValueError):
        band_max_db(50.0, 40.0)
    assert "49.5 Hz to 50.5 Hz" in band_max_db(49.5, 50.5).label
    assert "50 Hz" in level_db(50.0).label


def test_specs_give_signed_margins_and_a_pass_per_row():
    batch = _batch(_LEVELS, _FREQ)
    specs = [Spec("hum", band_max_db(49.5, 50.5), "<=", -20.0),
             Spec("pass band", band_min_db(1.0, 40.0), ">=", -3.0)]
    result = apply_specs(batch, specs)
    np.testing.assert_allclose(result.margins,
                               [[1.0, 1.0], [-11.0, -0.5]])
    np.testing.assert_array_equal(result.passed, [True, False])
    np.testing.assert_array_equal(result.known, [True, True])
    np.testing.assert_allclose(result.worst_margin, [1.0, -11.0])
    assert frequencies_needed(specs) == [1.0, 40.0, 49.5, 50.5]
    assert "<= -20 dB" in specs[0].describe()


def test_spec_scale_changes_the_weight_not_the_verdict():
    batch = _batch(_LEVELS, _FREQ)
    loose = apply_specs(batch, [Spec("hum", band_max_db(49.5, 50.5),
                                     "<=", -20.0, scale=10.0)])
    np.testing.assert_allclose(loose.scaled[:, 0], [0.1, -1.1])
    np.testing.assert_array_equal(loose.passed, [True, False])


def test_a_build_that_did_not_simulate_is_unknown_and_not_passed():
    levels = np.array(_LEVELS)
    batch = _batch(levels, _FREQ)
    batch.response[1] = np.nan
    batch.ok[1] = False
    result = apply_specs(batch, [Spec("hum", band_max_db(49.5, 50.5),
                                      "<=", -20.0)])
    np.testing.assert_array_equal(result.known, [True, False])
    np.testing.assert_array_equal(result.passed, [True, False])


def test_spec_rejects_unknown_comparisons():
    with pytest.raises(ValueError):
        Spec("x", level_db(1.0), "<", 0.0)
    with pytest.raises(ValueError):
        apply_specs(_batch(_LEVELS, _FREQ), [])


@pytest.mark.parametrize("bad", [np.nan, np.inf, -np.inf])
def test_limits_and_frequencies_must_be_finite(bad):
    """A NaN frequency used to read the first point of the sweep, a NaN
    limit failed every build and an infinite one passed them all."""
    with pytest.raises(ValueError, match="finite"):
        level_db(bad)
    with pytest.raises(ValueError):
        band_max_db(1.0, bad)
    with pytest.raises(ValueError, match="finite"):
        Spec("s", level_db(1.0), "<=", bad)
    with pytest.raises(ValueError, match="finite"):
        Spec("s", level_db(1.0), "<=", 0.0, scale=bad)


def test_an_unusable_range_or_target_is_a_value_error():
    with pytest.raises(ValueError, match="finite"):
        series_values("E12", 1.0, np.inf)
    with pytest.raises(ValueError, match="unknown series"):
        series_values(None, 1.0, 10.0)
    for target in (np.nan, 0.0, -1.0, np.inf):
        with pytest.raises(ValueError, match="positive and finite"):
            nearest_index([1.0, 2.0], target)


def test_a_value_just_under_a_decade_rounds_up_into_it():
    assert snap("E12", 9.5) == 10.0
    assert snap("E96", 9.9e3) == 10e3
    assert snap("E6", 8.3e-9) == 1e-8
    assert snap("E6", 8.2e-9) == 6.8e-9


def test_a_perfect_null_passes_and_a_missing_result_never_does():
    batch = _batch([[-np.inf, 0.0], [np.nan, np.nan]], [1.0, 2.0])
    deep = apply_specs(batch, [Spec("n", level_db(1.0), "<=", -40.0)])
    assert deep.passed.tolist() == [True, False]
    for spec in (Spec("a", level_db(1.0), "<=", 1e9),
                 Spec("b", band_max_db(1.0, 2.0), "<=", 1e9),
                 Spec("c", band_min_db(1.0, 2.0), ">=", -1e9),
                 Spec("d", band_ripple_db(1.0, 2.0), "<=", 1e9)):
        assert apply_specs(batch, [spec]).passed.tolist() == [True, False]
