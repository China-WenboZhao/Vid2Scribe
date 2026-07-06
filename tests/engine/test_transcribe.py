"""Tests for engine/pipeline/transcribe.py — subtitle parsing (pure functions)."""
from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from engine.pipeline.stop_queue import StopQueue
from engine.pipeline.transcribe import (
    _detect_language,
    _extract_audio,
    _find_subtitle_file,
    _parse_srt,
    _parse_vtt,
    run_transcribe,
)


class TestParseSrt:
    def test_parse_srt_basic(self):
        """Parse a simple SRT with two entries."""
        srt = """\
1
00:00:01,000 --> 00:00:04,000
Hello world

2
00:00:05,500 --> 00:00:08,200
Second subtitle line
"""
        segments = _parse_srt(srt)
        assert len(segments) == 2
        assert segments[0]["start"] == pytest.approx(1.0)
        assert segments[0]["end"] == pytest.approx(4.0)
        assert segments[0]["text"] == "Hello world"
        assert segments[1]["start"] == pytest.approx(5.5)
        assert segments[1]["end"] == pytest.approx(8.2)
        assert segments[1]["text"] == "Second subtitle line"

    def test_parse_srt_html_tags_stripped(self):
        """HTML tags in SRT text should be stripped."""
        srt = """\
1
00:00:00,000 --> 00:00:03,000
<b>Bold</b> and <i>italic</i> text

2
00:01:00,000 --> 00:01:05,000
<font color="#ffffff">Colored</font> word
"""
        segments = _parse_srt(srt)
        assert len(segments) == 2
        assert segments[0]["text"] == "Bold and italic text"
        assert segments[1]["text"] == "Colored word"


class TestParseVtt:
    def test_parse_vtt_basic(self):
        """Parse a simple VTT with HH:MM:SS.mmm format."""
        vtt = """\
WEBVTT

00:00:01.000 --> 00:00:04.000
First cue

00:00:05.500 --> 00:00:08.200
Second cue
"""
        segments = _parse_vtt(vtt)
        assert len(segments) == 2
        assert segments[0]["start"] == pytest.approx(1.0)
        assert segments[0]["end"] == pytest.approx(4.0)
        assert segments[0]["text"] == "First cue"
        assert segments[1]["start"] == pytest.approx(5.5)
        assert segments[1]["end"] == pytest.approx(8.2)
        assert segments[1]["text"] == "Second cue"

    def test_parse_vtt_mm_ss_format(self):
        """Parse VTT with MM:SS.mmm timestamps (no hour)."""
        vtt = """\
WEBVTT

01:30.000 --> 01:35.500
Short format cue
"""
        segments = _parse_vtt(vtt)
        assert len(segments) == 1
        assert segments[0]["start"] == pytest.approx(90.0)
        assert segments[0]["end"] == pytest.approx(95.5)
        assert segments[0]["text"] == "Short format cue"


class TestDetectLanguage:
    def test_detect_language_from_filename(self):
        """Detect language code from subtitle filename patterns."""
        assert _detect_language("video.en.srt") == "en"
        assert _detect_language("video.zh-CN.srt") == "zh-CN"
        assert _detect_language("video.ai-zh.vtt") == "ai-zh"

    def test_detect_language_no_lang(self):
        """Returns 'unknown' when filename has no language component."""
        assert _detect_language("subtitles.srt") == "unknown"


class TestFindSubtitleFile:
    def test_find_subtitle_file(self, tmp_path: Path):
        """Finds an .srt file in the work directory."""
        srt_file = tmp_path / "video.en.srt"
        srt_file.write_text("1\n00:00:00,000 --> 00:00:01,000\nHello\n")

        result = _find_subtitle_file(tmp_path)
        assert result is not None
        assert result.name == "video.en.srt"

    def test_find_subtitle_file_prefers_video_prefix(self, tmp_path: Path):
        """Prefers video.*.srt over random *.srt when both exist."""
        (tmp_path / "random.srt").write_text("1\n00:00:00,000 --> 00:00:01,000\nR\n")
        (tmp_path / "video.en.srt").write_text("1\n00:00:00,000 --> 00:00:01,000\nV\n")

        result = _find_subtitle_file(tmp_path)
        assert result is not None
        # The function checks video.*.srt first
        assert "video" in result.name

    def test_find_subtitle_file_none_when_empty(self, tmp_path: Path):
        """Returns None when no subtitle files exist."""
        result = _find_subtitle_file(tmp_path)
        assert result is None


