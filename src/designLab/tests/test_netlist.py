"""The netlist reader: what it accepts, what it refuses, and why."""
import os

import pytest

from designLab.netlist import (NetlistError, format_value, line_nodes,
                               parse_value, read_netlist)

# Found from this file, so the suite also runs when collected together
# with other packages' tests (each has a conftest of its own).
EXAMPLES = os.path.abspath(os.path.join(
    os.path.dirname(__file__), "..", "..", "..", "Examples"))


@pytest.mark.parametrize("token, expected", [
    ("1k", 1e3), ("4.7K", 4.7e3), ("10u", 10e-6), ("10uF", 10e-6),
    ("100n", 100e-9), ("1meg", 1e6), ("1MEG", 1e6), ("2.2m", 2.2e-3),
    ("1M", 1e-3),            # SPICE: a lone M is milli, in any case
    ("47p", 47e-12), ("1e-9", 1e-9), ("1.5E3", 1.5e3), ("200", 200.0),
    ("1kOhm", 1e3), ("100KHz", 100e3), (".5", 0.5), ("3f", 3e-15),
])
def test_parse_value(token, expected):
    assert parse_value(token) == pytest.approx(expected, rel=1e-12)


@pytest.mark.parametrize("token", ["{rload}", "rmod", "1k+2k", "", "k"])
def test_parse_value_rejects_non_numbers(token):
    with pytest.raises(ValueError):
        parse_value(token)


def test_format_value_round_trips():
    for value in (31830.988618379068, 1e-7, 4.7e3, 1 / 3):
        assert float(format_value(value)) == value
        assert parse_value(format_value(value)) == value


def test_rc_netlist_is_split_into_circuit_and_harness(rc_path):
    deck = read_netlist(rc_path)
    assert [p.name for p in deck.parts] == ["r1", "c1"]
    assert [p.value for p in deck.parts] == [1e3, 10e-6]
    assert deck.probes == ["in", "out"]
    assert deck.ac_sources == ["v1"]
    assert deck.analysis == ".ac dec 20 1Hz 100KHz"
    # The run harness is gone: no control block, no analysis, no .end.
    assert all(not line.startswith(".") for line in deck.body)
    assert not any("plot_data" in line for line in deck.body + deck.header)


def test_nodes_are_read_from_node_positions_only(rc_path):
    deck = read_netlist(rc_path)
    assert deck.nodes() == ["in", "out"]          # no gnd, no values
    assert line_nodes("q1 c b e Q2N2222") == ["c", "b", "e"]
    assert line_nodes("x1 a b ? lm_741 gain=2") == ["a", "b", "?"]
    assert line_nodes("e1 out gnd nt gnd 1") == ["out", "gnd", "nt", "gnd"]


def test_relative_include_becomes_absolute(tmp_path):
    (tmp_path / "NPN.lib").write_text(".model Q2N2222 NPN\n")
    path = tmp_path / "amp.cir.out"
    path.write_text(
        "* amp\n.include NPN.lib\nr1 in b 10k\n"
        "q1 out b gnd Q2N2222\nv1 in gnd ac 1\n.end\n")
    deck = read_netlist(str(path))
    assert len(deck.header) == 1
    target = deck.header[0].split('"')[1]
    assert os.path.isabs(target)
    assert os.path.isfile(target)


def test_continuation_lines_are_folded(tmp_path):
    path = tmp_path / "c.cir.out"
    path.write_text("* c\nr1 in out\n+ 2k\nv1 in gnd ac 1\n.end\n")
    deck = read_netlist(str(path))
    assert deck.part("r1").value == 2e3


def test_expression_valued_parts_are_kept_but_not_tunable(tmp_path):
    path = tmp_path / "p.cir.out"
    path.write_text(
        "* p\n.param rload=1k\nr1 in out {rload}\nr2 out gnd 2k\n"
        "v1 in gnd ac 1\n.end\n")
    deck = read_netlist(str(path))
    assert [p.name for p in deck.parts] == ["r2"]
    assert any("{rload}" in line for line in deck.body)
    assert ".param rload=1k" in deck.header


def test_subcircuit_definitions_are_hoisted_whole(tmp_path):
    path = tmp_path / "s.cir.out"
    path.write_text(
        "* s\n.subckt buf a b\ne1 b 0 a 0 1\nr9 a 0 1meg\n.ends buf\n"
        "x1 in out buf\nr1 out gnd 1k\nv1 in gnd ac 1\n.end\n")
    deck = read_netlist(str(path))
    assert deck.header[0].startswith(".subckt buf")
    assert deck.header[-1] == ".ends buf"
    # r9 lives inside the definition: not one of the circuit's own parts.
    assert [p.name for p in deck.parts] == ["r1"]


