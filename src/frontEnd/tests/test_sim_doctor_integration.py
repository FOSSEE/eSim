"""The Simulation Doctor inside the AI assistant.

After a run that ngspice reports as successful, the main window hands the
project to ChatbotGUI.review_simulation; the checks run in a worker
thread, and only a report with problems opens the panel and starts an
explanation. These tests use real projects on disk and the real checks,
but never start Ollama.
"""

import os
import sys
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

_FE = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if _FE not in sys.path:
    sys.path.insert(0, _FE)

from chatbot.sim_doctor import diagnose  # noqa: E402

CLIPPED_NET = """* clipped stage
vcc vcc gnd dc 12
v1 in gnd sin(0 1 1k 0 0)
r1 in out 1k
.tran 10e-06 5e-03 0e-03
.control
run
plot v(out)
.endc
.end
"""

HEALTHY_NET = CLIPPED_NET.replace("* clipped stage", "* fine")


def _raw(out):
    import math

    n = 1001
    rows = []
    for p in range(n):
        t = 5e-3 * p / (n - 1)
        rows.append(
            f" {p}\t{t:.15e}\n\t{math.sin(2 * math.pi * 1e3 * t):.15e}\n"
            f"\t{out(t):.15e}\n"
        )
    return (
        "Title: * t\nDate: x\nPlotname: Transient Analysis\nFlags: real\n"
        f"No. Variables: 3\nNo. Points: {n}\nVariables:\n"
        "\t0\ttime\ttime\n\t1\tv(in)\tvoltage\n\t2\tv(out)\tvoltage\nValues:\n"
        + "".join(rows)
    )


def _project(tmp_path, net, out, console=""):
    import math
    import time

    project = tmp_path / "amp"
    project.mkdir()
    (project / "amp.cir.out").write_text(net)
    raw = project / "plot_data.raw"
    raw.write_text(_raw(lambda t: out(math.sin(2 * math.pi * 1e3 * t))))
    later = time.time() + 5
    os.utime(raw, (later, later))
    (project / "ngspice_console.log").write_text(console)
    return project


def _gui(busy=False):
    """A ChatbotGUI stand-in carrying only what the Doctor path touches."""
    from frontEnd import Chatbot

    gui = MagicMock()
    gui._is_generating = busy
    gui._doctor_seq = 0
    gui._pending_doctor = None
    for name in (
        "_show_doctor_report",
        "_run_doctor",
        "review_simulation",
        "check_netlist_health",
        "_on_doctor_report",
        "_flush_pending_doctor",
    ):
        setattr(gui, name, getattr(Chatbot.ChatbotGUI, name).__get__(gui))
    return gui


def test_clipped_run_opens_panel_and_asks_the_model(tmp_path):
    from frontEnd import Chatbot

    report = diagnose(
        str(_project(tmp_path, CLIPPED_NET, lambda s: min(s, 0.4)))
    )
    gui = _gui()
    opened = []

    Chatbot.ChatbotGUI._show_doctor_report(
        gui, report, lambda: opened.append(1), True
    )

    assert opened == [1]
    card = gui.chat_display.append.call_args[0][0]
    assert "Simulation Doctor" in card and "SD-H04" in card
    history = gui._launch_text_worker.call_args[0][0]
    assert "SD-H04" in history[0] and history[0].startswith("User: ")
    assert gui._current_session_kind == "simulation_health"
    # the user's chat is saved, not overwritten
    gui._new_chat.assert_called_once()
    gui._switch_to_text_model.assert_called_once()


def test_healthy_run_stays_quiet(tmp_path):
    from frontEnd import Chatbot

    report = diagnose(str(_project(tmp_path, HEALTHY_NET, lambda s: 0.5 * s)))
    gui = _gui()
    opened = []

    Chatbot.ChatbotGUI._show_doctor_report(
        gui, report, lambda: opened.append(1), True
    )

    assert report.healthy and opened == []
    gui.chat_display.append.assert_not_called()
    gui._launch_text_worker.assert_not_called()


