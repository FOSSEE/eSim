"""The charts on their own: what is drawn, and what can be pointed at."""
import numpy as np
import pytest
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.figure import Figure

from designLab import charts, style
from designLab.measure import Measurement, Spec

FREQ = np.linspace(0.5, 100.5, 201)
NOTCH = -30.0 * np.exp(-((FREQ - 50.0) / 2.0) ** 2)


@pytest.fixture
def look(qapp):
    return charts.Look(style.palette(False), 1.0)


@pytest.fixture
def figure():
    figure = Figure(figsize=(11, 6), dpi=100)
    FigureCanvasAgg(figure)
    return figure


def _specs():
    return [Spec("Hum removed", Measurement("band_max_db", 49.5, 50.5),
                 "<=", -20.0),
            Spec("Heartbeat kept", Measurement("band_min_db", 0.5, 40.0),
                 ">=", -3.0)]


def _texts(figure):
    return [text.get_text() for axes in figure.axes for text in axes.texts]


def test_a_narrow_goal_is_found_and_a_wide_one_is_not():
    specs = _specs()
    assert charts.narrow_goal(FREQ, specs) == 0
    assert charts.narrow_goal(FREQ, specs[1:]) == -1
    assert charts.narrow_goal(FREQ, specs, selected=1) == 0


def test_the_response_gets_a_detail_beside_it_for_a_narrow_goal(
        look, figure):
    targets = charts.response(figure, look, FREQ, [(NOTCH, "")], _specs())
    main, detail = figure.axes
    assert detail.get_position().x0 > main.get_position().x1
    assert main.get_position().width > 1.8 * detail.get_position().width
    assert detail.get_ylim() == main.get_ylim()
    assert [target["kind"] for target in targets] == ["lines", "lines"]
    figure.canvas.draw()                      # and it can be painted
    # A limit is labelled with its number, never with a sentence.
    labels = [text for text in _texts(figure) if "dB" in text]
    assert style.limit(_specs()[0]) in labels
    assert all(len(text) <= 12 for text in labels)


def test_without_detail_or_limits_only_the_response_is_left(look, figure):
    charts.response(figure, look, FREQ, [(NOTCH, "")], _specs(),
                    limits=False, detail=False)
    axes, = figure.axes
    assert len(axes.lines) == 1 and not axes.collections
    assert not [text for text in _texts(figure) if "dB" in text]
    assert axes.get_xlabel() == "Frequency (Hz)"
    assert axes.get_ylabel() == "Level (dB)"


def test_a_limit_is_a_line_with_a_shallow_strip_not_a_filled_region(
        look, figure):
    charts.response(figure, look, FREQ, [(NOTCH, "")], _specs()[1:],
                    detail=False)
    axes, = figure.axes
    bottom, top = axes.get_ylim()
    strip, = axes.collections
    box = strip.get_datalim(axes.transData)
    assert box.y1 == pytest.approx(-3.0)      # it hangs from the limit
    assert 0 < box.height < 0.05 * (top - bottom)
    assert (box.x0, box.x1) == pytest.approx((0.5, 40.0))


def test_two_responses_are_told_apart_by_line_style_too(look, figure):
    targets = charts.response(
        figure, look, FREQ, [(NOTCH, "Selected"), (NOTCH / 3, "Rounded")],
        _specs(), detail=False)
    axes, = figure.axes
    curves = [line for line in axes.lines if len(line.get_xdata()) > 2]
    assert len(curves) == 2
    assert len({str(line.get_linestyle()) for line in curves}) == 2
    assert [name for name, _level in targets[0]["series"]] == [
        "Selected", "Rounded"]


def test_values_mark_the_point_closest_to_each_limit(look, figure):
    charts.response(figure, look, FREQ, [(NOTCH, "")], _specs(),
                    detail=False, markers=True)
    assert any(text.endswith("dB") and "\u2264" not in text
               and "\u2265" not in text for text in _texts(figure))


def _builds(seed, centre):
    values = np.random.default_rng(seed).normal(centre, 2.0, 1024)
    return {"values": values, "passed": values <= -20.0}


