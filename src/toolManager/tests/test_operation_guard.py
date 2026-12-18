"""Tests for operation_guard.OperationGuard (Qt-free, runs everywhere)."""
from pathlib import Path

import pytest


@pytest.fixture
def guard(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1]))
    from operation_guard import OperationGuard
    return OperationGuard()


def test_idle_guard(guard):
    assert not guard.busy
    assert guard.description is None


def test_second_acquire_is_refused_until_release(guard):
    token = guard.acquire("Analog Mode installation")
    assert token is not None
    assert guard.busy and guard.description == "Analog Mode installation"

    assert guard.acquire("Installation of ghdl") is None
    assert guard.description == "Analog Mode installation"   # unchanged

    guard.release(token)
    assert not guard.busy
    assert guard.acquire("Installation of ghdl") is not None


def test_release_with_a_stale_or_missing_token_is_ignored(guard):
    first = guard.acquire("first")
    guard.release(first)
    second = guard.acquire("second")

    guard.release(first)      # a stale token must not free someone else's run
    guard.release(None)
    assert guard.busy and guard.description == "second"

    guard.release(second)
    assert not guard.busy


def test_messages_name_the_running_operation(guard):
    guard.acquire("Uninstall of kicad, ngspice")
    assert guard.busy_message().startswith("Uninstall of kicad, ngspice is still running.")
    assert "half-installed" in guard.close_message()
