"""Importing tool_manager_windows must not create files or folders.

It used to create Download/ next to the code at import time, so merely
importing it (a test, a tool, a check) left a folder in the source tree.
Download/ is now created only when something is downloaded, or when the
user is told to put an offline installer there.
"""
import shutil
import subprocess
import sys
import urllib.error
from pathlib import Path

import pytest

TOOLMANAGER_DIR = Path(__file__).resolve().parents[1]


def test_import_in_a_fresh_process_creates_nothing(tmp_path):
    # Import a copy, with the real Path.mkdir, so nothing touches the tree.
    for src in TOOLMANAGER_DIR.glob("*.py"):
        shutil.copy2(src, tmp_path / src.name)
    before = sorted(p.name for p in tmp_path.iterdir())

    result = subprocess.run(
        [sys.executable, "-B", "-c", "import tool_manager_windows"],
        cwd=tmp_path, capture_output=True, text=True, timeout=60,
    )

    assert result.returncode == 0, result.stderr
    assert sorted(p.name for p in tmp_path.iterdir()) == before
    assert not (tmp_path / "Download").exists()


@pytest.fixture
def tmw(fresh_import, monkeypatch, tmp_path):
    mod = fresh_import("tool_manager_windows", "linux")
    monkeypatch.setattr(mod, "DOWNLOAD_DIR", tmp_path / "Download")   # not created
    return mod


def test_download_creates_the_folder_it_needs(tmw, monkeypatch):
    def fake_urlretrieve(url, filename, reporthook=None):
        Path(filename).write_bytes(b"MZ installer")
        return str(filename), None
    monkeypatch.setattr(tmw.urllib.request, "urlretrieve", fake_urlretrieve)

    result = tmw._get_package("eSim-2.4_installer.exe", "https://example.invalid/x")

    assert result == tmw.DOWNLOAD_DIR / "eSim-2.4_installer.exe"
    assert result.read_bytes() == b"MZ installer"


def test_failed_esim_install_creates_the_folder_it_tells_the_user_about(tmw, monkeypatch, capsys):
    def offline(url, filename, reporthook=None):
        raise urllib.error.URLError("offline")
    monkeypatch.setattr(tmw.urllib.request, "urlretrieve", offline)
    monkeypatch.setattr(tmw.subprocess, "run", lambda *a, **k: pytest.fail("ran an installer"))

    tmw.install_esim("2.4")

    out = capsys.readouterr().out
    assert f"Place it in {tmw.DOWNLOAD_DIR}" in out
    assert "install_failed|installer_not_found|2.4" in out
    assert tmw.DOWNLOAD_DIR.is_dir()          # so the user can put a file there


def test_verilator_offline_hint_creates_the_folder(tmw, capsys):
    version = next(iter(tmw.VERILATOR_VERSIONS))

    tmw.install_verilator(version)            # no archive, no MSYS2 here

    out = capsys.readouterr().out
    assert f"Place it in: {tmw.DOWNLOAD_DIR}" in out
    assert "install_failed|msys2_missing" in out
    assert tmw.DOWNLOAD_DIR.is_dir()
