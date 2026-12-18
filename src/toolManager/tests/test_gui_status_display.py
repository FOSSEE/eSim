"""Regression tests for the status/version text the two GUIs display.

main.load_installed_versions() feeds the status bar, and
gui_fixed.ToolManagerGUI.update_row() fills the Individual Tools table. Both
used to read a fixed field of the backend's status line, which showed
"latest" (Windows) or the tool name (Linux) as the installed version.

PyQt6 is not installed in CI's unit-test job, so these tests import the two
GUI modules with a minimal stand-in for PyQt6 that is only present while
each test runs. No window is created; update_row() is called on a small fake
"self" holding fake labels.
"""
import subprocess
import sys
import types

import pytest


class _AnythingMeta(type):
    """Lets class-level lookups such as QApplication.processEvents succeed."""

    def __getattr__(cls, name):
        if name.startswith("__"):
            raise AttributeError(name)
        return _Anything()


class _Anything(metaclass=_AnythingMeta):
    """Accepts any construction, call and attribute access (a Qt stand-in)."""

    def __init__(self, *args, **kwargs):
        pass

    def __call__(self, *args, **kwargs):
        return _Anything()

    def __getattr__(self, name):
        return _Anything()


class _QtModule(types.ModuleType):
    """A module whose every attribute is a fresh stand-in class."""

    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        cls = type(name, (_Anything,), {})
        setattr(self, name, cls)
        return cls


@pytest.fixture
def gui(monkeypatch, fresh_import):
    """Return (main, gui_fixed) imported with PyQt6 stubbed out."""
    package = types.ModuleType("PyQt6")
    monkeypatch.setitem(sys.modules, "PyQt6", package)
    for sub in ("QtWidgets", "QtCore", "QtGui"):
        mod = _QtModule(f"PyQt6.{sub}")
        monkeypatch.setitem(sys.modules, f"PyQt6.{sub}", mod)
        setattr(package, sub, mod)
    for name in ("main", "gui_fixed", "status_protocol"):
        monkeypatch.delitem(sys.modules, name, raising=False)

    # fresh_import puts src/toolManager on sys.path and restores the backend
    # modules afterwards; the host platform is kept (the format is set below).
    gui_fixed = fresh_import("gui_fixed", sys.platform)
    main = fresh_import("main", sys.platform)
    yield main, gui_fixed
    for name in ("main", "gui_fixed", "status_protocol"):
        sys.modules.pop(name, None)


def _fake_run(outputs):
    """subprocess.run stand-in answering `backend check <tool> none`."""
    def run(cmd, **kwargs):
        tool = cmd[3]
        return subprocess.CompletedProcess(cmd, 0, stdout=outputs.get(tool, ""), stderr="")
    return run


class TestStatusBar:
    def test_windows_shows_installed_version_not_target(self, gui, monkeypatch):
        main, _ = gui
        monkeypatch.setattr(main, "STATUS_FORMAT", "windows")
        monkeypatch.setattr(main.subprocess, "run", _fake_run({
            "kicad":   "[INFO] probing\ninstalled|9.0.7|latest\n",
            "ngspice": "installed|unknown|latest\n",
            "ghdl":    "not_installed|none|latest\n",
        }))
        versions = main.load_installed_versions()
        assert versions["kicad"] == "9.0.7"          # was "latest"
        assert versions["ngspice"] == "installed"    # was "latest"
        assert versions["ghdl"] == "Not installed"
        assert versions["llvm"] == "Not installed"   # no status line at all

    def test_linux_shows_no_tool_name_or_path(self, gui, monkeypatch):
        main, _ = gui
        monkeypatch.setattr(main, "STATUS_FORMAT", "linux")
        monkeypatch.setattr(main.subprocess, "run", _fake_run({
            "kicad":   "installed|kicad|/usr/bin/kicad\n",
            "ngspice": "installed|ngspice|dpkg\n",
            "ghdl":    "not_installed|ghdl|none\n",
        }))
        versions = main.load_installed_versions()
        assert versions["kicad"] == "installed"      # was "kicad"
        assert versions["ngspice"] == "installed"    # was "dpkg"
        assert versions["ghdl"] == "Not installed"


class _Label:
    def __init__(self):
        self.text = None

    def setText(self, text):
        self.text = text

    def setStyleSheet(self, style):
        pass


class _FakeGUI:
    """The parts of ToolManagerGUI that update_row() touches."""

    def __init__(self):
        self.rows = {"kicad": {"installed": _Label(), "status": _Label()}}
        self.table = types.SimpleNamespace(repaint=lambda: None)
        self.logged = []

    def log(self, msg):
        self.logged.append(msg)


class TestIndividualToolsTable:
    @pytest.mark.parametrize("fmt,output,installed,status", [
        ("windows", "installed|9.0.7|latest",          "9.0.7",                   "✓ Installed"),
        ("windows", "install_failed|not_found|9",      "—",                       "✗ Failed"),
        ("linux",   "installed|kicad|/usr/bin/kicad",  "Installed (ver unknown)", "✓ Installed"),
        ("linux",   "not_installed|kicad|none",        "Not installed",           "✗ Not Installed"),
        ("linux",   "install_failed|kicad|exit_100",   "—",                       "✗ Failed"),
    ])
    def test_installed_column(self, gui, monkeypatch, fmt, output, installed, status):
        _, gui_fixed = gui
        monkeypatch.setattr(gui_fixed, "STATUS_FORMAT", fmt)
        fake = _FakeGUI()
        gui_fixed.ToolManagerGUI.update_row(fake, "kicad", output)
        assert fake.rows["kicad"]["installed"].text == installed
        assert fake.rows["kicad"]["status"].text == status

    def test_failure_reason_goes_to_the_log(self, gui, monkeypatch):
        _, gui_fixed = gui
        monkeypatch.setattr(gui_fixed, "STATUS_FORMAT", "linux")
        fake = _FakeGUI()
        gui_fixed.ToolManagerGUI.update_row(fake, "kicad", "install_failed|kicad|exit_100")
        assert "kicad: install_failed (exit_100)" in fake.logged

    def test_no_status_line(self, gui, monkeypatch):
        _, gui_fixed = gui
        fake = _FakeGUI()
        gui_fixed.ToolManagerGUI.update_row(fake, "kicad", "Command failed: boom")
        assert fake.rows["kicad"]["installed"].text == "Error"
        assert fake.rows["kicad"]["status"].text == "No Status"
