"""Extract stage: OCR+pHash on group boundaries → merge → emit keyframes.

Checkpoints after each boundary pair so pause/resume works at pair granularity.
"""
from __future__ import annotations

import re
import tempfile
from pathlib import Path
from typing import Callable, Optional

from .checkpoint import (
    load_checkpoint,
    mark_stage_done,
    update_extract_progress,
)
from .stop_queue import StopQueue
from .video_utils import extract_frame, run_cmd

_TOKEN_RE = re.compile(r"[a-z0-9一-鿿぀-ヿͰ-Ͽ]+")
_DEFAULT_OCR_CONFIDENCE_MIN = 0.7
_DEFAULT_PHASH_THRESHOLD = 0.85
_DEFAULT_TEXT_CONTAIN_THRESHOLD = 0.80


def _ocr_tokens(frame: Path, *, confidence_min: float = _DEFAULT_OCR_CONFIDENCE_MIN) -> set[str]:
    """Run OCR on a frame and return a set of lowercase tokens."""
    from .ocr import get_backend
    backend = get_backend()
    lines = backend.recognize(frame)
    tokens: set[str] = set()
    for line in lines:
        if line.confidence >= confidence_min:
            tokens.update(_TOKEN_RE.findall(line.text.lower()))
    return tokens


def _phash_bits(frame: Path, *, size: int = 32) -> list[int]:
    """1024-bit average-hash on a 32x32 grayscale render."""
    with tempfile.NamedTemporaryFile(suffix=".pgm", delete=False) as f:
        tmp = Path(f.name)
    try:
        run_cmd([
            "ffmpeg", "-loglevel", "error",
            "-i", str(frame),
            "-vf", f"scale={size}:{size},format=gray",
            "-frames:v", "1", "-y", str(tmp),
        ])
        data = tmp.read_bytes()
        idx = data.find(b"\n", data.find(b"\n", data.find(b"\n") + 1) + 1) + 1
        pixels = data[idx: idx + size * size]
        if len(pixels) < size * size:
            return [0] * (size * size)
        avg = sum(pixels) / len(pixels)
        return [1 if p > avg else 0 for p in pixels]
    finally:
        tmp.unlink(missing_ok=True)


def _hamming(a: list[int], b: list[int]) -> int:
    return sum(x != y for x, y in zip(a, b))


def _belongs_to_same_slide(
    *,
    tokens_a: set[str], phash_a: list[int],
    tokens_b: set[str], phash_b: list[int],
    phash_threshold: float,
    text_contain_threshold: float,
) -> bool:
    """Same-slide predicate from lazy_ocr."""
    visual_sim = 1.0 - _hamming(phash_a, phash_b) / max(len(phash_a), 1)
    if not tokens_a:
        return visual_sim >= phash_threshold
    containment = len(tokens_a & tokens_b) / len(tokens_a)
    if len(tokens_a) < 8:
        return visual_sim >= phash_threshold
    if len(tokens_a) >= 16:
        return containment >= text_contain_threshold
    return containment >= text_contain_threshold and visual_sim >= phash_threshold


def _reconstruct_groups(work_dir: Path, cp) -> list:
    """Rebuild preprocess group structure from checkpoint data.

    The orchestrator passes groups=[] on resume (run_preprocess returns []
    once preprocess is done), so extract rebuilds _Frame groups from the
    persisted preprocess checkpoint.
    """
    from .preprocess import _Frame

    samples_dir = work_dir / "_samples"
    group_indices = cp.preprocess.get("groups", [])
    kept_indices = cp.preprocess.get("kept_frame_indices", [])
    kept_timestamps = cp.preprocess.get("kept_frame_timestamps", [])
    ts_by_index = dict(zip(kept_indices, kept_timestamps))

    groups: list[list] = []
    for g in group_indices:
        frames = []
        for idx in g:
            frame = _Frame.__new__(_Frame)
            frame.index = idx
            frame.timestamp = ts_by_index.get(idx, float(idx))
            frame.path = samples_dir / f"sample_{idx:05d}.jpg"
            frame.cnn_feat = None
            frames.append(frame)
        if frames:
            groups.append(frames)
    return groups


