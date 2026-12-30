"""Regression tests for projManagement.Validation.

Covers project-input validation:
  - validateSub returns an explicit "NOSUBCKT" when a .sub file exists but
    holds no ".subckt" line (previously fell off the end returning None, which
    string-comparing callers turned into a confusing wrong-branch message).
  - validateSubcir no longer raises IndexError on a bare ".subckt" line.
"""

import os
import sys
import tempfile
import shutil

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.dirname(os.path.dirname(HERE))       # .../src
if SRC not in sys.path:
    sys.path.insert(0, SRC)

from projManagement.Validation import Validation    # noqa: E402


def _tmpdir():
    return tempfile.mkdtemp(prefix="esim_sub_")


def _write(path, text):
    with open(path, "w") as fh:
        fh.write(text)


def test_validate_sub_true_and_port():
    d = _tmpdir()
    try:
        _write(os.path.join(d, "ua741.sub"),
               ".subckt ua741 6 7 3\n.ends ua741\n")
        v = Validation()
        assert v.validateSub(d, 3) == "True"
        assert v.validateSub(d, 2) == "PORT"
    finally:
        shutil.rmtree(d, ignore_errors=True)


def test_validate_sub_nosubckt():
    """.sub file with no .subckt line -> explicit NOSUBCKT, never None."""
    d = _tmpdir()
    try:
        _write(os.path.join(d, "empty.sub"),
               "* just a comment\n\n* another comment\n")
        v = Validation()
        assert v.validateSub(d, 3) == "NOSUBCKT"
    finally:
        shutil.rmtree(d, ignore_errors=True)


def test_validate_sub_no_file():
    d = _tmpdir()
    try:
        assert Validation().validateSub(d, 3) == "DIREC"
    finally:
        shutil.rmtree(d, ignore_errors=True)


def test_validate_subcir_bare_subckt_line_no_indexerror():
    """A first content line of exactly '.subckt' must not raise IndexError."""
    d = _tmpdir()
    try:
        path = os.path.join(d, "bad.sub")
        _write(path, ".subckt\n.ends\n")
        # Should return False cleanly (malformed first line), not crash.
        assert Validation().validateSubcir(path, "bad") is False
    finally:
        shutil.rmtree(d, ignore_errors=True)


# -- SPICE is case-insensitive -----------------------------------------------
# Vendor models are usually written in upper case (".SUBCKT X ... .ENDS X");
# eSim ships some itself (SubcircuitLibrary/MCP73831/mcp73831_01.sub).

# IR2130.sub as shipped: three upper-case helper subcircuits come BEFORE the
# part's own definition, so "the first .subckt" is the wrong one to read.
_IR2130_HELPERS = (
    ".SUBCKT MY_INV A Y VDD VSS\n.ENDS MY_INV\n"
    ".SUBCKT MY_AND A B Y VDD VSS\n.ENDS MY_AND\n"
    ".SUBCKT MY_SRFF S R CLK SET RST Q QBAR VDD VSS\n.ENDS MY_SRFF\n")
_IR2130_MAIN = (
    ".subckt IR2130 HIN1 HIN2 HIN3 LIN1 LIN2 LIN3 ITRIP VCC VSS VB1 VS1 HO1"
    " VB2 VS2 HO2 VB3 VS3 HO3 LO1 LO2 LO3 COM\n.ends IR2130\n")


def test_validate_sub_accepts_an_upper_case_subckt(tmp_path):
    _write(str(tmp_path / "opamp.sub"),
           "* vendor model\n.SUBCKT opamp 1 2 3\nR1 1 2 1k\n.ENDS opamp\n")
    v = Validation()
    assert v.validateSub(str(tmp_path), 3) == "True"
    assert v.validateSub(str(tmp_path), 2) == "PORT"


def test_validate_sub_matches_the_name_in_any_case(tmp_path):
    _write(str(tmp_path / "lm358.sub"),
           ".SubCkt LM358 1 2 3 4 5\n.Ends LM358\n")
    assert Validation().validateSub(str(tmp_path), 5) == "True"


def test_validate_sub_reads_its_own_definition_not_a_helper(tmp_path):
    _write(str(tmp_path / "drv.sub"),
           ".subckt helper a b\n.ends helper\n"
           ".subckt drv in out vdd gnd\n.ends drv\n")
    v = Validation()
    assert v.validateSub(str(tmp_path), 4) == "True"
    assert v.validateSub(str(tmp_path), 2) == "PORT"


def test_validate_sub_ir2130_keeps_its_22_ports(tmp_path):
    _write(str(tmp_path / "IR2130.sub"), _IR2130_HELPERS + _IR2130_MAIN)
    v = Validation()
    assert v.validateSub(str(tmp_path), 22) == "True"
    assert v.validateSub(str(tmp_path), 4) == "PORT"     # MY_INV's count


def test_validate_sub_helper_first_name_in_another_case(tmp_path):
    """Helpers first AND the part's name cased differently from its file."""
    _write(str(tmp_path / "ir2130.sub"), _IR2130_HELPERS + _IR2130_MAIN)
    v = Validation()
    assert v.validateSub(str(tmp_path), 22) == "True"
    assert v.validateSub(str(tmp_path), 4) == "PORT"


def test_validate_sub_without_a_named_definition_uses_the_first(tmp_path):
    _write(str(tmp_path / "block.sub"),
           ".SUBCKT inner a b c\n.ENDS inner\n")
    assert Validation().validateSub(str(tmp_path), 3) == "True"


def test_validate_subcir_accepts_upper_case_keywords(tmp_path):
    path = str(tmp_path / "MCP73831.sub")
    _write(path, "* Microchip model\n.SUBCKT MCP73831 STAT VSS VBAT VDD PROG\n"
                 "R1 STAT VSS 1k\n.ENDS MCP73831\n")
    assert Validation().validateSubcir(path, "MCP73831") is True


def test_validate_subcir_matches_the_name_in_any_case(tmp_path):
    path = str(tmp_path / "lm358.sub")
    _write(path, ".SUBCKT LM358 1 2 3 4 5\n.ENDS LM358\n")
    assert Validation().validateSubcir(path, "lm358") is True


def test_validate_subcir_lower_case_still_accepted(tmp_path):
    path = str(tmp_path / "ua741.sub")
    _write(path, ".subckt ua741 6 7 3\nR1 6 7 1k\n.ends ua741\n")
    assert Validation().validateSubcir(path, "ua741") is True


def test_validate_subcir_still_rejects_another_name(tmp_path):
    path = str(tmp_path / "ua741.sub")
    _write(path, ".SUBCKT other 6 7 3\n.ENDS other\n")
    assert Validation().validateSubcir(path, "ua741") is False
