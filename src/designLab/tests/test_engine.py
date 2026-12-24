"""The batch engine against exact answers and against plain single runs.

A batch engine can be wrong in quiet ways: rows swapped, a stale grid, a
neighbouring copy's result.  So the checks here are of three kinds:
closed-form circuits (RC, series RLC), agreement with an unwrapped
single run on netlists eSim ships, and invariance under reordering and
re-chunking of the rows.
"""
import os
import threading
import time

import numpy as np
import pytest

from designLab.engine import (Cancelled, Circuit, EngineError, Sweep,
                              read_raw)
from designLab.netlist import NetlistError

# Found from this file, so the suite also runs when collected together
# with other packages' tests (each has a conftest of its own).
EXAMPLES = os.path.abspath(os.path.join(
    os.path.dirname(__file__), "..", "..", "..", "Examples"))


def _rc_exact(freq, r, c):
    return 1.0 / (1.0 + 2j * np.pi * freq * r * c)


def _rlc_exact(freq, r, ind, c):
    w = 2 * np.pi * freq
    return 1j * w * ind / (r + 1j * w * ind + 1.0 / (1j * w * c))


# -- sweeps -------------------------------------------------------------
def test_sweep_grid_and_command():
    sweep = Sweep(0.5, 50.5, 101)
    assert sweep.grid()[0] == 0.5 and sweep.grid()[-1] == 50.5
    assert sweep.grid()[99] == pytest.approx(50.0)
    assert sweep.command() == "ac lin 101 0.5 50.5"
    assert Sweep.point(50.0).command() == "ac lin 1 50 50"


@pytest.mark.parametrize("args", [
    (5.0, 25.0, 2),          # Ngspice returns one point for this
    (25.0, 5.0, 5),          # reversed
    (0.0, 10.0, 5),          # not positive
    (-1.0, 10.0, 5),
    (1.0, float("inf"), 5),
    (5.0, 6.0, 1),           # one point must have start == stop
])
def test_sweep_refuses_what_ngspice_would_silently_change(args):
    with pytest.raises(ValueError):
        Sweep(*args)


# -- construction -------------------------------------------------------
def test_circuit_describes_itself(rc_path):
    with Circuit.from_netlist(rc_path, outputs=["out"],
                              reference="in") as circuit:
        assert circuit.names == ["r1", "c1"]
        np.testing.assert_array_equal(circuit.nominal, [1e3, 10e-6])
        assert circuit.outputs == ["out"]
        assert circuit.default_chunk == 256


def test_names_are_not_case_sensitive_so_repeats_are_refused(rc_path):
    with pytest.raises(ValueError, match="named twice"):
        Circuit.from_netlist(rc_path, vary=["r1", "R1"], outputs=["out"])
    with pytest.raises(ValueError, match="named twice"):
        Circuit.from_netlist(rc_path, outputs=["out", "OUT"])


def test_a_value_is_not_mistaken_for_a_node(rc_path):
    """'1k' appears in the netlist, but as a value, not as a node."""
    with pytest.raises(NetlistError, match="not in the circuit"):
        Circuit.from_netlist(rc_path, outputs=["1k"])


def test_circuit_refuses_unknown_node(rc_path):
    with pytest.raises(NetlistError, match="not in the circuit"):
        Circuit.from_netlist(rc_path, outputs=["nowhere"])


def test_circuit_refuses_a_netlist_without_an_ac_source(tmp_path):
    path = tmp_path / "t.cir.out"
    path.write_text("* t\nr1 in out 1k\nc1 out gnd 1u\n"
                    "v1 in gnd sine(0 1 1k 0 0)\n* u1 out plot_v1\n.end\n")
    with pytest.raises(NetlistError, match="no AC source"):
        Circuit.from_netlist(str(path))


def test_evaluate_checks_its_input(rc_path):
    with Circuit.from_netlist(rc_path, outputs=["out"]) as circuit:
        sweep = Sweep(1, 100, 3)
        with pytest.raises(ValueError, match="shape"):
            circuit.evaluate([[1e3, 1e-6, 5.0]], sweep)
        with pytest.raises(ValueError, match="positive"):
            circuit.evaluate([[1e3, -1e-6]], sweep)
        with pytest.raises(ValueError, match="positive"):
            circuit.evaluate([[np.nan, 1e-6]], sweep)


