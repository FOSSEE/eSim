"""Real-PyQt6 tests: one install/update/uninstall at a time, and no unsafe close.

These build the actual Tool Manager windows offscreen and point them at a
fake backend script that only sleeps and records when each command starts
and ends, so nothing is installed. They need PyQt6 and are skipped where it
is not installed (CI's unit-test job does not install it).

Before the fix:
  * a second Quick Setup confirmation replaced the running QThread and Qt
    aborted the whole process (Windows exit status 0xC0000409);
  * ticking several tools in Individual Tools installed them in parallel;
  * the main window and Individual Tools could install at the same time;
  * the windows closed while an installation was still running.
"""
import os
import sys
import textwrap
import time

import pytest

pytest.importorskip("PyQt6.QtWidgets")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtWidgets import QApplication, QMessageBox  # noqa: E402
from PyQt6.QtTest import QTest  # noqa: E402

FAKE_BACKEND = textwrap.dedent('''
    import os, sys, time
    cmd, tool, version = sys.argv[1:4]
    if cmd == "check":
        print(f"not_installed|none|{version}", flush=True)
        sys.exit(0)
    log = os.environ["FAKE_BACKEND_LOG"]
    with open(log, "a") as f:
        f.write(f"start {cmd} {tool} {time.time():.4f}\\n")
    print(f"[FAKE] {cmd} {tool}", flush=True)
    time.sleep(float(os.environ.get("FAKE_BACKEND_SECONDS", "0.4")))
    with open(log, "a") as f:
        f.write(f"end {cmd} {tool} {time.time():.4f}\\n")
    if tool in os.environ.get("FAKE_BACKEND_FAIL", "").split(","):
        print(f"{cmd}_failed|fake_error|{version}", flush=True)
        sys.exit(1)
    print("not_installed|none|none" if cmd == "uninstall"
          else f"installed|1.0|{version}", flush=True)
''')

_GUI_MODULES = ("main", "gui_fixed", "status_protocol", "operation_guard")


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication(sys.argv)


@pytest.fixture
def env(qapp, fresh_import, monkeypatch, tmp_path):
    """Fresh GUI modules wired to the fake backend; QMessageBox auto-answered."""
    backend = tmp_path / "fake_backend.py"
    backend.write_text(FAKE_BACKEND)
    log = tmp_path / "runs.log"
    monkeypatch.setenv("FAKE_BACKEND_LOG", str(log))

    for name in _GUI_MODULES:
        monkeypatch.delitem(sys.modules, name, raising=False)
    gui_fixed = fresh_import("gui_fixed", sys.platform)
    main = fresh_import("main", sys.platform)
    monkeypatch.setattr(gui_fixed, "BACKEND", backend)
    monkeypatch.setattr(main, "BACKEND", backend)
    # Linux asks for a sudo password before installing; not under test here.
    monkeypatch.setattr(gui_fixed.ToolManagerGUI, "get_sudo_password", lambda self: True)

    messages = []

    def answer(kind, ret):
        def f(*args, **kwargs):
            messages.append((kind, args[1] if len(args) > 1 else ""))
            return ret
        return staticmethod(f)

    for kind in ("question", "warning"):
        monkeypatch.setattr(QMessageBox, kind, answer(kind, QMessageBox.StandardButton.Yes))
    for kind in ("information", "critical"):
        monkeypatch.setattr(QMessageBox, kind, answer(kind, QMessageBox.StandardButton.Ok))

    class Env:
        pass

    e = Env()
    e.main, e.gui_fixed, e.messages, e.log = main, gui_fixed, messages, log
    e.guard = sys.modules["operation_guard"].GUARD
    e.windows = []
    yield e

    # Never leave a running QThread behind: Qt aborts if one is destroyed.
    wait_until(lambda: not e.guard.busy, timeout=30)
    for w in e.windows:
        for worker in getattr(w, "workers", []):
            worker.wait(10000)
        iw = getattr(w, "_install_worker", None)
        if iw is not None:
            iw.wait(10000)
        w.hide()
        w.deleteLater()
    QTest.qWait(50)
    for name in _GUI_MODULES:
        sys.modules.pop(name, None)


def wait_until(condition, timeout=20.0):
    end = time.monotonic() + timeout
    while not condition():
        if time.monotonic() > end:
            raise AssertionError("timed out waiting for the GUI")
        QTest.qWait(30)


def make_main_window(env):
    win = env.main.ToolManagerWindow()
    env.windows.append(win)
    tools = win.findChildren(env.gui_fixed.ToolManagerGUI)
    tm = tools[0] if tools else None
    if tm is not None:
        env.windows.append(tm)
        wait_until(lambda: not tm.active_tools)      # startup checks finished
    return win, tm


def make_tools_gui(env):
    tm = env.gui_fixed.ToolManagerGUI()
    env.windows.append(tm)
    wait_until(lambda: not tm.active_tools)
    return tm


def runs(env):
    """[(kind, "cmd tool", time)] from the fake backend, in time order."""
    if not env.log.exists():
        return []
    rows = []
    for line in env.log.read_text().splitlines():
        kind, cmd, tool, t = line.split()
        rows.append((float(t), kind, f"{cmd} {tool}"))
    return [(k, w, t) for t, k, w in sorted(rows)]


def started(env):
    return [what for kind, what, _ in runs(env) if kind == "start"]


