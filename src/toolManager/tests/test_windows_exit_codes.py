"""Exit codes of tool_manager_windows.main().

The Windows backend used to exit 0 whatever happened, so callers could only
guess success from the printed text. It now exits like the Linux backend:
0 ok, 1 failed, 3 not supported, based on the last status line it printed
(the line the GUI reads). Tool functions are faked; nothing is installed.
"""
import pytest


@pytest.fixture
def tmw(fresh_import):
    return fresh_import("tool_manager_windows", "linux")


def _fake(*lines):
    """A tool function that prints the given status lines via print_status."""
    def fn(tmw):
        def run(version, upgrade=False):
            for state in lines:
                tmw.print_status(state, "x", version)
        return run
    return fn


@pytest.mark.parametrize("state,code", [
    ("installed", 0),
    ("not_installed", 0),
    ("wrong_version", 0),    # a check that worked: it reports a fact
    ("install_failed", 1),
    ("update_failed", 1),
    ("uninstall_failed", 1),
    ("error", 1),
    (None, 1),               # nothing printed: the result is unknown
    ("not_supported", 3),
])
def test_exit_code_for_check(tmw, state, code):
    assert tmw.exit_code_for(state, "check") == code


@pytest.mark.parametrize("cmd,state,code", [
    ("install",   "installed",        0),
    ("install",   "wrong_version",    1),   # requested version not reached
    ("install",   "not_installed",    1),
    ("update",    "installed",        0),
    ("update",    "wrong_version",    1),
    ("update",    "install_failed",   1),   # updates reuse the install code
    ("uninstall", "not_installed",    0),
    ("uninstall", "installed",        1),   # still there
    ("uninstall", "wrong_version",    1),
    ("install",   "not_supported",    3),
    ("uninstall", "not_supported",    3),
])
def test_exit_code_for_changes(tmw, cmd, state, code):
    assert tmw.exit_code_for(state, cmd) == code


def test_chocolatey_present_at_another_version_is_not_a_successful_install(tmw, monkeypatch, capsys):
    # install_chocolatey only runs a check when Chocolatey is already there,
    # which ends in wrong_version: the requested version was not installed.
    monkeypatch.setattr(tmw, "find_chocolatey",
                        lambda target: (r"C:\ProgramData\chocolatey\bin\choco.exe", "1.4.0"))

    assert tmw.main(["install", "chocolatey", "2.2.2"]) == tmw.EXIT_FAILED
    assert "wrong_version|1.4.0|2.2.2" in capsys.readouterr().out
    assert tmw.main(["check", "chocolatey", "2.2.2"]) == tmw.EXIT_OK


@pytest.mark.parametrize("cmd,lines,code", [
    ("install",   ["installed"],                      0),
    ("install",   ["install_failed"],                 1),   # used to exit 0
    ("update",    ["update_failed"],                  1),   # used to exit 0
    ("uninstall", ["not_installed"],                  0),
    ("uninstall", ["uninstall_failed"],               1),   # used to exit 0
    ("check",     ["not_installed"],                  0),   # a check that worked
    ("check",     ["wrong_version"],                  0),
    ("install",   ["wrong_version"],                  1),
    ("uninstall", ["installed"],                      1),
    ("check",     ["error"],                          1),
    ("install",   [],                                 1),   # no status at all
    ("install",   ["installed", "install_failed"],    1),   # the last line counts
    ("install",   ["install_failed", "installed"],    0),
])
def test_main_exit_code_follows_the_last_status(tmw, monkeypatch, cmd, lines, code):
    fake = _fake(*lines)(tmw)
    monkeypatch.setitem(tmw.TOOLS, "kicad", (fake, fake, fake))

    assert tmw.main([cmd, "kicad", "latest"]) == code


def test_unknown_tool_is_not_supported(tmw, capsys):
    assert tmw.main(["install", "nosuchtool", "latest"]) == tmw.EXIT_UNSUPPORTED
    assert capsys.readouterr().out.strip().endswith("not_supported|none|none")


def test_uninstall_without_an_uninstaller_is_not_supported(tmw):
    assert tmw.TOOLS["chocolatey"][2] is None
    assert tmw.main(["uninstall", "chocolatey", "none"]) == tmw.EXIT_UNSUPPORTED


def test_real_install_of_an_unsupported_ghdl_version(tmw, capsys):
    # install_ghdl rejects the version before downloading anything.
    assert tmw.main(["install", "ghdl", "0.0.1"]) == tmw.EXIT_UNSUPPORTED
    assert "not_supported|none|0.0.1" in capsys.readouterr().out


def test_each_run_starts_without_an_earlier_state(tmw, monkeypatch):
    failing = _fake("install_failed")(tmw)
    silent = _fake()(tmw)
    monkeypatch.setitem(tmw.TOOLS, "kicad", (failing, failing, failing))
    monkeypatch.setitem(tmw.TOOLS, "ngspice", (silent, silent, silent))

    assert tmw.main(["install", "kicad", "latest"]) == 1
    # A run that prints nothing must not inherit the previous run's state.
    assert tmw.main(["install", "ngspice", "latest"]) == 1
    monkeypatch.setitem(tmw.TOOLS, "ngspice", (_fake("installed")(tmw),) * 3)
    assert tmw.main(["install", "ngspice", "latest"]) == 0
