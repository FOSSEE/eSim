"""Three questions asked of a circuit, answered with SciPy.

With a circuit available as a vectorised function (``Circuit.evaluate``),
three design questions become library calls:

* **Which standard parts meet the spec?**  ``select_components`` searches
  catalogue values directly with ``scipy.optimize.differential_evolution``
  (integer variables, one batch per generation).
* **How many builds will work?**  ``yield_analysis`` spreads builds over
  the part tolerances with scrambled Sobol' points (``scipy.stats.qmc``)
  and reports the share that meets every spec, with an interval.
* **Which part's tolerance matters?**  ``sensitivity`` apportions the
  build-to-build variation between the parts with
  ``scipy.stats.sobol_indices``.

Choices that are easy to get quietly wrong are made once, here:

* Sobol' points are not independent draws, so a binomial interval on their
  pass rate is not valid.  The interval comes from independent scrambled
  replicates instead.  It is approximate: with 16 replicates whose pass
  rates take only a few distinct values it can cover less often than it
  states, so it is never drawn narrower than three builds in the total.
* One failed simulation turns every Sobol index into zero without any
  warning, so sensitivity refuses to run on an incomplete set.
* A catalogue search is a heuristic.  Its result is reported as "a design
  that meets the spec", with the seed, never as "the best design".
* SciPy renamed its random-number keyword (``seed``, ``random_state``,
  ``rng``) between 1.11 and 1.15, and an integer means different streams
  under the old and the new name.  A ``numpy.random.Generator`` is passed
  under whichever name the installed SciPy has.
"""
import inspect
import logging
import threading
from dataclasses import dataclass
from typing import Callable, Dict, List, Optional, Sequence, Tuple, Union

import numpy as np

from .catalog import nearest_index
from .engine import Batch, Cancelled, Circuit, Sweep
from .measure import Measurement, Spec, SpecResult, apply_specs

logger = logging.getLogger(__name__)

Sweeps = Union[Sweep, Sequence[Sweep]]
_FAILED_COST = 1e12
# The walk that finishes a catalogue search: how many of the leading
# designs it steps away from each round, and for how many rounds.
_WALK_CENTRES = 6
_WALK_ROUNDS = 12
_WALK_WIDER = 2           # further rounds around designs that pass
_WALK_MOVES = 4096       # most designs simulated in one round


class AnalysisError(RuntimeError):
    """An analysis could not give an honest answer, and says why."""


def rng_keyword(function: Callable, generator: np.random.Generator
                ) -> Dict[str, np.random.Generator]:
    """Return ``{keyword: generator}`` for this SciPy's spelling."""
    parameters = inspect.signature(function).parameters
    for name in ('rng', 'seed', 'random_state'):
        if name in parameters:
            return {name: generator}
    return {}


def spawn_generators(seed: int, count: int) -> List[np.random.Generator]:
    """``count`` independent generators derived from one seed."""
    return [np.random.default_rng(child)
            for child in np.random.SeedSequence(seed).spawn(count)]


@dataclass(frozen=True)
class Tolerance:
    """How far a real part may sit from its label.

    ``fraction`` 0.05 is a 5 % part.  ``uniform`` puts a part anywhere in
    that range with equal chance.  ``normal`` is a bell curve cut off at
    the tolerance, with the tolerance at three standard deviations.
    """

    fraction: float
    distribution: str = 'uniform'

    def __post_init__(self) -> None:
        if not 0 <= self.fraction < 1:
            raise ValueError('a tolerance is a fraction from 0 to 1')
        if self.distribution not in ('uniform', 'normal'):
            raise ValueError("distribution is 'uniform' or 'normal'")


def _tolerances(items, count: int) -> List[Tolerance]:
    items = [item if isinstance(item, Tolerance) else Tolerance(float(item))
             for item in items]
    if len(items) != count:
        raise ValueError('one tolerance per varied part is needed '
                         '(%d parts, %d tolerances)' % (count, len(items)))
    return items


