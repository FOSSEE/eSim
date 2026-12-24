"""Tests for chatbot answers based on loaded simulation results."""

from types import SimpleNamespace

import numpy as np
import pytest

from frontEnd.Chatbot import ChatbotGUI


@pytest.fixture
def chatbot_with_results():
    """Create a lightweight chatbot with mocked, loaded simulation data."""
    chatbot = ChatbotGUI.__new__(ChatbotGUI)

    data = SimpleNamespace(
        NBList=["v(in)", "v(out)", "vin"],
        y=[
            np.array([1.0, 2.0, 3.0]),
            np.array([-1.0, 0.0, 3.0]),
            np.array([4.0, 5.0, 6.0]),
        ],
    )
    plot_widget = SimpleNamespace(obj_dataext=data)
    dock = SimpleNamespace(_tool_widget=plot_widget)
    project = {"ProjectName": "/tmp/test_project"}
    dock_area = SimpleNamespace(
        obj_appconfig=SimpleNamespace(current_project=project),
        _live_tool_dock=lambda tool, path: dock,
    )
    chatbot.dock_area = dock_area

    return chatbot


def test_lists_loaded_signal_names(chatbot_with_results):
    answer = chatbot_with_results._handle_simulation_results_question(
        "What signals are available?"
    )

    assert "v(in)" in answer
    assert "v(out)" in answer
    assert "vin" in answer



def test_recognizes_common_signal_listing_phrases(chatbot_with_results):
    questions = [
        "List available simulation signals",
        "List the signals",
        "Show all signals",
        "List all signals",
        "Display available signals",
    ]

    for question in questions:
        answer = chatbot_with_results._handle_simulation_results_question(
            question
        )
        assert "Available simulation signals:" in answer, question
        assert "v(in)" in answer, question
        assert "v(out)" in answer, question


def test_returns_statistics_from_loaded_data(chatbot_with_results):
    answer = chatbot_with_results._handle_simulation_results_question(
        "What is the maximum of v(out)?"
    )

    assert "Simulation results for v(out):" in answer
    assert "Maximum: 3" in answer
    assert "Minimum:" not in answer



def test_does_not_match_short_signal_inside_minimum(chatbot_with_results):
    answer = chatbot_with_results._handle_simulation_results_question(
        "What is the minimum?"
    )

    assert "Which signal should I use?" in answer
    assert "Simulation results for in:" not in answer


def test_does_not_match_short_signal_inside_points(chatbot_with_results):
    answer = chatbot_with_results._handle_simulation_results_question(
        "What is the max over all points?"
    )

    assert "Which signal should I use?" in answer
    assert "Simulation results for in:" not in answer


def test_matches_short_signal_as_complete_name(chatbot_with_results):
    data = chatbot_with_results.dock_area._live_tool_dock(
        "plotting", "/tmp/test_project"
    )._tool_widget.obj_dataext
    data.NBList.append("in")
    data.y.append(np.array([1.0, 2.0, 3.0]))

    answer = chatbot_with_results._handle_simulation_results_question(
        "What is the minimum of in?"
    )

    assert "Simulation results for in:" in answer
    assert "Minimum: 1" in answer


def test_matches_signal_inside_voltage_notation(chatbot_with_results):
    answer = chatbot_with_results._handle_simulation_results_question(
        "What is the RMS of v(out)?"
    )

    assert "Simulation results for v(out):" in answer
    assert "RMS:" in answer


def test_returns_all_statistics_when_only_signal_is_requested(
    chatbot_with_results,
):
    answer = chatbot_with_results._handle_simulation_results_question(
        "Tell me the statistics for v(out)"
    )

    assert "Minimum: -1" in answer
    assert "Maximum: 3" in answer
    assert "Mean: 0.666667" in answer
    assert "Standard deviation:" in answer
    assert "RMS:" in answer
    assert "Peak-to-peak: 4" in answer