@pytest.mark.parametrize("text, reason", [
    ("* x\na1 [in] [out] bridge1\nv1 in gnd ac 1\n.end\n", "XSPICE"),
    ("* x\n.global vdd\nr1 in out 1k\nv1 in gnd ac 1\n.end\n", ".global"),
    ("* x\n.weird 1 2\nr1 in out 1k\n.end\n", "unsupported card"),
    ("* x\n.subckt a b\nr1 b 0 1\nr2 in out 1k\n.end\n", "never closed"),
    ("* x\n.end\n", "no circuit elements"),
])
def test_unsupported_netlists_are_refused_with_a_reason(
        tmp_path, text, reason):
    path = tmp_path / "bad.cir.out"
    path.write_text(text)
    with pytest.raises(NetlistError) as caught:
        read_netlist(str(path))
    assert reason in str(caught.value)


def test_refusal_names_the_line(tmp_path):
    path = tmp_path / "bad.cir.out"
    path.write_text("* x\nr1 in out 1k\na1 [in] [out] bridge1\n.end\n")
    with pytest.raises(NetlistError) as caught:
        read_netlist(str(path))
    assert caught.value.line_no == 3
    assert "a1" in caught.value.line


def _shipped_netlists():
    if not os.path.isdir(EXAMPLES):
        return []
    found = []
    for folder in sorted(os.listdir(EXAMPLES)):
        path = os.path.join(EXAMPLES, folder, folder + ".cir.out")
        if os.path.isfile(path):
            found.append(path)
    return found


@pytest.mark.parametrize("path", _shipped_netlists(),
                         ids=lambda p: os.path.basename(os.path.dirname(p)))
def test_every_shipped_example_is_read_or_refused_cleanly(path):
    """No shipped example may crash the reader: each one either parses
    or is refused with a NetlistError that says why."""
    try:
        deck = read_netlist(path)
    except NetlistError as refusal:
        assert refusal.reason
        return
    assert deck.body


# -- syntax a real netlist can contain (found in review) ----------------
def test_atto_suffix():
    assert parse_value("10aF") == pytest.approx(1e-17, rel=1e-12)


def test_continuation_skips_comments_blanks_and_indentation(tmp_path):
    path = tmp_path / "c.cir.out"
    path.write_text("* c\nr1 in out\n* a note in between\n\n   + 2k\n"
                    "v1 in gnd ac 1 ; drive\n.end\n")
    deck = read_netlist(str(path))
    assert deck.part("r1").value == 2e3
    assert deck.ac_sources == ["v1"]
    assert not any(";" in line for line in deck.body)


def test_unquoted_include_path_with_spaces(tmp_path):
    folder = tmp_path / "my models"
    folder.mkdir()
    (folder / "NPN.lib").write_text(".model Q2N2222 NPN\n")
    path = tmp_path / "a.cir.out"
    path.write_text("* a\n.include %s\nr1 in b 10k\n"
                    "q1 out b gnd Q2N2222\nv1 in gnd ac 1\n.end\n"
                    % (folder / "NPN.lib"))
    deck = read_netlist(str(path))
    target = deck.header[0].split('"')[1]
    assert target.endswith("my models/NPN.lib") and os.path.isfile(target)


def test_global_behind_a_quoted_nested_include_with_spaces(tmp_path):
    folder = tmp_path / "my models"
    folder.mkdir()
    (folder / "bad.inc").write_text(".global vdd\n")
    (tmp_path / "outer.inc").write_text('.include "my models/bad.inc"\n')
    path = tmp_path / "g.cir.out"
    path.write_text("* g\n.include outer.inc\nr1 in out 1k\n"
                    "v1 in gnd ac 1\n.end\n")
    with pytest.raises(NetlistError, match="declares a .global"):
        read_netlist(str(path))


def test_code_model_inside_an_included_subcircuit_is_refused(tmp_path):
    (tmp_path / "timer.sub").write_text(
        ".subckt timer a b\na1 [a] [b] latch1\n.ends timer\n")
    path = tmp_path / "t.cir.out"
    path.write_text("* t\n.include timer.sub\nx1 in out timer\n"
                    "r1 out gnd 1k\nv1 in gnd ac 1\n.end\n")
    with pytest.raises(NetlistError, match="XSPICE code model"):
        read_netlist(str(path))


