import sys
from pathlib import Path
from unittest.mock import patch, MagicMock
import json
import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))

from engine.pipeline.stop_queue import StopQueue
from engine.pipeline.transcribe import (
    run_transcribe,
    _parse_srt,
    _parse_vtt,
    _detect_language,
    _extract_audio,
    _transcribe_with_whisper,
    TRANSCRIPT_FILENAME,
)


@pytest.fixture
def work_dir(tmp_path):
    return tmp_path


# ---------- SRT parsing ---------- #

def test_parse_srt_basic():
    srt = (
        "1\n"
        "00:00:01,000 --> 00:00:03,500\n"
        "Hello world\n\n"
        "2\n"
        "00:00:04,000 --> 00:00:06,000\n"
        "Second line\n"
    )
    segments = _parse_srt(srt)
    assert len(segments) == 2
    assert segments[0]["start"] == 1.0
    assert segments[0]["end"] == 3.5
    assert segments[0]["text"] == "Hello world"
    assert segments[1]["text"] == "Second line"


def test_parse_srt_strips_html_tags():
    srt = (
        "1\n"
        "00:00:00,000 --> 00:00:02,000\n"
        "<font color='white'>Hello</font> <b>world</b>\n"
    )
    segments = _parse_srt(srt)
    assert segments[0]["text"] == "Hello world"


def test_parse_srt_multiline_text():
    srt = (
        "1\n"
        "00:00:00,000 --> 00:00:02,000\n"
        "Line one\n"
        "Line two\n"
    )
    segments = _parse_srt(srt)
    assert segments[0]["text"] == "Line one Line two"


def test_parse_srt_empty():
    assert _parse_srt("") == []
    assert _parse_srt("   \n\n  ") == []


def test_parse_srt_skips_malformed_blocks():
    srt = (
        "1\n"
        "not a timestamp\n"
        "Hello\n\n"
        "2\n"
        "00:00:01,000 --> 00:00:02,000\n"
        "Valid\n"
    )
    segments = _parse_srt(srt)
    assert len(segments) == 1
    assert segments[0]["text"] == "Valid"


# ---------- VTT parsing ---------- #

def test_parse_vtt_basic():
    vtt = (
        "WEBVTT\n\n"
        "00:00:01.000 --> 00:00:03.500\n"
        "Hello world\n\n"
        "00:00:04.000 --> 00:00:06.000\n"
        "Second line\n"
    )
    segments = _parse_vtt(vtt)
    assert len(segments) == 2
    assert segments[0]["start"] == 1.0
    assert segments[0]["end"] == 3.5
    assert segments[0]["text"] == "Hello world"


def test_parse_vtt_mm_ss_format():
    vtt = (
        "WEBVTT\n\n"
        "01:30.000 --> 02:00.000\n"
        "Short format\n"
    )
    segments = _parse_vtt(vtt)
    assert len(segments) == 1
    assert segments[0]["start"] == 90.0
    assert segments[0]["end"] == 120.0


def test_parse_vtt_strips_html_tags():
    vtt = (
        "WEBVTT\n\n"
        "00:00:00.000 --> 00:00:02.000\n"
        "<c.colorE5E5E5>styled text</c>\n"
    )
    segments = _parse_vtt(vtt)
    assert segments[0]["text"] == "styled text"


def test_parse_vtt_skips_cue_identifiers():
    vtt = (
        "WEBVTT\n\n"
        "cue-1\n"
        "00:00:01.000 --> 00:00:02.000\n"
        "Has identifier\n"
    )
    segments = _parse_vtt(vtt)
    assert len(segments) == 1
    assert segments[0]["text"] == "Has identifier"


# ---------- _detect_language ---------- #

def test_detect_language_from_filename():
    assert _detect_language("video.en.srt") == "en"
    assert _detect_language("video.zh-CN.vtt") == "zh-CN"


def test_detect_language_unknown():
    assert _detect_language("transcript.srt") == "unknown"
    assert _detect_language("video.toolonglang.srt") == "unknown"


# ---------- run_transcribe with existing transcript ---------- #

def test_skips_if_transcript_exists(work_dir):
    transcript = work_dir / TRANSCRIPT_FILENAME
    transcript.write_text('{"source": "yt-dlp", "segments": []}')

    stages = []
    result = run_transcribe(
        work_dir=work_dir,
        url="https://example.com/video",
        job_id="j1",
        on_stage=lambda jid, s: stages.append(s),
        on_progress=lambda jid, s, pct, d: None,
    )
    assert result == transcript
    assert "transcribe" in stages


# ---------- run_transcribe yt-dlp path ---------- #