def test_returns_standard_deviation_when_requested(chatbot_with_results):
    answer = chatbot_with_results._handle_simulation_results_question(
        "What is the standard deviation of v(out)?"
    )

    assert "Simulation results for v(out):" in answer
    assert "Standard deviation:" in answer
    assert "Minimum:" not in answer
    assert "RMS:" not in answer


def test_returns_none_for_unrelated_question(chatbot_with_results):
    answer = chatbot_with_results._handle_simulation_results_question(
        "Explain how a capacitor works."
    )

    assert answer is None


def test_overlapping_signal_names_prefer_longest_match(
    chatbot_with_results,
):
    answer = chatbot_with_results._handle_simulation_results_question(
        "What is the maximum of vin?"
    )

    assert "Simulation results for vin:" in answer
    assert "Maximum: 6" in answer


def test_missing_signal_lists_available_signals(chatbot_with_results):
    answer = chatbot_with_results._handle_simulation_results_question(
        "What is the maximum of v(unknown)?"
    )

    assert "Please include the exact signal name" in answer
    assert "v(in)" in answer
    assert "v(out)" in answer


def test_returns_none_for_unrecognized_statistic_word(
    chatbot_with_results,
):
    answer = chatbot_with_results._handle_simulation_results_question(
        "The minimum circuit requirements are unclear."
    )

    assert answer is None


def test_resolves_current_probe_reference_from_loaded_signal(
    chatbot_with_results,
):
    data = chatbot_with_results.dock_area._live_tool_dock(
        "plotting", "/tmp/test_project"
    )._tool_widget.obj_dataext

    data.NBList.append("i(v_u1)")
    data.y.append(np.array([0.001, 0.002, 0.003]))

    answer = chatbot_with_results._handle_simulation_results_question(
        "What is the maximum current measured by U1?"
    )

    assert "Simulation results for i(v_u1):" in answer
    assert "Maximum: 0.003" in answer


def test_basic_current_through_probe_question(chatbot_with_results):
    data = chatbot_with_results.dock_area._live_tool_dock(
        "plotting", "/tmp/test_project"
    )._tool_widget.obj_dataext

    data.NBList.append("i(v_u1)")
    data.y.append(np.array([0.001, 0.002, 0.003]))

    answer = chatbot_with_results._handle_simulation_results_question(
        "What is the current through U1?"
    )

    assert "Simulation results for i(v_u1):" in answer
    assert "Mean: 0.002" in answer


def test_probe_reference_returns_all_current_statistics(
    chatbot_with_results,
):
    data = chatbot_with_results.dock_area._live_tool_dock(
        "plotting", "/tmp/test_project"
    )._tool_widget.obj_dataext

    data.NBList.append("i(v_u1)")
    data.y.append(np.array([0.001, 0.002, 0.003]))

    answer = chatbot_with_results._handle_simulation_results_question(
        "Tell me the average current through probe U1"
    )

    assert "Simulation results for i(v_u1):" in answer
    assert "Mean: 0.002" in answer


def test_does_not_invent_current_for_unavailable_probe(
    chatbot_with_results,
):
    answer = chatbot_with_results._handle_simulation_results_question(
        "What is the maximum current measured by U1?"
    )

    assert "Please include the exact signal name" in answer
    assert "i(v_u1)" not in answer


def test_loaded_results_are_answered_without_an_ollama_model(
    chatbot_with_results,
):
    chatbot = chatbot_with_results
    replies = []
    worker_calls = []
    status_messages = []

    chatbot.user_input = SimpleNamespace(
        text=lambda: "What is the maximum of v(out)?",
        add_to_history=lambda text: None,
        clear=lambda: None,
    )
    chatbot._staged_images = []
    chatbot._is_generating = False
    chatbot.model_combo = SimpleNamespace(
        currentText=lambda: "No models found"
    )
    chatbot.status_label = SimpleNamespace(
        setText=status_messages.append
    )
    chatbot._viewing_past_session = False
    chatbot._editing_prompt_text = None
    chatbot._last_image_paths = []
    chatbot._current_session_kind = None
    chatbot.chat_history = []
    chatbot.chat_display = SimpleNamespace(append=lambda item: None)

    chatbot._check_topic_switch = lambda text: None
    chatbot._switch_to_text_model = lambda: None
    chatbot._scroll_to_bottom = lambda: None
    chatbot._start_thinking = lambda: None
    chatbot.display_response = lambda response: (replies.append(response), chatbot.chat_history.append(f"Bot: {response}"))
    chatbot._launch_text_worker = lambda history: worker_calls.append(history)

    chatbot.ask_ollama()

    assert len(replies) == 1
    assert "Simulation results for v(out):" in replies[0]
    assert "Maximum: 3" in replies[0]
    assert worker_calls == []
    assert status_messages == []
    assert chatbot.chat_history[-1] == f"Bot: {replies[0]}"