def test_code_model_inside_an_inline_subcircuit_is_refused(tmp_path):
    path = tmp_path / "i.cir.out"
    path.write_text("* i\n.subckt timer a b\na1 [a] [b] latch1\n"
                    ".ends timer\nx1 in out timer\nr1 out gnd 1k\n"
                    "v1 in gnd ac 1\n.end\n")
    with pytest.raises(NetlistError, match="XSPICE code model"):
        read_netlist(str(path))


def test_unclosed_quote_is_an_error(tmp_path):
    path = tmp_path / "q.cir.out"
    path.write_text('* q\n.include "NPN.lib\nr1 in out 1k\n.end\n')
    with pytest.raises(NetlistError, match="never closed"):
        read_netlist(str(path))


def test_ac_is_read_from_the_source_spec_not_from_node_names(tmp_path):
    path = tmp_path / "s.cir.out"
    path.write_text("* s\nv1 ac gnd dc 5\nv2 in gnd ac=1\n"
                    "r1 in ac 1k\n.end\n")
    deck = read_netlist(str(path))
    assert deck.ac_sources == ["v2"]


def test_line_nodes_on_awkward_lines():
    assert line_nodes("q1 c b e sub Q2N2222") == ["c", "b", "e", "sub"]
    assert line_nodes("q1 c b e Q2N2222 1.5") == ["c", "b", "e"]
    assert line_nodes("e1 out gnd value = {v(in)*2}") == ["out", "gnd"]
    assert line_nodes("x1 in out amp gain = 2") == ["in", "out"]


def test_examples_with_code_models_in_their_subcircuits_are_refused():
    """These parsed cleanly once and then failed inside Ngspice, because
    the engine starts it without code models."""
    path = os.path.join(EXAMPLES, "Astable555", "Astable555.cir.out")
    if not os.path.isfile(path):
        pytest.skip("example not present")
    with pytest.raises(NetlistError, match="XSPICE code model"):
        read_netlist(path)


# -- text as people and Windows really write it ---------------------------
def _netlist(folder, body, encoding="utf-8"):
    path = folder / "x.cir.out"
    path.write_bytes(("* t\n%s\n.end\n" % body).encode(encoding))
    return read_netlist(str(path))


@pytest.mark.parametrize("comment", ["$ load", "; load", "// load"])
def test_a_trailing_comment_does_not_swallow_a_continuation(
        tmp_path, comment):
    deck = _netlist(tmp_path, "r1 in out %s\n+ 1k\nv1 in gnd ac 1"
                    % comment)
    assert deck.body[0] == "r1 in out 1k"
    assert [(p.name, p.value) for p in deck.parts] == [("r1", 1000.0)]


def test_words_in_a_dollar_comment_are_not_nodes_or_sources(tmp_path):
    deck = _netlist(tmp_path, "x1 in out half $ my half\nr1 in out 1k\n"
                              "v1 in gnd dc 1 $ was ac 1")
    assert deck.nodes() == ["in", "out"]
    assert deck.ac_sources == []


def test_a_quoted_path_may_hold_comment_characters(tmp_path):
    folder = tmp_path / "a; b $ c"
    folder.mkdir()
    (folder / "d.lib").write_text(".model d1 d\n")
    deck = _netlist(tmp_path, '.include "a; b $ c/d.lib"\nr1 a 0 1k')
    assert deck.header == ['.include "%s"' % (
        str(folder / "d.lib").replace("\\", "/"))]


def test_a_netlist_in_the_windows_encoding_keeps_its_accents(
        tmp_path, monkeypatch):
    """eSim writes with the system's encoding, not UTF-8, on Windows."""
    monkeypatch.setattr("locale.getpreferredencoding",
                        lambda *_args: "cp1252")
    deck = _netlist(tmp_path, ".include C:/Users/José/d.lib\nr1 a 0 1k\n"
                              "c1 a 0 10µF", encoding="cp1252")
    assert "José/d.lib" in deck.header[0]
    assert deck.part("c1").value == 10e-6


@pytest.mark.parametrize("token, expected", [
    ("10µ", 10e-6), ("4.7μF", 4.7e-6), ("33kΩ", 33e3)])
def test_values_copied_from_a_label_are_read(token, expected):
    assert parse_value(token) == expected


def test_nodes_in_brackets_are_named_without_them():
    assert line_nodes("r1 (in out) 1k") == ["in", "out"]
