"""Helpers for querying measurements from extracted simulation results."""

from typing import Sequence

import numpy as np


def list_available_signals(signal_names: Sequence[str]) -> list:
    """Return the non-empty signal names provided by DataExtraction."""
    return [str(name) for name in signal_names if str(name).strip()]


def calculate_signal_statistics(
    signal_names: Sequence[str],
    signal_arrays: Sequence[np.ndarray],
    requested_signal: str,
    time_values: Sequence[float] = None,
) -> dict:
    """Calculate deterministic statistics for one exactly matched signal.

    Args:
        signal_names: Signal names from DataExtraction.NBList.
        signal_arrays: Corresponding arrays from DataExtraction.y.
        requested_signal: The signal name requested by the caller.
        time_values: Optional time axis for time-weighted transient RMS.

    Returns:
        A dictionary containing the signal name, finite sample count,
        minimum, maximum, mean, RMS, and peak-to-peak value.

    Raises:
        ValueError: If the signal is missing or ambiguous, the inputs do
            not align, or no usable numerical samples are available.
    """
    query = str(requested_signal).strip()
    if not query:
        raise ValueError("Please provide a signal name.")

    if len(signal_names) != len(signal_arrays):
        raise ValueError(
            "Signal names and signal arrays have different lengths."
        )

    matches = [
        index
        for index, name in enumerate(signal_names)
        if str(name).strip().casefold() == query.casefold()
    ]

    if not matches:
        available = ", ".join(list_available_signals(signal_names))
        raise ValueError(
            f"Signal '{query}' was not found. Available signals: "
            f"{available or 'none'}"
        )

    if len(matches) > 1:
        raise ValueError(
            f"Signal name '{query}' is ambiguous because it occurs "
            "more than once."
        )

    signal_name = str(signal_names[matches[0]]).strip()

    values = np.asarray(signal_arrays[matches[0]])

    if np.iscomplexobj(values):
        raise ValueError(
            "Complex-valued signal data is not supported by this "
            "statistics helper."
        )

    try:
        values = values.astype(float, copy=False)
    except (TypeError, ValueError) as exc:
        raise ValueError(
            "Signal data must contain real numerical samples."
        ) from exc


    if values.ndim != 1:
        raise ValueError("Signal data must be a one-dimensional array.")

    values = values[np.isfinite(values)]
    if values.size == 0:
        raise ValueError(
            f"Signal '{signal_name}' has no usable numerical samples."
        )

    minimum = float(np.min(values))
    maximum = float(np.max(values))

    rms_method = "sample-based"
    rms = float(np.sqrt(np.mean(np.square(values))))

    if time_values is not None:
        times = np.asarray(time_values, dtype=float)

        if times.ndim != 1 or times.size != np.asarray(
            signal_arrays[matches[0]]
        ).size:
            raise ValueError(
                "The transient time axis and signal samples have different lengths."
            )

        if not np.all(np.isfinite(times)):
            raise ValueError("The transient time axis contains non-finite values.")

        if times.size < 2 or np.any(np.diff(times) <= 0):
            raise ValueError(
                "At least two strictly increasing transient time values are required."
            )

        original_values = np.asarray(
            signal_arrays[matches[0]], dtype=float
        )
        finite_mask = np.isfinite(original_values)
        if not np.all(finite_mask):
            raise ValueError("Time-weighted RMS requires all signal samples to be finite.")
        weighted_values = original_values[finite_mask]
        weighted_times = times[finite_mask]

        if weighted_values.size < 2:
            raise ValueError(
                "At least two finite transient samples are required for time-weighted RMS."
            )

        duration = float(weighted_times[-1] - weighted_times[0])
        if duration <= 0:
            raise ValueError(
                "The transient time axis must span a positive duration."
            )

        integrate = np.trapezoid if hasattr(np, "trapezoid") else np.trapz
        mean_square = float(
            integrate(np.square(weighted_values), x=weighted_times) / duration
        )
        rms = float(np.sqrt(max(mean_square, 0.0)))
        rms_method = "time-weighted"

    return {
        "signal": signal_name,
        "sample_count": int(values.size),
        "min": minimum,
        "max": maximum,
        "mean": float(np.mean(values)),
        "std": float(np.std(values)),
        "rms": rms,
        "rms_method": rms_method,
        "peak_to_peak": float(maximum - minimum),
    }
