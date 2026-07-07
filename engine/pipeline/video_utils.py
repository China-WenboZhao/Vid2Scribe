"""Shared ffmpeg / yt-dlp helpers used by every algorithm.

All functions are stateless and have no algorithm-specific logic.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path


# ---------- shell ---------- #

def run_cmd(cmd: list[str], *, capture: bool = True, check: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=capture, text=True, check=check)


def have(binary: str) -> bool:
    return shutil.which(binary) is not None


# ---------- ffprobe ---------- #

def ffprobe_duration(video: Path) -> float:
    """Return the duration of `video` in seconds via ffprobe."""
    out = run_cmd([
        "ffprobe", "-v", "error",
        "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1",
        str(video),
    ]).stdout.strip()
    return float(out)


# ---------- frame sampling ---------- #

def sample_frames(video: Path, sample_seconds: float, out_dir: Path) -> list[Path]:
    """Extract one frame every `sample_seconds` at source resolution.

    Full-res samples preserve small body text and equations for OCR; pHash
    does its own internal downscale to 32×32 so it doesn't care.
    Returns frames in time order.
    """
    out_template = out_dir / "sample_%05d.jpg"
    fps = 1.0 / sample_seconds
    run_cmd([
        "ffmpeg", "-loglevel", "error",
        "-i", str(video),
        "-vf", f"fps={fps:.6f}",
        "-q:v", "3",
        "-y", str(out_template),
    ])
    return sorted(out_dir.glob("sample_*.jpg"))


def frame_timestamp(index: int, sample_seconds: float) -> float:
    """Timestamp in seconds for the i-th sampled frame.

    ffmpeg's fps filter places the i-th frame at t = (i + 0.5) * S seconds
    (midpoint of the sampling window). We approximate as i * S since drift
    over a video is bounded by sample_seconds / 2.
    """
    return index * sample_seconds


# ---------- keyframe extraction ---------- #

_SEEK_PAD = 8.0


def extract_frame(video: Path, t: float, out: Path) -> None:
    """Extract a single high-quality PNG from `video` at timestamp `t`.

    Uses an 8-second pre-seek so ffmpeg can find a nearby keyframe quickly,
    then a fine relative seek to land on the exact frame.
    """
    seek_base = max(0.0, t - _SEEK_PAD)
    rel = t - seek_base
    run_cmd([
        "ffmpeg", "-loglevel", "error",
        "-ss", f"{seek_base:.3f}", "-i", str(video),
        "-ss", f"{rel:.3f}",
        "-vframes", "1", "-q:v", "2",
        "-y", str(out),
    ])


# ---------- yt-dlp download ---------- #

def _yt_dlp_browser_flags(*, download: bool = False) -> list[str]:
    """Return yt-dlp flags for cookies, impersonation, and JS runtime.

    Set download=True for actual video downloads to enable EJS component fetching.
    """
    flags: list[str] = []
    browser = os.environ.get("YT_DLP_COOKIES_BROWSER", "")
    if browser:
        flags += ["--cookies-from-browser", browser]
    flags += ["--impersonate", "chrome"]
    js = shutil.which("qjs") or shutil.which("deno") or shutil.which("node")
    if js:
        name = Path(js).stem
        runtime = {"qjs": "quickjs"}.get(name, name)
        flags += ["--js-runtimes", f"{runtime}:{js}"]
        if download:
            flags += ["--remote-components", "ejs:github"]
    return flags


def _find_yt_dlp() -> list[str]:
    """Return command list to invoke yt-dlp."""
    # Frozen (PyInstaller): yt_dlp is bundled; invoke via sidecar --yt-dlp
    if getattr(sys, 'frozen', False):
        return [sys.executable, "--yt-dlp"]
    sibling = Path(sys.executable).parent / "yt-dlp"
    if sibling.exists():
        return [str(sibling)]
    found = shutil.which("yt-dlp")
    if found:
        return [found]
    raise RuntimeError(
        "yt-dlp not found. Install it with: pip install yt-dlp  "
        "or brew install yt-dlp"
    )


def find_video_file(work_dir: Path) -> Path | None:
    """Find a video file in work_dir (video.mp4 preferred, then any video)."""
    for ext in (".mp4", ".mkv", ".webm", ".mov", ".avi", ".flv"):
        p = work_dir / f"video{ext}"
        if p.exists():
            return p
    matches = [p for p in work_dir.glob("video.*")
               if p.suffix not in (".part", ".json", ".srt", ".vtt")]
    return matches[0] if matches else None


def download_video(url: str, out_dir: Path, *, stop=None) -> Path:
    """Download a video from `url` into `out_dir` via yt-dlp.

    Prefers 720p mp4 with avc1 video codec. Resumes from a partial
    download (.part file) when present. Polls the stop flag every 0.5 s
    and terminates yt-dlp if it is set. Returns the path to the file.
    """
    import time
    import threading

    yt_dlp_cmd = _find_yt_dlp()
    out_template = str(out_dir / "video.%(ext)s")
    format_spec = (
        "bestvideo[height<=720][ext=mp4][vcodec^=avc1]+bestaudio[ext=m4a]"
        "/bestvideo[height<=720]+bestaudio"
        "/best[height<=720]"
        "/best"
    )
    cmd = yt_dlp_cmd + [
        "--no-playlist",
        "-f", format_spec,
        "--merge-output-format", "mp4",
        "-o", out_template,
    ]
    if list(out_dir.glob("video.*.part")) or list(out_dir.glob("video.part")):
        cmd.append("-c")
    is_youtube = "youtube.com" in url or "youtu.be" in url
    if is_youtube:
        cmd += ["--extractor-args", "youtube:player-client=web_embedded,default"]
    cmd += _yt_dlp_browser_flags(download=True)
    cmd.append(url)

    stderr_lines: list[str] = []
    proc = subprocess.Popen(cmd, stderr=subprocess.PIPE, text=True)

    def _drain_stderr():
        for line in proc.stderr:
            stderr_lines.append(line)
    stderr_thread = threading.Thread(target=_drain_stderr, daemon=True)
    stderr_thread.start()

    while proc.poll() is None:
        if stop is not None and stop.is_set():
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
            raise StopIteration("stopped during download")
        time.sleep(0.5)

    stderr_thread.join(timeout=2)

    if proc.returncode != 0:
        stderr = "".join(stderr_lines).strip()
        detail = f"\n{stderr}" if stderr else ""
        raise RuntimeError(f"yt-dlp exited with code {proc.returncode}{detail}")

    found = find_video_file(out_dir)
    if not found:
        raise RuntimeError(f"yt-dlp finished but no file at {out_dir}")
    return found
