"""Shared pytest fixtures for the Design Lab test suite.

Puts eSim's ``src`` tree on sys.path, forces a headless Qt platform for the
few tests that build the dock, and provides small circuits with exact
analytic answers.  Tests that need a simulator use the ``ngspice`` fixture
and skip cleanly where Ngspice is not installed.
"""
import os
import sys

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

_SRC = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _SRC not in sys.path:
    sys.path.insert(0, _SRC)

EXAMPLES = os.path.abspath(os.path.join(_SRC, "..", "Examples"))

# An RC low-pass in the shape eSim writes: lower-case element lines, a
# ``gnd`` node, probe comments, an analysis card and a control block.
RC_NETLIST = """* rc low-pass
r1  in out 1k
c1  out gnd 10u
v1 in gnd  ac 10 0
* u1  in plot_v1
* u2  out plot_v1
.ac dec 20 1Hz 100KHz

* Control Statements
.control
run
print allv > plot_data_v.txt
print alli > plot_data_i.txt
.endc
.end
"""

# A series RLC with the output across the inductor (eSim's
# Series_Resonance example, by another name).
RLC_NETLIST = """* series rlc
r1  in mid 1
l1  out gnd 100m
c1  out mid 10u
v1 in gnd  ac 1 0
* u1  in plot_v1
* u2  out plot_v1
.ac lin 20 1Hz 250Hz
.control
run
.endc
.end
"""


@pytest.fixture(scope="session")
def ngspice():
    """Path of the Ngspice executable, or skip the test.

    Resolved once, before the suite-wide fixture that points HOME at a
    temporary folder hides eSim's simulator configuration, and pinned in
    the environment so every Circuit built by a test finds the same one.
    """
    from designLab.engine import EngineError, find_ngspice
    try:
        path = find_ngspice()
    except EngineError:
        pytest.skip("Ngspice is not installed")
    previous = os.environ.get("ESIM_DESIGNLAB_NGSPICE")
    os.environ["ESIM_DESIGNLAB_NGSPICE"] = path
    yield path
    if previous is None:
        os.environ.pop("ESIM_DESIGNLAB_NGSPICE", None)
    else:
        os.environ["ESIM_DESIGNLAB_NGSPICE"] = previous


@pytest.fixture(scope="session")
def qapp():
    """Session-wide QApplication; reused if one already exists."""
    from PyQt6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    yield app


@pytest.fixture
def rc_path(tmp_path):
    """An RC low-pass netlist on disk (R = 1 kOhm, C = 10 uF)."""
    path = tmp_path / "rc.cir.out"
    path.write_text(RC_NETLIST)
    return str(path)


@pytest.fixture
def rlc_path(tmp_path):
    """A series RLC netlist on disk (R = 1 Ohm, L = 100 mH, C = 10 uF)."""
    path = tmp_path / "rlc.cir.out"
    path.write_text(RLC_NETLIST)
    return str(path)