# -- exact answers ------------------------------------------------------
def test_rc_matches_the_formula(ngspice, rc_path):
    rng = np.random.default_rng(1)
    values = np.array([1e3, 10e-6]) * rng.uniform(0.5, 2.0, (300, 2))
    sweep = Sweep(1, 1000, 41)
    with Circuit.from_netlist(rc_path, outputs=["out"],
                              reference="in") as circuit:
        batch = circuit.evaluate(values, sweep)
    assert batch.ok.all() and not batch.messages
    np.testing.assert_allclose(batch.freq, sweep.grid(), rtol=1e-12)
    exact = _rc_exact(batch.freq[None, :], values[:, :1], values[:, 1:])
    np.testing.assert_allclose(batch.response[:, 0, :], exact,
                               rtol=1e-10, atol=1e-12)


def test_series_rlc_matches_the_formula_on_both_sides_of_resonance(
        ngspice, rlc_path):
    values = np.array([[1.0, 0.1, 10e-6], [2.0, 0.05, 22e-6],
                       [0.5, 0.2, 4.7e-6]])
    sweep = Sweep(50, 350, 61)
    with Circuit.from_netlist(rlc_path, vary=["r1", "l1", "c1"],
                              outputs=["out"], reference="in") as circuit:
        batch = circuit.evaluate(values, sweep)
    exact = _rlc_exact(batch.freq[None, :], values[:, :1], values[:, 1:2],
                       values[:, 2:])
    np.testing.assert_allclose(batch.response[:, 0, :], exact,
                               rtol=1e-9, atol=1e-12)
    # At resonance the inductor voltage is j*sqrt(L/C)/R times the input.
    f0 = 1 / (2 * np.pi * np.sqrt(0.1 * 10e-6))
    with Circuit.from_netlist(rlc_path, vary=["r1", "l1", "c1"],
                              outputs=["out"], reference="in") as circuit:
        at_f0 = circuit.evaluate(values[:1], Sweep.point(f0))
    assert at_f0.response[0, 0, 0] == pytest.approx(
        1j * np.sqrt(0.1 / 10e-6) / 1.0, rel=1e-6)


def test_without_a_reference_the_result_is_the_node_voltage(
        ngspice, rc_path):
    with Circuit.from_netlist(rc_path, outputs=["out"]) as circuit:
        batch = circuit.evaluate(circuit.nominal, Sweep.point(1.0))
    # The netlist's source is 10 V; at 1 Hz the filter passes nearly all.
    assert abs(batch.response[0, 0, 0]) == pytest.approx(
        10 * abs(_rc_exact(1.0, 1e3, 10e-6)), rel=1e-9)


def test_several_sweeps_are_concatenated_in_order(ngspice, rc_path):
    sweeps = [Sweep(1, 10, 4), Sweep.point(50.0), Sweep(100, 300, 3)]
    with Circuit.from_netlist(rc_path, outputs=["out"],
                              reference="in") as circuit:
        batch = circuit.evaluate(circuit.nominal, sweeps)
    expected = np.concatenate([s.grid() for s in sweeps])
    np.testing.assert_allclose(batch.freq, expected, rtol=1e-12)
    np.testing.assert_allclose(
        batch.response[0, 0], _rc_exact(expected, 1e3, 10e-6), rtol=1e-10)


# -- invariances --------------------------------------------------------
def test_row_order_and_chunking_do_not_change_any_row(ngspice, rc_path):
    rng = np.random.default_rng(2)
    values = np.array([1e3, 10e-6]) * rng.uniform(0.5, 2.0, (50, 2))
    order = rng.permutation(50)
    sweep = Sweep(1, 1000, 11)
    with Circuit.from_netlist(rc_path, outputs=["out"],
                              reference="in") as circuit:
        whole = circuit.evaluate(values, sweep, chunk=256)
        shuffled = circuit.evaluate(values[order], sweep, chunk=256)
        small = circuit.evaluate(values, sweep, chunk=7, workers=3)
        duplicated = circuit.evaluate(
            np.vstack([values[:3], values[:3]]), sweep)
    np.testing.assert_array_equal(shuffled.response, whole.response[order])
    np.testing.assert_allclose(small.response, whole.response, rtol=1e-12)
    np.testing.assert_array_equal(duplicated.response[:3],
                                  duplicated.response[3:])
    assert small.processes == 8       # ceil(50 / 7) decks


def test_batch_agrees_with_a_plain_single_run(ngspice, rc_path):
    with Circuit.from_netlist(rc_path, outputs=["out"],
                              reference="in") as circuit:
        values = circuit.nominal * np.array([[1.07, 0.93], [0.5, 2.0]])
        sweep = Sweep(1, 1000, 21)
        batch = circuit.evaluate(values, sweep)
        for row in range(2):
            np.testing.assert_allclose(
                batch.response[row], circuit.verify(values[row], sweep),
                rtol=1e-10, atol=1e-12)