def spread(nominal: np.ndarray, tolerances: Sequence[Tolerance],
           unit: np.ndarray) -> np.ndarray:
    """Map points of the unit cube to part values within tolerance."""
    unit = np.clip(np.asarray(unit, dtype=float), 1e-12, 1 - 1e-12)
    values = np.empty_like(unit)
    for column, tolerance in enumerate(tolerances):
        if tolerance.distribution == 'uniform':
            offset = 2.0 * unit[:, column] - 1.0
        else:
            from scipy.stats import truncnorm
            offset = truncnorm.ppf(unit[:, column], -3.0, 3.0) / 3.0
        values[:, column] = nominal[column] * (
            1.0 + tolerance.fraction * offset)
    return values


def _power_of_two(count: int, what: str) -> int:
    exponent = int(round(np.log2(count))) if count > 0 else -1
    if exponent < 0 or 2 ** exponent != count:
        raise ValueError('%s must be a power of two (Sobol\' points are '
                         'balanced only then); got %d' % (what, count))
    return exponent


def _check_confidence(confidence: float) -> None:
    """Refuse 95 for 0.95: it would quietly give 0 to 100 %."""
    if not 0 < confidence < 1:
        raise ValueError('confidence is a share between 0 and 1, for '
                         'example 0.95')


def percent(share: float) -> str:
    """A share as a percentage to one decimal, or to as many as it
    takes not to call 2047 builds of 2048 "100.0", or one "0.0"."""
    for digits in range(1, 7):
        text = '%.*f' % (digits, 100 * share)
        if share in (0, 1) or float(text) not in (0.0, 100.0):
            break
    return text


def _t_interval(samples: np.ndarray, confidence: float
                ) -> Tuple[float, float]:
    """Mean and Student-t half-width over independent replicates."""
    from scipy.stats import t as student_t
    count = len(samples)
    mean = float(np.mean(samples))
    deviation = float(np.std(samples, ddof=1))
    half = float(student_t.ppf(0.5 + confidence / 2.0, count - 1)
                 * deviation / np.sqrt(count))
    return mean, half


# ---------------------------------------------------------------------------
#  How many builds will work?
# ---------------------------------------------------------------------------
@dataclass
class YieldResult:
    """The share of builds that meets every spec, and how sure we are."""

    pass_rate: float
    interval: Tuple[float, float]
    confidence: float
    method: str                  # 'replicates' or 'exact binomial'
    replicate_rates: np.ndarray  # pass rate of each independent replicate
    unit: np.ndarray             # (n, parts) the draws, in the unit cube
    values: np.ndarray           # (n, parts) the part values simulated
    batch: Batch
    specs: SpecResult
    builds: int
    unknown: int                 # builds that did not simulate
    seed: int

    def summary(self) -> str:
        """One sentence for a status line or a log."""
        text = '%s %% of %d builds pass (%.0f %% interval %s to ' \
               '%s %%, %s)' % (
                   percent(self.pass_rate), self.builds,
                   100 * self.confidence, percent(self.interval[0]),
                   percent(self.interval[1]), self.method)
        if self.unknown:
            text += '; %d builds did not simulate and count as failing' % (
                self.unknown)
        return text


