"""Tests for engine/pipeline/download.py — download stage with title fetching."""
from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from engine.pipeline.download import _fetch_title, run_download
from engine.pipeline.stop_queue import StopQueue
from tests.engine.conftest import mock_env


class TestFetchTitle:
    @patch("engine.pipeline.download._yt_dlp_browser_flags", return_value=[])
    @patch("engine.pipeline.download._find_yt_dlp", return_value=["yt-dlp"])
    @patch("engine.pipeline.download.subprocess.run")
    def test_fetch_title_from_yt_dlp(self, mock_run, mock_find_yt, mock_flags):
        """Returns title from yt-dlp stdout."""
        mock_run.return_value = MagicMock(
            returncode=0,
            stdout="My Video Title\n",
        )

        result = _fetch_title("http://example.com/video")
        assert result == "My Video Title"
        mock_run.assert_called_once()
        cmd = mock_run.call_args[0][0]
        assert "yt-dlp" in cmd
        assert "--print" in cmd
        assert "title" in cmd

    @patch("engine.pipeline.download._yt_dlp_browser_flags", return_value=[])
    @patch("engine.pipeline.download._find_yt_dlp", return_value=["yt-dlp"])
    @patch("engine.pipeline.download.subprocess.run")
    def test_fetch_title_na_falls_through(self, mock_run, mock_find_yt, mock_flags, tmp_path):
        """When yt-dlp returns 'NA', falls back to ffprobe."""
        video_path = tmp_path / "video.mp4"
        video_path.write_bytes(b"fake video")

        # First call returns NA (yt-dlp), second call returns title (ffprobe)
        mock_run.side_effect = [
            MagicMock(returncode=0, stdout="NA\n"),
            MagicMock(returncode=0, stdout="FFprobe Title\n"),
        ]

        result = _fetch_title("http://example.com/vid", video_path=video_path)
        assert result == "FFprobe Title"
        assert mock_run.call_count == 2

    @patch("engine.pipeline.download._yt_dlp_browser_flags", return_value=[])
    @patch("engine.pipeline.download._find_yt_dlp", return_value=["yt-dlp"])
    @patch("engine.pipeline.download.subprocess.run")
    def test_fetch_title_empty_falls_through(self, mock_run, mock_find_yt, mock_flags, tmp_path):
        """When yt-dlp returns empty, falls back to ffprobe."""
        video_path = tmp_path / "video.mp4"
        video_path.write_bytes(b"fake video")

        mock_run.side_effect = [
            MagicMock(returncode=0, stdout="\n"),  # empty
            MagicMock(returncode=0, stdout="Video From Metadata\n"),  # ffprobe
        ]

        result = _fetch_title("http://example.com/vid", video_path=video_path)
        assert result == "Video From Metadata"

    @patch("engine.pipeline.download._yt_dlp_browser_flags", return_value=[])
    @patch("engine.pipeline.download._find_yt_dlp", return_value=["yt-dlp"])
    @patch("engine.pipeline.download.subprocess.run")
    def test_fetch_title_both_fail_returns_none(self, mock_run, mock_find_yt, mock_flags, tmp_path):
        """Returns None when both yt-dlp and ffprobe fail."""
        video_path = tmp_path / "video.mp4"
        video_path.write_bytes(b"fake video")

        mock_run.side_effect = Exception("process failed")

        result = _fetch_title("http://example.com/vid", video_path=video_path)
        assert result is None

    @patch("engine.pipeline.download._yt_dlp_browser_flags", return_value=[])
    @patch("engine.pipeline.download._find_yt_dlp", return_value=["yt-dlp"])
    @patch("engine.pipeline.download.subprocess.run")
    def test_fetch_title_no_video_path_returns_none(self, mock_run, mock_find_yt, mock_flags):
        """Returns None when yt-dlp fails and no video_path provided."""
        mock_run.side_effect = Exception("fail")

        result = _fetch_title("http://example.com/vid")
        assert result is None

    @patch("engine.pipeline.download._yt_dlp_browser_flags", return_value=[])
    @patch("engine.pipeline.download._find_yt_dlp", return_value=["yt-dlp"])
    @patch("engine.pipeline.download.subprocess.run")
    def test_fetch_title_sets_browser_env(self, mock_run, mock_find_yt, mock_flags):
        """When browser param is passed, sets YT_DLP_COOKIES_BROWSER env var."""
        mock_run.return_value = MagicMock(returncode=0, stdout="Title\n")

        import os
        with mock_env(YT_DLP_COOKIES_BROWSER=None):
            _fetch_title("http://example.com/vid", browser="chrome")
            # After the call, the env should have been set
            assert os.environ.get("YT_DLP_COOKIES_BROWSER") == "chrome"

    @patch("engine.pipeline.download._yt_dlp_browser_flags", return_value=[])
    @patch("engine.pipeline.download._find_yt_dlp", return_value=["yt-dlp"])
    @patch("engine.pipeline.download.subprocess.run")
    def test_fetch_title_ffprobe_empty_returns_none(self, mock_run, mock_find_yt, mock_flags, tmp_path):
        """Returns None when ffprobe returns empty string."""
        video_path = tmp_path / "video.mp4"
        video_path.write_bytes(b"fake video")

        mock_run.side_effect = [
            MagicMock(returncode=0, stdout=""),  # yt-dlp empty
            MagicMock(returncode=0, stdout="\n"),  # ffprobe empty
        ]

        result = _fetch_title("http://example.com/vid", video_path=video_path)
        assert result is None


