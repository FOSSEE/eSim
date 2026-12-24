"""Standard part values: the E series of IEC 60063.

Resistors, capacitors and inductors are sold in preferred values, a fixed
set of numbers per decade: 12 for E12, 24 for E24, 96 for E96.  A design
that calls for 31.83 kOhm has to be built from 30 k, 33 k or a combination,
so a search for buildable designs works on these values and nothing in
between.

E6, E12 and E24 are historical tables and are written out.  E48 and E96
follow a rule (the 3-significant-figure rounding of 10**(i/96)) and are
generated from it; a test compares the result with a reviewed table.
Values are composed in decimal, so 4.7 in the kilo decade is exactly the
float 4700.0.
"""
from decimal import Decimal
from typing import Dict, List, Sequence

import numpy as np

_E24 = ['1.0', '1.1', '1.2', '1.3', '1.5', '1.6', '1.8', '2.0', '2.2',
        '2.4', '2.7', '3.0', '3.3', '3.6', '3.9', '4.3', '4.7', '5.1',
        '5.6', '6.2', '6.8', '7.5', '8.2', '9.1']
_E96 = ['%.2f' % (round(10 ** (i / 96.0) * 100) / 100.0) for i in range(96)]

MANTISSAS: Dict[str, List[str]] = {
    'E6': _E24[::4], 'E12': _E24[::2], 'E24': list(_E24),
    'E48': _E96[::2], 'E96': list(_E96),
}

# Typical tolerance each series is sold in, as a fraction.
TYPICAL_TOLERANCE = {'E6': 0.20, 'E12': 0.10, 'E24': 0.05,
                     'E48': 0.02, 'E96': 0.01}


def series_names() -> List[str]:
    """The supported series, coarsest first."""
    return ['E6', 'E12', 'E24', 'E48', 'E96']


def series_values(series: str, low: float, high: float) -> np.ndarray:
    """Every value of ``series`` from ``low`` to ``high`` inclusive, sorted.

    ``low`` and ``high`` are in SI units (ohms, farads, henries).
    """
    try:
        mantissas = MANTISSAS[str(series).upper()]
    except KeyError:
        raise ValueError('unknown series %r; choose from %s' % (
            series, ', '.join(series_names())))
    if not (low > 0 and high >= low and np.isfinite(high)):
        raise ValueError('a value range needs 0 < low <= high, both '
                         'finite')
    first = int(np.floor(np.log10(low))) - 1
    last = int(np.ceil(np.log10(high))) + 1
    values = [float(Decimal(m).scaleb(decade))
              for decade in range(first, last + 1) for m in mantissas]
    edge = 1e-12
    kept = sorted(v for v in set(values)
                  if low * (1 - edge) <= v <= high * (1 + edge))
    if not kept:
        raise ValueError('series %s has no value from %g to %g' % (
            series, low, high))
    return np.array(kept)


def nearest_index(values: Sequence[float], target: float) -> int:
    """Index of the catalogue value closest to ``target`` as a ratio.

    Parts are compared by ratio, not difference: 220 is closer to 200
    than 180 is (a factor 1.100 against 1.111).  An exact tie goes to the
    lower value, so the result never depends on float noise.
    """
    if not (target > 0 and np.isfinite(target)):
        raise ValueError('a part value must be positive and finite, '
                         'not %g' % target)
    values = np.asarray(values, dtype=float)
    distance = np.abs(np.log(values) - np.log(target))
    best = distance.min()
    return int(np.flatnonzero(distance <= best * (1 + 1e-12) + 1e-15)[0])


def snap(series: str, target: float) -> float:
    """The value of ``series`` nearest to ``target`` (by ratio)."""
    values = series_values(series, target / 10.0, target * 10.0)
    return float(values[nearest_index(values, target)])
