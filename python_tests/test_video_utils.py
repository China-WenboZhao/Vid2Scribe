import sys
from pathlib import Path
from unittest.mock import patch, MagicMock
import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))

from engine.pipeline.video_utils import (
    find_video_file,
    ffprobe_duration,
    frame_timestamp,
    extract_frame,
    _find_yt_dlp,
)


@pytest.fixture
def work_dir(tmp_path):
    return tmp_path


# ---------- find_video_file ---------- #

def test_find_video_file_prefers_video_mp4(work_dir):
    (work_dir / "video.mp4").write_bytes(b"mp4")
    (work_dir / "video.mkv").write_bytes(b"mkv")
    assert find_video_file(work_dir).name == "video.mp4"


def test_find_video_file_finds_mkv(work_dir):
    (work_dir / "video.mkv").write_bytes(b"mkv")
    assert find_video_file(work_dir).name == "video.mkv"


def test_find_video_file_finds_webm(work_dir):
    (work_dir / "video.webm").write_bytes(b"webm")
    assert find_video_file(work_dir).name == "video.webm"


def test_find_video_file_ignores_part_files(work_dir):
    (work_dir / "video.part").write_bytes(b"partial")
    (work_dir / "video.mp4.part").write_bytes(b"partial")
    assert find_video_file(work_dir) is None


def test_find_video_file_ignores_json_and_subs(work_dir):
    (work_dir / "video.json").write_text("{}")
    (work_dir / "video.srt").write_text("subtitles")
    (work_dir / "video.vtt").write_text("subtitles")
    assert find_video_file(work_dir) is None


def test_find_video_file_returns_none_for_empty_dir(work_dir):
    assert find_video_file(work_dir) is None


def test_find_video_file_finds_non_standard_extension(work_dir):
    (work_dir / "video.mov").write_bytes(b"mov")
    assert find_video_file(work_dir).name == "video.mov"


# ---------- ffprobe_duration ---------- #

def test_ffprobe_duration_parses_output(work_dir):
    with patch("engine.pipeline.video_utils.run_cmd") as mock:
        mock.return_value = MagicMock(stdout="123.456\n")
        dur = ffprobe_duration(work_dir / "video.mp4")
    assert dur == 123.456


# ---------- frame_timestamp ---------- #

def test_frame_timestamp_zero():
    assert frame_timestamp(0, 2.0) == 0.0


def test_frame_timestamp_index_5():
    assert frame_timestamp(5, 2.0) == 10.0


def test_frame_timestamp_fractional():
    assert abs(frame_timestamp(3, 1.5) - 4.5) < 1e-9


# ---------- extract_frame ---------- #

def test_extract_frame_calls_ffmpeg(work_dir):
    out_path = work_dir / "frame.png"
    with patch("engine.pipeline.video_utils.run_cmd") as mock:
        extract_frame(work_dir / "video.mp4", 10.0, out_path)

    cmd = mock.call_args[0][0]
    assert "ffmpeg" in cmd
    assert str(out_path) in cmd


def test_extract_frame_uses_pre_seek_for_large_timestamps(work_dir):
    out_path = work_dir / "frame.png"
    with patch("engine.pipeline.video_utils.run_cmd") as mock:
        extract_frame(work_dir / "video.mp4", 100.0, out_path)

    cmd = mock.call_args[0][0]
    ss_indices = [i for i, x in enumerate(cmd) if x == "-ss"]
    assert len(ss_indices) == 2
    seek_base = float(cmd[ss_indices[0] + 1])
    assert seek_base == pytest.approx(92.0, abs=0.01)


def test_extract_frame_no_negative_seek_for_small_timestamps(work_dir):
    out_path = work_dir / "frame.png"
    with patch("engine.pipeline.video_utils.run_cmd") as mock:
        extract_frame(work_dir / "video.mp4", 3.0, out_path)

    cmd = mock.call_args[0][0]
    ss_indices = [i for i, x in enumerate(cmd) if x == "-ss"]
    seek_base = float(cmd[ss_indices[0] + 1])
    assert seek_base >= 0.0


# ---------- _find_yt_dlp ---------- #

def test_find_yt_dlp_uses_sibling(work_dir):
    fake_exe = work_dir / "python3"
    fake_ytdlp = work_dir / "yt-dlp"
    fake_ytdlp.write_text("#!/bin/sh")
    fake_ytdlp.chmod(0o755)

    with patch("engine.pipeline.video_utils.sys.executable", str(fake_exe)):
        result = _find_yt_dlp()
    assert result == str(fake_ytdlp)


def test_find_yt_dlp_falls_back_to_path():
    with patch("engine.pipeline.video_utils.sys.executable", "/nonexistent/python3"), \
         patch("engine.pipeline.video_utils.shutil.which", return_value="/usr/local/bin/yt-dlp"):
        result = _find_yt_dlp()
    assert result == "/usr/local/bin/yt-dlp"


def test_find_yt_dlp_raises_when_not_found():
    with patch("engine.pipeline.video_utils.sys.executable", "/nonexistent/python3"), \
         patch("engine.pipeline.video_utils.shutil.which", return_value=None):
        with pytest.raises(RuntimeError, match="yt-dlp not found"):
            _find_yt_dlp()