def test_asked_for_check_reports_even_when_healthy(tmp_path):
    from frontEnd import Chatbot

    report = diagnose(str(_project(tmp_path, HEALTHY_NET, lambda s: 0.5 * s)))
    gui = _gui()

    Chatbot.ChatbotGUI._show_doctor_report(gui, report, None, False)

    assert "no problems found" in gui.chat_display.append.call_args[0][0]
    gui._launch_text_worker.assert_not_called()


def test_report_waits_for_a_reply_in_progress(tmp_path, qapp):
    # The stream anchor rewrites the end of the chat while a reply streams,
    # which would erase a card appended now: the report waits instead.
    from frontEnd import Chatbot

    report = diagnose(
        str(_project(tmp_path, CLIPPED_NET, lambda s: min(s, 0.4)))
    )
    gui = _gui(busy=True)

    Chatbot.ChatbotGUI._show_doctor_report(gui, report, None, True)

    gui.chat_display.append.assert_not_called()
    gui._new_chat.assert_not_called()
    assert gui._pending_doctor[0] is report

    Chatbot.ChatbotGUI._flush_pending_doctor(gui)  # still busy: keeps waiting
    gui.chat_display.append.assert_not_called()
    gui._is_generating = False
    Chatbot.ChatbotGUI._flush_pending_doctor(gui)

    assert "SD-H04" in gui.chat_display.append.call_args[0][0]
    gui._launch_text_worker.assert_called_once()
    assert gui._pending_doctor is None


def test_only_the_newest_check_reports(tmp_path):
    from frontEnd import Chatbot

    report = diagnose(
        str(_project(tmp_path, CLIPPED_NET, lambda s: min(s, 0.4)))
    )
    gui = _gui()
    gui._doctor_seq = 2

    Chatbot.ChatbotGUI._on_doctor_report(gui, 1, report, None, True)  # stale
    gui.chat_display.append.assert_not_called()
    Chatbot.ChatbotGUI._on_doctor_report(gui, 2, report, None, True)
    gui.chat_display.append.assert_called()


def test_report_errors_never_reach_qt(tmp_path):
    from frontEnd import Chatbot

    report = diagnose(
        str(_project(tmp_path, CLIPPED_NET, lambda s: min(s, 0.4)))
    )
    gui = _gui()
    gui._new_chat.side_effect = RuntimeError("boom")

    Chatbot.ChatbotGUI._on_doctor_report(
        gui, 0, report, None, True
    )  # must not raise


def test_failed_check_is_silent():
    from frontEnd import Chatbot

    gui = _gui()
    Chatbot.ChatbotGUI._show_doctor_report(gui, None, MagicMock(), True)
    gui.chat_display.append.assert_not_called()


def test_worker_reads_console_and_reports(tmp_path, qapp):
    from frontEnd import Chatbot

    project = _project(
        tmp_path,
        CLIPPED_NET,
        lambda s: min(s, 0.4),
        console="Warning: singular matrix:  check node out\n",
    )
    log = (project / "ngspice_console.log").read_text()
    worker = Chatbot.SimDoctorWorker(str(project), log)
    got = []
    worker.report_signal.connect(got.append)

    worker.run()  # synchronously

    codes = {f.code for f in got[0].findings}
    assert {"SD-H04", "SD-C05"} <= codes


def test_worker_survives_a_checker_crash(monkeypatch, qapp):
    from frontEnd import Chatbot

    def boom(*a, **k):
        raise RuntimeError("bug")

    monkeypatch.setattr(Chatbot, "_doctor_diagnose", boom)
    worker = Chatbot.SimDoctorWorker("/nowhere")
    got = []
    worker.report_signal.connect(got.append)

    worker.run()

    assert got == [None]


