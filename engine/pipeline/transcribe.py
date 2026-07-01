"""Transcribe stage: download subtitles via yt-dlp.

Tries to fetch existing subtitles (manual or auto-generated) from the video
source. If the transcript file already exists on disk, skips the download.
On pause/resume, simply re-runs from scratch (yt-dlp subtitle fetch is fast).
"""
from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path
from typing import Callable, Optional

from .stop_queue import StopQueue
from .video_utils import _find_yt_dlp, _yt_dlp_browser_flags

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

    # Skip for local files — yt-dlp can't fetch subs for file:// URLs
    if url.startswith("file://"):
        on_progress(job_id, "transcribe", 100, "local file, no subtitles available")
        return None

    on_progress(job_id, "transcribe", 0, "fetching subtitles...")

    yt_dlp_bin = _find_yt_dlp()
    out_template = str(work_dir / "video")

    cmd = [
        yt_dlp_bin,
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
        result = subprocess.run(
            cmd, capture_output=True, text=True, timeout=60,
        )
    except subprocess.TimeoutExpired:
        on_progress(job_id, "transcribe", 100, "subtitle fetch timed out")
        return None

    if StopQueue.is_stop(stop):
        raise StopIteration("stopped during transcribe")

    # Find the downloaded subtitle file
    sub_file = _find_subtitle_file(work_dir)
    if not sub_file:
        on_progress(job_id, "transcribe", 100, "no subtitles available")
        return None

    on_progress(job_id, "transcribe", 50, "parsing subtitles...")

    # Parse the subtitle file
    content = sub_file.read_text(encoding="utf-8", errors="replace")
    if sub_file.suffix == ".vtt":
        segments = _parse_vtt(content)
    else:
        segments = _parse_srt(content)

    if not segments:
        on_progress(job_id, "transcribe", 100, "subtitle file empty")
        return None

    # Write structured transcript
    transcript_data = {
        "source": "yt-dlp",
        "language": _detect_language(sub_file.name),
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
