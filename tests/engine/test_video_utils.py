"""Tests for engine/pipeline/video_utils.py — utility functions (no ffmpeg required)."""
from __future__ import annotations

import os
import subprocess
import threading
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from engine.pipeline.video_utils import (
    _yt_dlp_browser_flags,
    download_video,
    extract_frame,
    find_video_file,
    frame_timestamp,
    run_cmd,
    sample_frames,
)
from tests.engine.conftest import mock_env


class TestFrameTimestamp:
    def test_frame_timestamp_calculation(self):
        """frame_timestamp(i, S) returns i * S."""
        assert frame_timestamp(0, 1.0) == pytest.approx(0.0)
        assert frame_timestamp(1, 1.0) == pytest.approx(1.0)
        assert frame_timestamp(5, 2.0) == pytest.approx(10.0)
        assert frame_timestamp(10, 0.5) == pytest.approx(5.0)
        assert frame_timestamp(100, 1.5) == pytest.approx(150.0)


class TestFindVideoFile:
    def test_find_video_file_prefers_mp4(self, tmp_path: Path):
        """Prefers video.mp4 over other extensions."""
        (tmp_path / "video.mp4").write_bytes(b"fake mp4")
        (tmp_path / "video.mkv").write_bytes(b"fake mkv")

        result = find_video_file(tmp_path)
        assert result is not None
        assert result.name == "video.mp4"

    def test_find_video_file_falls_back_to_mkv(self, tmp_path: Path):
        """Falls back to video.mkv when no mp4 exists."""
        (tmp_path / "video.mkv").write_bytes(b"fake mkv")

        result = find_video_file(tmp_path)
        assert result is not None
        assert result.name == "video.mkv"

    def test_find_video_file_returns_none_when_empty(self, tmp_path: Path):
        """Returns None when no video files exist."""
        result = find_video_file(tmp_path)
        assert result is None

    def test_find_video_file_ignores_part_files(self, tmp_path: Path):
        """Ignores .part and .json files."""
        (tmp_path / "video.part").write_bytes(b"partial")
        (tmp_path / "video.json").write_text("{}")

        result = find_video_file(tmp_path)
        assert result is None


class TestYtDlpBrowserFlags:
    def test_yt_dlp_browser_flags_empty_when_no_env(self):
        """Returns empty list when YT_DLP_COOKIES_BROWSER is not set."""
        with mock_env(YT_DLP_COOKIES_BROWSER=None):
            with patch("shutil.which", return_value=None):
                flags = _yt_dlp_browser_flags()
                # No browser flags should be present
                assert "--cookies-from-browser" not in flags

    def test_yt_dlp_browser_flags_with_env(self):
        """Returns browser flags when YT_DLP_COOKIES_BROWSER is set."""
        with mock_env(YT_DLP_COOKIES_BROWSER="chrome"):
            with patch("shutil.which", return_value=None):
                flags = _yt_dlp_browser_flags()
                assert "--cookies-from-browser" in flags
                assert "chrome" in flags
                assert "--impersonate" in flags

    def test_yt_dlp_browser_flags_with_node_runtime(self):
        """Includes --js-runtimes when node is found."""
        with mock_env(YT_DLP_COOKIES_BROWSER="firefox"):
            with patch("shutil.which", side_effect=lambda x: "/usr/local/bin/node" if x == "node" else None):
                flags = _yt_dlp_browser_flags()
                assert "--js-runtimes" in flags
                assert "node:/usr/local/bin/node" in flags


class TestRunCmd:
    def test_run_cmd_success(self):
        """Successful command returns CompletedProcess."""
        result = run_cmd(["echo", "hello"])
        assert result.returncode == 0
        assert result.stdout.strip() == "hello"

    def test_run_cmd_failure_raises(self):
        """Failed command raises CalledProcessError."""
        with pytest.raises(subprocess.CalledProcessError):
            run_cmd(["false"])