def test_the_histogram_has_a_bin_edge_on_the_limit(look, figure):
    spec = _specs()[0]
    targets = charts.histogram(figure, look, [_builds(0, -19.0)], spec)
    axes, = figure.axes
    edges = targets[0]["edges"]
    assert np.isclose(edges, spec.limit).any()
    assert targets[0]["good"].sum() + targets[0]["bad"].sum() == 1024
    # No bar holds both builds that pass and builds that miss the goal
    # the axis shows: the limit is never inside a bar.
    left = edges[:-1] < spec.limit - 1e-9
    assert targets[0]["bad"][left].sum() == 0
    assert targets[0]["good"][~left].sum() == 0
    assert axes.get_xlabel() == "Hum removed (dB)"
    texts = _texts(figure)
    assert style.limit(spec) in texts
    # The two fills are named by the panel's key strip, not in the plot.
    assert not any(text.endswith((" pass", " miss")) for text in texts)
    assert targets[0]["words"] == ("pass", "miss")
    figure.canvas.draw()


def test_before_and_after_are_two_panels_on_one_axis(look, figure):
    spec = _specs()[0]
    before = dict(_builds(0, -19.0), title="Before", rate="33 %")
    after = dict(_builds(1, -23.0), title="After", rate="95 %")
    targets = charts.histogram(figure, look, [before, after], spec)
    top, bottom = figure.axes
    assert top.get_xlim() == bottom.get_xlim()
    assert top.get_ylim() == bottom.get_ylim()    # heights can be compared
    assert (targets[0]["edges"] == targets[1]["edges"]).all()
    assert top.get_position().y0 > bottom.get_position().y1
    texts = _texts(figure)
    assert "Before" in texts and "After" in texts
    assert "33 %" in texts and "95 %" in texts
    figure.canvas.draw()


def test_builds_that_meet_this_goal_but_miss_another_are_explained(
        look, figure):
    """They are the light caps on the passing side of the limit, which
    would otherwise look like a mistake in the drawing."""
    builds = _builds(0, -19.0)
    here = builds["values"] <= -20.0
    builds["passed"] = here & (np.arange(1024) % 10 != 0)
    elsewhere = int(np.count_nonzero(here & ~builds["passed"]))
    assert elsewhere > 0
    targets = charts.histogram(figure, look, [builds], _specs()[0],
                               several=True)
    assert targets[0]["elsewhere"] == elsewhere
    assert targets[0]["words"] == ("pass all goals", "miss a goal")
    assert "%d miss another goal" % elsewhere in _texts(figure)
    # With one goal there is no other goal to miss, and no such note.
    targets = charts.histogram(figure, look, [_builds(0, -19.0)],
                               _specs()[0])
    assert not any("another" in text for text in _texts(figure))


def test_every_build_is_in_a_bin_of_its_own_value(look, figure):
    """The ends of the range once gathered the outliers into one bar."""
    builds = _builds(3, -19.0)
    targets = charts.histogram(figure, look, [builds], _specs()[0])
    edges = targets[0]["edges"]
    assert edges[0] <= builds["values"].min()
    assert edges[-1] >= builds["values"].max()
    counts, _ = np.histogram(builds["values"], bins=edges)
    assert (targets[0]["good"] + targets[0]["bad"] == counts).all()


def test_no_builds_gives_a_plain_message(look, figure):
    empty = {"values": np.array([]), "passed": np.array([], dtype=bool)}
    assert charts.histogram(figure, look, [empty], _specs()[0]) == []
    assert not figure.axes


def test_effects_are_ranked_with_the_largest_on_top(look, figure):
    names = ["r1", "c1", "c2", "r2"]
    total = np.array([0.04, 0.71, 0.35, 0.0])
    alone = np.array([0.01, 0.10, 0.06, 0.0])
    interval = np.stack([total - 0.05, total + 0.05], axis=1)
    targets = charts.effects(
        figure, look, names, total, alone, interval,
        [0.01, 0.05, 0.05, 0.01], [1, 2], "Hum removed")
    rows = targets[0]["rows"]
    assert [row[0] for row in rows] == ["C1", "C2", "R1", "R2"]
    assert list(targets[0]["places"]) == [3, 2, 1, 0]
    axes = figure.axes[0]
    assert axes.get_xlabel() == "Effect on variation in hum removed (%)"
    texts = _texts(figure)
    assert "C1" in texts and style.pct(0.71) in texts
    assert style.tol(0.05) in texts
    # Nothing is drawn below zero, whatever the interval says.
    assert min(row[3] for row in rows) == 0.0
    figure.canvas.draw()


