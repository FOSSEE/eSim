"""The three analyses against answers known in closed form.

Most tests here use a stand-in circuit whose response is a formula, so
they run without a simulator, in milliseconds, and can inject failures a
real simulator would rarely produce on demand.  One test at the end runs
the whole chain on Ngspice.
"""
import threading

import numpy as np
import pytest

from designLab import analyses
from designLab.analyses import (AnalysisError, Tolerance, compare_grades,
                                rank_by_pass_rate, rng_keyword,
                                select_components, sensitivity,
                                spawn_generators, spread, yield_analysis)
from designLab.catalog import series_values
from designLab.engine import Batch, Cancelled, Circuit, Sweep
from designLab.measure import Spec, level_db


class FormulaCircuit:
    """A circuit whose level in dB is ``formula(values)``, at any sweep."""

    def __init__(self, formula, nominal, names=None, fail_rows=()):
        self.formula = formula
        self.nominal = np.asarray(nominal, dtype=float)
        self.names = list(names or ["p%d" % k
                                    for k in range(len(self.nominal))])
        self.fail_rows = set(fail_rows)
        self.calls = 0
        self.rows = 0

    def evaluate(self, values, sweeps, cancel=None, progress=None, **_):
        if cancel is not None and cancel.is_set():
            raise Cancelled()
        values = np.atleast_2d(np.asarray(values, dtype=float))
        sweeps = [sweeps] if isinstance(sweeps, Sweep) else list(sweeps)
        freq = np.concatenate([s.grid() for s in sweeps])
        level = np.asarray(self.formula(values), dtype=float)
        response = np.repeat(
            (10.0 ** (level / 20.0)).astype(complex)[:, None, None],
            len(freq), axis=2)
        for row in self.fail_rows:
            if row < len(values):
                response[row] = np.nan
        self.calls += 1
        self.rows += len(values)
        ok = np.all(np.isfinite(response), axis=(1, 2))
        return Batch(freq=freq, response=response, ok=ok, outputs=["out"])

    def verify(self, values, sweeps):
        return self.evaluate(values, sweeps).response[0]


_AT = Sweep.point(1.0)
_LEVEL = level_db(1.0)


# -- helpers ------------------------------------------------------------
def test_rng_keyword_follows_the_installed_spelling():
    generator = np.random.default_rng(0)

    def new(a, rng=None):
        return rng

    def old(a, seed=None):
        return seed

    def older(a, random_state=None):
        return random_state

    def none(a):
        return a
    assert rng_keyword(new, generator) == {"rng": generator}
    assert rng_keyword(old, generator) == {"seed": generator}
    assert rng_keyword(older, generator) == {"random_state": generator}
    assert rng_keyword(none, generator) == {}


def test_spawned_generators_are_independent_and_repeatable():
    first = [g.random() for g in spawn_generators(7, 3)]
    again = [g.random() for g in spawn_generators(7, 3)]
    assert first == again
    assert len(set(first)) == 3
    assert first != [g.random() for g in spawn_generators(8, 3)]


def test_spread_stays_inside_the_tolerance():
    unit = np.random.default_rng(0).random((4000, 2))
    values = spread(np.array([1000.0, 1e-6]),
                    [Tolerance(0.05), Tolerance(0.10, "normal")], unit)
    assert values[:, 0].min() >= 950.0 and values[:, 0].max() <= 1050.0
    assert values[:, 1].min() >= 0.9e-6 and values[:, 1].max() <= 1.1e-6
    # Uniform fills the range evenly; the bell curve crowds the middle.
    assert np.std(values[:, 0] / 1000.0) == pytest.approx(
        0.05 / np.sqrt(3), rel=0.05)
    assert np.std(values[:, 1] / 1e-6) < 0.10 / np.sqrt(3) * 0.7


def test_tolerance_is_checked():
    with pytest.raises(ValueError):
        Tolerance(1.5)
    with pytest.raises(ValueError):
        Tolerance(0.05, "triangular")


# -- pass rate ----------------------------------------------------------
def _product_circuit():
    """Level = 100 * (x*y - 1): passes when the product is at most 1."""
    return FormulaCircuit(lambda v: 100.0 * (v[:, 0] * v[:, 1] - 1.0),
                          nominal=[1.0, 1.0])