def yield_analysis(circuit: Circuit, sweeps: Sweeps, specs: Sequence[Spec],
                   tolerances, nominal: Optional[Sequence[float]] = None,
                   replicates: int = 16, points: int = 128, seed: int = 0,
                   unit: Optional[np.ndarray] = None,
                   confidence: float = 0.95,
                   cancel: Optional[threading.Event] = None,
                   progress: Optional[Callable[[int, int], None]] = None,
                   **evaluate_options) -> YieldResult:
    """Estimate the share of builds that meets every spec.

    ``replicates`` independent scrambled Sobol' nets of ``points`` builds
    each are simulated.  The interval is Student-t over the replicate pass
    rates, an approximation (see the module notes), and never narrower
    than three builds in the total.  If no build passes, or every build
    does, the replicates carry no spread at all; the binomial bound for
    that many independent builds is then reported and named, as a
    reference (Sobol' points are not independent, so it is not exact).

    Pass ``unit`` (from an earlier result) to reuse the same draws, so two
    tolerance grades are compared on identical builds.
    """
    from scipy.stats import binomtest, qmc
    _check_confidence(confidence)
    nominal = np.asarray(circuit.nominal if nominal is None else nominal,
                         dtype=float)
    dimension = len(nominal)
    tolerances = _tolerances(tolerances, dimension)
    if replicates < 2:
        raise ValueError('at least two replicates are needed for an '
                         'interval')
    if unit is None:
        exponent = _power_of_two(points, 'points per replicate')
        if points < 2:
            raise ValueError('at least two points per replicate are '
                             'needed')
        nets = []
        for generator in spawn_generators(seed, replicates):
            sampler = qmc.Sobol(dimension, scramble=True,
                                **rng_keyword(qmc.Sobol, generator))
            nets.append(sampler.random_base2(exponent))
        unit = np.vstack(nets)
    else:
        unit = np.asarray(unit, dtype=float)
        if unit.shape[1] != dimension or len(unit) % replicates:
            raise ValueError('reused draws do not match this study')
        points = len(unit) // replicates
    values = spread(nominal, tolerances, unit)
    batch = circuit.evaluate(values, sweeps, cancel=cancel,
                             progress=progress, **evaluate_options)
    result = apply_specs(batch, specs)
    builds = len(values)
    rates = result.passed.reshape(replicates, points).mean(axis=1)
    mean, half = _t_interval(rates, confidence)
    passes = int(result.passed.sum())
    if 0 < passes < builds:
        # Replicate rates are multiples of 1/points.  When nearly all
        # replicates agree (or all do, as when every net splits a
        # one-part circuit exactly in half), their spread says little,
        # so the interval is kept at least as wide as three builds out
        # of the total.
        half = max(half, 3.0 / builds)
        interval = (max(0.0, mean - half), min(1.0, mean + half))
        method = 'replicates'
    else:
        exact = binomtest(int(result.passed.sum()), builds).proportion_ci(
            confidence_level=confidence, method='exact')
        interval = (float(exact.low), float(exact.high))
        method = 'exact binomial'
    return YieldResult(
        pass_rate=mean, interval=interval, confidence=confidence,
        method=method, replicate_rates=rates, unit=unit, values=values,
        batch=batch, specs=result, builds=builds,
        unknown=int((~result.known).sum()), seed=seed)


@dataclass
class GradeComparison:
    """Pass rates of several tolerance grades on the same builds."""

    results: Dict[str, YieldResult]
    baseline: str
    # label -> (change in pass rate against the baseline, (low, high))
    changes: Dict[str, Tuple[float, Tuple[float, float]]]


def compare_grades(circuit: Circuit, sweeps: Sweeps, specs: Sequence[Spec],
                   grades: Dict[str, Sequence], **options
                   ) -> GradeComparison:
    """Compare tolerance grades on identical draws.

    Every grade is simulated on the same points of the unit cube, so the
    difference between two grades is not blurred by sampling: a build
    that sat at +80 % of its tolerance in one grade sits at +80 % in the
    other.  The first grade is the baseline.
    """
    labels = list(grades)
    if len(labels) < 2:
        raise ValueError('at least two grades are needed to compare')
    confidence = options.get('confidence', 0.95)
    results: Dict[str, YieldResult] = {}
    unit = options.pop('unit', None)
    for label in labels:
        results[label] = yield_analysis(
            circuit, sweeps, specs, grades[label], unit=unit, **options)
        unit = results[label].unit
    baseline = results[labels[0]]
    changes = {}
    for label in labels[1:]:
        difference = results[label].replicate_rates \
            - baseline.replicate_rates
        mean, half = _t_interval(difference, confidence)
        # A change smaller than three builds in the total is not
        # resolved by this many builds, whatever the replicates say.
        half = max(half, 3.0 / baseline.builds)
        changes[label] = (mean, (max(-1.0, mean - half),
                                 min(1.0, mean + half)))
    return GradeComparison(results=results, baseline=labels[0],
                           changes=changes)


# ---------------------------------------------------------------------------
#  Which part's tolerance matters?
# ---------------------------------------------------------------------------
@dataclass
class SensitivityResult:
    """Each part's share of the build-to-build variation."""

    names: List[str]
    # Share of the variation that would go if this part alone were
    # exact (first order), and that share plus the part's combinations
    # with the others (total order).  Totals can sum to more than one;
    # a first-order estimate can come out slightly negative.
    first_order: np.ndarray
    total_order: np.ndarray
    first_interval: np.ndarray    # (parts, 2)
    total_interval: np.ndarray    # (parts, 2)
    confidence: float
    samples: int
    evaluations: int
    variance: float
    widest_interval: float
    # 'converged', 'leader clear', 'leaders tied' or 'under-sampled'
    verdict: str
    nominal_value: float
    one_at_a_time: np.ndarray     # (parts, 2) value at -tol and +tol
    seed: int

    def ranking(self) -> List[int]:
        """Part indices, most influential (total order) first."""
        return [int(k) for k in np.argsort(-self.total_order)]