_SHIPPED_AC = [
    ("Low_Pass_Filter", 1e-10), ("High_Pass_Filter", 1e-10),
    ("Series_Resonance", 1e-10), ("Parallel_Resonance", 1e-10),
    # Transistor circuits iterate to an operating point; the wrapped and
    # the plain deck stop at slightly different ones.
    ("BJT_Frequency_Response", 2e-5), ("FrequencyResponse_JFET", 2e-5),
]


@pytest.mark.parametrize("name, rtol", _SHIPPED_AC,
                         ids=[n for n, _ in _SHIPPED_AC])
def test_shipped_ac_examples_batch_equals_plain(ngspice, name, rtol):
    path = os.path.join(EXAMPLES, name, name + ".cir.out")
    if not os.path.isfile(path):
        pytest.skip("example not present")
    rng = np.random.default_rng(3)
    with Circuit.from_netlist(path) as circuit:
        values = circuit.nominal * rng.uniform(
            0.9, 1.1, (5, len(circuit.names)))
        sweep = Sweep(20, 2000, 9)
        batch = circuit.evaluate(values, sweep)
        assert batch.ok.all(), batch.messages
        for row in (0, 4):
            np.testing.assert_allclose(
                batch.response[row], circuit.verify(values[row], sweep),
                rtol=rtol, atol=1e-9)


# -- failures -----------------------------------------------------------
def test_one_singular_design_costs_only_its_own_row(ngspice, tmp_path):
    """A -1 mS conductance cancels the two 2 kOhm branches exactly when
    r2 is 2 kOhm.  That row must come back failed, with the simulator's
    words, and its neighbours must come back right."""
    path = tmp_path / "neg.cir.out"
    path.write_text(
        "* negative conductance\nr1 in out 2k\nr2 out gnd 1k\n"
        "g1 out gnd out gnd -1m\nv1 in gnd ac 1 0\n"
        "* u1 in plot_v1\n* u2 out plot_v1\n.end\n")
    with Circuit.from_netlist(str(path), vary=["r2"], outputs=["out"],
                              reference="in") as circuit:
        batch = circuit.evaluate([[1e3], [2e3], [4e3], [8e3]],
                                 Sweep.point(10.0), chunk=4)
    np.testing.assert_array_equal(batch.ok, [True, False, True, True])
    assert 1 in batch.messages and batch.messages[1]
    np.testing.assert_allclose(
        batch.response[[0, 2, 3], 0, 0], [1.0, -2.0, -4.0 / 3.0],
        rtol=1e-9)
    assert np.isnan(batch.response[1]).all()


def test_a_grid_that_differs_from_the_request_is_an_error(
        ngspice, rc_path, monkeypatch):
    """If Ngspice returns other frequencies than were asked for, nothing
    downstream may use them as if they were right."""
    monkeypatch.setattr(Sweep, "command",
                        lambda self: "ac lin 3 5 26")
    with Circuit.from_netlist(rc_path, outputs=["out"]) as circuit:
        with pytest.raises(EngineError, match="returned 3 frequencies"):
            circuit.evaluate(circuit.nominal, Sweep(5, 25, 3))


def test_ngspice_two_point_sweep_really_returns_one_point(
        ngspice, rc_path, monkeypatch):
    """The reason Sweep refuses two points, kept as a regression: this
    is the simulator behaviour that once let an optimiser 'win' by
    checking a single frequency."""
    monkeypatch.setattr(Sweep, "command",
                        lambda self: "ac lin 2 5 25")
    with Circuit.from_netlist(rc_path, outputs=["out"]) as circuit:
        with pytest.raises(EngineError, match="returned 1 frequencies"):
            circuit.evaluate(circuit.nominal, Sweep(5, 25, 3))


def test_cancel_before_start_raises_cancelled(ngspice, rc_path):
    stop = threading.Event()
    stop.set()
    with Circuit.from_netlist(rc_path, outputs=["out"]) as circuit:
        with pytest.raises(Cancelled):
            circuit.evaluate(circuit.nominal, Sweep(1, 10, 3), cancel=stop)


def test_cancel_during_a_run_never_returns_a_result(ngspice, rc_path):
    """Cancel set while decks are running: the call must raise, even if
    a simulator happened to finish first."""
    stop = threading.Event()
    values = np.array([1e3, 10e-6]) * np.ones((4000, 2))
    with Circuit.from_netlist(rc_path, outputs=["out"]) as circuit:
        timer = threading.Timer(0.05, stop.set)
        timer.start()
        with pytest.raises(Cancelled):
            circuit.evaluate(values, Sweep(1, 1000, 201), chunk=50,
                             workers=2, cancel=stop)
        timer.cancel()