class TestRunTranscribe:
    def test_existing_transcript_returns_path(self, tmp_path):
        """If transcript.json exists, returns immediately."""
        transcript = tmp_path / "transcript.json"
        transcript.write_text('{"source":"test","language":"en","segments":[]}')
        on_stage = MagicMock()
        on_progress = MagicMock()
        result = run_transcribe(
            work_dir=tmp_path, url="http://x.com/v", job_id="j1",
            on_stage=on_stage, on_progress=on_progress,
        )
        assert result == transcript
        on_stage.assert_called_once_with("j1", "transcribe")
        on_progress.assert_called_once_with("j1", "transcribe", 100, "transcript already exists")

    @patch("engine.pipeline.transcribe.subprocess.run")
    @patch("engine.pipeline.transcribe._find_yt_dlp", return_value=["yt-dlp"])
    @patch("engine.pipeline.transcribe._yt_dlp_browser_flags", return_value=[])
    def test_downloads_subtitles_srt(self, mock_flags, mock_find_yt, mock_subproc, tmp_path):
        """Downloads and parses SRT subtitles via yt-dlp."""
        # Simulate yt-dlp creating an .srt file as a side effect
        srt_content = "1\n00:00:01,000 --> 00:00:04,000\nHello world\n"

        def create_srt(*args, **kwargs):
            (tmp_path / "video.en.srt").write_text(srt_content)
            return MagicMock(returncode=0)

        mock_subproc.side_effect = create_srt

        on_stage = MagicMock()
        on_progress = MagicMock()
        result = run_transcribe(
            work_dir=tmp_path, url="http://example.com/vid", job_id="j2",
            on_stage=on_stage, on_progress=on_progress,
        )
        assert result is not None
        assert result.name == "transcript.json"
        data = json.loads(result.read_text())
        assert data["source"] == "yt-dlp"
        assert data["language"] == "en"
        assert len(data["segments"]) == 1
        assert data["segments"][0]["text"] == "Hello world"

    def test_stop_before_start_raises(self, tmp_path):
        """Stop set before start raises StopIteration."""
        stop = StopQueue()
        stop.set()
        on_stage = MagicMock()
        on_progress = MagicMock()
        with pytest.raises(StopIteration, match="stopped before transcribe"):
            run_transcribe(
                work_dir=tmp_path, url="http://x.com/v", job_id="j3",
                on_stage=on_stage, on_progress=on_progress, stop=stop,
            )

    @patch("engine.pipeline.transcribe._transcribe_with_whisper")
    @patch("engine.pipeline.transcribe._extract_audio")
    @patch("engine.pipeline.transcribe.find_video_file")
    @patch("engine.pipeline.transcribe.subprocess.run")
    @patch("engine.pipeline.transcribe._find_yt_dlp", return_value=["yt-dlp"])
    @patch("engine.pipeline.transcribe._yt_dlp_browser_flags", return_value=[])
    def test_whisper_fallback(
        self, mock_flags, mock_find_yt, mock_subproc, mock_find_video,
        mock_extract_audio, mock_whisper, tmp_path,
    ):
        """Falls back to whisper when no subtitles found."""
        # yt-dlp runs but creates no subtitle file
        mock_subproc.return_value = MagicMock(returncode=0)

        video_path = tmp_path / "video.mp4"
        video_path.write_bytes(b"fake")
        mock_find_video.return_value = video_path

        audio_path = tmp_path / "audio.wav"
        audio_path.write_bytes(b"fake wav")
        mock_extract_audio.return_value = audio_path

        mock_whisper.return_value = [
            {"start": 0.0, "end": 2.0, "text": "Whisper segment"},
        ]

        on_stage = MagicMock()
        on_progress = MagicMock()
        result = run_transcribe(
            work_dir=tmp_path, url="http://example.com/vid", job_id="j4",
            on_stage=on_stage, on_progress=on_progress,
        )
        assert result is not None
        data = json.loads(result.read_text())
        assert data["source"] == "mlx-whisper"
        assert data["language"] == "en"
        assert len(data["segments"]) == 1
        assert data["segments"][0]["text"] == "Whisper segment"
        mock_whisper.assert_called_once_with(audio_path, on_progress, "j4")


