"""Tests for engine/ytdlp_updater.py."""
from __future__ import annotations

import hashlib
import io
import subprocess
import sys
import zipfile
from pathlib import Path
from unittest.mock import patch

import pytest

from engine import ytdlp_updater as u
from tests.engine.conftest import mock_env


class _Resp:
    """Minimal urlopen() response: read() + context manager."""
    def __init__(self, data: bytes):
        import io
        self._b = io.BytesIO(data)

    def read(self, n=-1):
        return self._b.read(n)

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def _make_override(root: Path, name: str, version: str) -> Path:
    d = root / name / "yt_dlp"
    d.mkdir(parents=True)
    (d / "version.py").write_text(f"__version__ = '{version}'\n")
    (root / "current").write_text(name)
    return root / name


class TestParseAndCompare:
    def test_parse_version(self):
        assert u.parse_version("2026.12.05") == (2026, 12, 5)

    def test_parse_version_rejects_non_numeric(self):
        with pytest.raises(ValueError):
            u.parse_version("2026.12.05.dev1")

    @pytest.mark.parametrize("latest,current,expected", [
        ("2026.12.5", "2026.11.23", True),
        ("2026.11.23", "2026.11.23", False),
        ("2026.12.5", "2026.12.05", False),
        ("2026.11.1", "2026.11.23", False),
        ("2027.1.1.1", "2027.1.1", True),
        ("garbage", "2026.11.23", False),
        ("2026.12.5", "", False),
    ])
    def test_is_newer(self, latest, current, expected):
        assert u.is_newer(latest, current) is expected


class TestDirs:
    def test_root_dir_unset(self):
        with mock_env(YTDLP_DIR=None):
            assert u.root_dir() is None

    def test_root_dir_set(self, tmp_path):
        with mock_env(YTDLP_DIR=str(tmp_path)):
            assert u.root_dir() == tmp_path

    def test_current_dir_valid(self, tmp_path):
        d = _make_override(tmp_path, "2026.12.5", "2026.12.05")
        with mock_env(YTDLP_DIR=str(tmp_path)):
            assert u.current_dir() == d

    def test_current_dir_no_pointer(self, tmp_path):
        with mock_env(YTDLP_DIR=str(tmp_path)):
            assert u.current_dir() is None

    def test_current_dir_pointer_to_missing_dir(self, tmp_path):
        (tmp_path / "current").write_text("2026.12.5")
        with mock_env(YTDLP_DIR=str(tmp_path)):
            assert u.current_dir() is None

    @pytest.mark.parametrize("bad", ["", "../evil", "a/b", ".hidden"])
    def test_current_dir_rejects_bad_names(self, tmp_path, bad):
        (tmp_path / "current").write_text(bad)
        with mock_env(YTDLP_DIR=str(tmp_path)):
            assert u.current_dir() is None

    def test_current_dir_no_root(self):
        with mock_env(YTDLP_DIR=None):
            assert u.current_dir() is None


class TestBundledVersion:
    def test_returns_yt_dlp_version(self):
        import yt_dlp.version
        assert u.bundled_version() == yt_dlp.version.__version__


class TestActiveVersion:
    def test_uses_override_when_newer(self, tmp_path):
        _make_override(tmp_path, "2026.12.5", "2026.12.05")
        with mock_env(YTDLP_DIR=str(tmp_path)), \
             patch.object(u, "bundled_version", return_value="2025.11.01"):
            assert u.active_version() == "2026.12.05"

    def test_returns_bundled_when_override_older(self, tmp_path):
        _make_override(tmp_path, "2024.1.1", "2024.01.01")
        with mock_env(YTDLP_DIR=str(tmp_path)), \
             patch.object(u, "bundled_version", return_value="2026.11.01"):
            assert u.active_version() == "2026.11.01"

    def test_falls_back_to_bundled(self, tmp_path):
        import yt_dlp.version
        with mock_env(YTDLP_DIR=str(tmp_path)):
            assert u.active_version() == yt_dlp.version.__version__

    def test_override_without_version_string_falls_back(self, tmp_path):
        d = _make_override(tmp_path, "x1", "1")
        (d / "yt_dlp" / "version.py").write_text("nothing here\n")
        import yt_dlp.version
        with mock_env(YTDLP_DIR=str(tmp_path)):
            assert u.active_version() == yt_dlp.version.__version__