def _product_truth(tol_x, tol_y, limit=1.0, grid=4001):
    """P(XY <= limit) for independent uniform X, Y, by integration."""
    x = np.linspace(1 - tol_x, 1 + tol_x, grid)
    y_limit = np.clip((limit / x - (1 - tol_y)) / (2 * tol_y), 0.0, 1.0)
    trapezoid = getattr(np, "trapezoid", None) or np.trapz   # NumPy < 2
    return float(trapezoid(y_limit, x) / (2 * tol_x))


def test_pass_rate_matches_the_integral():
    spec = [Spec("product", _LEVEL, "<=", 0.5)]      # x*y <= 1.005
    truth = _product_truth(0.05, 0.10, limit=1.005)
    result = yield_analysis(_product_circuit(), _AT, spec, [0.05, 0.10],
                            replicates=16, points=256, seed=1)
    assert result.method == "replicates"
    assert result.builds == 16 * 256 and result.unknown == 0
    assert result.interval[0] <= truth <= result.interval[1]
    assert abs(result.pass_rate - truth) < 0.01
    assert result.interval[1] - result.interval[0] < 0.03
    assert "builds pass" in result.summary()


def test_interval_covers_the_truth_about_as_often_as_it_claims():
    spec = [Spec("product", _LEVEL, "<=", 0.5)]
    truth = _product_truth(0.05, 0.10, limit=1.005)
    hits = 0
    for seed in range(40):
        result = yield_analysis(_product_circuit(), _AT, spec, [0.05, 0.10],
                                replicates=16, points=64, seed=seed)
        hits += result.interval[0] <= truth <= result.interval[1]
    assert hits >= 33          # 95 % nominal; 40 trials leave slack


def test_all_pass_falls_back_to_the_exact_binomial_bound():
    spec = [Spec("product", _LEVEL, "<=", 1e6)]
    result = yield_analysis(_product_circuit(), _AT, spec, [0.05, 0.10],
                            replicates=16, points=64)
    assert result.pass_rate == 1.0
    assert result.method == "exact binomial"
    assert result.interval[1] == 1.0
    assert 0.99 < result.interval[0] < 1.0     # 0 failures in 1,024


def test_same_seed_same_answer_and_reused_draws_are_identical():
    spec = [Spec("product", _LEVEL, "<=", 0.5)]
    one = yield_analysis(_product_circuit(), _AT, spec, [0.05, 0.10], seed=3)
    two = yield_analysis(_product_circuit(), _AT, spec, [0.05, 0.10], seed=3)
    other = yield_analysis(_product_circuit(), _AT, spec, [0.05, 0.10],
                           seed=4)
    np.testing.assert_array_equal(one.values, two.values)
    assert one.pass_rate == two.pass_rate
    assert not np.array_equal(one.values, other.values)
    reused = yield_analysis(_product_circuit(), _AT, spec, [0.05, 0.10],
                            unit=one.unit)
    np.testing.assert_array_equal(reused.values, one.values)


def test_builds_that_do_not_simulate_count_as_failing_and_are_reported():
    spec = [Spec("product", _LEVEL, "<=", 1e6)]
    circuit = _product_circuit()
    circuit.fail_rows = {0, 5, 700}
    result = yield_analysis(circuit, _AT, spec, [0.05, 0.10],
                            replicates=16, points=64)
    assert result.unknown == 3
    assert result.pass_rate == pytest.approx(1 - 3 / 1024)
    assert "did not simulate" in result.summary()


def test_interval_holds_up_when_replicates_nearly_all_agree():
    """Found by review.  Level = x, x uniform on [0.5, 1.5], pass when
    x <= 1.00153125: every 128-point net has 64 passes, plus one more
    about one time in five.  Sixteen such rates barely vary, and a bare
    t-interval then covered the true rate (0.50153125) only 87 % of the
    time.  With the floor of three builds it must reach its 95 %."""
    circuit = FormulaCircuit(lambda v: v[:, 0], nominal=[1.0])
    spec = [Spec("limit", _LEVEL, "<=", 1.00153125)]
    truth = 0.50153125
    hits = 0
    for seed in range(200):
        result = yield_analysis(circuit, _AT, spec, [0.5], seed=seed)
        hits += result.interval[0] <= truth <= result.interval[1]
        low, high = result.interval
        assert high - low >= 2 * 3.0 / result.builds - 1e-12
    assert hits >= 190