class TestExtractAudio:
    def test_extract_audio_existing_file(self, tmp_path):
        """Returns existing audio.wav without calling ffmpeg."""
        audio = tmp_path / "audio.wav"
        audio.write_bytes(b"existing audio")
        video = tmp_path / "video.mp4"
        video.write_bytes(b"fake video")

        result = _extract_audio(video, tmp_path)
        assert result == audio

    @patch("engine.pipeline.transcribe.subprocess.run")
    def test_extract_audio_calls_ffmpeg(self, mock_run, tmp_path):
        """Calls ffmpeg when audio.wav doesn't exist."""
        video = tmp_path / "video.mp4"
        video.write_bytes(b"fake video")

        # Simulate ffmpeg creating the audio file
        def create_audio(*args, **kwargs):
            (tmp_path / "audio.wav").write_bytes(b"extracted audio")
            return MagicMock(returncode=0)

        mock_run.side_effect = create_audio

        result = _extract_audio(video, tmp_path)
        assert result == tmp_path / "audio.wav"
        mock_run.assert_called_once()
        cmd = mock_run.call_args[0][0]
        assert cmd[0] == "ffmpeg"
        assert str(video) in cmd
        assert str(tmp_path / "audio.wav") in cmd

    @patch("engine.pipeline.transcribe.subprocess.run")
    def test_extract_audio_failure_returns_none(self, mock_run, tmp_path):
        """Returns None when ffmpeg fails."""
        import subprocess as sp

        video = tmp_path / "video.mp4"
        video.write_bytes(b"fake video")
        mock_run.side_effect = sp.CalledProcessError(1, "ffmpeg")

        result = _extract_audio(video, tmp_path)
        assert result is None


class TestTranscribeWithWhisper:
    """Tests for _transcribe_with_whisper function."""

    def test_transcribe_with_whisper_import_error_returns_none(self, tmp_path):
        """Returns None when mlx_whisper is not installed."""
        from engine.pipeline.transcribe import _transcribe_with_whisper

        audio = tmp_path / "audio.wav"
        audio.write_bytes(b"fake audio")

        import sys
        # Temporarily make mlx_whisper unimportable
        with patch.dict(sys.modules, {"mlx_whisper": None}):
            # Force reimport by patching builtins
            import builtins
            real_import = builtins.__import__

            def fail_import(name, *args, **kwargs):
                if name == "mlx_whisper":
                    raise ImportError("no mlx_whisper")
                return real_import(name, *args, **kwargs)

            with patch("builtins.__import__", side_effect=fail_import):
                result = _transcribe_with_whisper(audio, MagicMock(), "j1")

        assert result is None

    def test_transcribe_with_whisper_success(self, tmp_path):
        """Successfully transcribes audio using mlx-whisper."""
        from engine.pipeline.transcribe import _transcribe_with_whisper

        audio = tmp_path / "audio.wav"
        audio.write_bytes(b"fake audio")

        mock_mlx_whisper = MagicMock()
        mock_mlx_whisper.transcribe.return_value = {
            "segments": [
                {"start": 0.0, "end": 2.5, "text": " Hello world "},
                {"start": 2.5, "end": 5.0, "text": " How are you "},
                {"start": 5.0, "end": 6.0, "text": "  "},  # empty after strip
            ]
        }

        import sys
        with patch.dict(sys.modules, {"mlx_whisper": mock_mlx_whisper}):
            on_progress = MagicMock()
            result = _transcribe_with_whisper(audio, on_progress, "j1")

        assert result is not None
        assert len(result) == 2  # third segment filtered (empty text)
        assert result[0]["text"] == "Hello world"
        assert result[0]["start"] == 0.0
        assert result[0]["end"] == 2.5
        assert result[1]["text"] == "How are you"
        on_progress.assert_called_with("j1", "transcribe", 30, "running speech-to-text (mlx-whisper)...")
        # Verify the correct model was used (default HuggingFace)
        mock_mlx_whisper.transcribe.assert_called_once_with(
            str(audio),
            path_or_hf_repo="mlx-community/whisper-base-mlx",
        )

    def test_transcribe_with_whisper_local_model(self, tmp_path):
        """Uses local model path from MODELS_DIR env var when available."""
        from engine.pipeline.transcribe import _transcribe_with_whisper

        audio = tmp_path / "audio.wav"
        audio.write_bytes(b"fake audio")

        # Create the local model directory
        models_dir = tmp_path / "models"
        whisper_model_dir = models_dir / "whisper-base-mlx"
        whisper_model_dir.mkdir(parents=True)

        mock_mlx_whisper = MagicMock()
        mock_mlx_whisper.transcribe.return_value = {
            "segments": [{"start": 0.0, "end": 1.0, "text": "test"}]
        }

        import sys
        with patch.dict(sys.modules, {"mlx_whisper": mock_mlx_whisper}):
            with patch.dict("os.environ", {"MODELS_DIR": str(models_dir)}):
                result = _transcribe_with_whisper(audio, MagicMock(), "j1")

        assert result is not None
        mock_mlx_whisper.transcribe.assert_called_once_with(
            str(audio),
            path_or_hf_repo=str(whisper_model_dir),
        )

    def test_transcribe_with_whisper_no_segments_returns_none(self, tmp_path):
        """Returns None when whisper returns empty segments."""
        from engine.pipeline.transcribe import _transcribe_with_whisper

        audio = tmp_path / "audio.wav"
        audio.write_bytes(b"fake audio")

        mock_mlx_whisper = MagicMock()
        mock_mlx_whisper.transcribe.return_value = {"segments": []}

        import sys
        with patch.dict(sys.modules, {"mlx_whisper": mock_mlx_whisper}):
            result = _transcribe_with_whisper(audio, MagicMock(), "j1")

        assert result is None


