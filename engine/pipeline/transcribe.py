"""Transcribe stage: download subtitles via yt-dlp, with mlx-whisper fallback.

Tries to fetch existing subtitles (manual or auto-generated) from the video
source. If no subtitles are available (or the video is a local file), falls
back to local speech-to-text via mlx-whisper (Apple Silicon GPU-accelerated).
If the transcript file already exists on disk, skips everything.
"""
from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Callable, Optional

from .stop_queue import StopQueue
from .video_utils import _find_yt_dlp, _yt_dlp_browser_flags, find_video_file

TRANSCRIPT_FILENAME = "transcript.json"


def _parse_srt(srt_text: str) -> list[dict]:
    """Parse SRT content into a list of {start, end, text} segments."""
    segments: list[dict] = []
    blocks = re.split(r"\n\n+", srt_text.strip())
    for block in blocks:
        lines = block.strip().split("\n")
        if len(lines) < 3:
            continue
        time_match = re.match(
            r"(\d{2}):(\d{2}):(\d{2})[,.](\d{3})\s*-->\s*(\d{2}):(\d{2}):(\d{2})[,.](\d{3})",
            lines[1],
        )
        if not time_match:
            continue
        h1, m1, s1, ms1, h2, m2, s2, ms2 = (int(x) for x in time_match.groups())
        start = h1 * 3600 + m1 * 60 + s1 + ms1 / 1000
        end = h2 * 3600 + m2 * 60 + s2 + ms2 / 1000
        text = " ".join(lines[2:]).strip()
        text = re.sub(r"<[^>]+>", "", text)
        if text:
            segments.append({"start": start, "end": end, "text": text})
    return segments


def _find_subtitle_file(work_dir: Path) -> Optional[Path]:
    """Find a downloaded subtitle file in work_dir."""
    for pattern in ("video.*.srt", "video.*.vtt", "*.srt", "*.vtt"):
        matches = list(work_dir.glob(pattern))
        if matches:
            return matches[0]
    return None


def _parse_vtt(vtt_text: str) -> list[dict]:
    """Parse VTT content into a list of {start, end, text} segments."""
    segments: list[dict] = []
    blocks = re.split(r"\n\n+", vtt_text.strip())
    for block in blocks:
        lines = block.strip().split("\n")
        time_line = None
        text_lines = []
        for line in lines:
            if "-->" in line:
                time_line = line
            elif time_line is not None:
                text_lines.append(line)
        if not time_line or not text_lines:
            continue
        time_match = re.match(
            r"(\d{2}):(\d{2}):(\d{2})[,.](\d{3})\s*-->\s*(\d{2}):(\d{2}):(\d{2})[,.](\d{3})",
            time_line,
        )
        if not time_match:
            # Try MM:SS.mmm format
            time_match = re.match(
                r"(\d{2}):(\d{2})[,.](\d{3})\s*-->\s*(\d{2}):(\d{2})[,.](\d{3})",
                time_line,
            )
            if not time_match:
                continue
            m1, s1, ms1, m2, s2, ms2 = (int(x) for x in time_match.groups())
            start = m1 * 60 + s1 + ms1 / 1000
            end = m2 * 60 + s2 + ms2 / 1000
        else:
            h1, m1, s1, ms1, h2, m2, s2, ms2 = (int(x) for x in time_match.groups())
            start = h1 * 3600 + m1 * 60 + s1 + ms1 / 1000
            end = h2 * 3600 + m2 * 60 + s2 + ms2 / 1000
        text = " ".join(text_lines).strip()
        text = re.sub(r"<[^>]+>", "", text)
        if text:
            segments.append({"start": start, "end": end, "text": text})
    return segments