def _sobol_estimates(f_a: np.ndarray, f_b: np.ndarray, f_ab: np.ndarray
                     ) -> Tuple[np.ndarray, np.ndarray]:
    """Saltelli (2010) estimators, as ``scipy.stats.sobol_indices`` uses.

    Works on the last axis, so a stack of resamples is handled at once.
    ``f_ab`` has the part axis second to last.
    """
    centre = np.mean(np.concatenate([f_a, f_b], axis=-1), axis=-1,
                     keepdims=True)
    a, b = f_a - centre, f_b - centre
    ab = f_ab - centre[..., None, :]
    variance = np.var(np.concatenate([a, b], axis=-1), axis=-1)
    first = np.mean(b[..., None, :] * (ab - a[..., None, :]), axis=-1)
    total = 0.5 * np.mean((a[..., None, :] - ab) ** 2, axis=-1)
    # A resample that happens to hold no variation divides by zero; the
    # caller counts those rather than letting them pass as numbers.
    with np.errstate(divide='ignore', invalid='ignore'):
        return first / variance[..., None], total / variance[..., None]


def sensitivity(circuit: Circuit, sweeps: Sweeps, measurement: Measurement,
                tolerances, nominal: Optional[Sequence[float]] = None,
                samples: int = 512, seed: int = 0, resamples: int = 999,
                confidence: float = 0.95,
                cancel: Optional[threading.Event] = None,
                progress: Optional[Callable[[int, int], None]] = None,
                **evaluate_options) -> SensitivityResult:
    """Apportion the variation of ``measurement`` between the parts.

    ``samples * (parts + 2)`` builds are simulated, in the arrangement
    ``scipy.stats.sobol_indices`` needs, and handed to it already
    evaluated.  Intervals come from resampling those builds with a seeded
    generator; they ignore the structure of the Sobol' sample and are
    approximate, and on the wide side: they treat the builds as
    independent draws, which overstates the error of a Sobol' sample.

    The verdict says what the sample supports.  ``leader clear`` needs
    the leading part's interval to sit apart from the runner-up's;
    overlapping leaders are ``leaders tied`` however narrow the
    intervals, because width alone does not establish an order.  A
    sample can also miss a narrow feature altogether (a part that only
    matters in a sliver of its tolerance); the one-at-a-time values are
    returned beside the shares as a cross-check.

    The indices describe the tolerances given, so a wider tolerance
    weighs more.  Parts are assumed to vary independently.
    """
    from scipy.stats import qmc, sobol_indices
    _check_confidence(confidence)
    nominal = np.asarray(circuit.nominal if nominal is None else nominal,
                         dtype=float)
    dimension = len(nominal)
    tolerances = _tolerances(tolerances, dimension)
    exponent = _power_of_two(samples, 'samples')
    if samples < 16:
        raise ValueError('at least 16 samples are needed; fewer cannot '
                         'tell the parts apart')
    sample_rng, resample_rng = spawn_generators(seed, 2)
    sampler = qmc.Sobol(2 * dimension, scramble=True,
                        **rng_keyword(qmc.Sobol, sample_rng))
    base = sampler.random_base2(exponent)
    unit_a, unit_b = base[:, :dimension], base[:, dimension:]
    blocks = [unit_a, unit_b]
    for column in range(dimension):
        mixed = unit_a.copy()
        mixed[:, column] = unit_b[:, column]
        blocks.append(mixed)
    values = spread(nominal, tolerances, np.vstack(blocks))
    # One part at a time, at each end of its tolerance, for comparison.
    probes = np.tile(nominal, (1 + 2 * dimension, 1))
    for column, tolerance in enumerate(tolerances):
        probes[1 + 2 * column, column] *= 1 - tolerance.fraction
        probes[2 + 2 * column, column] *= 1 + tolerance.fraction
    batch = circuit.evaluate(np.vstack([values, probes]), sweeps,
                             cancel=cancel, progress=progress,
                             **evaluate_options)
    measured = measurement(batch)
    main, extra = measured[:len(values)], measured[len(values):]
    missing = int((~np.isfinite(main)).sum())
    if missing:
        raise AnalysisError(
            '%d of %d builds did not simulate. Sensitivity needs every '
            'build: a single gap would silently turn all shares into '
            'zero.' % (missing, len(main)))
    f_a, f_b = main[:samples], main[samples:2 * samples]
    f_ab = main[2 * samples:].reshape(dimension, samples)
    both = np.concatenate([f_a, f_b])
    variance = float(np.var(both))
    # Round-off alone gives a variance of about 1e-29; that is not a
    # measurement that varies.
    if not np.ptp(both) > 1e-9 * max(1.0, float(np.abs(both).max())):
        raise AnalysisError('the measurement does not change when the '
                            'parts vary, so there is nothing to apportion')
    degenerate = 0
    if dimension == 1:
        # One varied part owns all of the variation; nothing to estimate.
        first = total = np.ones(1)
        first_interval = total_interval = np.ones((1, 2))
    else:
        # Copies: SciPy before 1.15 centres these arrays in place.
        indices = sobol_indices(
            func={'f_A': f_a[None, :].copy(), 'f_B': f_b[None, :].copy(),
                  'f_AB': f_ab[:, None, :].copy()}, n=samples)
        first = np.asarray(indices.first_order, dtype=float).reshape(-1)
        total = np.asarray(indices.total_order, dtype=float).reshape(-1)
        picks = resample_rng.integers(0, samples,
                                      size=(resamples, samples))
        boot_first, boot_total = _sobol_estimates(
            f_a[picks], f_b[picks], np.moveaxis(f_ab[:, picks], 0, 1))
        tail = 100 * (1 - confidence) / 2.0
        first_interval = np.nanpercentile(
            boot_first, [tail, 100 - tail], axis=0).T
        total_interval = np.nanpercentile(
            boot_total, [tail, 100 - tail], axis=0).T
        if not (np.all(np.isfinite(first_interval))
                and np.all(np.isfinite(total_interval))):
            raise AnalysisError('the shares could not be resampled; the '
                                'measurement barely varies')
        # Resamples with no variation at all mean the variation in the
        # sample hangs on very few builds: nothing may be concluded.
        degenerate = int((~np.isfinite(boot_total).all(axis=1)).sum())
    widest = float((total_interval[:, 1] - total_interval[:, 0]).max())
    order = np.argsort(-total)
    separated = (dimension < 2 or
                 total_interval[order[0], 0] > total_interval[order[1], 1])
    if degenerate or (widest > 0.15 and not separated):
        verdict = 'under-sampled'
    elif not separated:
        verdict = 'leaders tied'
    elif widest <= 0.05:
        verdict = 'converged'
    else:
        verdict = 'leader clear'
    return SensitivityResult(
        names=list(circuit.names), first_order=first, total_order=total,
        first_interval=first_interval, total_interval=total_interval,
        confidence=confidence, samples=samples,
        evaluations=len(values) + len(probes),
        variance=variance, widest_interval=widest, verdict=verdict,
        nominal_value=float(extra[0]),
        one_at_a_time=extra[1:].reshape(dimension, 2), seed=seed)


