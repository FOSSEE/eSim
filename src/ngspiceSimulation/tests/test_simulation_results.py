"""Tests for deterministic simulation-result measurements."""

import numpy as np
import pytest

from ngspiceSimulation.simulation_results import (
    calculate_signal_statistics,
    list_available_signals,
)


def test_list_available_signals():
    assert list_available_signals(["v(in)", "v(out)", "", "  "]) == [
        "v(in)", "v(out)"
    ]


def test_calculate_signal_statistics():
    result = calculate_signal_statistics(
        ["v(out)"],
        [np.array([1.0, -2.0, 3.0])],
        "V(OUT)",
    )

    assert result["signal"] == "v(out)"
    assert result["sample_count"] == 3
    assert result["min"] == -2.0
    assert result["max"] == 3.0
    assert result["mean"] == pytest.approx(2.0 / 3.0)
    assert result["std"] == pytest.approx(np.std([1.0, -2.0, 3.0]))
    assert result["rms"] == pytest.approx(np.sqrt(14.0 / 3.0))
    assert result["peak_to_peak"] == 5.0


def test_statistics_ignore_non_finite_samples():
    result = calculate_signal_statistics(
        ["v(out)"],
        [np.array([1.0, np.nan, 3.0, np.inf])],
        "v(out)",
    )

    assert result["sample_count"] == 2
    assert result["min"] == 1.0
    assert result["max"] == 3.0
    assert result["mean"] == 2.0


def test_missing_signal_reports_available_names():
    with pytest.raises(ValueError, match="Available signals"):
        calculate_signal_statistics(
            ["v(in)", "v(out)"],
            [np.array([1.0]), np.array([2.0])],
            "v(unknown)",
        )


def test_duplicate_signal_name_is_rejected():
    with pytest.raises(ValueError, match="ambiguous"):
        calculate_signal_statistics(
            ["v(out)", "V(OUT)"],
            [np.array([1.0]), np.array([2.0])],
            "v(out)",
        )


def test_mismatched_names_and_arrays_are_rejected():
    with pytest.raises(ValueError, match="different lengths"):
        calculate_signal_statistics(
            ["v(out)"],
            [],
            "v(out)",
        )


def test_empty_or_non_finite_signal_is_rejected():
    for values in (np.array([]), np.array([np.nan, np.inf])):
        with pytest.raises(ValueError, match="no usable numerical samples"):
            calculate_signal_statistics(["v(out)"], [values], "v(out)")


def test_multidimensional_signal_is_rejected():
    with pytest.raises(ValueError, match="one-dimensional"):
        calculate_signal_statistics(
            ["v(out)"],
            [np.array([[1.0, 2.0]])],
            "v(out)",
        )



def test_complex_signal_data_is_rejected():
    with pytest.raises(ValueError, match="Complex-valued"):
        calculate_signal_statistics(
            ["v(out)"],
            [np.array([1.0 + 2.0j, 3.0 + 4.0j])],
            "v(out)",
        )


def test_blank_signal_name_is_rejected():
    with pytest.raises(ValueError, match="provide a signal name"):
        calculate_signal_statistics(
            ["v(out)"],
            [np.array([1.0, 2.0])],
            "   ",
        )

def test_transient_rms_is_time_weighted_for_non_uniform_samples():
    result = calculate_signal_statistics(
        ["v(out)"],
        [np.array([0.0, 2.0, 2.0])],
        "v(out)",
        time_values=np.array([0.0, 1.0, 3.0]),
    )

    # Integral of y^2: 2 + 8 = 10; duration = 3.
    assert result["rms"] == pytest.approx(np.sqrt(10.0 / 3.0))
    assert result["rms_method"] == "time-weighted"


def test_transient_rms_rejects_non_finite_signal_samples():
    with pytest.raises(ValueError, match="all signal samples to be finite"):
        calculate_signal_statistics(
            ["v(out)"],
            [np.array([1.0, np.nan, 3.0])],
            "v(out)",
            time_values=np.array([0.0, 1.0, 2.0]),
        )


def test_transient_rms_rejects_misaligned_time_axis():
    with pytest.raises(ValueError, match="different lengths"):
        calculate_signal_statistics(
            ["v(out)"],
            [np.array([1.0, 2.0, 3.0])],
            "v(out)",
            time_values=np.array([0.0, 1.0]),
        )


def test_rms_remains_sample_based_without_time_axis():
    result = calculate_signal_statistics(
        ["v(out)"],
        [np.array([1.0, 2.0, 3.0])],
        "v(out)",
    )

    assert result["rms"] == pytest.approx(np.sqrt(14.0 / 3.0))
    assert result["rms_method"] == "sample-based"


def test_short_signal_name_does_not_match_substrings():
    with pytest.raises(ValueError, match="was not found"):
        calculate_signal_statistics(
            ["minimum", "points"],
            [np.array([1.0, 2.0]), np.array([3.0, 4.0])],
            "in",
        )


def test_transient_rms_rejects_non_finite_time_values():
    with pytest.raises(ValueError, match="time axis contains non-finite values"):
        calculate_signal_statistics(
            ["v(out)"],
            [np.array([1.0, 2.0, 3.0])],
            "v(out)",
            time_values=np.array([0.0, np.nan, 2.0]),
        )


def test_transient_rms_rejects_non_increasing_time_values():
    with pytest.raises(ValueError, match="strictly increasing transient time values"):
        calculate_signal_statistics(
            ["v(out)"],
            [np.array([1.0, 2.0, 3.0])],
            "v(out)",
            time_values=np.array([0.0, 1.0, 1.0]),
        )