def test_ordinary_question_starts_ollama_when_offline(
    chatbot_with_results, monkeypatch
):
    import chatbot.chatbot_thread as chatbot_thread

    monkeypatch.setattr(
        chatbot_thread, "is_ollama_running", lambda: False
    )

    chatbot = chatbot_with_results
    status_messages = []
    boot_calls = []
    worker_calls = []

    chatbot.user_input = SimpleNamespace(
        text=lambda: "Explain how a capacitor works.",
        add_to_history=lambda text: None,
        clear=lambda: None,
    )
    chatbot._staged_images = []
    chatbot._is_generating = False
    chatbot.model_combo = SimpleNamespace(
        currentText=lambda: "No models found"
    )
    chatbot.status_label = SimpleNamespace(
        setText=status_messages.append
    )
    chatbot._boot_server_then_check = lambda: boot_calls.append(True)
    chatbot._launch_text_worker = lambda history: worker_calls.append(history)

    chatbot.ask_ollama()

    assert status_messages == ["Starting Ollama for your request..."]
    assert boot_calls == [True]
    assert worker_calls == []
    assert chatbot._pending_ollama_request is True



def test_ollama_startup_import_failure_resets_boot_state(chatbot_with_results, monkeypatch):
    import builtins

    chatbot = chatbot_with_results
    statuses = []
    enabled = []
    chatbot._boot_in_progress = False
    chatbot._pending_ollama_request = True
    chatbot.user_input = SimpleNamespace(setEnabled=enabled.append)
    chatbot.send_button = SimpleNamespace(setEnabled=enabled.append)
    chatbot.status_label = SimpleNamespace(setText=statuses.append)
    original_import = builtins.__import__

    def failing_import(name, *args, **kwargs):
        if name == "chatbot.chatbot_thread":
            raise ImportError("simulated Ollama import failure")
        return original_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", failing_import)

    chatbot._boot_server_then_check()

    assert chatbot._boot_in_progress is False
    assert chatbot._pending_ollama_request is False
    assert enabled == [True, True]
    assert len(statuses) == 1
    assert "simulated Ollama import failure" in statuses[0]
    assert "Simulation-result questions remain available" in statuses[0]

def test_reports_when_no_simulation_results_are_loaded(chatbot_with_results):
    chatbot = chatbot_with_results
    dock = chatbot.dock_area._live_tool_dock("plotting", "/tmp/test_project")
    dock._tool_widget.obj_dataext.NBList = []
    dock._tool_widget.obj_dataext.y = []
    answer = chatbot._handle_simulation_results_question("What is the maximum of v(out)?")
    assert "couldn't find loaded simulation results" in answer.lower()


def test_asks_for_exact_signal_when_matches_are_ambiguous(chatbot_with_results):
    chatbot = chatbot_with_results
    data = chatbot.dock_area._live_tool_dock("plotting", "/tmp/test_project")._tool_widget.obj_dataext
    data.NBList = ["net_a", "net_b"]
    data.y = [np.array([1.0, 2.0, 3.0]), np.array([4.0, 5.0, 6.0])]
    answer = chatbot._handle_simulation_results_question("What is the maximum of net_a and net_b?")
    assert "multiple signal names" in answer.lower()
    assert "specify one exact signal name" in answer.lower()