def test_a_change_too_small_to_resolve_is_not_reported_as_exactly_zero():
    circuit = FormulaCircuit(lambda v: v[:, 0], nominal=[1.0])
    spec = [Spec("limit", _LEVEL, "<=", 1.003)]
    comparison = compare_grades(circuit, _AT, spec,
                                {"50 %": [0.50], "49 %": [0.49]}, seed=0)
    _change, (low, high) = comparison.changes["49 %"]
    assert high - low > 0


def test_yield_input_checks():
    spec = [Spec("product", _LEVEL, "<=", 0.5)]
    with pytest.raises(ValueError, match="power of two"):
        yield_analysis(_product_circuit(), _AT, spec, [0.05, 0.10],
                       points=100)
    with pytest.raises(ValueError, match="one tolerance per"):
        yield_analysis(_product_circuit(), _AT, spec, [0.05])
    with pytest.raises(ValueError, match="two replicates"):
        yield_analysis(_product_circuit(), _AT, spec, [0.05, 0.10],
                       replicates=1)


def test_grades_are_compared_on_the_same_builds():
    # |x*y - 1| <= 0.06: x at 5 % alone always fits, y at 10 % does not.
    spec = [Spec("product", _LEVEL, "<=", 6.0),
            Spec("product low", _LEVEL, ">=", -6.0)]
    comparison = compare_grades(
        _product_circuit(), _AT, spec,
        {"loose": [0.05, 0.10], "tight y": [0.05, 0.01],
         "tight x": [0.005, 0.10]}, seed=2)
    assert comparison.baseline == "loose"
    loose = comparison.results["loose"]
    np.testing.assert_array_equal(comparison.results["tight y"].unit,
                                  loose.unit)
    gain_y, (low_y, _high_y) = comparison.changes["tight y"]
    gain_x, _ = comparison.changes["tight x"]
    # y carries the wide tolerance, so tightening it is what helps.
    assert gain_y > 0.3 and low_y > 0.25
    assert gain_x < 0.1


# -- sensitivity --------------------------------------------------------
def test_additive_case_matches_the_variance_split():
    """Level = a*x + b*y: each share is its own variance over the sum."""
    circuit = FormulaCircuit(lambda v: 3.0 * v[:, 0] + 1.0 * v[:, 1],
                             nominal=[1.0, 1.0], names=["x", "y"])
    result = sensitivity(circuit, _AT, _LEVEL, [0.01, 0.05], samples=1024,
                         seed=0)
    share_x = (3 * 0.01) ** 2 / ((3 * 0.01) ** 2 + (1 * 0.05) ** 2)
    np.testing.assert_allclose(result.first_order, [share_x, 1 - share_x],
                               atol=0.02)
    np.testing.assert_allclose(result.total_order, result.first_order,
                               atol=0.02)
    assert result.names == ["x", "y"]
    assert result.ranking() == [1, 0]
    assert result.evaluations == 1024 * 4 + 5     # plus the 2d+1 probes
    assert result.verdict in ("converged", "leader clear")


def test_product_case_shows_the_interaction_in_the_total_order():
    """Level = x*y with x, y uniform on [0.01, 1.99] (nearly [0, 2]):
    first order 3/7 each, total order 4/7 each, and the totals sum to
    more than one because the interaction is counted under both."""
    circuit = FormulaCircuit(lambda v: v[:, 0] * v[:, 1],
                             nominal=[1.0, 1.0])
    result = sensitivity(circuit, _AT, _LEVEL, [0.99, 0.99], samples=4096,
                         seed=1)
    np.testing.assert_allclose(result.first_order, [3 / 7, 3 / 7],
                               atol=0.03)
    np.testing.assert_allclose(result.total_order, [4 / 7, 4 / 7],
                               atol=0.03)
    assert result.total_order.sum() > 1.05
    for k in range(2):
        low, high = result.total_interval[k]
        assert low < 4 / 7 < high
    # One at a time, each end of the tolerance, others at nominal.
    np.testing.assert_allclose(result.one_at_a_time,
                               [[0.01, 1.99], [0.01, 1.99]])
    assert result.nominal_value == pytest.approx(1.0)


