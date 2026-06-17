"""Pipeline orchestrator — replaces the lazy_ocr black-box wrapper.

Coordinates the three pipeline stages with checkpointing and stop-event
forwarding. Each stage handles its own resume logic internally.
"""
from __future__ import annotations

import shutil
import threading
from pathlib import Path
from typing import Callable, Optional

from engine.pipeline.download import run_download
from engine.pipeline.extract import run_extract
from engine.pipeline.preprocess import run_preprocess
from engine.pipeline.stop_queue import StopQueue


def cleanup_work_dir(work_dir: Path) -> None:
    """Remove large/temporary artifacts once extraction is complete.

    Keeps: slide_*.png, pipeline_checkpoint.json, notes.md, and the source
    video (needed for notes generation). Removes: sampled frames (_samples/)
    and CNN feature store (_features.npz).
    """
    samples = work_dir / "_samples"
    if samples.exists():
        shutil.rmtree(samples, ignore_errors=True)

    (work_dir / "_features.npz").unlink(missing_ok=True)


def run_extraction(
    job_id: str,
    url: str,
    on_stage: Callable[[str, str], None],
    stop_event: Optional[threading.Event] = None,
    on_title: Optional[Callable[[str, str], None]] = None,
    on_progress: Optional[Callable[[str, str, int, str], None]] = None,
    work_dir: Optional[Path] = None,
) -> None:
    """Orchestrate all three pipeline stages.

    Compatible with the original extractor.py signature.
    stop_event (threading.Event) is wrapped in a StopQueue for de-duplication.
    """
    import tempfile
    cleanup_dir: Optional[Path] = None

    if work_dir is None:
        cleanup_dir = Path(tempfile.mkdtemp(prefix="vid2scribe_"))
        work_dir = cleanup_dir

    work_dir.mkdir(parents=True, exist_ok=True)

    # Wrap threading.Event in StopQueue (idempotent; None-safe)
    stop: Optional[StopQueue] = None
    if stop_event is not None:
        stop = StopQueue()
        if stop_event.is_set():
            stop.set()
        # Bridge: forward future sets from threading.Event to StopQueue
        def _bridge() -> None:
            stop_event.wait()
            stop.set()
        threading.Thread(target=_bridge, daemon=True).start()

    _progress = on_progress or (lambda jid, s, pct, d: None)

    try:
        # Stage 1: Download
        video_path = run_download(
            work_dir=work_dir,
            url=url,
            job_id=job_id,
            on_stage=on_stage,
            on_title=on_title,
            stop=stop,
        )

        # Stage 2: Preprocess
        groups = run_preprocess(
            work_dir=work_dir,
            video_path=video_path,
            job_id=job_id,
            on_stage=on_stage,
            on_progress=_progress,
            stop=stop,
        )

        # Stage 3: Extract
        run_extract(
            work_dir=work_dir,
            video_path=video_path,
            job_id=job_id,
            groups=groups,
            on_stage=on_stage,
            on_progress=_progress,
            stop=stop,
        )

        # All stages done — remove large intermediates, keep slides + checkpoint.
        cleanup_work_dir(work_dir)

    except StopIteration:
        pass  # Clean stop — not an error
    finally:
        if cleanup_dir is not None:
            import shutil
            shutil.rmtree(cleanup_dir, ignore_errors=True)