def test_unrecognized_simulation_explanation_reaches_ollama(
    chatbot_with_results,
):
    chatbot = chatbot_with_results
    worker_calls = []

    chatbot.user_input = SimpleNamespace(
        text=lambda: "Why is my output waveform zero?",
        add_to_history=lambda text: None,
        clear=lambda: None,
    )
    chatbot._staged_images = []
    chatbot._is_generating = False
    chatbot.model_combo = SimpleNamespace(
        currentText=lambda: "qwen2.5:3b"
    )
    chatbot._viewing_past_session = False
    chatbot._editing_prompt_text = None
    chatbot._last_image_paths = []
    chatbot._current_session_kind = None
    chatbot.chat_history = []
    chatbot.chat_display = SimpleNamespace(append=lambda item: None)

    chatbot._check_topic_switch = lambda text: None
    chatbot._switch_to_text_model = lambda: None
    chatbot._scroll_to_bottom = lambda: None
    chatbot._start_thinking = lambda: None
    chatbot._launch_text_worker = lambda history: worker_calls.append(history)

    chatbot.ask_ollama()

    assert len(worker_calls) == 1
    assert "Why is my output waveform zero?" in worker_calls[0][0]

def test_pending_question_is_retried_after_models_load(
    chatbot_with_results, monkeypatch
):
    import chatbot.chatbot_thread as chatbot_thread
    import frontEnd.Chatbot as chatbot_module

    monkeypatch.setattr(
        chatbot_thread, "is_ollama_running", lambda: True
    )

    chatbot = chatbot_with_results
    question = "Explain how a capacitor works."
    worker_calls = []
    scheduled_calls = []

    chatbot.user_input = SimpleNamespace(
        text=lambda: question,
        add_to_history=lambda text: None,
        clear=lambda: None,
    )
    chatbot._staged_images = []
    chatbot._is_generating = False
    chatbot._viewing_past_session = False
    chatbot._editing_prompt_text = None
    chatbot._last_image_paths = []
    chatbot._current_session_kind = None
    chatbot.chat_history = []
    chatbot.chat_display = SimpleNamespace(append=lambda item: None)
    chatbot._pending_ollama_request = True
    chatbot._model_fetch_in_progress = False
    chatbot.model_combo = SimpleNamespace(
        clear=lambda: None,
        addItem=lambda name: None,
        count=lambda: 1,
        itemText=lambda index: "qwen2.5:3b",
        currentText=lambda: "qwen2.5:3b",
        setCurrentIndex=lambda index: None,
        setEnabled=lambda enabled: None,
    )
    chatbot.status_label = SimpleNamespace(setText=lambda text: None)
    chatbot._check_topic_switch = lambda text: None
    chatbot._switch_to_text_model = lambda: None
    chatbot._scroll_to_bottom = lambda: None
    chatbot._start_thinking = lambda: None
    chatbot._launch_text_worker = lambda history: worker_calls.append(history)

    monkeypatch.setattr(
        chatbot_module.QTimer,
        "singleShot",
        lambda delay, callback: scheduled_calls.append(callback),
    )

    chatbot._on_models_fetched(["qwen2.5:3b"])

    assert chatbot._pending_ollama_request is False
    assert len(scheduled_calls) == 1

    assert scheduled_calls[0].__self__ is chatbot
    assert scheduled_calls[0].__func__ is ChatbotGUI.ask_ollama
    scheduled_calls[0]()

    assert len(worker_calls) == 1
    assert question in worker_calls[0][0]

def test_ollama_startup_failure_keeps_local_queries_available(chatbot_with_results):
    chatbot = chatbot_with_results
    statuses = []
    enabled = []
    chatbot._boot_in_progress = True
    chatbot._pending_ollama_request = True
    chatbot.user_input = SimpleNamespace(setEnabled=enabled.append)
    chatbot.send_button = SimpleNamespace(setEnabled=enabled.append)
    chatbot.status_label = SimpleNamespace(setText=statuses.append)

    chatbot._on_server_ready(False)

    assert chatbot._boot_in_progress is False
    assert chatbot._pending_ollama_request is False
    assert enabled == [True, True]
    assert len(statuses) == 1
    assert "Simulation-result questions remain available" in statuses[0]
    assert "general AI chat requires Ollama" in statuses[0]
    answer = chatbot._handle_simulation_results_question(
        "What is the maximum of v(out)?"
    )
    assert "Simulation results for v(out):" in answer
    assert "Maximum: 3" in answer


