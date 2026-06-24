"""Download stage: yt-dlp fetch with checkpoint and title extraction."""
from __future__ import annotations

import os
import subprocess
from pathlib import Path
from typing import Callable, Optional

from .checkpoint import PipelineCheckpoint, load_checkpoint, update_download
from .stop_queue import StopQueue
from .video_utils import _find_yt_dlp, _yt_dlp_browser_flags, download_video


def _fetch_title(url: str, video_path: Optional[Path] = None, browser: Optional[str] = None) -> Optional[str]:
    """Get the video title via yt-dlp metadata query, falling back to ffprobe."""
    if browser:
        os.environ["YT_DLP_COOKIES_BROWSER"] = browser
    try:
        cmd = [_find_yt_dlp(), "--print", "title", "--no-download", "--no-playlist"]
        cmd += _yt_dlp_browser_flags()
        cmd.append(url)
        result = subprocess.run(
            cmd, capture_output=True, text=True, timeout=30,
        )
        title = result.stdout.strip()
        if title and title != "NA":
            return title
    except Exception:
        pass
    if video_path:
        try:
            result = subprocess.run(
                ["ffprobe", "-v", "error", "-show_entries", "format_tags=title",
                 "-of", "default=noprint_wrappers=1:nokey=1", str(video_path)],
                capture_output=True, text=True, timeout=10,
            )
            title = result.stdout.strip()
            if title:
                return title
        except Exception:
            pass
    return None


def run_download(
    *,
    work_dir: Path,
    url: str,
    job_id: str,
    on_stage: Callable[[str, str], None],
    on_title: Optional[Callable[[str, str], None]] = None,
    stop: Optional[StopQueue] = None,
) -> Path:
    """Download the video. Returns the path to the video file.

    Skips the download if the checkpoint shows it's already done and the
    video file exists on disk.
    """
    work_dir.mkdir(parents=True, exist_ok=True)
    cp = load_checkpoint(work_dir, job_id=job_id, url=url)

    # Resume: skip if already done and file exists
    if cp.download["done"] and cp.download["video_path"]:
        existing = Path(cp.download["video_path"])
        if existing.exists():
            if on_title and cp.download["title"]:
                on_title(job_id, cp.download["title"])
            return existing

    if StopQueue.is_stop(stop):
        raise StopIteration("stopped before download")

    on_stage(job_id, "download")

    title = _fetch_title(url)
    if on_title and title:
        on_title(job_id, title)

    video_path = download_video(url, work_dir, stop=stop)

    update_download(work_dir, cp, video_path=str(video_path), title=title)
    return video_path
