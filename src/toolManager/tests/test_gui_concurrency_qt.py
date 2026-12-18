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
  * the main window ran its six status checks one after another on the GUI
    thread (startup, Refresh, after every install), freezing the window.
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
        check_log = os.environ.get("FAKE_CHECK_LOG")
        if check_log:
            with open(check_log, "a") as f:
                f.write(f"{os.path.basename(sys.argv[0])} {tool}\\n")
        if tool in os.environ.get("FAKE_CHECK_HANG", "").split(","):
            time.sleep(30)
        time.sleep(float(os.environ.get("FAKE_CHECK_SECONDS", "0")))
        if tool in os.environ.get("FAKE_CHECK_FAIL", "").split(","):
            print("Traceback (most recent call last): boom", flush=True)
            sys.exit(1)
        if tool in os.environ.get("FAKE_INSTALLED", "").split(","):
            print(f"installed|9.9|{version}", flush=True)
        else:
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
    backend = tmp_path / "fake_backend.py"          # used by the main window
    backend.write_text(FAKE_BACKEND)
    table_backend = tmp_path / "fake_table_backend.py"   # Individual Tools
    table_backend.write_text(FAKE_BACKEND)
    log = tmp_path / "runs.log"
    monkeypatch.setenv("FAKE_BACKEND_LOG", str(log))
    check_log = tmp_path / "checks.log"
    monkeypatch.setenv("FAKE_CHECK_LOG", str(check_log))

    for name in _GUI_MODULES:
        monkeypatch.delitem(sys.modules, name, raising=False)
    gui_fixed = fresh_import("gui_fixed", sys.platform)
    main = fresh_import("main", sys.platform)
    monkeypatch.setattr(gui_fixed, "BACKEND", table_backend)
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
    e.check_log = check_log
    e.guard = sys.modules["operation_guard"].GUARD
    e.windows = []
    yield e

    # Never leave a running QThread behind: Qt aborts if one is destroyed.
    wait_until(lambda: not e.guard.busy, timeout=30)
    for w in e.windows:
        for worker in getattr(w, "workers", []):
            worker.wait(10000)
        for attr in ("_install_worker", "_status_worker"):
            t = getattr(w, attr, None)
            if t is not None:
                t.wait(30000)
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
    wait_until(lambda: win._status_worker is None)   # status bar filled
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


# ------------------------------------------- status bar refresh (BUG-7)

def status_checks(env):
    """Tools checked by the main window's status bar, in order."""
    if not env.check_log.exists():
        return []
    return [line.split()[1] for line in env.check_log.read_text().splitlines()
            if line.startswith("fake_backend.py ")]


def status_texts(win):
    from PyQt6.QtWidgets import QLabel
    return " ".join(l.text() for l in win._status_frame.findChildren(QLabel))


class Heartbeat:
    """Measures the longest gap between 20 ms timer ticks on the GUI thread."""

    def __init__(self):
        from PyQt6.QtCore import QTimer
        self.longest, self.ticks, self._last = 0.0, 0, time.monotonic()
        self.timer = QTimer()
        self.timer.timeout.connect(self._tick)
        self.timer.start(20)

    def _tick(self):
        now = time.monotonic()
        self.ticks += 1
        self.longest = max(self.longest, now - self._last)
        self._last = now

    def stop(self):
        self.timer.stop()


def test_startup_status_check_runs_in_the_background(env, monkeypatch):
    monkeypatch.setenv("FAKE_CHECK_SECONDS", "0.3")
    monkeypatch.setenv("FAKE_INSTALLED", "kicad")

    t0 = time.monotonic()
    win = env.main.ToolManagerWindow()       # used to block 6 x 0.3 s here
    env.windows.append(win)
    env.windows.extend(win.findChildren(env.gui_fixed.ToolManagerGUI))
    assert time.monotonic() - t0 < 1.0

    assert set(win.installed_versions.values()) == {env.main.CHECKING}
    assert not win._refresh_button.isEnabled()

    wait_until(lambda: win._status_worker is None)
    assert win.installed_versions["kicad"] == "9.9"
    assert win.installed_versions["ngspice"] == "Not installed"
    assert "9.9" in status_texts(win) and "…" not in status_texts(win)
    assert win._refresh_button.isEnabled()