def test_an_included_global_node_is_refused(tmp_path):
    """A .global hidden in an include would join every copy of the
    circuit at that node, and each row's answer would then depend on its
    neighbours.  Found by review: two rows returned 0.4 and 0.4 where
    the plain runs gave 0.5 and 0.25."""
    (tmp_path / "node.inc").write_text(".global mid\n")
    path = tmp_path / "d.cir.out"
    path.write_text(
        "* divider\n.include node.inc\nv1 in 0 ac 1\nr1 in mid 1k\n"
        "r2 mid 0 1k\ne1 out 0 mid 0 1\n* u1 out plot_v1\n.end\n")
    with pytest.raises(NetlistError, match="declares a .global"):
        Circuit.from_netlist(str(path), vary=["r1"], outputs=["out"])


def test_a_perfect_null_is_a_very_low_level_not_a_missing_one(
        ngspice, tmp_path):
    """Two identical dividers, output is their difference: exactly
    zero.  That is the best possible notch, not an unknown."""
    path = tmp_path / "bridge.cir.out"
    path.write_text(
        "* bridge\nv1 in 0 ac 1\nr1 in a 1k\nr2 a 0 1k\nr3 in b 1k\n"
        "r4 b 0 1k\ne1 out 0 a b 1\n* u1 out plot_v1\n.end\n")
    with Circuit.from_netlist(str(path), vary=["r1"], outputs=["out"],
                              reference="in") as circuit:
        batch = circuit.evaluate([[1000.0], [1001.0]], Sweep.point(50.0))
    assert batch.ok.all()
    level = batch.magnitude_db(0)[:, 0]
    assert np.isfinite(level).all()
    assert level[0] < -300 and level[0] < level[1]


def test_missing_simulator_is_reported_plainly(rc_path):
    with Circuit.from_netlist(rc_path, outputs=["out"],
                              ngspice="no_such_ngspice_here") as circuit:
        with pytest.raises(EngineError, match="could not start Ngspice"):
            circuit.evaluate(circuit.nominal, Sweep(1, 10, 3))


def test_generated_names_avoid_the_users_own(ngspice, tmp_path):
    """A user parameter called like ours must not be captured."""
    path = tmp_path / "p.cir.out"
    path.write_text(
        "* p\n.param dlp0=4k\nr1 in out 1k\nr2 out gnd {dlp0}\n"
        "v1 in gnd ac 1 0\n* u1 in plot_v1\n* u2 out plot_v1\n.end\n")
    with Circuit.from_netlist(str(path), outputs=["out"],
                              reference="in") as circuit:
        assert circuit.names == ["r1"]
        batch = circuit.evaluate([[1e3], [4e3]], Sweep.point(10.0))
    np.testing.assert_allclose(batch.response[:, 0, 0].real,
                               [4e3 / 5e3, 4e3 / 8e3], rtol=1e-9)


# -- raw files ----------------------------------------------------------
def _raw_bytes(n_points=3, n_vars=2, payload=None):
    header = (
        "Title: t\nDate: d\nPlotname: AC Analysis\nFlags: complex\n"
        "No. Variables: %d\nNo. Points: %d\nVariables:\n"
        "\t0\tfrequency\tfrequency grid=3\n\t1\tv(out)\tvoltage\n"
        "Binary:\n" % (n_vars, n_points)).encode()
    if payload is None:
        payload = np.arange(n_points * n_vars, dtype="<c16").tobytes()
    return header + payload


def test_read_raw_round_trip(tmp_path):
    path = tmp_path / "ok.raw"
    path.write_bytes(_raw_bytes())
    names, data = read_raw(str(path))
    assert names == ["frequency", "v(out)"]
    assert data.shape == (3, 2)
    assert data[2, 1] == 5


def test_read_raw_refuses_a_truncated_file(tmp_path):
    path = tmp_path / "short.raw"
    path.write_bytes(_raw_bytes()[:-8])
    with pytest.raises(EngineError, match="header promises"):
        read_raw(str(path))


def test_read_raw_tolerates_windows_line_endings(tmp_path):
    blob = _raw_bytes()
    head, _, payload = blob.partition(b"Binary:\n")
    path = tmp_path / "crlf.raw"
    path.write_bytes(head.replace(b"\n", b"\r\n") + b"Binary:\r\n" + payload)
    names, data = read_raw(str(path))
    assert names == ["frequency", "v(out)"] and data.shape == (3, 2)


