"""Tests for _get_package(), the cached download used for the eSim installer.

A download that stops part-way must never be left under the final file name:
the next run treats any file with that name as a complete cached installer.
urllib is always faked; nothing is downloaded.
"""
import urllib.error

import pytest


@pytest.fixture
def tmw(fresh_import, monkeypatch, tmp_path):
    # Imported with a non-Windows platform, as in the other Windows tests,
    # so the module does not re-wrap sys.stdout.
    mod = fresh_import("tool_manager_windows", "linux")
    download_dir = tmp_path / "Download"
    download_dir.mkdir()
    monkeypatch.setattr(mod, "DOWNLOAD_DIR", download_dir)
    return mod


class FakeUrlretrieve:
    """Writes *data* to the target, then optionally fails like a dropped download."""

    def __init__(self, data=b"MZ complete installer", fail_after_write=None):
        self.data = data
        self.fail_after_write = fail_after_write
        self.targets = []

    def __call__(self, url, filename, reporthook=None):
        self.targets.append(str(filename))
        with open(filename, "wb") as f:
            f.write(self.data)
        if self.fail_after_write is not None:
            raise self.fail_after_write
        return str(filename), None


def test_complete_download_is_renamed_into_place(tmw, monkeypatch):
    fake = FakeUrlretrieve()
    monkeypatch.setattr(tmw.urllib.request, "urlretrieve", fake)

    result = tmw._get_package("eSim-2.4_installer.exe", "https://example.invalid/x.exe")

    dest = tmw.DOWNLOAD_DIR / "eSim-2.4_installer.exe"
    assert result == dest
    assert dest.read_bytes() == b"MZ complete installer"
    # It was written under a temporary name, never directly to the final one.
    assert fake.targets == [str(tmw.DOWNLOAD_DIR / "eSim-2.4_installer.exe.part")]
    assert not (tmw.DOWNLOAD_DIR / "eSim-2.4_installer.exe.part").exists()


@pytest.mark.parametrize("error", [
    urllib.error.ContentTooShortError("retrieval incomplete: got only 10 bytes", None),
    urllib.error.URLError("connection reset"),
    OSError("disk full"),
])
def test_interrupted_download_leaves_nothing_to_reuse(tmw, monkeypatch, error):
    monkeypatch.setattr(tmw.urllib.request, "urlretrieve",
                        FakeUrlretrieve(data=b"MZ trunc", fail_after_write=error))

    assert tmw._get_package("eSim-2.4_installer.exe", "https://example.invalid/x.exe") is None

    assert list(tmw.DOWNLOAD_DIR.iterdir()) == []


def test_next_run_downloads_again_after_an_interruption(tmw, monkeypatch):
    monkeypatch.setattr(tmw.urllib.request, "urlretrieve",
                        FakeUrlretrieve(data=b"MZ trunc",
                                        fail_after_write=urllib.error.URLError("reset")))
    tmw._get_package("eSim-2.4_installer.exe", "https://example.invalid/x.exe")

    fake = FakeUrlretrieve()
    monkeypatch.setattr(tmw.urllib.request, "urlretrieve", fake)
    result = tmw._get_package("eSim-2.4_installer.exe", "https://example.invalid/x.exe")

    assert len(fake.targets) == 1          # downloaded, not "Using cached"
    assert result.read_bytes() == b"MZ complete installer"


def test_download_stopped_without_cleanup_is_not_reused(tmw, monkeypatch, capsys):
    # Models the process being stopped mid-download (window closed, killed):
    # no except/cleanup code runs. KeyboardInterrupt is not an Exception, so
    # _get_package's handler does not see it either.
    monkeypatch.setattr(tmw.urllib.request, "urlretrieve",
                        FakeUrlretrieve(data=b"MZ trunc", fail_after_write=KeyboardInterrupt()))
    with pytest.raises(KeyboardInterrupt):
        tmw._get_package("eSim-2.4_installer.exe", "https://example.invalid/x.exe")

    # Before the fix the truncated file stayed under the final name here...
    assert not (tmw.DOWNLOAD_DIR / "eSim-2.4_installer.exe").exists()

    # ...and the next run reported "Using cached" and ran it.
    fake = FakeUrlretrieve()
    monkeypatch.setattr(tmw.urllib.request, "urlretrieve", fake)
    capsys.readouterr()
    result = tmw._get_package("eSim-2.4_installer.exe", "https://example.invalid/x.exe")
    assert "Using cached" not in capsys.readouterr().out
    assert result.read_bytes() == b"MZ complete installer"


def test_leftover_part_file_from_a_killed_run_is_not_used(tmw, monkeypatch, capsys):
    # A run that was killed (not an exception) leaves only the .part file.
    (tmw.DOWNLOAD_DIR / "eSim-2.4_installer.exe.part").write_bytes(b"MZ trunc")
    fake = FakeUrlretrieve()
    monkeypatch.setattr(tmw.urllib.request, "urlretrieve", fake)

    result = tmw._get_package("eSim-2.4_installer.exe", "https://example.invalid/x.exe")

    assert "Using cached" not in capsys.readouterr().out
    assert len(fake.targets) == 1
    assert result.read_bytes() == b"MZ complete installer"


def test_existing_complete_file_is_still_used_as_cache(tmw, monkeypatch, capsys):
    (tmw.DOWNLOAD_DIR / "eSim-2.4_installer.exe").write_bytes(b"MZ placed by user")
    fake = FakeUrlretrieve()
    monkeypatch.setattr(tmw.urllib.request, "urlretrieve", fake)

    result = tmw._get_package("eSim-2.4_installer.exe", "https://example.invalid/x.exe")

    assert fake.targets == []
    assert result.read_bytes() == b"MZ placed by user"
    assert "Using cached" in capsys.readouterr().out


def test_install_esim_fallback_never_picks_a_part_file(tmw, monkeypatch, capsys):
    # The download fails and only a stale .part is in the folder: install_esim
    # must not run it through its "eSim*.exe" fallback.
    (tmw.DOWNLOAD_DIR / "eSim-2.3_installer.exe.part").write_bytes(b"MZ trunc")
    monkeypatch.setattr(tmw.urllib.request, "urlretrieve",
                        FakeUrlretrieve(fail_after_write=urllib.error.URLError("offline")))
    ran = []
    monkeypatch.setattr(tmw.subprocess, "run", lambda cmd, **kw: ran.append(cmd))

    tmw.install_esim("2.4")

    assert ran == []
    assert "install_failed|installer_not_found|2.4" in capsys.readouterr().out