def test_own_estimator_agrees_with_scipy():
    rng = np.random.default_rng(0)
    f_a, f_b = rng.normal(size=256), rng.normal(size=256)
    f_ab = rng.normal(size=(3, 256))
    from scipy.stats import sobol_indices
    reference = sobol_indices(
        func={"f_A": f_a[None], "f_B": f_b[None], "f_AB": f_ab[:, None]},
        n=256)
    first, total = analyses._sobol_estimates(f_a, f_b, f_ab)
    np.testing.assert_allclose(first, reference.first_order.reshape(-1))
    np.testing.assert_allclose(total, reference.total_order.reshape(-1))


def test_equal_shares_are_reported_as_a_tie_not_as_a_ranking():
    """x + y with equal tolerances: both own half.  Which one comes out
    a hair ahead depends on the seed, so no leader may be announced."""
    circuit = FormulaCircuit(lambda v: v[:, 0] + v[:, 1],
                             nominal=[1.0, 1.0])
    for seed in (0, 1):
        result = sensitivity(circuit, _AT, _LEVEL, [0.5, 0.5], samples=512,
                             seed=seed)
        np.testing.assert_allclose(result.total_order, [0.5, 0.5],
                                   atol=0.05)
        assert result.verdict == "leaders tied"


def test_a_single_varied_part_owns_everything():
    circuit = FormulaCircuit(lambda v: 3.0 * v[:, 0], nominal=[1.0])
    result = sensitivity(circuit, _AT, _LEVEL, [0.05], samples=64)
    np.testing.assert_array_equal(result.first_order, [1.0])
    np.testing.assert_array_equal(result.total_order, [1.0])
    assert result.verdict == "converged"


def test_zero_tolerance_is_nothing_to_apportion():
    """With no tolerance the measurement varies only by round-off; that
    must be refused, not divided by."""
    circuit = FormulaCircuit(
        lambda v: 20 * np.log10(v[:, 0] * v[:, 1]) + 1e-15 * v[:, 0],
        nominal=[1.0, 1.0])
    with pytest.raises(AnalysisError, match="does not change"):
        sensitivity(circuit, _AT, _LEVEL, [0.0, 0.0], samples=64)


def test_sensitivity_refuses_an_incomplete_set():
    """SciPy turns one missing value into all-zero indices without a
    word.  That must never reach a chart."""
    circuit = FormulaCircuit(lambda v: v[:, 0] + v[:, 1],
                             nominal=[1.0, 1.0], fail_rows={17})
    with pytest.raises(AnalysisError, match="1 of 512 builds"):
        sensitivity(circuit, _AT, _LEVEL, [0.05, 0.05], samples=128)


def test_sensitivity_refuses_a_measurement_that_does_not_move():
    circuit = FormulaCircuit(lambda v: np.zeros(len(v)), nominal=[1.0, 1.0])
    with pytest.raises(AnalysisError, match="does not change"):
        sensitivity(circuit, _AT, _LEVEL, [0.05, 0.05], samples=64)


def test_small_samples_are_called_under_sampled():
    """Five interacting parts and 16 samples cannot rank anything."""
    circuit = FormulaCircuit(
        lambda v: v[:, 0] * v[:, 1] + v[:, 2] * v[:, 3] * v[:, 4],
        nominal=[1.0] * 5)
    result = sensitivity(circuit, _AT, _LEVEL, [0.5] * 5, samples=16,
                         seed=3)
    assert result.verdict == "under-sampled"
    assert result.widest_interval > 0.15


# -- catalogue search ---------------------------------------------------
def _target_circuit():
    """Level in dB = 20*log10(x*y / 1000): 0 dB when x*y = 1000."""
    return FormulaCircuit(
        lambda v: 20 * np.log10(v[:, 0] * v[:, 1] / 1000.0),
        nominal=[30.0, 30.0], names=["r1", "c1"])


_ON_TARGET = [Spec("not low", _LEVEL, ">=", -0.05, scale=0.05),
              Spec("not high", _LEVEL, "<=", 0.05, scale=0.05)]