def test_card_escapes_netlist_text():
    from frontEnd import Chatbot
    from chatbot.sim_doctor.findings import Finding

    report = SimpleNamespace(
        findings=[
            Finding(
                "SD-L03", "error", "r<1> twice", "a & b", "fix <it>", "pre-run"
            )
        ],
        notes=[],
        summary=lambda: "1 error",
    )
    card = Chatbot._doctor_bubble(report, "10:00")
    assert "r&lt;1&gt;" in card and "a &amp; b" in card and "<it>" not in card


def test_card_text_has_its_own_colour():
    """The card has a light background, so its text must not inherit the
    panel's text colour, which is light in eSim's dark theme."""
    from frontEnd import Chatbot
    from chatbot.sim_doctor.findings import Finding

    for severity in ("error", "warning", "info"):
        report = SimpleNamespace(
            findings=[Finding("SD-X", severity, "t", "d", "s", "post-run")],
            notes=[],
            summary=lambda: "1 problem",
        )
        card = Chatbot._doctor_bubble(report, "10:00")
        finding_cell = card.split("border-left:")[1].split(">")[0]
        assert "color:#2b2b2b" in finding_cell


# ── main window wiring ────────────────────────────────────────────────


@pytest.fixture
def current_project(tmp_path, monkeypatch):
    from configuration.Appconfig import Appconfig

    project = tmp_path / "amp"
    project.mkdir()
    monkeypatch.setitem(Appconfig.current_project, "ProjectName", str(project))
    return project


def _window(chat_window, dock=True):
    from frontEnd.Application import Application

    win = MagicMock()
    win.chatbot_dock = MagicMock() if dock else None
    win.chatbot_window = chat_window
    win.obj_appconfig.current_project = {"ProjectName": None}
    return win, Application


def test_successful_run_is_sent_to_the_doctor(current_project):
    chat = MagicMock()
    win, Application = _window(chat)
    win.obj_appconfig.current_project = {"ProjectName": str(current_project)}

    Application._check_simulation_health(win)

    args, kwargs = chat.review_simulation.call_args
    assert args == (str(current_project),)
    kwargs["on_problems"]()
    win._show_chatbot.assert_called_once()


def test_no_doctor_without_assistant_or_project(current_project):
    chat = MagicMock()
    win, Application = _window(chat, dock=False)
    win.obj_appconfig.current_project = {"ProjectName": str(current_project)}
    Application._check_simulation_health(win)

    win, Application = _window(chat)  # no current project
    Application._check_simulation_health(win)

    chat.review_simulation.assert_not_called()


def test_chat_widget_without_doctor_is_skipped(current_project):
    chat = SimpleNamespace()  # e.g. a test stand-in
    win, Application = _window(chat)
    win.obj_appconfig.current_project = {"ProjectName": str(current_project)}

    Application._check_simulation_health(win)  # must not raise


def test_explorer_menu_offers_health_check(qapp):
    from PyQt6.QtWidgets import QMenu
    from frontEnd.ProjectExplorer import ProjectExplorer

    explorer = MagicMock()
    explorer.window.return_value.chatbot_dock = MagicMock()
    explorer._projectLabel.return_value = "amp"
    explorer.tr.side_effect = lambda s: s
    explorer._check_health_in_chatbot.side_effect = (
        lambda t, p: ProjectExplorer._check_health_in_chatbot(explorer, t, p)
    )
    menu = QMenu()

    ProjectExplorer._add_chatbot_actions(explorer, menu, 0, "/proj/amp")
    actions = {a.text(): a for a in menu.actions()}
    actions["Check Simulation Health"].trigger()
    ProjectExplorer._add_chatbot_actions(
        explorer, menu, 1, "/proj/amp/amp.cir.out"
    )
    [a for a in menu.actions() if a.text() == "Check Simulation Health"][
        1
    ].trigger()

    chat = explorer.window.return_value.chatbot_window
    chat.review_simulation.assert_called_once_with(
        "/proj/amp", quiet_when_healthy=False
    )
    chat.check_netlist_health.assert_called_once_with("/proj/amp/amp.cir.out")
