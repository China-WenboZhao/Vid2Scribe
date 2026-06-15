"""Granular checkpoint for the Vid2Scribe pipeline.

Written atomically (tmp + rename) after every meaningful unit of work.
On resume, each sub-stage reads the checkpoint and skips already-done work.
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Any, Optional

_FILENAME = "pipeline_checkpoint.json"


@dataclass
class PipelineCheckpoint:
    job_id: str
    url: str
    stage: str = "download"
    download: dict[str, Any] = field(default_factory=lambda: {
        "done": False,
        "video_path": None,
        "title": None,
    })
    preprocess: dict[str, Any] = field(default_factory=lambda: {
        "done": False,
        "total_frames": 0,
        "sampled_frames": 0,
        "classified_frames": 0,
        "kept_frames": 0,
        "groups_formed": 0,
        "kept_frame_indices": [],
        "kept_frame_timestamps": [],
        "groups": [],
    })
    extract: dict[str, Any] = field(default_factory=lambda: {
        "done": False,
        "total_boundaries": 0,
        "boundaries_processed": 0,
        "keyframes": [],
    })


def load_checkpoint(work_dir: Path, *, job_id: str, url: str) -> PipelineCheckpoint:
    """Load from disk, or create a fresh checkpoint if none exists."""
    path = work_dir / _FILENAME
    if not path.exists():
        return PipelineCheckpoint(job_id=job_id, url=url)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        cp = PipelineCheckpoint(job_id=data["job_id"], url=data["url"])
        cp.stage = data.get("stage", "download")
        cp.download = {**cp.download, **data.get("download", {})}
        cp.preprocess = {**cp.preprocess, **data.get("preprocess", {})}
        cp.extract = {**cp.extract, **data.get("extract", {})}
        return cp
    except (json.JSONDecodeError, KeyError):
        return PipelineCheckpoint(job_id=job_id, url=url)


def save_checkpoint(work_dir: Path, cp: PipelineCheckpoint) -> None:
    """Atomically write checkpoint to disk."""
    path = work_dir / _FILENAME
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(asdict(cp), indent=2), encoding="utf-8")
    os.replace(tmp, path)


def update_download(
    work_dir: Path, cp: PipelineCheckpoint,
    *, video_path: str, title: Optional[str],
) -> None:
    cp.download["done"] = True
    cp.download["video_path"] = video_path
    cp.download["title"] = title
    cp.stage = "preprocess"
    save_checkpoint(work_dir, cp)


def update_preprocess_progress(
    work_dir: Path, cp: PipelineCheckpoint,
    *, total_frames: int, sampled_frames: int,
    classified_frames: int, kept_frames: int, groups_formed: int,
    kept_frame_indices: Optional[list] = None,
    kept_frame_timestamps: Optional[list] = None,
    groups: Optional[list] = None,
) -> None:
    cp.preprocess.update({
        "total_frames": total_frames,
        "sampled_frames": sampled_frames,
        "classified_frames": classified_frames,
        "kept_frames": kept_frames,
        "groups_formed": groups_formed,
    })
    if kept_frame_indices is not None:
        cp.preprocess["kept_frame_indices"] = kept_frame_indices
    if kept_frame_timestamps is not None:
        cp.preprocess["kept_frame_timestamps"] = kept_frame_timestamps
    if groups is not None:
        cp.preprocess["groups"] = groups
    save_checkpoint(work_dir, cp)


def update_extract_progress(
    work_dir: Path, cp: PipelineCheckpoint,
    *, total_boundaries: int, boundaries_processed: int,
    keyframes: list[str],
) -> None:
    cp.extract.update({
        "total_boundaries": total_boundaries,
        "boundaries_processed": boundaries_processed,
        "keyframes": keyframes,
    })
    save_checkpoint(work_dir, cp)


def mark_stage_done(
    work_dir: Path, cp: PipelineCheckpoint,
    stage: str, next_stage: str,
) -> None:
    cp.__dict__[stage]["done"] = True
    cp.stage = next_stage
    save_checkpoint(work_dir, cp)