def test_search_finds_what_full_enumeration_finds():
    tables = [series_values("E12", 10, 100), series_values("E12", 10, 100)]
    circuit = _target_circuit()
    result = select_components(circuit, _AT, _ON_TARGET, tables, seed=0)
    grid = np.array([[x, y] for x in tables[0] for y in tables[1]])
    level = 20 * np.log10(grid[:, 0] * grid[:, 1] / 1000.0)
    best_possible = np.abs(level).min()
    assert abs(result.best.measured[0]) == pytest.approx(best_possible,
                                                         abs=1e-9)
    assert result.combinations == len(tables[0]) * len(tables[1])
    assert result.simulated <= result.combinations
    assert result.requested > result.simulated       # memoised repeats
    assert circuit.rows <= result.simulated + 2      # + the final check
    assert result.check_error_db == pytest.approx(0.0, abs=1e-9)
    assert "not a proof" in result.summary()
    assert "seed 0" in result.summary()


def test_search_reports_the_rounded_starting_design():
    tables = [series_values("E12", 10, 100), series_values("E12", 10, 100)]
    result = select_components(_target_circuit(), _AT, _ON_TARGET, tables)
    np.testing.assert_array_equal(result.rounded.values, [33.0, 33.0])
    assert not result.rounded.passes
    assert result.best.cost <= result.rounded.cost
    costs = [candidate.cost for candidate in result.candidates]
    assert costs == sorted(costs)
    assert len({c.indices for c in result.candidates}) == len(costs)


def test_search_is_repeatable_for_a_seed():
    tables = [series_values("E24", 10, 1000), series_values("E24", 1, 100)]
    one = select_components(_target_circuit(), _AT, _ON_TARGET, tables,
                            seed=5)
    two = select_components(_target_circuit(), _AT, _ON_TARGET, tables,
                            seed=5)
    assert one.best.indices == two.best.indices
    assert one.simulated == two.simulated


def test_a_design_that_cannot_be_simulated_never_wins():
    circuit = _target_circuit()
    circuit.fail_rows = {0}                # the rounded start fails
    tables = [series_values("E12", 10, 100), series_values("E12", 10, 100)]
    result = select_components(circuit, _AT, _ON_TARGET, tables)
    assert result.rounded.cost == analyses._FAILED_COST
    assert result.best.cost < 1.0


def test_a_design_that_did_not_simulate_ranks_below_any_that_did():
    """Found by review: with a small spec scale a simulated design's
    penalty grew past the fixed cost of a failed one, and the failed
    one won with NaN results."""
    circuit = FormulaCircuit(lambda v: np.zeros(len(v)), nominal=[1.0])
    spec = [Spec("far off", _LEVEL, ">=", 15.0, scale=0.01)]
    values = np.array([[1.0], [2.0]])
    circuit.fail_rows = {1}
    from designLab.measure import apply_specs
    cost = analyses._cost(apply_specs(circuit.evaluate(values, _AT), spec))
    assert cost[0] < cost[1]
    result = select_components(circuit, _AT, spec, [[1.0, 2.0]],
                               generations=2)
    assert all(candidate.simulated for candidate in result.candidates)
    assert not np.isnan(result.best.measured).any()


def test_a_search_where_nothing_simulates_says_so():
    circuit = FormulaCircuit(lambda v: np.zeros(len(v)), nominal=[1.0],
                             fail_rows=set(range(64)))
    spec = [Spec("any", _LEVEL, "<=", 1.0)]
    with pytest.raises(AnalysisError, match="could be simulated"):
        select_components(circuit, _AT, spec, [[1.0, 2.0]], generations=2)


class _NeighbourDependent(FormulaCircuit):
    """A circuit whose plain run disagrees with its batched result, as
    happens when copies share a node: the plain run is 3 dB lower."""

    def verify(self, values, sweeps):
        return super().verify(values, sweeps) * 10 ** (-3.0 / 20.0)


def test_the_check_compares_the_search_result_with_a_plain_run():
    """Found by review: the check used to re-run a one-row batch and
    compare that with the plain run, so it reported zero error for a
    design whose plain run reversed the verdict."""
    tables = [series_values("E12", 10, 100), series_values("E12", 10, 100)]
    honest = select_components(_target_circuit(), _AT, _ON_TARGET, tables)
    assert honest.check_error_db == pytest.approx(0.0, abs=1e-9)
    assert honest.check_passes is True and honest.check_agrees is True
    assert "Warning" not in honest.summary()

    crooked = _NeighbourDependent(
        lambda v: 20 * np.log10(v[:, 0] * v[:, 1] / 1000.0),
        nominal=[30.0, 30.0], names=["r1", "c1"])
    result = select_components(crooked, _AT, _ON_TARGET, tables)
    assert result.best.passes
    assert result.check_error_db == pytest.approx(3.0, abs=1e-6)
    assert result.check_passes is False and result.check_agrees is False
    assert "opposite verdict" in result.summary()