def test_ytdlp_success(work_dir):
    sub_file = work_dir / "video.en.srt"
    sub_file.write_text(
        "1\n00:00:01,000 --> 00:00:03,000\nHello\n\n"
        "2\n00:00:04,000 --> 00:00:06,000\nWorld\n"
    )

    with patch("engine.pipeline.transcribe.subprocess.run") as mock_run:
        mock_run.return_value = MagicMock(returncode=0)
        result = run_transcribe(
            work_dir=work_dir,
            url="https://youtube.com/watch?v=abc",
            job_id="j1",
            on_stage=lambda jid, s: None,
            on_progress=lambda jid, s, pct, d: None,
        )

    assert result is not None
    data = json.loads(result.read_text())
    assert data["source"] == "yt-dlp"
    assert data["language"] == "en"
    assert len(data["segments"]) == 2


def test_ytdlp_timeout_falls_through_to_whisper(work_dir):
    """When yt-dlp times out and no sub file exists, falls back to whisper."""
    import subprocess
    (work_dir / "video.mp4").write_bytes(b"fake video")

    mock_segments = [{"start": 0.0, "end": 2.0, "text": "hello"}]

    with patch("engine.pipeline.transcribe.subprocess.run",
               side_effect=subprocess.TimeoutExpired(cmd="yt-dlp", timeout=60)), \
         patch("engine.pipeline.transcribe._extract_audio",
               return_value=work_dir / "audio.wav"), \
         patch("engine.pipeline.transcribe._transcribe_with_whisper",
               return_value=mock_segments):
        result = run_transcribe(
            work_dir=work_dir,
            url="https://youtube.com/watch?v=abc",
            job_id="j1",
            on_stage=lambda jid, s: None,
            on_progress=lambda jid, s, pct, d: None,
        )

    assert result is not None
    data = json.loads(result.read_text())
    assert data["source"] == "mlx-whisper"


# ---------- run_transcribe local file (whisper fallback) ---------- #

def test_local_file_uses_whisper_fallback(work_dir):
    (work_dir / "video.mp4").write_bytes(b"fake video")
    mock_segments = [
        {"start": 0.0, "end": 2.0, "text": "first segment"},
        {"start": 2.0, "end": 4.0, "text": "second segment"},
    ]

    with patch("engine.pipeline.transcribe._extract_audio",
               return_value=work_dir / "audio.wav"), \
         patch("engine.pipeline.transcribe._transcribe_with_whisper",
               return_value=mock_segments):
        result = run_transcribe(
            work_dir=work_dir,
            url="file:///path/to/video.mp4",
            job_id="j1",
            on_stage=lambda jid, s: None,
            on_progress=lambda jid, s, pct, d: None,
        )

    assert result is not None
    data = json.loads(result.read_text())
    assert data["source"] == "mlx-whisper"
    assert data["language"] == "en"
    assert len(data["segments"]) == 2


def test_local_file_no_video_raises_error(work_dir):
    with pytest.raises(RuntimeError, match="No video file found"):
        run_transcribe(
            work_dir=work_dir,
            url="file:///path/to/video.mp4",
            job_id="j1",
            on_stage=lambda jid, s: None,
            on_progress=lambda jid, s, pct, d: None,
        )


def test_local_file_audio_extraction_fails_raises_error(work_dir):
    (work_dir / "video.mp4").write_bytes(b"fake video")

    with patch("engine.pipeline.transcribe._extract_audio", return_value=None):
        with pytest.raises(RuntimeError, match="Failed to extract audio"):
            run_transcribe(
                work_dir=work_dir,
                url="file:///path/to/video.mp4",
                job_id="j1",
                on_stage=lambda jid, s: None,
                on_progress=lambda jid, s, pct, d: None,
            )


def test_whisper_fails_raises_error(work_dir):
    (work_dir / "video.mp4").write_bytes(b"fake video")

    with patch("engine.pipeline.transcribe._extract_audio",
               return_value=work_dir / "audio.wav"), \
         patch("engine.pipeline.transcribe._transcribe_with_whisper", return_value=None):
        with pytest.raises(RuntimeError, match="transcription failed"):
            run_transcribe(
                work_dir=work_dir,
                url="file:///path/to/video.mp4",
                job_id="j1",
                on_stage=lambda jid, s: None,
                on_progress=lambda jid, s, pct, d: None,
            )


# ---------- stop during transcribe ---------- #

def test_stop_before_transcribe(work_dir):
    stop = StopQueue()
    stop.set()

    with pytest.raises(StopIteration):
        run_transcribe(
            work_dir=work_dir,
            url="https://example.com",
            job_id="j1",
            on_stage=lambda jid, s: None,
            on_progress=lambda jid, s, pct, d: None,
            stop=stop,
        )