class TestRunDownload:
    @patch("engine.pipeline.download.download_video")
    @patch("engine.pipeline.download._fetch_title")
    def test_run_download_full_flow(self, mock_fetch_title, mock_download, tmp_path):
        """Full flow: fetches title, calls on_title, downloads video."""
        video_path = tmp_path / "video.mp4"
        video_path.write_bytes(b"fake video")

        mock_fetch_title.return_value = "My Video"
        mock_download.return_value = video_path

        on_stage = MagicMock()
        on_title = MagicMock()

        result = run_download(
            work_dir=tmp_path,
            url="http://example.com/vid",
            job_id="j1",
            on_stage=on_stage,
            on_title=on_title,
        )

        assert result == video_path
        on_stage.assert_called_once_with("j1", "download")
        on_title.assert_called_once_with("j1", "My Video")
        mock_download.assert_called_once_with("http://example.com/vid", tmp_path, stop=None)

    @patch("engine.pipeline.download.download_video")
    @patch("engine.pipeline.download._fetch_title")
    def test_run_download_no_title_skips_callback(self, mock_fetch_title, mock_download, tmp_path):
        """When _fetch_title returns None, on_title is not called."""
        video_path = tmp_path / "video.mp4"
        video_path.write_bytes(b"fake video")

        mock_fetch_title.return_value = None
        mock_download.return_value = video_path

        on_title = MagicMock()

        run_download(
            work_dir=tmp_path,
            url="http://example.com/vid",
            job_id="j2",
            on_stage=MagicMock(),
            on_title=on_title,
        )

        on_title.assert_not_called()

    @patch("engine.pipeline.download.download_video")
    @patch("engine.pipeline.download._fetch_title")
    def test_run_download_no_on_title_callback(self, mock_fetch_title, mock_download, tmp_path):
        """When on_title is None, doesn't crash even with a title."""
        video_path = tmp_path / "video.mp4"
        video_path.write_bytes(b"fake video")

        mock_fetch_title.return_value = "My Video"
        mock_download.return_value = video_path

        # on_title defaults to None
        result = run_download(
            work_dir=tmp_path,
            url="http://example.com/vid",
            job_id="j3",
            on_stage=MagicMock(),
        )
        assert result == video_path

    def test_run_download_stop_before_start(self, tmp_path):
        """Stop set before download raises StopIteration."""
        stop = StopQueue()
        stop.set()

        with pytest.raises(StopIteration, match="stopped before download"):
            run_download(
                work_dir=tmp_path,
                url="http://example.com/vid",
                job_id="j4",
                on_stage=MagicMock(),
                stop=stop,
            )

    @patch("engine.pipeline.download.download_video")
    @patch("engine.pipeline.download._fetch_title")
    def test_run_download_creates_work_dir(self, mock_fetch_title, mock_download, tmp_path):
        """run_download creates work_dir if it doesn't exist."""
        work_dir = tmp_path / "new" / "nested" / "dir"
        assert not work_dir.exists()

        mock_fetch_title.return_value = None
        video_path = work_dir / "video.mp4"
        mock_download.return_value = video_path

        run_download(
            work_dir=work_dir,
            url="http://example.com/vid",
            job_id="j5",
            on_stage=MagicMock(),
        )

        assert work_dir.exists()