def test_search_can_be_cancelled():
    stop = threading.Event()
    stop.set()
    tables = [series_values("E12", 10, 100), series_values("E12", 10, 100)]
    with pytest.raises(Cancelled):
        select_components(_target_circuit(), _AT, _ON_TARGET, tables,
                          cancel=stop)


def test_restarts_pool_what_each_start_finds():
    tables = [series_values("E24", 10, 1000), series_values("E24", 1, 100)]
    once = select_components(_target_circuit(), _AT, _ON_TARGET, tables,
                             seed=5, generations=8)
    more = select_components(_target_circuit(), _AT, _ON_TARGET, tables,
                             seed=5, generations=8, restarts=3)
    assert more.simulated > once.simulated
    assert more.best.cost <= once.best.cost
    assert len(more.passing) >= len(once.passing)
    assert all(candidate.passes for candidate in more.passing)
    assert len({c.indices for c in more.passing}) == len(more.passing)


def test_ranking_by_pass_rate_prefers_the_design_with_headroom():
    """Two designs meet a one-sided spec; one sits on the limit.  With
    exact parts they are equal as far as pass or fail goes.  With real
    parts the one on the limit loses about half its builds."""
    circuit = FormulaCircuit(lambda v: 100.0 * (v[:, 0] - 1.0),
                             nominal=[1.0])
    spec = [Spec("at most", _LEVEL, "<=", 0.0)]

    def candidate(value):
        return analyses.Candidate(
            indices=(int(value * 1000),), values=np.array([value]),
            cost=0.0, measured=np.array([0.0]), margins=np.array([0.0]),
            passes=True)
    on_limit, centred = candidate(1.0), candidate(0.95)
    ranked = rank_by_pass_rate(circuit, _AT, spec, [on_limit, centred],
                               [0.05], replicates=8, points=64)
    assert ranked[0][0] is centred and ranked[0][1] == 1.0
    assert ranked[1][0] is on_limit
    assert ranked[1][1] == pytest.approx(0.5, abs=0.05)
    assert circuit.calls == 1          # every candidate in one batch
    assert rank_by_pass_rate(circuit, _AT, spec, [], [0.05]) == []


def test_search_checks_its_input():
    with pytest.raises(ValueError, match="one catalogue per"):
        select_components(_target_circuit(), _AT, _ON_TARGET,
                          [series_values("E12", 10, 100)])


# -- the whole chain on the real simulator ------------------------------
def test_rc_corner_end_to_end_on_ngspice(ngspice, rc_path):
    """Pick E-series parts for a 1 kHz corner, then check the two
    analyses against what an RC corner must give: only the product R*C
    matters, so the 5 % capacitor owns (5/1)**2 = 25 times the share of
    the 1 % resistor."""
    sweep = Sweep.point(1000.0)
    at_corner = level_db(1000.0)
    specs = [Spec("corner not low", at_corner, ">=", -3.5),
             Spec("corner not high", at_corner, "<=", -2.5)]
    with Circuit.from_netlist(rc_path, outputs=["out"],
                              reference="in") as circuit:
        chosen = select_components(
            circuit, sweep, specs,
            [series_values("E24", 100, 1e6),
             series_values("E12", 1e-9, 1e-5)], seed=0, generations=25)
        assert chosen.best.passes and not chosen.rounded.passes
        r, c = chosen.best.values
        assert 1 / (2 * np.pi * r * c) == pytest.approx(1000.0, rel=0.06)
        assert chosen.check_error_db < 1e-6
        share = sensitivity(circuit, sweep, at_corner, [0.01, 0.05],
                            nominal=chosen.best.values, samples=256)
        np.testing.assert_allclose(share.first_order, [1 / 26, 25 / 26],
                                   atol=0.03)
        rate = yield_analysis(circuit, sweep, specs, [0.01, 0.05],
                              nominal=chosen.best.values, points=64)
        assert rate.pass_rate > 0.95 and rate.unknown == 0