class TestPruneStale:
    def test_removes_when_override_equals_bundled(self, tmp_path):
        _make_override(tmp_path, "2026.11.01", "2026.11.01")
        with mock_env(YTDLP_DIR=str(tmp_path)), \
             patch.object(u, "bundled_version", return_value="2026.11.01"):
            assert u.prune_stale() is True
        assert not (tmp_path / "current").exists()
        assert not (tmp_path / "2026.11.01").exists()

    def test_removes_when_override_older_than_bundled(self, tmp_path):
        _make_override(tmp_path, "2026.10.01", "2026.10.01")
        with mock_env(YTDLP_DIR=str(tmp_path)), \
             patch.object(u, "bundled_version", return_value="2026.11.01"):
            assert u.prune_stale() is True
        assert not (tmp_path / "current").exists()
        assert not (tmp_path / "2026.10.01").exists()

    def test_removes_when_override_version_unreadable(self, tmp_path):
        d = _make_override(tmp_path, "2026.12.5", "2026.12.05")
        (d / "yt_dlp" / "version.py").write_text("nothing here\n")
        with mock_env(YTDLP_DIR=str(tmp_path)), \
             patch.object(u, "bundled_version", return_value="2026.11.01"):
            assert u.prune_stale() is True
        assert not (tmp_path / "current").exists()

    def test_keeps_when_override_newer(self, tmp_path):
        _make_override(tmp_path, "2026.12.5", "2026.12.05")
        with mock_env(YTDLP_DIR=str(tmp_path)), \
             patch.object(u, "bundled_version", return_value="2026.11.01"):
            assert u.prune_stale() is False
        assert (tmp_path / "current").exists()
        assert (tmp_path / "2026.12.5").exists()

    def test_returns_false_with_no_override(self, tmp_path):
        with mock_env(YTDLP_DIR=str(tmp_path)):
            assert u.prune_stale() is False

    def test_returns_false_when_bundled_version_raises(self, tmp_path):
        _make_override(tmp_path, "2026.12.5", "2026.12.05")
        with mock_env(YTDLP_DIR=str(tmp_path)), \
             patch.object(u, "bundled_version", side_effect=RuntimeError("import failed")):
            result = u.prune_stale()
        assert result is False  # must not raise


class TestCheck:
    def test_not_frozen_returns_none(self, tmp_path):
        with mock_env(YTDLP_DIR=str(tmp_path)), patch.object(sys, "frozen", False, create=True):
            assert u.check() is None

    def test_no_root_returns_none(self):
        with mock_env(YTDLP_DIR=None), patch.object(sys, "frozen", True, create=True):
            assert u.check() is None

    def test_newer_available(self, tmp_path):
        with mock_env(YTDLP_DIR=str(tmp_path)), patch.object(sys, "frozen", True, create=True), \
             patch.object(u, "active_version", return_value="2026.11.23"), \
             patch.object(u, "_get_json", return_value={"info": {"version": "2026.12.5"}}) as gj:
            assert u.check() == {"current": "2026.11.23", "latest": "2026.12.5"}
            gj.assert_called_once_with("https://pypi.org/pypi/yt-dlp/json")

    def test_up_to_date(self, tmp_path):
        with mock_env(YTDLP_DIR=str(tmp_path)), patch.object(sys, "frozen", True, create=True), \
             patch.object(u, "active_version", return_value="2026.12.05"), \
             patch.object(u, "_get_json", return_value={"info": {"version": "2026.12.5"}}):
            assert u.check() is None

    def test_network_error_returns_none(self, tmp_path):
        with mock_env(YTDLP_DIR=str(tmp_path)), patch.object(sys, "frozen", True, create=True), \
             patch.object(u, "_get_json", side_effect=OSError("offline")):
            assert u.check() is None


class TestGetJson:
    def test_get_json_reads_response(self):
        import json
        with patch("urllib.request.urlopen", return_value=_Resp(json.dumps({"a": 1}).encode())) as uo:
            assert u._get_json("https://pypi.org/x") == {"a": 1}
            assert uo.call_args.kwargs["timeout"] == u.TIMEOUT