# ---------------------------------------------------------------------------
#  Which standard parts meet the spec?
# ---------------------------------------------------------------------------
@dataclass
class Candidate:
    """One buildable design: a catalogue value for every varied part."""

    indices: Tuple[int, ...]
    values: np.ndarray
    cost: float
    measured: np.ndarray     # value of each spec's measurement
    margins: np.ndarray      # signed, positive = spec met
    passes: bool
    simulated: bool = True   # False: the simulator gave no result


@dataclass
class SelectionResult:
    """The outcome of a catalogue search."""

    names: List[str]
    candidates: List[Candidate]   # distinct designs, best first
    rounded: Candidate            # each part rounded to its nearest value
    simulated: int                # distinct designs actually simulated
    requested: int                # designs the optimiser asked for
    passing: List[Candidate]      # every distinct design found that passes
    combinations: float           # size of the catalogue search space
    seed: int
    # The best design simulated again the plain way, on its own.
    # ``check_error_db`` is the largest difference between what the
    # search measured for it (in a batch, among other designs) and what
    # the plain run measures; ``check_passes`` is the plain run's
    # verdict.  Both are None if the plain run could not be made.
    check_error_db: Optional[float]
    check_passes: Optional[bool] = None

    @property
    def check_agrees(self) -> Optional[bool]:
        """True when the plain run confirms the search's verdict."""
        if self.check_passes is None:
            return None
        return self.check_passes == self.best.passes

    @property
    def best(self) -> Candidate:
        """The leading design: lowest cost among those simulated."""
        return self.candidates[0]

    def summary(self) -> str:
        """An honest one-liner: what was found, and how."""
        best = self.best
        found = ('meets every spec' if best.passes
                 else 'comes closest but misses a spec')
        text = ('A buildable design that %s (heuristic search, seed %d, '
                '%d of %.3g combinations simulated; not a proof of the '
                'best possible).' % (found, self.seed, self.simulated,
                                     self.combinations))
        if self.check_agrees is None:
            text += ' It could not be re-checked with a plain run.'
        elif not self.check_agrees:
            text += (' Warning: a plain run of this design gives the '
                     'opposite verdict.')
        return text