# -- edge cases found in review -----------------------------------------
def test_a_sample_where_almost_nothing_moves_is_under_sampled():
    """A step that only one draw in 32 crosses.  Many resamples then hold
    no variation at all; dropping those quietly once produced a 'leader
    clear' verdict from a single build."""
    circuit = FormulaCircuit(lambda v: 1.0 * (v[:, 0] > 1.049),
                             nominal=[1.0, 1.0])
    try:
        result = sensitivity(circuit, _AT, _LEVEL, [0.05, 0.05],
                             samples=16, seed=0)
    except AnalysisError:
        return                 # nothing moved at all: also an honest end
    assert result.verdict == "under-sampled"


def test_too_few_samples_are_refused():
    circuit = FormulaCircuit(lambda v: v[:, 0] + v[:, 1], nominal=[1.0, 1.0])
    with pytest.raises(ValueError, match="at least 16 samples"):
        sensitivity(circuit, _AT, _LEVEL, [0.05, 0.05], samples=1)
    spec = [Spec("limit", _LEVEL, "<=", 2.0)]
    with pytest.raises(ValueError, match="at least two points"):
        yield_analysis(circuit, _AT, spec, [0.05, 0.05], points=1)


def test_an_exact_half_is_not_called_a_binomial_result():
    """One part, pass when it is at most nominal: every Sobol' net puts
    exactly half its points on each side.  The replicates then agree
    exactly, at 50 %, which is not the 'all pass or none' case."""
    circuit = FormulaCircuit(lambda v: v[:, 0], nominal=[1.0])
    result = yield_analysis(circuit, _AT, [Spec("half", _LEVEL, "<=", 1.0)],
                            [0.5])
    assert result.pass_rate == pytest.approx(0.5)
    assert result.method == "replicates"
    assert result.interval[1] - result.interval[0] == pytest.approx(
        2 * 3.0 / result.builds)


def test_grade_changes_stay_within_what_a_pass_rate_can_change_by():
    spec = [Spec("product", _LEVEL, "<=", 6.0),
            Spec("product low", _LEVEL, ">=", -6.0)]
    one = yield_analysis(_product_circuit(), _AT, spec, [0.2, 0.2],
                         replicates=2, points=16, seed=5)
    comparison = compare_grades(
        _product_circuit(), _AT, spec,
        {"loose": [0.2, 0.2], "tight": [0.001, 0.001]},
        replicates=2, points=16, seed=5, unit=one.unit)
    _change, (low, high) = comparison.changes["tight"]
    assert -1.0 <= low <= high <= 1.0
    np.testing.assert_array_equal(comparison.results["loose"].unit, one.unit)


def test_search_input_edge_cases():
    circuit = _target_circuit()
    fixed = select_components(circuit, _AT, _ON_TARGET, [[33.0], [33.0]])
    np.testing.assert_array_equal(fixed.best.values, [33.0, 33.0])
    assert fixed.simulated == 1
    tables = [series_values("E12", 10, 100), series_values("E12", 10, 100)]
    with pytest.raises(ValueError, match="keep must be"):
        select_components(circuit, _AT, _ON_TARGET, tables, keep=0)
    with pytest.raises(ValueError, match="at least one value"):
        select_components(circuit, _AT, _ON_TARGET, [[], [33.0]])


def test_ranking_is_plain_integers():
    import json
    circuit = FormulaCircuit(lambda v: 3 * v[:, 0] + v[:, 1],
                             nominal=[1.0, 1.0])
    result = sensitivity(circuit, _AT, _LEVEL, [0.05, 0.05], samples=64)
    assert json.dumps(result.ranking()) == "[0, 1]"


# -- the walk that finishes a search ------------------------------------
def _bowl(parts=3, centre=5.0):
    """Level rises with the squared distance of every part from 5."""
    circuit = FormulaCircuit(
        lambda v: 0.5 * ((v - centre) ** 2).sum(axis=1), [1.0] * parts)
    tables = [np.arange(1.0, 10.0)] * parts
    return circuit, tables, [Spec("low", _LEVEL, "<=", 1.0)]