def _wheel_bytes(files: dict[str, str]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for name, content in files.items():
            z.writestr(name, content)
    return buf.getvalue()


YTDLP_WHL = _wheel_bytes({
    "yt_dlp/__init__.py": "",
    "yt_dlp/version.py": "__version__ = '2026.12.05'\n",
    "yt_dlp-2026.12.5.dist-info/METADATA": "Name: yt-dlp\n",
})
EJS_WHL = _wheel_bytes({"yt_dlp_ejs/__init__.py": ""})


def _meta(filename: str, data: bytes, requires=None, version="1") -> dict:
    return {
        "info": {"version": version, "requires_dist": requires},
        "urls": [
            {"packagetype": "sdist", "filename": "x.tar.gz", "url": "https://files/x.tar.gz",
             "digests": {"sha256": "0"}},
            {"packagetype": "bdist_wheel", "filename": filename,
             "url": f"https://files/{filename}", "digests": {"sha256": hashlib.sha256(data).hexdigest()}},
        ],
    }


@pytest.fixture
def pypi(monkeypatch):
    """Fake PyPI: metadata via _get_json, wheel bytes via urlopen."""
    state = {
        "json": {
            "https://pypi.org/pypi/yt-dlp/2026.12.5/json": _meta(
                "yt_dlp-2026.12.5-py3-none-any.whl", YTDLP_WHL,
                requires=['yt-dlp-ejs==0.9.0; extra == "default"', "brotli; extra == 'default'"],
            ),
            "https://pypi.org/pypi/yt-dlp-ejs/0.9.0/json": _meta(
                "yt_dlp_ejs-0.9.0-py3-none-any.whl", EJS_WHL),
            "https://pypi.org/pypi/yt-dlp-ejs/json": _meta(
                "yt_dlp_ejs-0.9.1-py3-none-any.whl", EJS_WHL),
        },
        "files": {
            "https://files/yt_dlp-2026.12.5-py3-none-any.whl": YTDLP_WHL,
            "https://files/yt_dlp_ejs-0.9.0-py3-none-any.whl": EJS_WHL,
            "https://files/yt_dlp_ejs-0.9.1-py3-none-any.whl": EJS_WHL,
        },
        "fetched": [],
    }

    def get_json(url):
        state["fetched"].append(url)
        return state["json"][url]

    def urlopen(url, timeout=None):
        state["fetched"].append(url)
        return _Resp(state["files"][url])

    monkeypatch.setattr(u, "_get_json", get_json)
    monkeypatch.setattr(u.urllib.request, "urlopen", urlopen)
    return state


@pytest.fixture
def smoke_ok(monkeypatch):
    calls = []

    def run(cmd, env=None, capture_output=None, text=None, timeout=None):
        calls.append((cmd, env))
        if cmd[-1] == "--version":
            return subprocess.CompletedProcess(cmd, 0, stdout="2026.12.05\n", stderr="")
        elif cmd[-1] == "--list-impersonate-targets":
            return subprocess.CompletedProcess(
                cmd, 0,
                stdout="Chrome-133      Macos-15     curl_cffi\nfirefox-135  Windows-10   curl_cffi\n",
                stderr="",
            )
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    monkeypatch.setattr(u.subprocess, "run", run)
    return calls


@pytest.fixture
def frozen(monkeypatch):
    monkeypatch.setattr(sys, "frozen", True, raising=False)


@pytest.mark.usefixtures("frozen")
class TestInstall:
    def test_not_frozen_raises(self, tmp_path):
        with mock_env(YTDLP_DIR=str(tmp_path)), \
             patch.object(sys, "frozen", False, create=True):
            with pytest.raises(RuntimeError, match="packaged app"):
                u.install("2026.12.5")

    def test_smoke_test_impersonate_unavailable(self, tmp_path, pypi, monkeypatch):
        """Chrome lines only appear as unavailable → raises, current unchanged, no version dir."""
        (tmp_path / "current").write_text("old")

        def run(cmd, env=None, capture_output=None, text=None, timeout=None):
            if cmd[-1] == "--version":
                return subprocess.CompletedProcess(cmd, 0, stdout="2026.12.05\n", stderr="")
            elif cmd[-1] == "--list-impersonate-targets":
                return subprocess.CompletedProcess(
                    cmd, 0,
                    stdout="Chrome    -    curl_cffi (unavailable)\nfirefox-135  Windows-10   curl_cffi\n",
                    stderr="",
                )
            return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

        monkeypatch.setattr(u.subprocess, "run", run)
        with mock_env(YTDLP_DIR=str(tmp_path)):
            with pytest.raises(RuntimeError, match="impersonate Chrome"):
                u.install("2026.12.5")
        assert (tmp_path / "current").read_text() == "old"
        assert not (tmp_path / "2026.12.5").exists()
        assert not (tmp_path / "2026.12.5.tmp").exists()

    def test_smoke_test_impersonate_nonzero_exit(self, tmp_path, pypi, monkeypatch):
        """Impersonate command exits non-zero → raises."""
        def run(cmd, env=None, capture_output=None, text=None, timeout=None):
            if cmd[-1] == "--version":
                return subprocess.CompletedProcess(cmd, 0, stdout="2026.12.05\n", stderr="")
            elif cmd[-1] == "--list-impersonate-targets":
                return subprocess.CompletedProcess(cmd, 1, stdout="", stderr="curl_cffi not found")
            return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

        monkeypatch.setattr(u.subprocess, "run", run)
        with mock_env(YTDLP_DIR=str(tmp_path)):
            with pytest.raises(RuntimeError, match="impersonate Chrome"):
                u.install("2026.12.5")

    def test_happy_path(self, tmp_path, pypi, smoke_ok):
        with mock_env(YTDLP_DIR=str(tmp_path)):
            assert u.install("2026.12.5") == "2026.12.5"
            assert (tmp_path / "current").read_text() == "2026.12.5"
            assert (tmp_path / "2026.12.5" / "yt_dlp" / "version.py").exists()
            assert (tmp_path / "2026.12.5" / "yt_dlp_ejs" / "__init__.py").exists()
            assert not (tmp_path / "2026.12.5.tmp").exists()
            assert u.current_dir() == tmp_path / "2026.12.5"
        cmd, env = smoke_ok[0]
        assert cmd == [sys.executable, "--yt-dlp", "--version"]
        assert env["YTDLP_OVERRIDE_DIR"] == str(tmp_path / "2026.12.5.tmp")
        assert "https://pypi.org/pypi/yt-dlp-ejs/0.9.0/json" in pypi["fetched"]

    def test_ejs_without_pin_uses_latest(self, tmp_path, pypi, smoke_ok):
        pypi["json"]["https://pypi.org/pypi/yt-dlp/2026.12.5/json"]["info"]["requires_dist"] = None
        with mock_env(YTDLP_DIR=str(tmp_path)):
            u.install("2026.12.5")
        assert "https://pypi.org/pypi/yt-dlp-ejs/json" in pypi["fetched"]

    def test_sha_mismatch_leaves_current_untouched(self, tmp_path, pypi, smoke_ok):
        pypi["files"]["https://files/yt_dlp-2026.12.5-py3-none-any.whl"] = b"tampered"
        (tmp_path / "current").write_text("old")
        with mock_env(YTDLP_DIR=str(tmp_path)):
            with pytest.raises(RuntimeError, match="SHA-256 mismatch"):
                u.install("2026.12.5")
        assert (tmp_path / "current").read_text() == "old"
        assert not (tmp_path / "2026.12.5.tmp").exists()
        assert not (tmp_path / "2026.12.5").exists()

    def test_smoke_test_failure(self, tmp_path, pypi, monkeypatch):
        monkeypatch.setattr(u.subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(
            a[0], 1, stdout="", stderr="ImportError: boom"))
        with mock_env(YTDLP_DIR=str(tmp_path)):
            with pytest.raises(RuntimeError, match="boom"):
                u.install("2026.12.5")
        assert not (tmp_path / "current").exists()
        assert not (tmp_path / "2026.12.5.tmp").exists()

    def test_smoke_test_wrong_version(self, tmp_path, pypi, monkeypatch):
        monkeypatch.setattr(u.subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(
            a[0], 0, stdout="2026.11.23\n", stderr=""))
        with mock_env(YTDLP_DIR=str(tmp_path)):
            with pytest.raises(RuntimeError, match="2026.11.23"):
                u.install("2026.12.5")
        assert not (tmp_path / "2026.12.5.tmp").exists()

    def test_rejects_path_traversal(self, tmp_path, pypi, smoke_ok):
        evil = _wheel_bytes({"../evil.py": "x"})
        pypi["files"]["https://files/yt_dlp-2026.12.5-py3-none-any.whl"] = evil
        pypi["json"]["https://pypi.org/pypi/yt-dlp/2026.12.5/json"] = _meta(
            "yt_dlp-2026.12.5-py3-none-any.whl", evil)
        with mock_env(YTDLP_DIR=str(tmp_path / "root")):
            with pytest.raises(RuntimeError, match="Unsafe path"):
                u.install("2026.12.5")
        assert not (tmp_path / "evil.py").exists()

    def test_rejects_absolute_path(self, tmp_path, pypi, smoke_ok):
        evil = _wheel_bytes({"/abs.py": "x"})
        pypi["files"]["https://files/yt_dlp-2026.12.5-py3-none-any.whl"] = evil
        pypi["json"]["https://pypi.org/pypi/yt-dlp/2026.12.5/json"] = _meta(
            "yt_dlp-2026.12.5-py3-none-any.whl", evil)
        with mock_env(YTDLP_DIR=str(tmp_path)):
            with pytest.raises(RuntimeError, match="Unsafe path"):
                u.install("2026.12.5")

    def test_no_wheel_in_release(self, tmp_path, pypi, smoke_ok):
        meta = pypi["json"]["https://pypi.org/pypi/yt-dlp/2026.12.5/json"]
        meta["urls"] = meta["urls"][:1]  # sdist only
        with mock_env(YTDLP_DIR=str(tmp_path)):
            with pytest.raises(RuntimeError, match="No py3-none-any wheel"):
                u.install("2026.12.5")

    @pytest.mark.parametrize("bad", ["../x", "1.2; rm", "", "abc"])
    def test_rejects_invalid_version(self, tmp_path, bad):
        with mock_env(YTDLP_DIR=str(tmp_path)):
            with pytest.raises(RuntimeError, match="Invalid version"):
                u.install(bad)

    def test_requires_root(self):
        with mock_env(YTDLP_DIR=None):
            with pytest.raises(RuntimeError, match="YTDLP_DIR"):
                u.install("2026.12.5")

    def test_keeps_previous_and_removes_older(self, tmp_path, pypi, smoke_ok):
        _make_override(tmp_path, "2026.11.1", "2026.11.01")
        (tmp_path / "2026.10.1" / "yt_dlp").mkdir(parents=True)
        _make_override(tmp_path, "2026.11.23", "2026.11.23")  # previous (current)
        with mock_env(YTDLP_DIR=str(tmp_path)):
            u.install("2026.12.5")
        names = sorted(p.name for p in tmp_path.iterdir() if p.is_dir())
        assert names == ["2026.11.23", "2026.12.5"]

    def test_stale_tmp_dir_is_replaced(self, tmp_path, pypi, smoke_ok):
        (tmp_path / "2026.12.5.tmp" / "junk").mkdir(parents=True)
        with mock_env(YTDLP_DIR=str(tmp_path)):
            u.install("2026.12.5")
        assert not (tmp_path / "2026.12.5" / "junk").exists()

    def test_write_current_failure_cleans_up(self, tmp_path, pypi, monkeypatch, smoke_ok):
        (tmp_path / "current").write_text("old")

        def raise_oserror(*a, **k):
            raise OSError("disk full")

        monkeypatch.setattr(u, "_write_current", raise_oserror)
        with mock_env(YTDLP_DIR=str(tmp_path)):
            with pytest.raises(OSError, match="disk full"):
                u.install("2026.12.5")

        assert not (tmp_path / "2026.12.5").exists()
        assert not (tmp_path / "2026.12.5.tmp").exists()
        assert (tmp_path / "current").read_text() == "old"

    def test_get_json_rejects_http(self):
        with pytest.raises(RuntimeError, match="non-HTTPS"):
            u._get_json("http://pypi.org/x")

    def test_install_rejects_http_wheel_url(self, tmp_path, pypi, monkeypatch):
        meta = pypi["json"]["https://pypi.org/pypi/yt-dlp/2026.12.5/json"]
        for f in meta["urls"]:
            if f.get("packagetype") == "bdist_wheel":
                f["url"] = "http://files/yt_dlp-2026.12.5-py3-none-any.whl"

        with mock_env(YTDLP_DIR=str(tmp_path)):
            with pytest.raises(RuntimeError, match="non-HTTPS"):
                u.install("2026.12.5")
        assert not (tmp_path / "2026.12.5").exists()
