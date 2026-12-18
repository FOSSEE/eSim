"""Tests for check_esim() in tool_manager_windows.py.

eSim installed by the official installer (not by the Tool Manager) has no
version recorded in information.json. Asking for a specific version must
then report "installed, version unknown", not "wrong_version".
"""
import pytest


@pytest.fixture
def tmw(fresh_import, monkeypatch, tmp_path):
    mod = fresh_import("tool_manager_windows", "linux")
    esim_dir = tmp_path / "FOSSEE" / "eSim"
    esim_dir.mkdir(parents=True)
    monkeypatch.setattr(mod, "ESIM_DIR", esim_dir)
    monkeypatch.setattr(mod, "BASE_DIR", tmp_path / "toolManager")
    return mod


def _status(out):
    return [l for l in out.splitlines() if l.count("|") == 2][-1]


def _install_esim_files(tmw):
    (tmw.ESIM_DIR / "eSim.bat").write_text("@echo off\n")


@pytest.mark.parametrize("recorded,target,expected", [
    (None,  "2.4",    "installed|unknown|2.4"),      # was wrong_version|unknown|2.4
    (None,  "latest", "installed|unknown|latest"),
    (None,  "none",   "installed|unknown|latest"),
    ("2.4", "2.4",    "installed|2.4|2.4"),
    ("2.3", "2.4",    "wrong_version|2.3|2.4"),      # a known, different version
])
def test_check_esim(tmw, monkeypatch, capsys, recorded, target, expected):
    _install_esim_files(tmw)
    monkeypatch.setattr(tmw, "get_state_version", lambda name: recorded)
    tmw.check_esim(target)
    assert _status(capsys.readouterr().out) == expected


def test_check_esim_not_installed(tmw, monkeypatch, capsys):
    monkeypatch.setattr(tmw, "get_state_version", lambda name: "2.4")
    tmw.check_esim("2.4")
    assert _status(capsys.readouterr().out) == "not_installed|none|2.4"