class TestDownloadVideo:
    @patch("engine.pipeline.video_utils._yt_dlp_browser_flags", return_value=[])
    @patch("engine.pipeline.video_utils._find_yt_dlp", return_value=["yt-dlp"])
    @patch("engine.pipeline.video_utils.subprocess.Popen")
    def test_download_video_success(self, mock_popen, mock_find_yt, mock_flags, tmp_path):
        """Downloads video successfully."""
        # Create the video file that find_video_file will locate
        video_file = tmp_path / "video.mp4"
        video_file.write_bytes(b"fake video content")

        # Mock process that completes immediately
        mock_proc = MagicMock()
        mock_proc.poll.return_value = 0
        mock_proc.returncode = 0
        mock_proc.stderr = iter([])
        mock_popen.return_value = mock_proc

        result = download_video("http://example.com/vid", tmp_path)
        assert result == video_file

    @patch("engine.pipeline.video_utils._yt_dlp_browser_flags", return_value=[])
    @patch("engine.pipeline.video_utils._find_yt_dlp", return_value=["yt-dlp"])
    @patch("engine.pipeline.video_utils.subprocess.Popen")
    def test_download_video_stop_terminates(self, mock_popen, mock_find_yt, mock_flags, tmp_path):
        """Stop event terminates the process and raises StopIteration."""
        stop = threading.Event()
        stop.set()  # Set before starting

        # Process that never completes on its own
        mock_proc = MagicMock()
        mock_proc.poll.return_value = None
        mock_proc.terminate = MagicMock()
        mock_proc.wait = MagicMock()
        mock_proc.stderr = iter([])
        mock_popen.return_value = mock_proc

        with pytest.raises(StopIteration, match="stopped during download"):
            download_video("http://example.com/vid", tmp_path, stop=stop)
        mock_proc.terminate.assert_called_once()

    @patch("engine.pipeline.video_utils._yt_dlp_browser_flags", return_value=[])
    @patch("engine.pipeline.video_utils._find_yt_dlp", return_value=["yt-dlp"])
    @patch("engine.pipeline.video_utils.subprocess.Popen")
    def test_download_video_nonzero_exit_raises(self, mock_popen, mock_find_yt, mock_flags, tmp_path):
        """Non-zero exit raises RuntimeError."""
        mock_proc = MagicMock()
        mock_proc.poll.return_value = 1
        mock_proc.returncode = 1
        mock_proc.stderr = iter(["ERROR: Video not found\n"])
        mock_popen.return_value = mock_proc

        with pytest.raises(RuntimeError, match="yt-dlp exited with code 1"):
            download_video("http://example.com/vid", tmp_path)


class TestSampleFrames:
    @patch("engine.pipeline.video_utils.run_cmd")
    def test_sample_frames_calls_ffmpeg(self, mock_run_cmd, tmp_path):
        """Calls ffmpeg with correct fps filter."""
        # Create sample frame files that glob will find
        for i in range(3):
            (tmp_path / f"sample_{i:05d}.jpg").write_bytes(b"frame")

        mock_run_cmd.return_value = MagicMock(returncode=0)

        video = tmp_path / "video.mp4"
        video.write_bytes(b"fake")
        result = sample_frames(video, 2.0, tmp_path)

        assert len(result) == 3
        mock_run_cmd.assert_called_once()
        cmd = mock_run_cmd.call_args[0][0]
        assert cmd[0] == "ffmpeg"
        assert "fps=0.500000" in " ".join(cmd)


class TestExtractFrame:
    @patch("engine.pipeline.video_utils.run_cmd")
    def test_extract_frame_pre_seek(self, mock_run_cmd):
        """Uses 8-second pre-seek for timestamps > 8."""
        mock_run_cmd.return_value = MagicMock(returncode=0)

        video = Path("/tmp/video.mp4")
        out = Path("/tmp/frame.png")
        extract_frame(video, 20.0, out)

        cmd = mock_run_cmd.call_args[0][0]
        assert cmd[0] == "ffmpeg"
        # First -ss is seek_base = 20 - 8 = 12
        ss_indices = [i for i, v in enumerate(cmd) if v == "-ss"]
        assert len(ss_indices) == 2
        assert cmd[ss_indices[0] + 1] == "12.000"
        # Second -ss is rel = 20 - 12 = 8
        assert cmd[ss_indices[1] + 1] == "8.000"

    @patch("engine.pipeline.video_utils.run_cmd")
    def test_extract_frame_no_pre_seek_for_small_timestamp(self, mock_run_cmd):
        """No pre-seek for timestamps <= 8."""
        mock_run_cmd.return_value = MagicMock(returncode=0)

        video = Path("/tmp/video.mp4")
        out = Path("/tmp/frame.png")
        extract_frame(video, 3.0, out)

        cmd = mock_run_cmd.call_args[0][0]
        ss_indices = [i for i, v in enumerate(cmd) if v == "-ss"]
        assert len(ss_indices) == 2
        # seek_base = max(0, 3-8) = 0
        assert cmd[ss_indices[0] + 1] == "0.000"
        # rel = 3 - 0 = 3
        assert cmd[ss_indices[1] + 1] == "3.000"


class TestFfprobeDuration:
    @patch("engine.pipeline.video_utils.run_cmd")
    def test_ffprobe_duration_returns_float(self, mock_run_cmd):
        """ffprobe_duration parses stdout as float duration."""
        from engine.pipeline.video_utils import ffprobe_duration

        mock_run_cmd.return_value = MagicMock(
            returncode=0,
            stdout="  123.456  \n",
        )

        video = Path("/tmp/video.mp4")
        result = ffprobe_duration(video)

        assert result == pytest.approx(123.456)
        # Verify ffprobe was called with correct args
        cmd = mock_run_cmd.call_args[0][0]
        assert cmd[0] == "ffprobe"
        assert "-show_entries" in cmd
        assert "format=duration" in cmd
        assert str(video) in cmd

    @patch("engine.pipeline.video_utils.run_cmd")
    def test_ffprobe_duration_integer(self, mock_run_cmd):
        """ffprobe_duration works with integer output."""
        from engine.pipeline.video_utils import ffprobe_duration

        mock_run_cmd.return_value = MagicMock(
            returncode=0,
            stdout="60\n",
        )

        result = ffprobe_duration(Path("/tmp/video.mp4"))
        assert result == 60.0