def test_a_deterministic_error_stops_the_queued_decks(
        ngspice, rc_path, monkeypatch):
    """A wrong grid would be wrong in every deck; after the first one
    reports it, the rest must not be started."""
    monkeypatch.setattr(Sweep, "command", lambda self: "ac lin 3 5 26")
    values = np.array([1e3, 10e-6]) * np.ones((200, 2))
    with Circuit.from_netlist(rc_path, outputs=["out"]) as circuit:
        with pytest.raises(EngineError, match="returned 3 frequencies"):
            circuit.evaluate(values, Sweep(5, 25, 3), chunk=10, workers=2)
        assert circuit._counter < 20       # 20 decks were queued


def test_a_result_with_no_points_is_an_engine_error(rc_path):
    with Circuit.from_netlist(rc_path, outputs=["out"]) as circuit:
        empty = (["frequency", "v(out)"], np.empty((0, 2), dtype=complex))
        with pytest.raises(EngineError, match="no frequencies"):
            circuit._collect([empty], [Sweep(1, 10, 3)], ["out"])


# -- stopping, and what is left behind ------------------------------------
def test_an_abandoned_evaluation_does_not_restart_killed_decks(
        ngspice, rc_path):
    """A killed simulator leaves no result, like a deck with a bad row;
    it must not be halved and run again."""
    values = np.array([1e3, 10e-6]) * np.ones((401, 2))

    def fail(_done, _total):
        raise RuntimeError("the caller gave up")

    with Circuit.from_netlist(rc_path, outputs=["out"]) as circuit:
        with pytest.raises(RuntimeError, match="gave up"):
            circuit.evaluate(values, Sweep(1, 1000, 20001), chunk=400,
                             workers=2, progress=fail)
        assert circuit._counter == 2       # two decks, neither run twice
        assert not circuit._running


def test_cancel_running_raises_cancelled_in_the_waiting_call(
        ngspice, rc_path):
    values = np.array([1e3, 10e-6]) * np.ones((400, 2))
    with Circuit.from_netlist(rc_path, outputs=["out"]) as circuit:
        def cancel_once_running():
            deadline = time.monotonic() + 30
            while not circuit._running and time.monotonic() < deadline:
                time.sleep(0.01)
            circuit.cancel_running()

        helper = threading.Thread(target=cancel_once_running)
        helper.start()
        with pytest.raises(Cancelled):
            circuit.evaluate(values, Sweep(1, 1000, 20001), chunk=400)
        helper.join()
        assert circuit._counter == 1


def test_closing_during_a_run_leaves_no_folder(ngspice, rc_path):
    values = np.array([1e3, 10e-6]) * np.ones((400, 2))
    circuit = Circuit.from_netlist(rc_path, outputs=["out"])
    timer = threading.Timer(0.3, circuit.close)
    timer.start()
    with pytest.raises((Cancelled, EngineError)):
        circuit.evaluate(values, Sweep(1, 1000, 20001), chunk=100,
                         workers=2)
    timer.join()
    circuit.close()
    assert not os.path.exists(circuit._workdir)
    with pytest.raises(EngineError, match="closed"):
        circuit.verify([1e3, 10e-6], Sweep.point(10.0))


def test_a_simulator_that_never_ends_is_stopped(
        ngspice, rc_path, monkeypatch):
    monkeypatch.setattr("designLab.engine._DECK_TIMEOUT", 0.1)
    values = np.array([1e3, 10e-6]) * np.ones((400, 2))
    with Circuit.from_netlist(rc_path, outputs=["out"]) as circuit:
        with pytest.raises(EngineError, match="still running"):
            circuit.evaluate(values, Sweep(1, 1000, 20001), chunk=400)
        assert not circuit._running


def test_no_rows_is_an_empty_batch_and_no_sweep_an_error(rc_path):
    with Circuit.from_netlist(rc_path, outputs=["out"]) as circuit:
        batch = circuit.evaluate(np.empty((0, 2)), Sweep(1, 10, 4))
        assert batch.response.shape == (0, 1, 4) and batch.ok.shape == (0,)
        with pytest.raises(ValueError, match="at least one sweep"):
            circuit.evaluate(circuit.nominal, [])


def test_read_raw_is_not_fooled_by_the_title(tmp_path):
    path = tmp_path / "t.raw"
    path.write_bytes(
        b"Title: a Binary: counter\nFlags: real\nNo. Variables: 1\n"
        b"No. Points: 2\nVariables:\n\t0\tv(out)\tvoltage\nBinary:\n"
        + np.array([1.0, 2.0]).tobytes())
    names, data = read_raw(str(path))
    assert names == ["v(out)"] and data[:, 0].tolist() == [1.0, 2.0]