def test_model_lookup_failure_resets_setup_state(chatbot_with_results, monkeypatch):
    import frontEnd.Chatbot as chatbot_module

    chatbot = chatbot_with_results
    statuses = []
    enabled = []
    chatbot._model_setup_in_progress = False
    chatbot._model_fetch_in_progress = False
    chatbot.user_input = SimpleNamespace(setEnabled=enabled.append)
    chatbot.send_button = SimpleNamespace(setEnabled=enabled.append)
    chatbot.status_label = SimpleNamespace(setText=statuses.append)

    class FakeSignal:
        def connect(self, callback):
            self.callback = callback

    class FakeModelFetchWorker:
        def __init__(self):
            self.result_signal = FakeSignal()
            self.error_signal = FakeSignal()

        def start(self):
            self.error_signal.callback("Ollama unavailable")

    monkeypatch.setattr(chatbot_module, "ModelFetchWorker", FakeModelFetchWorker)
    chatbot._check_and_pull_models()

    assert chatbot._model_setup_in_progress is False
    assert enabled == [True, True]
    assert len(statuses) == 1
    assert "Could not check Ollama models" in statuses[0]
    assert "Ollama unavailable" in statuses[0]


def test_failed_model_download_continues_with_next_model(chatbot_with_results, monkeypatch):
    import frontEnd.Chatbot as chatbot_module

    chatbot = chatbot_with_results
    started = []

    class FakePullWorker:
        def __init__(self, model):
            self.model = model
            self.progress_signal = SimpleNamespace(connect=lambda callback: None)
            self.done_signal = SimpleNamespace(connect=lambda callback: None)

        def start(self):
            started.append(self.model)

    monkeypatch.setattr(chatbot_module, "ModelPullWorker", FakePullWorker)
    chatbot._pull_queue = ["model-b"]
    chatbot._failed_model_pulls = []
    chatbot._current_model_pull = "model-a"
    chatbot._model_setup_in_progress = True
    chatbot.status_label = SimpleNamespace(setText=lambda text: None)

    chatbot._on_model_pulled(False)

    assert chatbot._failed_model_pulls == ["model-a"]
    assert started == ["model-b"]
    assert chatbot._model_setup_in_progress is True

def test_failed_model_download_is_recorded(chatbot_with_results):
    chatbot = chatbot_with_results
    statuses = []
    enabled = []
    populated = []

    chatbot._pull_queue = []
    chatbot._failed_model_pulls = []
    chatbot._current_model_pull = "qwen2.5:3b"
    chatbot._model_setup_in_progress = True
    chatbot.user_input = SimpleNamespace(setEnabled=enabled.append)
    chatbot.send_button = SimpleNamespace(setEnabled=enabled.append)
    chatbot.status_label = SimpleNamespace(setText=statuses.append)
    chatbot._populate_models = lambda: populated.append(True)

    chatbot._on_model_pulled(False)

    assert chatbot._failed_model_pulls == ["qwen2.5:3b"]
    assert chatbot._model_setup_in_progress is False
    assert enabled == [True, True]
    assert populated == [True]
    assert any(
        "qwen2.5:3b" in status and "failed" in status.lower()
        for status in statuses
    )

