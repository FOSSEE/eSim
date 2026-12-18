
# ==============================================================================
# test_convert_characterization.py -- regression tests for netlist conversion.
#
# Covers:
# - KiCad built-in sine source recognition.
# - Sine source recognition with and without whitespace before "(".
# - Adjacent IC component processing.
# - Single-pass modelParamXML indexing.
# - Grouped subcircuit fan-out and netlist generation.
# - Preservation of nonzero sine phase during conversion.
# ==============================================================================

import os
import sys
import shutil
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
PKG = os.path.dirname(HERE)
SRC = os.path.dirname(PKG)

for _p in (SRC, PKG):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from kicadtoNgspice import Convert, TrackWidget  # noqa: E402
from kicadtoNgspice import Processing  # noqa: E402


def test_kicad_builtin_sine_source_is_recognized_as_sine():
    proc = Processing.PrcocessNetlist()
    schematic = [
        "v1 net__r1_pad1 0 dc 0 sin( 0 1 1k 0 0 0 ) ac 1"
    ]
    sources = []

    proc.insertSpecialSourceParam(schematic, sources)

    assert len(sources) == 1, sources
    assert sources[0][2] == "sine", sources[0]
    assert sources[0][0] == 0, sources[0]


def test_kicad_builtin_sine_source_allows_whitespace_before_parenthesis():
    proc = Processing.PrcocessNetlist()
    schematic = [
        "v1 net__r1_pad1 0 dc 0 SIN ( 0 1 1k 0 0 0 ) ac 1"
    ]
    sources = []

    proc.insertSpecialSourceParam(schematic, sources)

    assert len(sources) == 1, sources
    assert sources[0][2] == "sine", sources[0]
    assert sources[0][0] == 0, sources[0]


def test_two_adjacent_ic_components_are_both_processed():
    # Two adjacent u* components must both survive processing.
    proc = Processing.PrcocessNetlist()
    schematic = ["u1 1 ic", "u2 2 ic"]

    out_sch, _out_opt, model_list, unknown, multiple, _plot = (
        proc.convertICintoBasicBlocks(list(schematic), [], [], [])
    )

    ref_names = {entry[3] for entry in model_list}
    assert ref_names == {"u1", "u2"}, ref_names

    assert "* u1 1 ic" in out_sch
    assert "* u2 2 ic" in out_sch
    assert unknown == [] and multiple == []


def test_modelparamxml_indexed_with_a_single_walk(monkeypatch):
    # Several model components should require only one os.walk.
    calls = {"n": 0}
    real_walk = os.walk

    def counting_walk(path):
        calls["n"] += 1
        return real_walk(path)

    monkeypatch.setattr(Processing.os, "walk", counting_walk)

    proc = Processing.PrcocessNetlist()
    schematic = [
        "u1 1 2 zzznotamodel",
        "u2 3 4 zzznotamodel",
        "u3 5 6 zzznotamodel",
    ]

    _s, _o, _m, unknown, _mult, _p = (
        proc.convertICintoBasicBlocks(list(schematic), [], [], [])
    )

    assert calls["n"] == 1, calls["n"]
    assert unknown.count("zzznotamodel") == 3


def _sub_dir(name, nports):
    directory = tempfile.mkdtemp(prefix="esim_char_")
    sub = os.path.join(directory, name)
    os.makedirs(sub)

    ports = " ".join(str(i) for i in range(nports))

    with open(os.path.join(sub, name + ".sub"), "w") as f:
        f.write(
            ".subckt %s %s\n.ends %s\n" % (name, ports, name)
        )

    return sub


def _convert(schematic, kicad_file, track):
    return Convert.Convert(None, None, list(schematic), kicad_file, track)


def test_grouped_subcircuit_fanout_produces_one_include_and_rewrites_lines():
    sub = _sub_dir("myamp", 3)
    proj = tempfile.mkdtemp(prefix="esim_proj_")
    kicad_file = os.path.join(proj, "proj.cir")

    try:
        schematic = [
            "x1 a b c lm_741",
            "x2 d e f lm_741",
        ]

        track = TrackWidget.TrackWidget()
        track.subcircuitTrack = {
            "x1": sub,
            "x2": sub,
        }

        track.subcircuitList = {
            "projx1": schematic[0].split(),
            "projx2": schematic[1].split(),
        }

        conv = _convert(schematic, kicad_file, track)
        out = conv.addSubcircuit(list(schematic), kicad_file)

        includes = [
            line for line in out if line.startswith(".include")
        ]
        assert includes == [".include myamp.sub"], includes

        body = [
            line for line in out
            if line and not line.startswith(".include")
        ]

        assert body[0].split()[-1] == "myamp"
        assert body[1].split()[-1] == "myamp"
        assert body[0].split()[0] == "x1"
        assert body[1].split()[0] == "x2"

        assert os.path.exists(os.path.join(proj, "myamp.sub"))

    finally:
        shutil.rmtree(sub, ignore_errors=True)
        shutil.rmtree(proj, ignore_errors=True)


class FakeEntry:
    def __init__(self, value):
        self.value = value

    def text(self):
        return self.value


def test_sine_source_preserves_nonzero_phase():
    entries = {
        1: FakeEntry("0"),
        2: FakeEntry("1"),
        3: FakeEntry("1k"),
        4: FakeEntry("0"),
        5: FakeEntry("2"),
        6: FakeEntry("45"),
    }

    schematic = [
        "v1 in 0 SIN( 0 1 1k 0 0 0 ) AC 1"
    ]
    source_track = [[0, "sine", 1, 6]]

    converter = Convert.Convert(
        source_track,
        entries,
        schematic,
        "test.cir",
    )

    converter.addSourceParameter()

    assert converter.sourcelistvalue == [
        [0, "v1 in 0 SIN(0 1 1k 0 2 45) AC 1"]
    ]
    assert converter.errors == []


# -- standalone runner ---------------------------------------------------------

def _main():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

    functions = [
        value
        for key, value in sorted(globals().items())
        if key.startswith("test_")
    ]

    failed = 0

    for function in functions:
        try:
            function()
            print("PASS  " + function.__name__)

        except AssertionError as error:
            failed += 1
            print("FAIL  " + function.__name__ + "  " + str(error))

        except Exception as error:  # noqa: BLE001
            failed += 1
            import traceback
            print("ERROR " + function.__name__ + "  " + repr(error))
            traceback.print_exc()

    print("\n==== %d / %d PASS ====" % (
        len(functions) - failed,
        len(functions),
    ))

    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(_main())


def test_legacy_five_parameter_sine_source_conversion():
    entries = {
        1: FakeEntry("0"),
        2: FakeEntry("1"),
        3: FakeEntry("1k"),
        4: FakeEntry("0"),
        5: FakeEntry("2"),
    }

    schematic = ["v1 in 0 sine ( 0 1 1k 0 2 )"]
    source_track = [[0, "sine", 1, 5]]

    converter = Convert.Convert(
        source_track,
        entries,
        schematic,
        "test.cir",
    )

    converter.addSourceParameter()

    assert converter.sourcelistvalue == [
        [0, "v1 in 0 sine (0 1 1k 0 2)"]
    ]
    assert converter.errors == []
