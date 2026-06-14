from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Optional

CHECKPOINT_FILE = "checkpoint.json"


@dataclass
class CheckpointData:
    job_id: str
    url: str
    completed_stages: list[str]
    current_stage: Optional[str]
    title: Optional[str]
    keyframes: list[str]


def write_checkpoint(work_dir: Path, cp: CheckpointData) -> None:
    import os
    path = work_dir / CHECKPOINT_FILE
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(asdict(cp), indent=2), encoding="utf-8")
    os.replace(tmp, path)  # atomic on POSIX, transactional on Windows


def read_checkpoint(work_dir: Path) -> Optional[CheckpointData]:
    path = work_dir / CHECKPOINT_FILE
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return CheckpointData(**data)
    except (json.JSONDecodeError, TypeError, KeyError):
        return None


def mark_stage_complete(
    work_dir: Path,
    stage: str,
    next_stage: Optional[str],
) -> None:
    cp = read_checkpoint(work_dir)
    if cp is None:
        return
    if stage not in cp.completed_stages:
        cp.completed_stages.append(stage)
    cp.current_stage = next_stage
    write_checkpoint(work_dir, cp)