def run_transcribe(
    *,
    work_dir: Path,
    url: str,
    job_id: str,
    on_stage: Callable[[str, str], None],
    on_progress: Callable[[str, str, int, str], None],
    stop: Optional[StopQueue] = None,
) -> Optional[Path]:
    """Download subtitles via yt-dlp and save as transcript.json.

    Returns the path to transcript.json, or None if no subtitles available.
    Skips if transcript.json already exists.
    """
    transcript_path = work_dir / TRANSCRIPT_FILENAME

    if transcript_path.exists():
        on_stage(job_id, "transcribe")
        on_progress(job_id, "transcribe", 100, "transcript already exists")
        return transcript_path

    if StopQueue.is_stop(stop):
        raise StopIteration("stopped before transcribe")

    on_stage(job_id, "transcribe")

    # Try yt-dlp subtitles first (skip for local files)
    segments = None
    source = "yt-dlp"
    language = "unknown"

    if not url.startswith("file://"):
        on_progress(job_id, "transcribe", 0, "fetching subtitles...")

        yt_dlp_cmd = _find_yt_dlp()
        out_template = str(work_dir / "video")

        cmd = yt_dlp_cmd + [
            "--no-playlist",
            "--skip-download",
            "--write-subs",
            "--write-auto-subs",
            "--sub-format", "srt",
            "--sub-langs", "en,en-orig,zh-CN,ai-zh,zh",
            "-o", out_template,
        ]
        cmd += _yt_dlp_browser_flags()
        cmd.append(url)

        if StopQueue.is_stop(stop):
            raise StopIteration("stopped during transcribe")

        try:
            subprocess.run(
                cmd, capture_output=True, text=True, timeout=60,
            )
        except subprocess.TimeoutExpired:
            pass

        if StopQueue.is_stop(stop):
            raise StopIteration("stopped during transcribe")

        sub_file = _find_subtitle_file(work_dir)
        if sub_file:
            on_progress(job_id, "transcribe", 50, "parsing subtitles...")
            content = sub_file.read_text(encoding="utf-8", errors="replace")
            if sub_file.suffix == ".vtt":
                segments = _parse_vtt(content)
            else:
                segments = _parse_srt(content)
            language = _detect_language(sub_file.name)

    # Fallback: mlx-whisper local speech-to-text
    if not segments:
        if StopQueue.is_stop(stop):
            raise StopIteration("stopped during transcribe")

        on_progress(job_id, "transcribe", 10, "no subtitles found, trying whisper...")

        video_path = find_video_file(work_dir)
        if not video_path:
            raise RuntimeError("No video file found for speech-to-text transcription")

        on_progress(job_id, "transcribe", 20, "extracting audio...")
        audio_path = _extract_audio(video_path, work_dir)
        if not audio_path:
            raise RuntimeError("Failed to extract audio from video for transcription")

        if StopQueue.is_stop(stop):
            raise StopIteration("stopped during transcribe")

        segments = _transcribe_with_whisper(audio_path, on_progress, job_id)
        if not segments:
            raise RuntimeError(
                "Speech-to-text transcription failed. Ensure the whisper model "
                "is downloaded (check Settings → Download Models)."
            )
        source = "whisper"
        language = "en"

    if not segments:
        on_progress(job_id, "transcribe", 100, "no transcript available")
        return None

    # Write structured transcript
    transcript_data = {
        "source": source,
        "language": language,
        "segments": segments,
    }
    transcript_path.write_text(
        json.dumps(transcript_data, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    on_progress(job_id, "transcribe", 100, f"{len(segments)} segments extracted")
    return transcript_path


def _detect_language(filename: str) -> str:
    """Guess language from subtitle filename like video.en.srt."""
    parts = filename.rsplit(".", 2)
    if len(parts) >= 3:
        lang = parts[-2]
        if len(lang) <= 6:
            return lang
    return "unknown"



def _run_whisper_cli(
    whisper_bin: str, model_path: str, audio_path: Path
) -> Optional[list[dict]]:
    """Run whisper-cli and parse its SRT output into segments."""
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        out_prefix = Path(tmp) / "out"
        result = subprocess.run(
            [
                whisper_bin,
                "-m", model_path,
                "-f", str(audio_path),
                "-osrt",
                "-of", str(out_prefix),
            ],
            capture_output=True, text=True, timeout=600,
        )
        srt_file = Path(f"{out_prefix}.srt")
        if result.returncode != 0 or not srt_file.exists() or srt_file.stat().st_size == 0:
            return None
        content = srt_file.read_text(encoding="utf-8", errors="replace")
    segments = _parse_srt(content)
    return segments if segments else None


def _extract_audio(video_path: Path, work_dir: Path) -> Optional[Path]:
    """Extract audio from video to WAV using ffmpeg."""
    audio_path = work_dir / "audio.wav"
    if audio_path.exists():
        return audio_path
    try:
        subprocess.run(
            [
                "ffmpeg", "-loglevel", "error",
                "-i", str(video_path),
                "-vn", "-acodec", "pcm_s16le",
                "-ar", "16000", "-ac", "1",
                str(audio_path),
            ],
            capture_output=True, text=True, timeout=120,
            check=True,
        )
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired, FileNotFoundError):
        return None
    return audio_path if audio_path.exists() else None


def _transcribe_with_whisper(
    audio_path: Path,
    on_progress: Callable[[str, str, int, str], None],
    job_id: str,
) -> Optional[list[dict]]:
    """Transcribe audio using whisper-cli (GGML) or mlx-whisper fallback."""
    import os
    import shutil

    # Try whisper-cli (works in both bundled and dev mode if installed)
    whisper_bin = shutil.which("whisper-cli")
    models_dir = os.environ.get("MODELS_DIR", "")
    ggml_model = os.path.join(models_dir, "ggml-base.bin") if models_dir else ""

    if whisper_bin and ggml_model and os.path.isfile(ggml_model):
        on_progress(job_id, "transcribe", 30, "running speech-to-text (whisper.cpp)...")
        return _run_whisper_cli(whisper_bin, ggml_model, audio_path)

    # Fallback: mlx-whisper (only works in dev mode, not frozen)
    if getattr(sys, 'frozen', False):
        return None
    try:
        import mlx_whisper
    except ImportError:
        return None

    on_progress(job_id, "transcribe", 30, "running speech-to-text (mlx-whisper)...")

    whisper_path = os.path.join(models_dir, "whisper-base-mlx") if models_dir else ""
    if whisper_path and os.path.isdir(whisper_path):
        repo = whisper_path
    else:
        repo = "mlx-community/whisper-base-mlx"

    result = mlx_whisper.transcribe(
        str(audio_path),
        path_or_hf_repo=repo,
    )

    raw_segments = result.get("segments", [])
    if not raw_segments:
        return None

    segments = []
    for seg in raw_segments:
        text = seg.get("text", "").strip()
        if text:
            segments.append({
                "start": seg["start"],
                "end": seg["end"],
                "text": text,
            })
    return segments if segments else None
