"""Tests for status_protocol.py: how the GUI reads a backend's status line.

The two backends fill the fields of ``state|field2|field3`` differently
(Windows: version|target, Linux: tool|location). The GUI used to read one
fixed field for both, which showed "latest" as the installed version on
Windows and the tool's name on Linux. The second half of this file feeds the
parser the REAL output of each backend (with tools and package managers
faked), so a change on either side that breaks the other is caught.
"""
import contextlib

import pytest


@pytest.fixture
def sp(fresh_import):
    return fresh_import("status_protocol", "linux")


# --------------------------------------------------------------------------- #
#  parse_status_line
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("line,state,version,detail", [
    ("installed|9.0.7|latest",         "installed",      "9.0.7",   "latest"),
    ("installed|unknown|latest",       "installed",      "unknown", "latest"),
    ("installed|none|latest",          "installed",      "unknown", "latest"),
    ("wrong_version|8.0.9|9",          "wrong_version",  "8.0.9",   "9"),
    ("not_installed|none|latest",      "not_installed",  None,      "latest"),
    ("install_failed|not_found|42",    "install_failed", None,      "not_found"),
    ("update_failed|choco_error|7",    "update_failed",  None,      "choco_error"),
    ("uninstall_failed|still_found|none", "uninstall_failed", None, "still_found"),
    ("not_supported|none|none",        "not_supported",  None,      "none"),
    ("error|none|Operation timed out", "error",          None,      "Operation timed out"),
])
def test_windows_lines(sp, line, state, version, detail):
    assert sp.parse_status_line(line, sp.WINDOWS) == sp.ToolStatus(state, version, detail)


@pytest.mark.parametrize("line,state,version,detail", [
    ("installed|kicad|/usr/bin/kicad",   "installed",      "unknown", "/usr/bin/kicad"),
    ("installed|esim|dpkg",              "installed",      "unknown", "dpkg"),
    ("not_installed|kicad|none",         "not_installed",  None,      "none"),
    ("install_failed|kicad|exit_100",    "install_failed", None,      "exit_100"),
    ("uninstall_failed|esim|still_found", "uninstall_failed", None,   "still_found"),
    ("not_supported|kicad|apk",          "not_supported",  None,      "apk"),
    ("error|none|boom",                  "error",          None,      "boom"),
])
def test_linux_lines(sp, line, state, version, detail):
    assert sp.parse_status_line(line, sp.LINUX) == sp.ToolStatus(state, version, detail)


@pytest.mark.parametrize("line", [
    "",
    "[INFO] Using pkexec for elevation.",
    "installed|9.0.7",                      # too few fields
    "installed|a|b|c",                      # too many fields
    "done|9.0.7|latest",                    # not a status state
    "Get:1 http://archive.ubuntu.com noble InRelease",
])
@pytest.mark.parametrize("fmt", ["windows", "linux"])
def test_non_status_lines_are_ignored(sp, line, fmt):
    assert sp.parse_status_line(line, fmt) is None


def test_backend_format(sp):
    assert sp.backend_format(True) == sp.WINDOWS
    assert sp.backend_format(False) == sp.LINUX


# --------------------------------------------------------------------------- #
#  last_status
# --------------------------------------------------------------------------- #
def test_last_status_takes_the_last_status_line(sp):
    out = "\n".join([
        "[1/2] Installing ngspice 42 via Chocolatey...",
        "installed|41|latest",               # an earlier line must not win
        "C:\\x\\tool_manager_windows.py:12: SyntaxWarning: invalid escape",
        "install_failed|not_found|42",
        "[INFO] trailing noise",
    ])
    assert sp.last_status(out, sp.WINDOWS) == sp.ToolStatus("install_failed", None, "not_found")


def test_last_status_without_a_status_line(sp):
    assert sp.last_status("Command failed: boom\n", sp.WINDOWS) is None
    assert sp.last_status("", sp.LINUX) is None


# --------------------------------------------------------------------------- #
#  Display text
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("status,text", [
    (("installed", "9.0.7", "latest"), "9.0.7"),
    (("installed", "unknown", "/usr/bin/kicad"), "installed"),
    (("not_installed", None, "none"), "Not installed"),
    (("install_failed", None, "not_found"), "Not installed"),
    (("error", None, "boom"), "Not installed"),
])
def test_status_bar_text(sp, status, text):
    assert sp.status_bar_text(sp.ToolStatus(*status)) == text


def test_status_bar_text_without_status(sp):
    assert sp.status_bar_text(None) == "Not installed"


@pytest.mark.parametrize("status,text", [
    (("installed", "9.0.7", "latest"), "9.0.7"),
    (("installed", "unknown", "dpkg"), "Installed (ver unknown)"),
    (("wrong_version", "8.0.9", "9"), "8.0.9"),
    (("not_installed", None, "none"), "Not installed"),
    (("install_failed", None, "not_found"), "—"),
    (("uninstall_failed", None, "still_found"), "—"),
    (("not_supported", None, "apk"), "—"),
    (("error", None, "boom"), "—"),
])
def test_installed_column_text(sp, status, text):
    assert sp.installed_column_text(sp.ToolStatus(*status)) == text