def test_refresh_keeps_the_window_responsive(env, monkeypatch):
    win, _ = make_main_window(env)
    monkeypatch.setenv("FAKE_CHECK_SECONDS", "0.3")
    monkeypatch.setenv("FAKE_INSTALLED", "ngspice")

    beat = Heartbeat()
    win._refresh_button.click()
    wait_until(lambda: win._status_worker is None)
    QTest.qWait(100)       # let pending timer ticks run
    beat.stop()

    assert beat.ticks > 0

    # Six checks of 0.3 s each ran; the GUI thread never stalled for that long.
    assert beat.longest < 0.5, f"GUI thread stalled for {beat.longest:.2f}s"
    assert win.installed_versions["ngspice"] == "9.9"


def test_repeated_refresh_clicks_run_one_more_check_not_many(env, monkeypatch):
    win, _ = make_main_window(env)
    env.check_log.unlink()
    monkeypatch.setenv("FAKE_CHECK_SECONDS", "0.1")

    win._refresh_status()
    for _ in range(5):                       # clicks while a check is running
        win._refresh_status()
    wait_until(lambda: win._status_worker is None and not win._status_pending)

    # The running check, then exactly one follow-up for all five requests.
    assert len(status_checks(env)) == 2 * len(env.main.TOOL_LABELS)


def test_failed_and_timed_out_checks_still_finish(env, monkeypatch):
    monkeypatch.setattr(env.main, "CHECK_TIMEOUT", 0.5)
    win, _ = make_main_window(env)
    monkeypatch.setenv("FAKE_INSTALLED", "esim")
    monkeypatch.setenv("FAKE_CHECK_FAIL", "kicad")
    monkeypatch.setenv("FAKE_CHECK_HANG", "ngspice")

    win._refresh_status()
    wait_until(lambda: win._status_worker is None, timeout=15)

    assert win.installed_versions["esim"] == "9.9"
    assert win.installed_versions["kicad"] == "Not installed"
    assert win.installed_versions["ngspice"] == "Not installed"
    assert env.main.CHECKING not in win.installed_versions.values()
    assert win._refresh_button.isEnabled()


def test_an_unexpected_worker_error_does_not_leave_checking(env, monkeypatch):
    def boom(*args, **kwargs):
        raise RuntimeError("unexpected")
    monkeypatch.setattr(env.main, "load_installed_versions", boom)

    win = env.main.ToolManagerWindow()
    env.windows.append(win)
    env.windows.extend(win.findChildren(env.gui_fixed.ToolManagerGUI))
    wait_until(lambda: win._status_worker is None)

    assert env.main.CHECKING not in win.installed_versions.values()
    assert win._refresh_button.isEnabled()


def test_refresh_during_an_install_does_not_take_the_guard(env):
    win, _ = make_main_window(env)
    win._run_install([("kicad", "latest")], "Analog Mode")
    win._refresh_status()

    assert env.guard.busy                    # still the install's guard
    wait_until(lambda: not env.guard.busy)
    assert started(env) == ["install kicad"]
    assert "Operation in progress" not in titles(env, "information")


def test_status_is_refreshed_in_the_background_after_an_install(env, monkeypatch):
    win, _ = make_main_window(env)
    monkeypatch.setenv("FAKE_INSTALLED", "kicad")
    monkeypatch.setenv("FAKE_CHECK_SECONDS", "0.2")

    win._run_install([("kicad", "latest")], "Analog Mode")
    wait_until(lambda: not env.guard.busy)
    assert win._status_worker is not None    # refresh started, not run inline
    wait_until(lambda: win._status_worker is None)
    assert win.installed_versions["kicad"] == "9.9"


def test_close_while_checking_stops_after_the_current_tool(env, monkeypatch):
    monkeypatch.setenv("FAKE_CHECK_SECONDS", "0.5")
    win = env.main.ToolManagerWindow()
    env.windows.append(win)
    env.windows.extend(win.findChildren(env.gui_fixed.ToolManagerGUI))
    win.show()
    QTest.qWait(100)
    worker = win._status_worker
    assert worker is not None and worker.isRunning()

    t0 = time.monotonic()
    assert win.close() is True
    # Waited for the running check, not all six (6 x 0.5 s).
    assert time.monotonic() - t0 < 2.0
    assert not worker.isRunning()
    assert len(status_checks(env)) < len(env.main.TOOL_LABELS)