class TestRunTranscribeYtDlpFlow:
    """Additional tests for run_transcribe yt-dlp subprocess flows."""

    @patch("engine.pipeline.transcribe.subprocess.run")
    @patch("engine.pipeline.transcribe._find_yt_dlp", return_value=["yt-dlp"])
    @patch("engine.pipeline.transcribe._yt_dlp_browser_flags", return_value=[])
    def test_run_transcribe_timeout_still_checks_subtitles(
        self, mock_flags, mock_find_yt, mock_subproc, tmp_path
    ):
        """When subprocess.run raises TimeoutExpired, still looks for subtitle files."""
        import subprocess as sp

        # First call: yt-dlp times out
        def timeout_but_create_file(*args, **kwargs):
            # Simulate yt-dlp creating the file before timeout
            (tmp_path / "video.en.srt").write_text(
                "1\n00:00:00,000 --> 00:00:02,000\nTimeout test\n"
            )
            raise sp.TimeoutExpired(cmd="yt-dlp", timeout=60)

        mock_subproc.side_effect = timeout_but_create_file

        on_stage = MagicMock()
        on_progress = MagicMock()
        result = run_transcribe(
            work_dir=tmp_path, url="http://example.com/vid", job_id="j5",
            on_stage=on_stage, on_progress=on_progress,
        )

        assert result is not None
        data = json.loads(result.read_text())
        assert data["segments"][0]["text"] == "Timeout test"

    @patch("engine.pipeline.transcribe._transcribe_with_whisper")
    @patch("engine.pipeline.transcribe._extract_audio")
    @patch("engine.pipeline.transcribe.find_video_file")
    @patch("engine.pipeline.transcribe.subprocess.run")
    @patch("engine.pipeline.transcribe._find_yt_dlp", return_value=["yt-dlp"])
    @patch("engine.pipeline.transcribe._yt_dlp_browser_flags", return_value=[])
    def test_run_transcribe_whisper_fails_raises_runtime_error(
        self, mock_flags, mock_find_yt, mock_subproc, mock_find_video,
        mock_extract_audio, mock_whisper, tmp_path
    ):
        """When whisper returns None, raises RuntimeError."""
        mock_subproc.return_value = MagicMock(returncode=0)

        video_path = tmp_path / "video.mp4"
        video_path.write_bytes(b"fake")
        mock_find_video.return_value = video_path

        audio_path = tmp_path / "audio.wav"
        audio_path.write_bytes(b"fake")
        mock_extract_audio.return_value = audio_path

        mock_whisper.return_value = None

        with pytest.raises(RuntimeError, match="Speech-to-text transcription failed"):
            run_transcribe(
                work_dir=tmp_path, url="http://example.com/vid", job_id="j6",
                on_stage=MagicMock(), on_progress=MagicMock(),
            )

    @patch("engine.pipeline.transcribe.subprocess.run")
    @patch("engine.pipeline.transcribe._find_yt_dlp", return_value=["yt-dlp"])
    @patch("engine.pipeline.transcribe._yt_dlp_browser_flags", return_value=[])
    def test_run_transcribe_parses_vtt(self, mock_flags, mock_find_yt, mock_subproc, tmp_path):
        """Parses VTT subtitles when .vtt file is created by yt-dlp."""
        vtt_content = "WEBVTT\n\n00:00:01.000 --> 00:00:04.000\nVTT segment\n"

        def create_vtt(*args, **kwargs):
            (tmp_path / "video.en.vtt").write_text(vtt_content)
            return MagicMock(returncode=0)

        mock_subproc.side_effect = create_vtt

        result = run_transcribe(
            work_dir=tmp_path, url="http://example.com/vid", job_id="j7",
            on_stage=MagicMock(), on_progress=MagicMock(),
        )

        assert result is not None
        data = json.loads(result.read_text())
        assert data["segments"][0]["text"] == "VTT segment"

    @patch("engine.pipeline.transcribe._transcribe_with_whisper")
    @patch("engine.pipeline.transcribe._extract_audio")
    @patch("engine.pipeline.transcribe.find_video_file")
    def test_run_transcribe_local_file_skips_yt_dlp(
        self, mock_find_video, mock_extract_audio, mock_whisper, tmp_path
    ):
        """For file:// URLs, skips yt-dlp and goes straight to whisper."""
        video_path = tmp_path / "video.mp4"
        video_path.write_bytes(b"fake video")
        mock_find_video.return_value = video_path

        audio_path = tmp_path / "audio.wav"
        audio_path.write_bytes(b"fake audio")
        mock_extract_audio.return_value = audio_path

        mock_whisper.return_value = [
            {"start": 0.0, "end": 1.0, "text": "Local file segment"},
        ]

        result = run_transcribe(
            work_dir=tmp_path, url="file:///path/to/video.mp4", job_id="j8",
            on_stage=MagicMock(), on_progress=MagicMock(),
        )

        assert result is not None
        data = json.loads(result.read_text())
        assert data["source"] == "mlx-whisper"
        assert data["segments"][0]["text"] == "Local file segment"

    @patch("engine.pipeline.transcribe._extract_audio")
    @patch("engine.pipeline.transcribe.find_video_file")
    @patch("engine.pipeline.transcribe.subprocess.run")
    @patch("engine.pipeline.transcribe._find_yt_dlp", return_value=["yt-dlp"])
    @patch("engine.pipeline.transcribe._yt_dlp_browser_flags", return_value=[])
    def test_run_transcribe_no_video_file_raises(
        self, mock_flags, mock_find_yt, mock_subproc, mock_find_video,
        mock_extract_audio, tmp_path
    ):
        """Raises RuntimeError when no video file is found for whisper fallback."""
        mock_subproc.return_value = MagicMock(returncode=0)
        mock_find_video.return_value = None  # No video file found

        with pytest.raises(RuntimeError, match="No video file found"):
            run_transcribe(
                work_dir=tmp_path, url="http://example.com/vid", job_id="j9",
                on_stage=MagicMock(), on_progress=MagicMock(),
            )

    @patch("engine.pipeline.transcribe._extract_audio")
    @patch("engine.pipeline.transcribe.find_video_file")
    @patch("engine.pipeline.transcribe.subprocess.run")
    @patch("engine.pipeline.transcribe._find_yt_dlp", return_value=["yt-dlp"])
    @patch("engine.pipeline.transcribe._yt_dlp_browser_flags", return_value=[])
    def test_run_transcribe_audio_extraction_fails_raises(
        self, mock_flags, mock_find_yt, mock_subproc, mock_find_video,
        mock_extract_audio, tmp_path
    ):
        """Raises RuntimeError when audio extraction fails."""
        mock_subproc.return_value = MagicMock(returncode=0)
        video_path = tmp_path / "video.mp4"
        video_path.write_bytes(b"fake")
        mock_find_video.return_value = video_path
        mock_extract_audio.return_value = None  # Audio extraction failed

        with pytest.raises(RuntimeError, match="Failed to extract audio"):
            run_transcribe(
                work_dir=tmp_path, url="http://example.com/vid", job_id="j10",
                on_stage=MagicMock(), on_progress=MagicMock(),
            )