def _cost(result: SpecResult) -> np.ndarray:
    """One number per design, lower is better, never flat.

    Meeting every spec scores minus the smallest margin, so more headroom
    is better.  Missing a spec adds a penalty that grows with the miss, so
    the search always has a slope to follow.  A design that did not
    simulate scores worst.
    """
    scaled = np.where(result.known[:, None], result.scaled, 0.0)
    miss = np.clip(-scaled, 0.0, None)
    cost = ((miss ** 2).sum(axis=1) + 10.0 * miss.sum(axis=1)
            - scaled.min(axis=1))
    # However badly a simulated design misses, it must still rank ahead
    # of one that could not be simulated at all.
    cost = np.clip(cost, -_FAILED_COST / 10.0, _FAILED_COST / 10.0)
    return np.where(result.known, cost, _FAILED_COST)


def select_components(circuit: Circuit, sweeps: Sweeps,
                      specs: Sequence[Spec],
                      catalogues: Sequence[Sequence[float]],
                      nominal: Optional[Sequence[float]] = None,
                      seed: int = 0, population: int = 15,
                      generations: int = 60, keep: int = 5,
                      restarts: int = 1,
                      cancel: Optional[threading.Event] = None,
                      progress: Optional[Callable[[int, int], None]] = None,
                      walk_moves: int = _WALK_MOVES,
                      **evaluate_options) -> SelectionResult:
    """Search catalogue values for a design that meets the specs.

    ``catalogues`` holds, for every varied part, the values it may take
    (for example ``series_values('E24', 1e3, 1e6)``).  The search runs
    ``differential_evolution`` on the catalogue indices, starting from
    each part rounded to its nearest value, then tries every one-step
    neighbour of the leading designs, then re-simulates the winner the
    plain way as a check.

    ``restarts`` repeats the search from independent random starts and
    pools everything found.  Different starts settle on different
    designs, so more of them gives ``rank_by_pass_rate`` a wider choice.

    ``walk_moves`` caps the designs simulated in one round of the
    closing walk; give a small number for a circuit that is slow to
    simulate.
    """
    from scipy.optimize import differential_evolution
    nominal = np.asarray(circuit.nominal if nominal is None else nominal,
                         dtype=float)
    tables = [np.asarray(table, dtype=float) for table in catalogues]
    dimension = len(nominal)
    if len(tables) != dimension:
        raise ValueError('one catalogue per varied part is needed')
    if any(len(table) == 0 for table in tables):
        raise ValueError('every catalogue needs at least one value')
    if keep < 1:
        raise ValueError('keep must be at least 1')
    sizes = np.array([len(table) for table in tables])
    cache: Dict[Tuple[int, ...], Candidate] = {}
    requested = [0]

    def decode(indices: np.ndarray) -> np.ndarray:
        return np.column_stack(
            [tables[k][indices[:, k]] for k in range(dimension)])

    def simulate(indices: np.ndarray) -> np.ndarray:
        """Cost of each index row; new designs are simulated once."""
        indices = np.clip(np.rint(indices).astype(int), 0, sizes - 1)
        keys = [tuple(int(i) for i in row) for row in indices]
        requested[0] += len(keys)
        fresh = [key for key in dict.fromkeys(keys) if key not in cache]
        if fresh:
            values = decode(np.array(fresh))
            result = apply_specs(
                circuit.evaluate(values, sweeps, cancel=cancel,
                                 **evaluate_options), specs)
            costs = _cost(result)
            for row, key in enumerate(fresh):
                cache[key] = Candidate(
                    indices=key, values=values[row], cost=float(costs[row]),
                    measured=result.values[row], margins=result.margins[row],
                    passes=bool(result.passed[row]),
                    simulated=bool(result.known[row]))
        return np.array([cache[key].cost for key in keys])

    start = np.array([nearest_index(tables[k], nominal[k])
                      for k in range(dimension)])
    simulate(start[None, :])
    generation = [0]

    budget = generations * max(1, restarts)
    # Progress counts the generations and then the rounds of the walk,
    # so the bar is not full while work is still going on.
    total = budget + _WALK_ROUNDS + _WALK_WIDER

    def advance(done: int) -> None:
        if progress is not None:
            progress(min(done, total), total)

    def stopped() -> bool:
        return bool(cancel is not None and cancel.is_set())

    def callback(_xk, convergence=0.0):
        generation[0] += 1
        advance(min(generation[0], budget))
        return stopped()

    searchable = bool(np.any(sizes > 1))
    for attempt, generator in enumerate(
            spawn_generators(seed, max(1, restarts) if searchable else 0)):
        options = rng_keyword(differential_evolution, generator)
        if attempt == 0:
            options['x0'] = start     # the rounded design, once
        differential_evolution(
            lambda x: simulate(np.atleast_2d(x.T)),
            bounds=[(0, int(size) - 1) for size in sizes],
            integrality=np.ones(dimension, dtype=bool), vectorized=True,
            updating='deferred', polish=False, init='sobol',
            popsize=population, maxiter=generations, tol=0.01,
            callback=callback, **options)
        if stopped():
            raise Cancelled()

    steps = [(k, step) for k in range(dimension) for step in (-1, 1)]
    # With many parts the double steps multiply; keep a round to a size
    # that still finishes, at the price of fewer centres or single steps.
    doubles = 2 * dimension * (dimension - 1) + 2 * dimension <= walk_moves
    per_centre = (2 * dimension * (dimension - 1) + 2 * dimension
                  if doubles else 2 * dimension)
    most_centres = max(1, min(_WALK_CENTRES, walk_moves // per_centre))

    def moves_around(centres) -> List[List[int]]:
        """Every single and double catalogue step away from the centres."""
        moves = []
        for centre in centres[:most_centres]:
            for first, (k1, step1) in enumerate(steps):
                one = list(centre.indices)
                one[k1] += step1
                if not 0 <= one[k1] < sizes[k1]:
                    continue
                moves.append(one)
                for k2, step2 in (steps[first + 1:] if doubles else ()):
                    two = list(one)
                    two[k2] += step2
                    if k2 != k1 and 0 <= two[k2] < sizes[k2]:
                        moves.append(two)
        return moves

    # A population search stops a step or two short, and on a circuit
    # whose parts must agree with each other (a notch needs its Rs and Cs
    # in ratio) no single step helps: two parts have to move together.
    # So walk on from the leaders by single and double steps until that
    # stops paying.  One round is one batch of simulations.
    explored = set()
    for round_number in range(_WALK_ROUNDS):
        if stopped():
            raise Cancelled()
        advance(budget + round_number)
        ordered = sorted(cache.values(), key=lambda c: c.cost)
        leaders_before = {c.indices for c in ordered[:_WALK_CENTRES]}
        centres = [c for c in ordered
                   if c.simulated and c.indices not in explored
                   ][:most_centres]
        moves = moves_around(centres)
        explored.update(centre.indices for centre in centres)
        if not moves:             # every catalogue holds a single value
            break
        simulate(np.array(moves))
        # Go on while the leading group changes: the best design may be
        # at rest while a runner-up is still climbing past it.
        ordered = sorted(cache.values(), key=lambda c: c.cost)
        if {c.indices for c in ordered[:_WALK_CENTRES]} == leaders_before:
            break

    # Then widen the choice: around designs that pass, look for more that
    # pass.  They cluster, and the ones whose builds pass most often are
    # rarely the ones with the best exact-value figure.
    for round_number in range(_WALK_WIDER):
        if stopped():
            raise Cancelled()
        advance(budget + _WALK_ROUNDS + round_number)
        centres = [c for c in sorted(cache.values(), key=lambda c: c.cost)
                   if c.passes and c.indices not in explored
                   ][:most_centres]
        moves = moves_around(centres)
        explored.update(centre.indices for centre in centres)
        if not moves:
            break
        simulate(np.array(moves))

    usable = [c for c in cache.values() if c.simulated]
    if not usable:
        raise AnalysisError('none of the %d designs tried could be '
                            'simulated' % len(cache))
    ranked = sorted(usable, key=lambda c: c.cost)[:keep]
    best = ranked[0]
    if stopped():
        raise Cancelled()
    # Re-simulate the winner on its own, unwrapped, and compare with what
    # the search measured for it inside a batch of other designs.
    check_error = check_passes = None
    try:
        plain = circuit.verify(best.values, sweeps)
        grid = [sweeps] if isinstance(sweeps, Sweep) else list(sweeps)
        alone = Batch(
            freq=np.concatenate([sweep.grid() for sweep in grid]),
            response=np.asarray(plain)[None, ...],
            ok=np.array([bool(np.all(np.isfinite(plain)))]),
            outputs=list(getattr(circuit, 'outputs', ['out'])))
        recheck = apply_specs(alone, specs)
        if recheck.known[0]:
            check_error = float(np.max(np.abs(
                recheck.values[0] - best.measured)))
            check_passes = bool(recheck.passed[0])
    except Cancelled:
        raise
    except Exception as exc:        # the check must not lose the result
        logger.warning('plain-run check failed: %s', exc)
    if stopped():                   # asked to stop during the check
        raise Cancelled()
    advance(total)
    return SelectionResult(
        names=list(circuit.names), candidates=ranked,
        rounded=cache[tuple(int(i) for i in start)],
        simulated=len(usable), requested=requested[0],
        passing=sorted((c for c in usable if c.passes),
                       key=lambda c: c.cost),
        combinations=float(np.prod(sizes.astype(float))), seed=seed,
        check_error_db=check_error, check_passes=check_passes)


def rank_by_pass_rate(circuit: Circuit, sweeps: Sweeps,
                      specs: Sequence[Spec],
                      candidates: Sequence[Candidate], tolerances,
                      replicates: int = 8, points: int = 32, seed: int = 0,
                      cancel: Optional[threading.Event] = None,
                      **evaluate_options
                      ) -> List[Tuple[Candidate, float]]:
    """Order designs by how many of their builds meet the specs.

    A design that meets the spec with exact parts may sit at the edge of
    it, and then most real builds fall off.  This simulates the same
    ``replicates * points`` tolerance draws around every candidate, in one
    batch, and returns ``(candidate, pass rate)`` pairs, best first.

    The rates are a screen for choosing between designs.  They share
    their draws, so they are fair to compare, but the winner's rate is
    optimistic for having been picked: quote the pass rate from a fresh
    ``yield_analysis`` of the chosen design.
    """
    from scipy.stats import qmc
    candidates = list(candidates)
    if not candidates:
        return []
    dimension = len(candidates[0].values)
    tolerances = _tolerances(tolerances, dimension)
    exponent = _power_of_two(points, 'points per replicate')
    nets = []
    for generator in spawn_generators(seed, replicates):
        sampler = qmc.Sobol(dimension, scramble=True,
                            **rng_keyword(qmc.Sobol, generator))
        nets.append(sampler.random_base2(exponent))
    unit = np.vstack(nets)
    values = np.vstack([spread(np.asarray(c.values, dtype=float),
                               tolerances, unit) for c in candidates])
    result = apply_specs(
        circuit.evaluate(values, sweeps, cancel=cancel, **evaluate_options),
        specs)
    rates = result.passed.reshape(len(candidates), len(unit)).mean(axis=1)
    order = sorted(range(len(candidates)),
                   key=lambda k: (-rates[k], candidates[k].cost))
    return [(candidates[k], float(rates[k])) for k in order]