class TestFindYtDlp:
    def test_find_yt_dlp_sibling(self, tmp_path):
        """Finds yt-dlp as sibling of sys.executable."""
        from engine.pipeline.video_utils import _find_yt_dlp

        # Create a fake yt-dlp next to a fake python
        fake_python = tmp_path / "python"
        fake_python.touch()
        fake_yt_dlp = tmp_path / "yt-dlp"
        fake_yt_dlp.touch()

        with patch("engine.pipeline.video_utils.sys.executable", str(fake_python)):
            result = _find_yt_dlp()

        assert result == [str(fake_yt_dlp)]

    def test_find_yt_dlp_on_path(self, tmp_path):
        """Falls back to shutil.which when sibling doesn't exist."""
        from engine.pipeline.video_utils import _find_yt_dlp

        fake_python = tmp_path / "python"
        fake_python.touch()
        # No sibling yt-dlp exists

        with patch("engine.pipeline.video_utils.sys.executable", str(fake_python)):
            with patch("engine.pipeline.video_utils.shutil.which", return_value="/usr/local/bin/yt-dlp"):
                result = _find_yt_dlp()

        assert result == ["/usr/local/bin/yt-dlp"]

    def test_find_yt_dlp_not_found_raises(self, tmp_path):
        """Raises RuntimeError when yt-dlp is not found anywhere."""
        from engine.pipeline.video_utils import _find_yt_dlp

        fake_python = tmp_path / "python"
        fake_python.touch()

        with patch("engine.pipeline.video_utils.sys.executable", str(fake_python)):
            with patch("engine.pipeline.video_utils.shutil.which", return_value=None):
                with pytest.raises(RuntimeError, match="yt-dlp not found"):
                    _find_yt_dlp()


class TestDownloadVideoPolling:
    @patch("engine.pipeline.video_utils._yt_dlp_browser_flags", return_value=[])
    @patch("engine.pipeline.video_utils._find_yt_dlp", return_value=["yt-dlp"])
    @patch("engine.pipeline.video_utils.subprocess.Popen")
    def test_download_video_stop_kills_on_timeout(self, mock_popen, mock_find_yt, mock_flags, tmp_path):
        """When terminate doesn't stop process within timeout, kill is called."""
        stop = threading.Event()
        stop.set()

        mock_proc = MagicMock()
        mock_proc.poll.return_value = None
        mock_proc.terminate = MagicMock()
        mock_proc.kill = MagicMock()
        mock_proc.wait.side_effect = subprocess.TimeoutExpired(cmd="yt-dlp", timeout=5)
        mock_proc.stderr = iter([])
        mock_popen.return_value = mock_proc

        with pytest.raises(StopIteration, match="stopped during download"):
            download_video("http://example.com/vid", tmp_path, stop=stop)

        mock_proc.terminate.assert_called_once()
        mock_proc.kill.assert_called_once()

    @patch("engine.pipeline.video_utils._yt_dlp_browser_flags", return_value=[])
    @patch("engine.pipeline.video_utils._find_yt_dlp", return_value=["yt-dlp"])
    @patch("engine.pipeline.video_utils.subprocess.Popen")
    def test_download_video_no_file_after_success_raises(self, mock_popen, mock_find_yt, mock_flags, tmp_path):
        """Raises RuntimeError when yt-dlp succeeds but no video file found."""
        mock_proc = MagicMock()
        mock_proc.poll.return_value = 0
        mock_proc.returncode = 0
        mock_proc.stderr = iter([])
        mock_popen.return_value = mock_proc

        # No video file in tmp_path
        with pytest.raises(RuntimeError, match="no file at"):
            download_video("http://example.com/vid", tmp_path)

    @patch("engine.pipeline.video_utils._yt_dlp_browser_flags", return_value=[])
    @patch("engine.pipeline.video_utils._find_yt_dlp", return_value=["yt-dlp"])
    @patch("engine.pipeline.video_utils.subprocess.Popen")
    def test_download_video_resumes_with_part_file(self, mock_popen, mock_find_yt, mock_flags, tmp_path):
        """Adds -c flag when .part files exist for resume."""
        # Create a .part file
        (tmp_path / "video.mp4.part").write_bytes(b"partial")

        # Create the finished video
        video_file = tmp_path / "video.mp4"
        video_file.write_bytes(b"video content")

        mock_proc = MagicMock()
        mock_proc.poll.return_value = 0
        mock_proc.returncode = 0
        mock_proc.stderr = iter([])
        mock_popen.return_value = mock_proc

        result = download_video("http://example.com/vid", tmp_path)

        # Verify -c flag was passed
        cmd = mock_popen.call_args[0][0]
        assert "-c" in cmd
        assert result == video_file