class TestParseSrtEdgeCases:
    """Additional edge case tests for _parse_srt."""

    def test_parse_srt_short_block_skipped(self):
        """Blocks with less than 3 lines are skipped."""
        srt = """\
1
00:00:01,000 --> 00:00:04,000

2
00:00:05,000 --> 00:00:08,000
Valid line
"""
        segments = _parse_srt(srt)
        # First block only has 2 lines (after stripping the empty text) — actually
        # the block "1\n00:00:01,000..." has only 2 lines → skipped
        assert len(segments) == 1
        assert segments[0]["text"] == "Valid line"

    def test_parse_srt_no_time_match_skipped(self):
        """Blocks where line[1] doesn't match timestamp pattern are skipped."""
        srt = """\
1
not a timestamp
Some text here

2
00:00:01,000 --> 00:00:02,000
Valid text
"""
        segments = _parse_srt(srt)
        assert len(segments) == 1
        assert segments[0]["text"] == "Valid text"


class TestParseVttEdgeCases:
    """Additional edge case tests for _parse_vtt."""

    def test_parse_vtt_no_time_match_skipped(self):
        """VTT blocks where timestamp line doesn't match any pattern are skipped."""
        vtt = """\
WEBVTT

badformat --> badformat
Some text

00:00:01.000 --> 00:00:02.000
Valid text
"""
        segments = _parse_vtt(vtt)
        assert len(segments) == 1
        assert segments[0]["text"] == "Valid text"