def test_progress_runs_through_the_walk_and_ends_full():
    circuit, tables, specs = _bowl()
    seen = []
    select_components(circuit, _AT, specs, tables, seed=0, population=4,
                      generations=3,
                      progress=lambda done, total: seen.append(
                          (done, total)))
    totals = {total for _, total in seen}
    assert len(totals) == 1                     # one scale throughout
    total = totals.pop()
    assert total > 3                            # more than the generations
    assert seen[-1] == (total, total)
    done = [value for value, _ in seen]
    assert done == sorted(done) and max(done) <= total


def test_a_stop_asked_for_during_the_final_check_is_obeyed():
    circuit, tables, specs = _bowl()
    cancel = threading.Event()
    plain = circuit.verify

    def verify(values, sweeps):
        cancel.set()                            # as late as it can come
        return plain(values, sweeps)
    circuit.verify = verify
    with pytest.raises(Cancelled):
        select_components(circuit, _AT, specs, tables, seed=0,
                          population=4, generations=3, cancel=cancel)


def test_far_misses_keep_their_order():
    """A goal nothing can meet: the nearest miss still comes first."""
    circuit = FormulaCircuit(lambda v: -v[:, 0], [1.0])
    result = select_components(
        circuit, _AT, [Spec("deep", _LEVEL, "<=", -400.0)],
        [np.arange(1.0, 50.0)], seed=0, population=4, generations=3)
    assert not result.passing
    assert result.best.values[0] == 49.0        # the lowest level there is
    assert result.best.cost < analyses._FAILED_COST / 10.0


def test_the_walk_stays_bounded_with_many_parts():
    circuit, tables, specs = _bowl(parts=32)
    before = circuit.rows
    select_components(circuit, _AT, specs, tables, seed=0, population=1,
                      generations=1)
    rounds = analyses._WALK_ROUNDS + analyses._WALK_WIDER
    assert circuit.rows - before <= 64 * 3 + rounds * analyses._WALK_MOVES


# -- what a figure may be read as ----------------------------------------
def test_one_failed_build_is_never_summed_up_as_all_of_them():
    # Fails only in the last 1/2048 of the range: one point of a net of
    # 2048 stratified draws, so the rate is 99.95 % and not "100.0 %".
    circuit = FormulaCircuit(lambda v: v[:, 0], nominal=[1.0])
    unit = ((np.arange(2048) + 0.5) / 2048)[:, None]
    limit = spread(np.array([1.0]), [Tolerance(0.05)], unit[-2:]).mean()
    result = yield_analysis(circuit, _AT, [Spec("x", _LEVEL, "<=", limit)],
                            [0.05], unit=unit)
    assert result.pass_rate == 2047 / 2048
    assert result.summary().startswith("99.95 % of 2048 builds")


def test_percentages_keep_clear_of_none_and_all():
    assert analyses.percent(1.0) == "100.0"
    assert analyses.percent(0.0) == "0.0"
    assert analyses.percent(0.9996) == "99.96"
    assert analyses.percent(0.0004) == "0.04"
    assert analyses.percent(0.876) == "87.6"


@pytest.mark.parametrize("confidence", [95, 1.0, 0.0, float("nan")])
def test_confidence_is_a_share(confidence):
    circuit = _product_circuit()
    spec = [Spec("product", _LEVEL, "<=", 0.5)]
    with pytest.raises(ValueError, match="between 0 and 1"):
        yield_analysis(circuit, _AT, spec, [0.05, 0.1],
                       confidence=confidence)
    with pytest.raises(ValueError, match="between 0 and 1"):
        sensitivity(circuit, _AT, _LEVEL, [0.05, 0.1],
                    confidence=confidence)


def test_yield_of_an_rc_corner_matches_the_closed_form():
    """|H| at f depends on RC alone, so "at least -3.2 dB" is a limit on
    the product of two uniform parts, whose probability is an integral."""
    r, c, f = 1e3, 159.155e-9, 1000.0

    def level(values):
        x = 2 * np.pi * f * values[:, 0] * values[:, 1]
        return -10 * np.log10(1 + x ** 2)

    limit = np.sqrt(10 ** 0.32 - 1) / (2 * np.pi * f * r * c)
    truth = _product_truth(0.05, 0.10, limit=limit)
    result = yield_analysis(
        FormulaCircuit(level, nominal=[r, c]), _AT,
        [Spec("corner", _LEVEL, ">=", -3.2)], [0.05, 0.10], points=256)
    assert 0.6 < truth < 0.9
    assert result.interval[0] <= truth <= result.interval[1]