def test_the_envelope_draws_bands_a_median_and_the_same_detail(
        look, figure):
    rng = np.random.default_rng(0)
    levels = NOTCH + rng.normal(0.0, 1.0, (64, 1))
    targets = charts.envelope(figure, look, FREQ, levels, _specs())
    main, detail = figure.axes               # as for a single response
    assert main.collections and main.lines
    assert detail.get_ylim() == main.get_ylim()
    assert [target["kind"] for target in targets] == ["lines", "lines"]
    assert targets[0]["series"][0][0] == "Median"
    figure.canvas.draw()
    charts.envelope(figure, look, FREQ, levels, _specs(), detail=False)
    assert len(figure.axes) == 1


def test_a_curve_cut_off_at_the_bottom_says_how_far_it_goes(look, figure):
    spec = [Spec("Flat", Measurement("band_min_db", 0.5, 20.0), ">=", -3.0)]
    needle = -78.0 * np.exp(-((FREQ - 50.0) / 0.6) ** 2)
    charts.response(figure, look, FREQ, [(needle, "")], spec, detail=False)
    assert "\u2193 \u221278" + "\u00a0" + "dB" in _texts(figure)
    charts.response(figure, look, FREQ, [(NOTCH / 3, "")], spec,
                    detail=False)
    assert not any("\u2193" in text for text in _texts(figure))


def test_a_limit_label_sits_clear_of_its_own_shade(look, figure):
    charts.response(figure, look, FREQ, [(NOTCH, "")], _specs()[1:],
                    detail=False)
    axes, = figure.axes
    figure.canvas.draw()
    strip = axes.collections[0].get_window_extent()
    label = next(text for text in axes.texts if "dB" in text.get_text())
    box = label.get_window_extent()
    assert box.y1 <= strip.y0 + 1 or box.y0 >= strip.y1 - 1


def test_a_needle_is_cut_off_but_a_roll_off_is_shown_whole(look, figure):
    """The notch dips to -30 dB at a few frequencies; a filter rolling
    off spends half the sweep down there."""
    spec = [Spec("Flat", Measurement("band_min_db", 0.5, 20.0), ">=", -3.0)]
    needle = -90.0 * np.exp(-((FREQ - 50.0) / 0.6) ** 2)
    charts.response(figure, look, FREQ, [(needle, "")], spec, detail=False)
    assert figure.axes[0].get_ylim()[0] == pytest.approx(-28.0)
    rolling = -60.0 * FREQ / FREQ[-1]
    charts.response(figure, look, FREQ, [(rolling, "")], spec, detail=False)
    assert figure.axes[0].get_ylim()[0] == pytest.approx(-62.0)


def test_a_wide_sweep_is_logarithmic_with_plain_tick_labels(look, figure):
    freq = np.logspace(0, 5, 101)
    level = -10.0 * np.log10(1.0 + (freq / 100.0) ** 2)
    charts.response(figure, look, freq, [(level, "")], [])
    axes, = figure.axes
    assert axes.get_xscale() == "log"
    figure.canvas.draw()
    labels = [tick.get_text() for tick in axes.get_xticklabels()]
    assert "100" in labels and "1\u202fk" in labels
    assert not any("^" in label or "$" in label for label in labels)


def test_text_scales_with_the_zoom(qapp, figure):
    small = charts.Look(style.palette(False), 1.0)
    large = charts.Look(style.palette(False), 1.5)
    assert large.pt(12) == pytest.approx(1.5 * small.pt(12))
    charts.response(figure, large, FREQ, [(NOTCH, "")], _specs())
    tick = figure.axes[0].get_xticklabels()[0]
    assert tick.get_fontsize() == pytest.approx(large.pt(12))