def run_extract(
    *,
    work_dir: Path,
    video_path: Path,
    job_id: str,
    groups: list,
    on_stage: Callable[[str, str], None],
    on_progress: Callable[[str, str, int, str], None],
    stop: Optional[StopQueue] = None,
    phash_threshold: float = _DEFAULT_PHASH_THRESHOLD,
    text_contain_threshold: float = _DEFAULT_TEXT_CONTAIN_THRESHOLD,
) -> list[Path]:
    """OCR+pHash boundary pairs, merge groups, emit keyframes. Returns keyframe paths.

    Checkpoints after each boundary pair for fine-grained resume. Persists the
    per-boundary merge decisions so resume rebuilds the exact merge structure,
    and skips keyframes already emitted to disk.
    """
    cp = load_checkpoint(work_dir, job_id=job_id, url="")

    if cp.extract["done"]:
        on_stage(job_id, "extract")
        return [Path(p) for p in cp.extract["keyframes"]]

    if StopQueue.is_stop(stop):
        raise StopIteration("stopped before extract")

    on_stage(job_id, "extract")

    # On resume the caller has no in-memory groups — rebuild from checkpoint.
    if not groups:
        groups = _reconstruct_groups(work_dir, cp)

    if not groups:
        mark_stage_done(work_dir, cp, "extract", next_stage="done")
        return []

    pairs = list(zip(groups[:-1], groups[1:]))
    total_pairs = len(pairs)
    already_processed = cp.extract.get("boundaries_processed", 0)
    # Per-boundary merge decisions (True=merge into prev slide, False=new slide).
    boundary_merges: list[bool] = list(cp.extract.get("boundary_merges", []))[:already_processed]

    ocr_cache: dict[Path, set[str]] = {}
    phash_cache: dict[Path, list[int]] = {}

    def tokens_for(frame) -> set[str]:
        if frame.path not in ocr_cache:
            ocr_cache[frame.path] = _ocr_tokens(frame.path)
        return ocr_cache[frame.path]

    def phash_for(frame) -> list[int]:
        if frame.path not in phash_cache:
            phash_cache[frame.path] = _phash_bits(frame.path)
        return phash_cache[frame.path]

    # Rebuild merge structure from saved decisions for already-processed pairs.
    merged: list[list] = [list(groups[0])]
    for pair_idx, (_G, H) in enumerate(pairs):
        if pair_idx >= already_processed:
            break
        if pair_idx < len(boundary_merges) and boundary_merges[pair_idx]:
            merged[-1].extend(H)
        else:
            merged.append(list(H))

    for pair_idx, (G, H) in enumerate(pairs):
        if pair_idx < already_processed:
            continue

        if StopQueue.is_stop(stop):
            update_extract_progress(
                work_dir, cp,
                total_boundaries=total_pairs,
                boundaries_processed=pair_idx,
                keyframes=list(cp.extract.get("keyframes", [])),
                boundary_merges=boundary_merges,
            )
            raise StopIteration(f"stopped at boundary pair {pair_idx}/{total_pairs}")

        g_last = G[-1]
        h_first = H[0]

        same = _belongs_to_same_slide(
            tokens_a=tokens_for(g_last), phash_a=phash_for(g_last),
            tokens_b=tokens_for(h_first), phash_b=phash_for(h_first),
            phash_threshold=phash_threshold,
            text_contain_threshold=text_contain_threshold,
        )

        if same:
            merged[-1].extend(H)
        else:
            merged.append(list(H))
        boundary_merges.append(bool(same))

        # pct=0 → bar shows the stage as active (indeterminate), never moves
        # backward. detail still carries the live pair count for the log.
        on_progress(job_id, "extract", 0,
                    f"{pair_idx + 1}/{total_pairs} boundary pairs processed")

        update_extract_progress(
            work_dir, cp,
            total_boundaries=total_pairs,
            boundaries_processed=pair_idx + 1,
            keyframes=list(cp.extract.get("keyframes", [])),
            boundary_merges=boundary_merges,
        )

    # Emit keyframes — skip any already written to disk (phase-2 resume).
    timestamps = [g[-1].timestamp for g in merged]
    keyframe_paths: list[Path] = []

    for i, t in enumerate(timestamps):
        if StopQueue.is_stop(stop):
            update_extract_progress(
                work_dir, cp,
                total_boundaries=total_pairs,
                boundaries_processed=total_pairs,
                keyframes=[str(p) for p in keyframe_paths],
                boundary_merges=boundary_merges,
            )
            raise StopIteration(f"stopped during keyframe emit at {i}/{len(timestamps)}")

        out_png = work_dir / f"slide_{i:03d}_{t:.2f}s.png"
        if out_png.exists():
            keyframe_paths.append(out_png)
        else:
            try:
                extract_frame(video_path, t, out_png)
                keyframe_paths.append(out_png)
            except Exception:
                pass

        on_progress(job_id, "extract", 0, f"emitted {i + 1}/{len(timestamps)} slides")

    final_keyframes = [str(p) for p in keyframe_paths]
    update_extract_progress(
        work_dir, cp,
        total_boundaries=total_pairs,
        boundaries_processed=total_pairs,
        keyframes=final_keyframes,
        boundary_merges=boundary_merges,
    )
    mark_stage_done(work_dir, cp, "extract", next_stage="done")
    on_progress(job_id, "extract", 0, f"extracted {len(keyframe_paths)} slides")
    return keyframe_paths


def cleanup_work_dir(work_dir: Path) -> None:
    """Remove large/temporary artifacts once extraction is complete.

    Keeps: slide_*.png, pipeline_checkpoint.json, notes.md, and the source
    video (needed for notes generation). Removes: sampled frames (_samples/)
    and CNN feature store (_features.npz).
    """
    import shutil
    samples = work_dir / "_samples"
    if samples.exists():
        shutil.rmtree(samples, ignore_errors=True)
    (work_dir / "_features.npz").unlink(missing_ok=True)
