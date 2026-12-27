"""Check cursor units and measurements against the displayed sweep."""

import pytest

from ngspiceSimulation.plot_window import plotWindow


@pytest.fixture
def make_plot(qapp, tmp_path):
    """Open a small ngspice print table without running the simulator."""
    windows = []

    def create(analysis, axis, values):
        (tmp_path / "analysis").write_text(analysis + "\n")
        suffix = ",\t0" if axis == "frequency" else ""
        rows = "".join(f"{i}\t{x}\t{i}{suffix}\n"
                       for i, x in enumerate(values))
        (tmp_path / "plot_data_v.txt").write_text(
            f"Index   {axis}   v(out)\n" + "-" * 40 + "\n" + rows
        )
        (tmp_path / "plot_data_i.txt").touch()
        window = plotWindow(str(tmp_path), "test")
        windows.append(window)
        window.traces[0].visible = True
        window.refresh_plot()
        return window

    yield create
    for window in windows:
        window.close()


def test_voltage_cursors_survive_view_change_and_drag(make_plot):
    """A voltage interval must never be interpreted as a period."""
    w = make_plot(".dc V1 0 2 1", "v-sweep", [0, 1, 2])
    w.set_cursor(0, 0.5)
    assert "X=0.5 V" in w.measure_label.text()
    w.set_cursor(1, 1.5)
    assert w.measure_label.text() == "ΔV: 1 V"
    assert "1 V" in w.delta_label.text()

    w.radio_stacked.setChecked(True)
    w.refresh_plot()
    assert w.measure_label.text() == "ΔV: 1 V"
    assert "1.5 V" in w.cursor2_label.text()
    w._update_cursor_position(1, 0.25)
    assert w.measure_label.text() == "ΔV: 0.25 V"
    assert "0.25 V" in w.delta_label.text()
    w._update_cursor_position(1, 0.5)
    assert w.measure_label.text() == "ΔV: 0 V"


@pytest.mark.parametrize("source, axis, expected", [
    ("V1", "v-sweep", "ΔV: 0.001 V"),
    ("I1", "i-sweep", "ΔI: 0.001 A"),
    ("R1", "res-sweep", "ΔR: 0.001 Ω"),
    ("temp", "temp-sweep", "ΔT: 0.001 °C"),
    ("other", "unknown", "ΔX: 0.001"),
])
def test_small_dc_sweep_uses_raw_units(make_plot, source, axis, expected):
    """A small sweep span must not trigger time-axis scaling."""
    w = make_plot(f".dc {source} 0 0.002 0.001", axis, [0, 0.001, 0.002])
    w.set_cursor(0, 0)
    w.set_cursor(1, 0.001)
    assert w.measure_label.text() == expected
    assert "0.001" in w.delta_label.text()
    header, _ = w._collect_plot_data()
    assert header[0] == w.axes.get_xlabel()


@pytest.mark.parametrize("mode", ["lin", "dec"])
def test_ac_cursors_show_frequency_difference(make_plot, mode):
    """AC keeps the frequency difference in the displayed axis units."""
    w = make_plot(f".ac {mode} 3 1k 3k", "frequency", [1000, 2000, 3000])
    w.set_cursor(0, 1000)
    w.set_cursor(1, 2000)
    assert w.measure_label.text() == "ΔF: 1 kHz"


def test_transient_cursors_show_reciprocal_time(make_plot):
    """Only a nonzero time interval has a reciprocal frequency."""
    w = make_plot(".tran 0.001 0.002", "time", [0, 0.001, 0.002])
    w.set_cursor(0, 0)
    w.set_cursor(1, 0.001)
    assert w.measure_label.text() == "Freq: 1000 Hz"
    assert "1 ms" in w.delta_label.text()
    w._update_cursor_position(1, 0)
    assert not w.measure_label.text()
