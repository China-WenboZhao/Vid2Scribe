"""Tests for engine/ytdlp_updater.py."""
from __future__ import annotations

import sys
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


class TestActiveVersion:
    def test_uses_override(self, tmp_path):
        _make_override(tmp_path, "2026.12.5", "2026.12.05")
        with mock_env(YTDLP_DIR=str(tmp_path)):
            assert u.active_version() == "2026.12.05"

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
