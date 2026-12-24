"""How the Design Lab writes a number, and where its colours come from."""
import pytest

from designLab import style

THIN, SPACE = "\u202f", "\u00a0"


class _Spec:
    def __init__(self, comparison, limit):
        self.comparison, self.limit = comparison, limit


def test_a_level_has_a_real_minus_a_space_and_its_unit():
    assert style.db(-24.13) == "\u221224.1" + SPACE + "dB"
    assert style.db(4.1) == "4.1" + SPACE + "dB"
    assert style.db(-0.04) == "0.0" + SPACE + "dB"      # never "-0.0"
    assert style.number(-8.5) == "\u22128.5"


def test_a_limit_carries_its_sign_and_no_needless_decimals():
    assert style.limit(_Spec("<=", -20.0)) == (
        "\u2264" + SPACE + "\u221220" + SPACE + "dB")
    assert style.limit(_Spec(">=", -1.5)) == (
        "\u2265" + SPACE + "\u22121.5" + SPACE + "dB")


def test_shares_close_to_all_or_nothing_keep_a_decimal():
    assert style.pct(0.33) == "33" + THIN + "%"
    assert style.pct(0.9982) == "99.8" + THIN + "%"
    assert style.pct(1.0) == "100" + THIN + "%"
    assert style.pct(0.0) == "0" + THIN + "%"
    assert style.pct(0.004) == "0.4" + THIN + "%"
    assert style.pct(0.0002) == "0" + THIN + "%"
    assert style.pct(0.99996) == "100" + THIN + "%"
    assert style.span(0.31, 0.35) == "31\u201335" + THIN + "%"
    assert style.span(0.9982, 1.0) == "99.8\u2013100" + THIN + "%"


def test_tolerances_counts_lists_and_bands():
    assert style.tol(0.05) == "\u00b15" + THIN + "%"
    assert style.tol(0.001) == "\u00b10.1" + THIN + "%"
    assert style.count(35695) == "35,695"
    assert style.count(4.7e13) == "4.7 \u00d7 10\u00b9\u00b3"
    assert style.listed(["C1"]) == "C1"
    assert style.listed(["C1", "C2"]) == "C1 and C2"
    assert style.listed(["C1", "C2", "C3"]) == "C1, C2 and C3"
    assert style.band(49.5, 50.5) == "49.5\u201350.5" + SPACE + "Hz"
    assert style.band(160.0, None) == "160" + SPACE + "Hz"


def test_a_level_close_to_its_limit_is_not_rounded_onto_it():
    """-25.98 against a limit of -26 is a miss; "-26.0" would read as
    exactly on the limit."""
    assert style.db_near(-25.9783, -26.0) == "\u221225.98" + SPACE + "dB"
    assert style.db_near(-25.9997, -26.0) == "\u221225.9997" + SPACE + "dB"
    assert style.db_near(-24.13, -20.0) == "\u221224.1" + SPACE + "dB"
    assert style.db_near(-20.0, -20.0) == "\u221220.0" + SPACE + "dB"


def test_a_unit_is_told_from_its_figure():
    assert style.split_unit(style.db(-24.1)) == ("\u221224.1", "dB")
    assert style.split_unit(style.pct(0.33)) == ("33", "%")
    assert style.split_unit("3 of 3") == ("3 of 3", "")
    assert style.split_unit("C1, C2, C3") == ("C1, C2, C3", "")


def test_the_readout_sets_a_unit_back_and_an_earlier_value_too(qapp):
    theme = style.palette(False)
    one = style.figure_html(style.db(-24.1), theme)
    assert "\u221224.1" in one and ">" + THIN + "dB<" in one
    assert theme["muted"] in one               # the unit is quieter
    both = style.figure_html("33" + THIN + "% \u2192 95" + THIN + "%", theme)
    before, after = both.split("\u2192")
    assert "33" in before and theme["muted"] in before
    assert "95" in after and theme["text"] in after
    # Words are escaped: a name with a bracket cannot break the markup.
    assert "&lt;b&gt;" in style.figure_html("<b>", theme)


@pytest.mark.parametrize("dark", [False, True])
def test_the_palette_is_neutral_with_one_data_colour(qapp, dark):
    theme = style.palette(dark)
    for key in ("surface", "text", "line", "rule", "hair", "wash",
                "muted", "faint", "data", "passes", "misses", "missed",
                "stale", "ink", "on_ink"):
        assert theme[key].startswith("#"), key
    assert theme["passes"] == theme["data"]
    assert theme["ink"] == theme["text"]       # the filled button is ink
    assert theme["misses"] != theme["data"]
    sheet = style.stylesheet(theme)
    # Flat: no gradient and no shadow anywhere in the panel's own styles.
    assert "gradient" not in sheet and "shadow" not in sheet
    assert "text-transform: none" in sheet


def _luminance(colour):
    parts = [int(colour[i:i + 2], 16) / 255.0 for i in (1, 3, 5)]
    lin = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4
           for c in parts]
    return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]


@pytest.mark.parametrize("dark", [False, True])
def test_pass_and_miss_differ_in_lightness_not_only_in_hue(qapp, dark):
    """So the two fills stay apart in greyscale, on a washed-out
    projector and for every kind of colour vision."""
    theme = style.palette(dark)
    one, two = sorted((_luminance(theme["passes"]),
                       _luminance(theme["misses"])))
    assert (two + 0.05) / (one + 0.05) >= 3.0
    # ... and each stands out from the chart's own background.
    ground = _luminance(theme["surface"])
    for key in ("passes", "misses"):
        fill = _luminance(theme[key])
        high, low = max(fill, ground), min(fill, ground)
        assert (high + 0.05) / (low + 0.05) >= (3.0 if dark else 1.7), key


@pytest.mark.parametrize("dark", [False, True])
def test_text_colours_can_be_read_on_the_surface(qapp, dark):
    theme = style.palette(dark)
    ground = _luminance(theme["surface"])
    for key, least in (("text", 7.0), ("muted", 4.5), ("missed", 4.5),
                       ("stale", 3.0), ("line", 3.0)):
        ink = _luminance(theme[key])
        high, low = max(ink, ground), min(ink, ground)
        assert (high + 0.05) / (low + 0.05) >= least, key


def test_a_pass_rate_never_calls_almost_all_all():
    assert style.rate(1.0) == style.pct(1.0)
    assert style.rate(0.0) == style.pct(0.0)
    assert style.rate(0.33) == style.pct(0.33)
    assert style.rate(8191 / 8192) == "99.99" + THIN + "%"
    assert style.rate(1 / 8192) == "0.01" + THIN + "%"