# ------------------------------------- Individual Tools cannot load (BUG-10)

def test_window_opens_and_explains_when_individual_tools_cannot_load(env, monkeypatch):
    from PyQt6.QtWidgets import QLabel, QTabWidget
    backend = env.main.BACKEND
    monkeypatch.setitem(sys.modules, "gui_fixed", None)    # import will fail
    monkeypatch.delitem(sys.modules, "main")
    import main as main_without_tools                      # used to NameError
    monkeypatch.setattr(main_without_tools, "BACKEND", backend)

    win = main_without_tools.ToolManagerWindow()
    env.windows.append(win)
    wait_until(lambda: win._status_worker is None)

    tabs = win.findChild(QTabWidget)
    names = [tabs.tabText(i) for i in range(tabs.count())]
    assert "Individual Tools" in names
    tab = tabs.widget(names.index("Individual Tools"))
    text = " ".join(l.text() for l in tab.findChildren(QLabel))
    assert "could not be loaded" in text and "ModuleNotFoundError" in text

    # Quick Setup still works without the tab.
    win._run_install([("kicad", "latest")], "Analog Mode")
    wait_until(lambda: not env.guard.busy)
    assert started(env) == ["install kicad"]


# ------------------------------------------ no backend for this OS (BUG-2)

@pytest.fixture
def no_backend(env, monkeypatch, tmp_path):
    """Point both windows at a backend script that does not exist (macOS)."""
    missing = tmp_path / "tool_manager_macos.py"
    monkeypatch.setattr(env.main, "BACKEND", missing)
    monkeypatch.setattr(env.gui_fixed, "BACKEND", missing)
    return env


def test_main_window_explains_instead_of_running_a_missing_backend(no_backend):
    env = no_backend
    win = env.main.ToolManagerWindow()
    env.windows.append(win)
    env.windows.extend(win.findChildren(env.gui_fixed.ToolManagerGUI))

    assert win._status_worker is None                  # no checks started
    assert "does not support" in status_texts(win)
    win._refresh_status()                              # nothing to refresh
    assert win._status_worker is None

    win._run_install([("kicad", "latest")], "Analog Mode")
    win._run_uninstall([("kicad", "none")], "Analog packages")
    assert titles(env, "information") == ["Not supported", "Not supported"]
    assert not env.guard.busy
    QTest.qWait(200)
    assert started(env) == [] and not env.check_log.exists()


def test_individual_tools_shows_not_supported_and_runs_nothing(no_backend):
    env = no_backend
    tm = env.gui_fixed.ToolManagerGUI()
    env.windows.append(tm)

    assert {r["status"].text() for r in tm.rows.values()} == {"Not supported"}
    assert not tm.btn_install.isEnabled() and not tm.btn_check.isEnabled()

    tm.rows["kicad"]["checkbox"].setChecked(True)
    tm.install_selected()
    tm.check_selected()
    tm.refresh_all()
    assert titles(env, "information") == ["Not supported"]
    assert not env.guard.busy and not tm.active_tools
    QTest.qWait(200)
    assert started(env) == [] and not env.check_log.exists()


def test_uninstall_window_explains_instead_of_running_a_missing_backend(no_backend):
    env = no_backend
    uw = env.gui_fixed.UninstallWindow()
    env.windows.append(uw)
    uw.tool_rows["kicad"]["checkbox"].setChecked(True)

    uw._uninstall_selected()

    assert titles(env, "information") == ["Not supported"]
    assert not env.guard.busy
    QTest.qWait(200)
    assert started(env) == []


# ------------------------------------------------- hung table check

def test_a_hung_table_check_times_out_and_the_window_can_close(env, monkeypatch):
    monkeypatch.setattr(env.gui_fixed, "CHECK_TIMEOUT", 1)
    monkeypatch.setattr(env.main, "CHECK_TIMEOUT", 1)
    monkeypatch.setenv("FAKE_CHECK_HANG", "kicad")
    win, tm = make_main_window(env)            # waits for every table check

    assert tm.rows["kicad"]["installed"].text() == "—"
    assert "timed out after 1s" in tm.console.toPlainText()
    t0 = time.monotonic()
    assert win.close() is True
    assert time.monotonic() - t0 < 5