# --------------------------------------------------------------------------- #
#  Contract: real backend output -> parser -> display text
# --------------------------------------------------------------------------- #
class TestLinuxBackendOutput:
    @pytest.fixture
    def tml(self, fresh_import, monkeypatch):
        monkeypatch.delenv("WSL_DISTRO_NAME", raising=False)
        mod = fresh_import("tool_manager_linux", "linux")
        monkeypatch.setattr(mod, "_IS_WSL", False)
        # pacman: no dpkg fallback, so only the faked PATH lookup decides.
        monkeypatch.setattr(mod, "detect_package_manager", lambda: "pacman")
        return mod

    def test_installed_tool_shows_no_tool_name_or_path(self, tml, sp, monkeypatch, capsys):
        monkeypatch.setattr(tml, "_which_native",
                            lambda b: "/usr/bin/kicad" if b == "kicad" else None)
        tml.check_tool("kicad", "none")
        status = sp.last_status(capsys.readouterr().out, sp.LINUX)
        assert status == sp.ToolStatus("installed", "unknown", "/usr/bin/kicad")
        # Before the fix: "kicad" (the tool name) in both places.
        assert sp.status_bar_text(status) == "installed"
        assert sp.installed_column_text(status) == "Installed (ver unknown)"

    def test_missing_tool_is_not_shown_as_installed(self, tml, sp, monkeypatch, capsys):
        monkeypatch.setattr(tml, "_which_native", lambda b: None)
        tml.check_tool("ngspice", "none")
        status = sp.last_status(capsys.readouterr().out, sp.LINUX)
        assert status.state == "not_installed"
        assert sp.status_bar_text(status) == "Not installed"
        # Before the fix the table showed "ngspice" here.
        assert sp.installed_column_text(status) == "Not installed"

    def test_failed_install_reports_its_reason(self, tml, sp, monkeypatch, capsys):
        monkeypatch.setattr(tml, "detect_package_manager", lambda: "apt")
        monkeypatch.setattr(tml, "_run_elevated", lambda args: 100)
        monkeypatch.setattr(tml, "_apt_lock", lambda pm="apt": contextlib.nullcontext())
        tml.install_tool("kicad", "latest")
        status = sp.last_status(capsys.readouterr().out, sp.LINUX)
        assert status == sp.ToolStatus("install_failed", None, "exit_100")
        assert sp.installed_column_text(status) == "—"


class TestWindowsBackendOutput:
    @pytest.fixture
    def tmw(self, fresh_import):
        # Imported with a non-Windows platform, as in the other Windows tests,
        # so the module does not re-wrap sys.stdout.
        return fresh_import("tool_manager_windows", "linux")

    def test_installed_version_not_target(self, tmw, sp, monkeypatch, capsys):
        monkeypatch.setattr(tmw, "find_kicad_fixed",
                            lambda v=None: (r"C:\Program Files\KiCad\9.0\bin\kicad.exe", "9.0.7"))
        tmw.check_kicad("none")
        status = sp.last_status(capsys.readouterr().out, sp.WINDOWS)
        assert status == sp.ToolStatus("installed", "9.0.7", "latest")
        # Before the fix the status bar showed "latest" (the target).
        assert sp.status_bar_text(status) == "9.0.7"
        assert sp.installed_column_text(status) == "9.0.7"

    def test_unknown_version(self, tmw, sp, monkeypatch, capsys):
        monkeypatch.setattr(tmw, "find_ngspice_safe",
                            lambda v=None: (r"C:\Program Files\ngspice\bin\ngspice.exe", "unknown"))
        tmw.check_ngspice("none")
        status = sp.last_status(capsys.readouterr().out, sp.WINDOWS)
        assert sp.status_bar_text(status) == "installed"
        assert sp.installed_column_text(status) == "Installed (ver unknown)"

    def test_not_installed(self, tmw, sp, monkeypatch, capsys):
        monkeypatch.setattr(tmw, "find_kicad_fixed", lambda v=None: (None, None))
        tmw.check_kicad("none")
        status = sp.last_status(capsys.readouterr().out, sp.WINDOWS)
        assert status.state == "not_installed"
        assert sp.status_bar_text(status) == "Not installed"
        assert sp.installed_column_text(status) == "Not installed"

    def test_wrong_version_shows_the_installed_one(self, tmw, sp, monkeypatch, capsys):
        monkeypatch.setattr(tmw, "find_kicad_fixed",
                            lambda v=None: (r"C:\Program Files\KiCad\9.0\bin\kicad.exe", "9.0.7"))
        tmw.check_kicad("8")
        status = sp.last_status(capsys.readouterr().out, sp.WINDOWS)
        assert status == sp.ToolStatus("wrong_version", "9.0.7", "8")
        assert sp.installed_column_text(status) == "9.0.7"

    def test_failure_reason_is_not_shown_as_a_version(self, tmw, sp, capsys):
        tmw._report_install_result("ngspice", None, None, "42")
        status = sp.last_status(capsys.readouterr().out, sp.WINDOWS)
        assert status == sp.ToolStatus("install_failed", None, "not_found")
        # Before the fix the table showed "not_found" in the Installed column.
        assert sp.installed_column_text(status) == "—"