def test_stop_during_ytdlp(work_dir):
    stop = StopQueue()

    def set_stop_on_run(*args, **kwargs):
        stop.set()
        return MagicMock(returncode=0)

    with patch("engine.pipeline.transcribe.subprocess.run", side_effect=set_stop_on_run):
        with pytest.raises(StopIteration):
            run_transcribe(
                work_dir=work_dir,
                url="https://youtube.com/watch?v=abc",
                job_id="j1",
                on_stage=lambda jid, s: None,
                on_progress=lambda jid, s, pct, d: None,
                stop=stop,
            )


def test_stop_before_whisper_fallback(work_dir):
    stop = StopQueue()

    with patch("engine.pipeline.transcribe.subprocess.run") as mock_run:
        mock_run.return_value = MagicMock(returncode=1)

        def set_stop(*args, **kwargs):
            stop.set()

        # yt-dlp returns no subs, then stop is set before whisper
        with patch("engine.pipeline.transcribe._find_subtitle_file", return_value=None):
            set_stop()
            with pytest.raises(StopIteration):
                run_transcribe(
                    work_dir=work_dir,
                    url="https://example.com",
                    job_id="j1",
                    on_stage=lambda jid, s: None,
                    on_progress=lambda jid, s, pct, d: None,
                    stop=stop,
                )


# ---------- _extract_audio ---------- #

def test_extract_audio_reuses_existing(work_dir):
    audio = work_dir / "audio.wav"
    audio.write_bytes(b"already extracted")

    result = _extract_audio(work_dir / "video.mp4", work_dir)
    assert result == audio


def test_extract_audio_calls_ffmpeg(work_dir):
    def fake_ffmpeg(*args, **kwargs):
        (work_dir / "audio.wav").write_bytes(b"extracted")
        return MagicMock(returncode=0)

    with patch("engine.pipeline.transcribe.subprocess.run", side_effect=fake_ffmpeg) as mock_run:
        result = _extract_audio(work_dir / "video.mp4", work_dir)

    assert result == work_dir / "audio.wav"
    cmd = mock_run.call_args[0][0]
    assert "ffmpeg" in cmd
    assert "-ar" in cmd
    assert "16000" in cmd


def test_extract_audio_returns_none_on_ffmpeg_failure(work_dir):
    import subprocess
    with patch("engine.pipeline.transcribe.subprocess.run",
               side_effect=subprocess.CalledProcessError(1, "ffmpeg")):
        result = _extract_audio(work_dir / "video.mp4", work_dir)
    assert result is None


# ---------- _transcribe_with_whisper ---------- #

def test_transcribe_with_whisper_success(work_dir):
    mock_result = {
        "segments": [
            {"start": 0.0, "end": 2.0, "text": " Hello world "},
            {"start": 2.0, "end": 4.0, "text": " Second segment "},
        ]
    }

    with patch.dict("sys.modules", {"mlx_whisper": MagicMock()}):
        import sys
        mock_mlx = sys.modules["mlx_whisper"]
        mock_mlx.transcribe.return_value = mock_result

        segments = _transcribe_with_whisper(
            work_dir / "audio.wav",
            on_progress=lambda jid, s, pct, d: None,
            job_id="j1",
        )

    assert len(segments) == 2
    assert segments[0]["text"] == "Hello world"
    assert segments[1]["start"] == 2.0


def test_transcribe_with_whisper_empty_segments(work_dir):
    with patch.dict("sys.modules", {"mlx_whisper": MagicMock()}):
        import sys
        mock_mlx = sys.modules["mlx_whisper"]
        mock_mlx.transcribe.return_value = {"segments": []}

        segments = _transcribe_with_whisper(
            work_dir / "audio.wav",
            on_progress=lambda jid, s, pct, d: None,
            job_id="j1",
        )
    assert segments is None


def test_transcribe_with_whisper_skips_blank_text(work_dir):
    mock_result = {
        "segments": [
            {"start": 0.0, "end": 1.0, "text": "   "},
            {"start": 1.0, "end": 2.0, "text": " Valid "},
            {"start": 2.0, "end": 3.0, "text": ""},
        ]
    }

    with patch.dict("sys.modules", {"mlx_whisper": MagicMock()}):
        import sys
        mock_mlx = sys.modules["mlx_whisper"]
        mock_mlx.transcribe.return_value = mock_result

        segments = _transcribe_with_whisper(
            work_dir / "audio.wav",
            on_progress=lambda jid, s, pct, d: None,
            job_id="j1",
        )

    assert len(segments) == 1
    assert segments[0]["text"] == "Valid"