def max_parallel(env):
    running, peak = 0, 0
    for kind, _, _ in runs(env):
        running += 1 if kind == "start" else -1
        peak = max(peak, running)
    return peak


def titles(env, kind):
    return [title for k, title in env.messages if k == kind]


# --------------------------------------------------------------- main window

def test_second_quick_setup_is_refused_and_does_not_crash(env):
    win, _ = make_main_window(env)
    tools = [("kicad", "latest"), ("ngspice", "latest")]

    win._run_install(tools, "Analog Mode")
    first_worker = win._install_worker
    win._run_install(tools, "Analog Mode")        # used to abort the process

    assert win._install_worker is first_worker
    assert titles(env, "information") == ["Operation in progress"]
    wait_until(lambda: not env.guard.busy)
    assert started(env) == ["install kicad", "install ngspice"]
    assert max_parallel(env) == 1


def test_quick_setup_can_run_again_after_finishing(env):
    win, _ = make_main_window(env)
    win._run_install([("kicad", "latest")], "Analog Mode")
    wait_until(lambda: not env.guard.busy)
    win._run_install([("ngspice", "latest")], "Analog Mode")
    wait_until(lambda: not env.guard.busy)

    assert started(env) == ["install kicad", "install ngspice"]
    assert "Operation in progress" not in titles(env, "information")


def test_main_window_close_is_refused_while_installing(env):
    win, _ = make_main_window(env)
    win.show()
    win._run_install([("kicad", "latest")], "Analog Mode")

    assert win.close() is False
    assert win.isVisible()
    assert titles(env, "warning") == ["Operation in progress"]

    wait_until(lambda: not env.guard.busy)
    assert win.close() is True


def test_uninstall_is_refused_while_quick_setup_runs(env):
    win, _ = make_main_window(env)
    win._run_install([("kicad", "latest")], "Analog Mode")
    win._run_uninstall([("ngspice", "none")], "Analog packages")

    wait_until(lambda: not env.guard.busy)
    assert started(env) == ["install kicad"]
    assert "Operation in progress" in titles(env, "information")


# ---------------------------------------------------------- Individual Tools

def test_selected_tools_install_one_after_another(env):
    tm = make_tools_gui(env)
    for tool in ("kicad", "ngspice", "ghdl"):
        tm.rows[tool]["checkbox"].setChecked(True)

    tm.install_selected()
    assert tm.rows["ngspice"]["status"].text() == "Queued"
    assert not tm.btn_install.isEnabled()

    wait_until(lambda: not env.guard.busy)
    assert started(env) == ["install kicad", "install ngspice", "install ghdl"]
    assert max_parallel(env) == 1
    for tool in ("kicad", "ngspice", "ghdl"):
        assert tm.rows[tool]["installed"].text() == "1.0"
    assert tm.btn_install.isEnabled()


def test_a_failed_step_does_not_stop_the_rest_or_keep_the_guard(env, monkeypatch):
    monkeypatch.setenv("FAKE_BACKEND_FAIL", "kicad")
    tm = make_tools_gui(env)
    for tool in ("kicad", "ngspice"):
        tm.rows[tool]["checkbox"].setChecked(True)

    tm.update_selected()
    wait_until(lambda: not env.guard.busy)

    assert started(env) == ["update kicad", "update ngspice"]
    assert tm.btn_install.isEnabled()


def test_individual_install_is_refused_while_quick_setup_runs(env):
    win, tm = make_main_window(env)
    assert tm is not None, "main window did not embed the Individual Tools tab"
    win._run_install([("kicad", "latest")], "Analog Mode")

    tm.rows["ghdl"]["checkbox"].setChecked(True)
    tm.install_selected()

    assert tm.rows["ghdl"]["status"].text() != "Queued"
    wait_until(lambda: not env.guard.busy)
    assert started(env) == ["install kicad"]
    assert "Operation in progress" in titles(env, "information")


def test_quick_setup_is_refused_while_individual_install_runs(env):
    win, tm = make_main_window(env)
    tm.rows["ghdl"]["checkbox"].setChecked(True)
    tm.install_selected()

    win._run_install([("kicad", "latest")], "Analog Mode")

    wait_until(lambda: not env.guard.busy)
    assert started(env) == ["install ghdl"]
    assert "Operation in progress" in titles(env, "information")


def test_tools_window_close_is_refused_while_installing(env):
    tm = make_tools_gui(env)
    tm.show()
    tm.rows["kicad"]["checkbox"].setChecked(True)
    tm.install_selected()

    assert tm.close() is False
    assert tm.isVisible()
    wait_until(lambda: not env.guard.busy)
    assert tm.close() is True


# ------------------------------------------------------------ Uninstall window

def test_uninstall_window_removes_tools_one_after_another(env):
    uw = env.gui_fixed.UninstallWindow()
    env.windows.append(uw)
    uw.show()
    for tool in ("kicad", "ngspice"):
        uw.tool_rows[tool]["checkbox"].setChecked(True)

    uw._uninstall_selected()
    assert uw.tool_rows["ngspice"]["status"].text() == "Queued"
    assert uw.close() is False                        # refused while running

    wait_until(lambda: not env.guard.busy)
    assert started(env) == ["uninstall kicad", "uninstall ngspice"]
    assert max_parallel(env) == 1
    assert uw.tool_rows["kicad"]["status"].text() == "✓ Uninstalled"
    assert uw.btn_uninstall.isEnabled()
    assert uw.close() is True
