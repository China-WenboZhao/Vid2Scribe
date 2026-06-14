"""Real lazy_ocr pipeline wrapper.

Stages (in order):
  download    yt-dlp fetch
  preprocess  ffprobe + ffmpeg frame sampling
  extract     ResNet-34 classify → CNN group → OCR+pHash merge → emit keyframes

Each stage emits a stage event before starting. Completed stages are written
to a checkpoint file in `work_dir` so the pipeline can resume from where it
stopped.

This module exposes `run_extraction()` with the same signature as the Plan 1
stub, plus optional `on_title` and `work_dir` kwargs for Plan 2 additions.

The internal `_run_lazy_ocr()` function is a thin wrapper around
`LazyOcrExtractor.extract()` — it is a separate function so tests can patch
it without patching the entire extractor module.
"""
from __future__ import annotations

import threading
from pathlib import Path
from typing import Callable, Optional

from engine.checkpoint import (
    CheckpointData,
    mark_stage_complete,
    read_checkpoint,
    write_checkpoint,
)

# Lazy import — only resolved when _run_lazy_ocr() is actually called,
# so the module can be imported even if lazy_ocr deps are not installed.


def _ensure_lazy_ocr_on_path() -> None:
    """Add vendor/video2slides to sys.path so lazy_ocr can be imported."""
    import sys
    repo_root = Path(__file__).parent.parent
    candidates = [
        repo_root / "vendor" / "video2slides",
        repo_root.parent / "video2slides",
    ]
    for candidate in candidates:
        if candidate.exists() and str(candidate) not in sys.path:
            sys.path.insert(0, str(candidate))
            break


def _run_lazy_ocr(url: str, work_dir: Path):
    """Run LazyOcrExtractor and return an ExtractionResult.

    This is a separate function so tests can patch it cleanly.
    """
    _ensure_lazy_ocr_on_path()
    from algorithms.lazy_ocr import LazyOcrConfig, LazyOcrExtractor

    config = LazyOcrConfig(extract_keyframes=True)
    extractor = LazyOcrExtractor(config)
    return extractor.extract(url, out_dir=work_dir)


PIPELINE_STAGES = ["download", "preprocess", "extract"]


def run_extraction(
    job_id: str,
    url: str,
    on_stage: Callable[[str, str], None],
    stop_event: Optional[threading.Event] = None,
    on_title: Optional[Callable[[str, str], None]] = None,
    work_dir: Optional[Path] = None,
) -> None:
    """Run the full extraction pipeline for one job.

    Args:
        job_id:     Identifier forwarded in all events.
        url:        YouTube or other yt-dlp-supported URL.
        on_stage:   Called with (job_id, stage_name) as each stage starts.
        stop_event: If set, pipeline halts before the next stage boundary.
        on_title:   Called with (job_id, title) once the video title is known.
        work_dir:   Persistent directory for this job. If None, a temp dir
                    is created (no resume possible without a checkpoint).
    """
    import tempfile
    cleanup_dir: Optional[Path] = None

    if work_dir is None:
        cleanup_dir = Path(tempfile.mkdtemp(prefix="vid2scribe_"))
        work_dir = cleanup_dir

    work_dir.mkdir(parents=True, exist_ok=True)

    # Load or create checkpoint
    cp = read_checkpoint(work_dir)
    if cp is None:
        cp = CheckpointData(
            job_id=job_id,
            url=url,
            completed_stages=[],
            current_stage=PIPELINE_STAGES[0],
            title=None,
            keyframes=[],
        )
        write_checkpoint(work_dir, cp)

    completed = set(cp.completed_stages)

    try:
        # lazy_ocr runs all three stages (download + preprocess + extract)
        # internally as one blocking call. We emit stage events before we
        # start each logical stage, check stop_event at boundaries, and use
        # the checkpoint to skip stages already done.

        # Emit download stage start (if not already done)
        if "download" not in completed:
            if stop_event and stop_event.is_set():
                return
            on_stage(job_id, "download")

        if "preprocess" not in completed:
            if stop_event and stop_event.is_set():
                return
            on_stage(job_id, "preprocess")

        if "extract" not in completed:
            if stop_event and stop_event.is_set():
                return
            on_stage(job_id, "extract")

            # Run the full lazy_ocr pipeline.
            # NOTE: lazy_ocr is batch — it downloads + preprocesses + extracts
            # internally. We cannot interrupt mid-stage. The stop_event is only
            # checked at stage boundaries (above). Once _run_lazy_ocr starts,
            # it runs to completion.
            result = _run_lazy_ocr(url, work_dir)

            # Extract title from yt-dlp metadata if available
            title = result.metadata.get("title") or result.metadata.get("yt_title")
            if title and on_title:
                on_title(job_id, str(title))

            # Write keyframe paths to checkpoint
            keyframes = [str(p) for p in result.keyframes if Path(p).exists()]
            cp = read_checkpoint(work_dir) or cp
            cp.title = title
            cp.keyframes = keyframes
            write_checkpoint(work_dir, cp)

            mark_stage_complete(work_dir, "extract", next_stage=None)

        # Mark preprocess and download done (they ran as part of lazy_ocr)
        if "download" not in completed:
            mark_stage_complete(work_dir, "download", next_stage="preprocess")
        if "preprocess" not in completed:
            mark_stage_complete(work_dir, "preprocess", next_stage="extract")

    finally:
        if cleanup_dir is not None:
            import shutil
            shutil.rmtree(cleanup_dir, ignore_errors=True)