def test_retry_uses_loaded_simulation_results_without_ollama(chatbot_with_results, monkeypatch):
    chatbot = chatbot_with_results
    data = chatbot.dock_area._live_tool_dock('plotting', '/tmp/test_project')._tool_widget.obj_dataext
    data.NBList.append('i(v_u1)')
    data.y.append(np.array([0.001, 0.002, 0.003]))
    chatbot._is_generating = False
    chatbot.chat_history = ['User: What is the current through U1?', 'Bot: Previous response']
    chatbot._last_image_paths = []
    displayed = []
    launched = []
    monkeypatch.setattr(chatbot, '_rebuild_chat_html_from_history', lambda: None)
    monkeypatch.setattr(chatbot, '_start_thinking', lambda: None)
    monkeypatch.setattr(chatbot, 'display_response', displayed.append)
    monkeypatch.setattr(chatbot, '_launch_text_worker', lambda history: launched.append(history))
    chatbot._retry_response(0)
    assert len(displayed) == 1
    assert 'Simulation results for i(v_u1):' in displayed[0]
    assert 'Mean: 0.002' in displayed[0]
    assert launched == []


def test_retry_falls_back_to_ollama_when_no_local_result(chatbot_with_results, monkeypatch):
    chatbot = chatbot_with_results
    chatbot._is_generating = False
    chatbot.chat_history = [
        'User: Explain how a MOSFET works',
        'Bot: Previous response'
    ]
    chatbot._last_image_paths = []
    displayed = []
    launched = []

    monkeypatch.setattr(chatbot, '_rebuild_chat_html_from_history', lambda: None)
    monkeypatch.setattr(chatbot, '_start_thinking', lambda: None)
    monkeypatch.setattr(chatbot, 'display_response', displayed.append)
    monkeypatch.setattr(chatbot, '_handle_simulation_results_question', lambda text: None)
    monkeypatch.setattr(chatbot, '_launch_text_worker', lambda history: launched.append(history))

    chatbot._retry_response(0)

    assert displayed == []
    assert len(launched) == 1
    assert launched[0] == ['User: Explain how a MOSFET works']



def test_retry_preserves_image_analysis_vision_worker(
    chatbot_with_results, monkeypatch, tmp_path
):
    chatbot = chatbot_with_results
    image_path = tmp_path / "schematic.png"
    image_path.write_bytes(b"test image")

    chatbot._is_generating = False
    chatbot.chat_history = [
        "User: [Image analysis request: schematic.png]\nWhat is in this schematic?",
        "Bot: Previous response",
    ]
    chatbot._last_image_paths = [str(image_path)]

    vision_calls = []
    text_calls = []

    monkeypatch.setattr(chatbot, "_rebuild_chat_html_from_history", lambda: None)
    monkeypatch.setattr(chatbot, "_start_thinking", lambda: None)
    monkeypatch.setattr(
        chatbot,
        "_handle_simulation_results_question",
        lambda text: pytest.fail("Image Retry must not use simulation results"),
    )
    monkeypatch.setattr(
        chatbot,
        "_launch_vision_worker",
        lambda paths, prompt: vision_calls.append((paths, prompt)),
    )
    monkeypatch.setattr(
        chatbot,
        "_launch_text_worker",
        lambda history: text_calls.append(history),
    )

    chatbot._retry_response(0)

    assert vision_calls == [([str(image_path)], "What is in this schematic?")]
    assert text_calls == []

def test_vague_current_question_asks_for_exact_signal(chatbot_with_results):
    answer = chatbot_with_results._handle_simulation_results_question(
        "What is the current at the input?"
    )

    assert "Please include the exact signal name" in answer
    assert "Simulation results for" not in answer


def test_model_dropdown_fetch_failure_resets_state(chatbot_with_results):
    chatbot = chatbot_with_results
    items = []
    enabled = []
    statuses = []

    chatbot._model_fetch_in_progress = True
    chatbot._pending_ollama_request = True
    chatbot.model_combo = SimpleNamespace(
        clear=lambda: items.clear(),
        addItem=items.append,
        setEnabled=enabled.append,
    )
    chatbot.status_label = SimpleNamespace(setText=statuses.append)

    chatbot._on_models_fetch_failed("Ollama unavailable")

    assert chatbot._model_fetch_in_progress is False
    assert chatbot._pending_ollama_request is False
    assert items == ["Models unavailable"]
    assert enabled == [False]
    assert len(statuses) == 1
    assert "Ollama unavailable" in statuses[0]
