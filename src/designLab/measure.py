"""Scalar measurements on a batch of responses, and specs built on them.

A response is a curve; a design decision needs a number.  A measurement
turns each row of a :class:`~designLab.engine.Batch` into one number (the
highest level in a band, the level at one frequency), and a spec compares
that number with a limit.

Measurements read the simulated grid and nothing else.  A band's edges must
be grid points, and a "maximum over a band" is the maximum over the points
simulated in it, which is how it is described wherever it is shown.  No
value is ever interpolated between simulated frequencies.

Margins are signed: positive means the spec is met with that much to
spare, negative means it is missed by that much.
"""
from dataclasses import dataclass
from typing import List, Optional, Sequence

import numpy as np

from .engine import Batch

_EDGE_RTOL = 1e-9
_KINDS = {
    'level_db': 'level at %s',
    'band_max_db': 'highest level, %s to %s',
    'band_min_db': 'lowest level, %s to %s',
    'band_ripple_db': 'spread of level, %s to %s',
}


def _hz(value: float) -> str:
    return '%g Hz' % value


def _on_grid(freq: np.ndarray, value: float) -> int:
    """Index of ``value`` on the grid, or a ValueError naming neighbours."""
    index = int(np.argmin(np.abs(freq - value)))
    # Close enough to be the same frequency: float round-off only, and
    # never as much as a quarter of the spacing to the next grid point.
    allowed = _EDGE_RTOL * abs(value)
    if len(freq) > 1:
        gaps = np.abs(np.diff(freq))
        nearby = gaps[max(0, index - 1):index + 1]
        nearby = nearby[nearby > 0]
        if nearby.size:
            allowed = min(allowed, 0.25 * float(nearby.min()))
    if abs(freq[index] - value) > allowed:
        raise ValueError(
            '%s is not one of the simulated frequencies; the nearest is '
            '%s. Choose a sweep that contains it.' % (
                _hz(value), _hz(freq[index])))
    return index


@dataclass(frozen=True)
class Measurement:
    """One number per build, read from the simulated response in dB."""

    kind: str
    low: float
    high: Optional[float] = None
    output: int = 0
    unit: str = 'dB'

    def __post_init__(self) -> None:
        if self.kind not in _KINDS:
            raise ValueError('unknown measurement %r' % self.kind)
        # A NaN compares false with everything, so it would be read as
        # the first frequency of the sweep without a word.
        if not np.all(np.isfinite(
                [self.low, self.low if self.high is None
                 else self.high])):
            raise ValueError('a frequency must be a finite number')
        if self.kind == 'level_db':
            if self.high is not None:
                raise ValueError('a level is read at one frequency')
        elif self.high is None or not self.high > self.low:
            raise ValueError('a band needs a low and a higher high edge')

    @property
    def label(self) -> str:
        """Plain-words description, for tables and axis labels."""
        if self.kind == 'level_db':
            return _KINDS[self.kind] % _hz(self.low)
        return _KINDS[self.kind] % (_hz(self.low), _hz(self.high))

    def __call__(self, batch: Batch) -> np.ndarray:
        """Return the measured value for every row; NaN where a row
        failed to simulate."""
        level = batch.magnitude_db(self.output)
        if self.kind == 'level_db':
            return level[:, _on_grid(batch.freq, self.low)]
        first = _on_grid(batch.freq, self.low)
        last = _on_grid(batch.freq, self.high)
        inside = (batch.freq >= batch.freq[first]) & (
            batch.freq <= batch.freq[last])
        band = level[:, inside]
        if self.kind == 'band_max_db':
            return band.max(axis=1)
        if self.kind == 'band_min_db':
            return band.min(axis=1)
        return band.max(axis=1) - band.min(axis=1)


def level_db(frequency: float, output: int = 0) -> Measurement:
    """The level at one simulated frequency."""
    return Measurement('level_db', frequency, None, output)


def band_max_db(low: float, high: float, output: int = 0) -> Measurement:
    """The highest simulated level between two grid frequencies."""
    return Measurement('band_max_db', low, high, output)


def band_min_db(low: float, high: float, output: int = 0) -> Measurement:
    """The lowest simulated level between two grid frequencies."""
    return Measurement('band_min_db', low, high, output)


def band_ripple_db(low: float, high: float, output: int = 0) -> Measurement:
    """Highest minus lowest simulated level between two frequencies."""
    return Measurement('band_ripple_db', low, high, output)


@dataclass(frozen=True)
class Spec:
    """A measurement, a comparison and a limit.

    ``scale`` is how much of the measurement counts as "one unit of
    concern".  It only matters when several specs are combined into one
    search objective, so that 1 dB of one spec and 1 dB of another weigh
    the same unless told otherwise.
    """

    name: str
    measurement: Measurement
    comparison: str           # '<=' or '>='
    limit: float
    scale: float = 1.0

    def __post_init__(self) -> None:
        if self.comparison not in ('<=', '>='):
            raise ValueError("a spec compares with '<=' or '>='")
        # No build could meet a NaN limit, and every build an infinite
        # one: either way the pass rate would mean nothing.
        if not np.isfinite(self.limit):
            raise ValueError('a spec limit must be a finite number')
        if not (self.scale > 0 and np.isfinite(self.scale)):
            raise ValueError('a spec scale must be positive and '
                             'finite')

    def margin(self, values: np.ndarray) -> np.ndarray:
        """Signed distance to the limit; positive means the spec is met."""
        if self.comparison == '>=':
            return values - self.limit
        return self.limit - values

    def describe(self) -> str:
        """One line a person can read: what must hold."""
        return '%s: %s %s %g %s' % (
            self.name, self.measurement.label, self.comparison,
            self.limit, self.measurement.unit)


@dataclass
class SpecResult:
    """Every spec applied to every row of a batch."""

    values: np.ndarray      # (n, specs) measured values
    margins: np.ndarray     # (n, specs) signed, positive = met
    scaled: np.ndarray      # (n, specs) margins divided by spec scale
    passed: np.ndarray      # (n,) every spec met
    known: np.ndarray       # (n,) the row simulated, so `passed` is real

    @property
    def worst_margin(self) -> np.ndarray:
        """Per row, the smallest scaled margin across specs."""
        return self.scaled.min(axis=1)


def apply_specs(batch: Batch, specs: Sequence[Spec]) -> SpecResult:
    """Measure every row against every spec.

    A row that failed to simulate has NaN values, is not ``known`` and
    does not count as passed.
    """
    specs = list(specs)
    if not specs:
        raise ValueError('at least one spec is needed')
    values = np.column_stack([spec.measurement(batch) for spec in specs])
    margins = np.column_stack(
        [spec.margin(values[:, k]) for k, spec in enumerate(specs)])
    scaled = margins / np.array([spec.scale for spec in specs])
    known = batch.ok & np.all(np.isfinite(values), axis=1)
    with np.errstate(invalid='ignore'):
        passed = known & np.all(margins >= 0, axis=1)
    return SpecResult(values=values, margins=margins, passed=passed,
                      known=known, scaled=scaled)


def frequencies_needed(specs: Sequence[Spec]) -> List[float]:
    """Every frequency the specs read, sorted: the sweep must hold them."""
    needed = set()
    for spec in specs:
        needed.add(spec.measurement.low)
        if spec.measurement.high is not None:
            needed.add(spec.measurement.high)
    return sorted(needed)
