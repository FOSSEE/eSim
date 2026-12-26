import os
import sys
from types import SimpleNamespace
import types

import pytest
from PyQt6.QtWidgets import QApplication, QWidget, QTextBrowser, QLineEdit, QPushButton
from PyQt6.QtGui import QPalette, QColor

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "src")
if SRC not in sys.path:
    sys.path.insert(0, SRC)


_worker_stub = types.ModuleType("chatbot.chatbot_thread")
_WorkerStub = type("WorkerStub", (), {})
_worker_stub.OllamaWorker = _WorkerStub
_worker_stub.OllamaVisionWorker = _WorkerStub
_worker_stub.MicWorker = _WorkerStub
_worker_stub.OllamaStatusWorker = _WorkerStub
_worker_stub.ModelFetchWorker = _WorkerStub
_worker_stub.ModelPullWorker = _WorkerStub
_worker_stub.REQUIRED_MODELS = []
_worker_stub.VISION_MODEL = ""
_worker_stub.detect_topic_switch = lambda *args, **kwargs: False
_worker_stub.get_stt_backend = lambda *args, **kwargs: None
_worker_stub.VISION_MODEL_KEYWORDS = []
_previous_worker_module = sys.modules.get("chatbot.chatbot_thread")
sys.modules["chatbot.chatbot_thread"] = _worker_stub
_simulation_package = types.ModuleType("ngspiceSimulation")
_simulation_package.__path__ = [os.path.join(SRC, "ngspiceSimulation")]
sys.modules["ngspiceSimulation"] = _simulation_package
_spec = __import__("importlib.util", fromlist=["spec_from_file_location"]).spec_from_file_location(
    "ngspiceSimulation.simulation_results",
    os.path.join(SRC, "ngspiceSimulation", "simulation_results.py"),
)
_simulation_results = __import__("importlib.util", fromlist=["module_from_spec"]).module_from_spec(_spec)
sys.modules["ngspiceSimulation.simulation_results"] = _simulation_results
_spec.loader.exec_module(_simulation_results)
try:
    from frontEnd import Chatbot
finally:
    sys.modules.pop("ngspiceSimulation.simulation_results", None)
    sys.modules.pop("ngspiceSimulation", None)
    if _previous_worker_module is None:
        sys.modules.pop("chatbot.chatbot_thread", None)
    else:
        sys.modules["chatbot.chatbot_thread"] = _previous_worker_module



@pytest.fixture(scope="session")
def app():
    instance = QApplication.instance() or QApplication([])
    yield instance


def test_palette_fallback_detects_dark_theme(app):
    widget = QWidget()
    palette = widget.palette()
    palette.setColor(QPalette.ColorRole.Window, QColor("#202020"))
    widget.setPalette(palette)

    assert Chatbot._chat_is_dark(widget) is True

    palette.setColor(QPalette.ColorRole.Window, QColor("#ffffff"))
    widget.setPalette(palette)

    assert Chatbot._chat_is_dark(widget) is False


def test_session_buttons_keep_fixed_sizes_after_theme_application(app):
    previous = app.styleSheet()
    try:
        app.setStyleSheet(
            "QPushButton { min-width: 80px; min-height: 60px; padding: 12px; }"
        )
        widget = Chatbot._SessionItemWidget(
            "test-session", "Test session", "Today"
        )

        for button in (widget._rename_btn, widget._del_btn):
            stylesheet = button.styleSheet()
            assert "min-width: 26px" in stylesheet
            assert "max-width: 26px" in stylesheet
            assert "min-height: 26px" in stylesheet
            assert "max-height: 26px" in stylesheet
            assert button.maximumWidth() == 28
            assert button.maximumHeight() == 28
    finally:
        app.setStyleSheet(previous)


def make_theme_test_window():
    display = QTextBrowser()
    display.setHtml('<p style="color:#1a1a2e">Existing message</p>')

    return SimpleNamespace(
        dark=True,
        _last_chat_theme_dark=False,
        _chat_document_theme_dark=False,
        _pending_chat_html_refresh=False,
        _stream_buf=None,
        chat_display=display,
        user_input=QLineEdit(),
        send_button=QPushButton(),
        stop_button=QPushButton(),
        _sidebar=SimpleNamespace(apply_theme=lambda dark: None),
    )


def test_existing_messages_recolour_on_theme_change(app, monkeypatch):
    window = make_theme_test_window()
    monkeypatch.setattr(Chatbot, "_chat_is_dark", lambda widget: widget.dark)

    Chatbot.ChatbotGUI._apply_chat_theme(window)

    assert window._last_chat_theme_dark is True
    assert window._chat_document_theme_dark is True
    assert "#e6e6e6" in window.chat_display.toHtml().lower()


def test_streaming_defers_existing_message_recolour(app, monkeypatch):
    window = make_theme_test_window()
    window._stream_buf = "partial response"
    original_html = window.chat_display.toHtml()

    monkeypatch.setattr(Chatbot, "_chat_is_dark", lambda widget: widget.dark)

    Chatbot.ChatbotGUI._apply_chat_theme(window)

    assert window._pending_chat_html_refresh is True
    assert window._chat_document_theme_dark is False
    assert window.chat_display.toHtml() == original_html


def test_stream_completion_applies_deferred_theme_refresh(app, monkeypatch):
    window = make_theme_test_window()
    window._pending_chat_html_refresh = True
    window._stream_buf = None
    window._stream_ts = None
    window._response_counter = 0
    window._bot_responses = {}
    window.chat_history = []
    window._current_session_id = "test-session"
    window._session_created_at = "Today"
    window._current_session_kind = "text"
    window._sidebar = SimpleNamespace(upsert_session=lambda session: None, apply_theme=lambda dark: None)

    window._stop_thinking = lambda: None
    window._reset_stream_state = lambda: setattr(window, "_stream_buf", None)
    window._scroll_to_bottom = lambda: None
    window._update_ollama_status = lambda: None
    window._derive_session_title = lambda: "Test session"
    window._save_history = lambda: None
    window._apply_chat_theme = lambda: Chatbot.ChatbotGUI._apply_chat_theme(window)

    monkeypatch.setattr(Chatbot, "_chat_is_dark", lambda widget=None: window.dark if widget is None else widget.dark)

    Chatbot.ChatbotGUI.display_response(window, "Completed response")

    assert window._pending_chat_html_refresh is False
    assert window._last_chat_theme_dark is True
    assert "#e6e6e6" in window.chat_display.toHtml().lower()
