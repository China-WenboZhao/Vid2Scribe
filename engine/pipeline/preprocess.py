"""Preprocess stage: sample frames + ResNet-34 classify + CNN-cosine group.

Checkpoints every CHECKPOINT_EVERY frames during classification so
pause/resume works at frame granularity.
"""
from __future__ import annotations

import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

from .checkpoint import (
    load_checkpoint,
    mark_stage_done,
    update_preprocess_classify_done,
    update_preprocess_progress,
    update_preprocess_sampling_done,
)
from .feature_store import FeatureStore
from .stop_queue import StopQueue
from .video_utils import ffprobe_duration, frame_timestamp, sample_frames

CHECKPOINT_EVERY = 50
_KEEP_CLASSES = frozenset({"slide", "presenter_slide"})
_DEFAULT_CNN_DEDUP_THRESHOLD = 0.95


@dataclass
class _Frame:
    index: int
    timestamp: float
    path: Path
    cnn_feat: "object"  # numpy ndarray


def _add_vendor_to_path() -> None:
    repo_root = Path(__file__).parent.parent.parent
    for candidate in [
        repo_root / "vendor" / "video2slides",
        repo_root.parent / "video2slides",
    ]:
        if candidate.exists() and str(candidate) not in sys.path:
            sys.path.insert(0, str(candidate))
            return


def _ensure_classifier():
    """Load the ResNet-34 slide classifier (cached singleton)."""
    _add_vendor_to_path()
    from algorithms.lazy_ocr.extractor import _ensure_classifier_checkpoint, _get_classifier
    return _get_classifier()


def _classify_frames(
    frame_paths: list[Path],
    *,
    sample_seconds: float,
    stop: Optional[StopQueue] = None,
    on_progress: Optional[Callable] = None,
    on_checkpoint: Optional[Callable] = None,
    job_id: str = "",
    already_classified: int = 0,
) -> tuple[list[_Frame], list[str]]:
    """Classify frames with ResNet-34. Returns (kept_frames, class_labels).

    Checks stop after every frame. Saves checkpoint and reports progress every
    CHECKPOINT_EVERY frames. on_checkpoint(kept, processed_count) is called
    periodically to persist mid-classify state.
    already_classified: count of frames already done (for progress reporting).
    """
    import numpy as np
    from PIL import Image

    model = _ensure_classifier()
    _add_vendor_to_path()
    from lecture2notes.models.slide_classifier import inference as ln_inference

    kept: list[_Frame] = []
    classes: list[str] = []
    total = len(frame_paths)

    for i, p in enumerate(frame_paths):
        if StopQueue.is_stop(stop):
            raise StopIteration(
                f"stopped at frame {already_classified + i}/{already_classified + total}"
            )

        with Image.open(str(p)) as img:
            img = img.convert("RGB")
            class_name, _idx, _probs, feats = ln_inference.get_prediction(
                model, img, extract_features=True,
            )
        classes.append(class_name)
        if class_name in _KEEP_CLASSES:
            import numpy as _np
            kept.append(_Frame(
                index=already_classified + i,
                timestamp=frame_timestamp(already_classified + i, sample_seconds),
                path=p,
                cnn_feat=_np.asarray(feats, dtype=_np.float32).flatten(),
            ))

        done = already_classified + i + 1
        if (i + 1) % CHECKPOINT_EVERY == 0:
            total_known = already_classified + total
            # pct=0 → bar shows the stage as active (indeterminate), never moves
            # backward. detail still carries the live frame count for the log.
            if on_progress:
                on_progress(job_id, "preprocess", 0, f"{done}/{total_known} frames classified")
            if on_checkpoint:
                on_checkpoint(kept, done)

    return kept, classes


def _group_by_cnn_cosine(
    frames: list[_Frame],
    *,
    cnn_dedup_threshold: float = _DEFAULT_CNN_DEDUP_THRESHOLD,
) -> list[list[_Frame]]:
    """Group consecutive frames by CNN cosine similarity."""
    import numpy as np

    def cosine(a, b) -> float:
        na = float(np.linalg.norm(a))
        nb = float(np.linalg.norm(b))
        if na == 0.0 or nb == 0.0:
            return 0.0
        return float(np.dot(a, b) / (na * nb))

    if not frames:
        return []
    groups: list[list[_Frame]] = [[frames[0]]]
    for f in frames[1:]:
        if cosine(f.cnn_feat, groups[-1][-1].cnn_feat) >= cnn_dedup_threshold:
            groups[-1].append(f)
        else:
            groups.append([f])
    return groups


def run_preprocess(
    *,
    work_dir: Path,
    video_path: Path,
    job_id: str,
    on_stage: Callable[[str, str], None],
    on_progress: Callable[[str, str, int, str], None],
    stop: Optional[StopQueue] = None,
    sample_seconds: float = 1.0,
    cnn_dedup_threshold: float = _DEFAULT_CNN_DEDUP_THRESHOLD,
) -> list[list[_Frame]]:
    """Run preprocess stage. Returns CNN groups (list of list of _Frame).

    Resumes from checkpoint if partial classify results exist.
    """
    cp = load_checkpoint(work_dir, job_id=job_id, url="")

    if cp.preprocess["done"]:
        on_stage(job_id, "preprocess")
        return []  # caller uses checkpoint data directly for extract stage

    if StopQueue.is_stop(stop):
        raise StopIteration("stopped before preprocess")

    on_stage(job_id, "preprocess")

    # Step 1: sample frames — skip if already done
    samples_dir = work_dir / "_samples"
    samples_dir.mkdir(exist_ok=True)

    if cp.preprocess.get("sampling_done"):
        frame_paths = sorted(samples_dir.glob("sample_*.jpg"))
        n_sampled = len(frame_paths)
    else:
        frame_paths = sample_frames(video_path, sample_seconds, samples_dir)
        n_sampled = len(frame_paths)
        update_preprocess_sampling_done(work_dir, cp, total_frames=n_sampled)

    on_progress(job_id, "preprocess", 0, f"sampled {n_sampled} frames")

    if StopQueue.is_stop(stop):
        raise StopIteration("stopped after sampling")

    # Feature store persists per-frame CNN embeddings so resume groups identically.
    feature_store = FeatureStore(work_dir).load()

    def _rebuild_kept(indices, timestamps) -> list:
        """Reconstruct kept frames using persisted features (zeros only if absent)."""
        import numpy as np
        out = []
        for idx, ts in zip(indices, timestamps):
            if idx >= len(frame_paths):
                continue
            feat = feature_store.get(idx)
            if feat is None:
                feat = np.zeros(512, dtype=np.float32)
            out.append(_Frame(index=idx, timestamp=ts, path=frame_paths[idx], cnn_feat=feat))
        return out

    # Step 2: classify — skip entirely if already done, else resume from saved offset
    if cp.preprocess.get("classify_done"):
        all_kept = _rebuild_kept(
            cp.preprocess.get("kept_frame_indices", []),
            cp.preprocess.get("kept_frame_timestamps", []),
        )
    else:
        already_done = cp.preprocess.get("classified_frames", 0)

        def _mid_classify_checkpoint(current_kept: list, processed_count: int) -> None:
            for f in current_kept:
                feature_store.add(f.index, f.cnn_feat)
            feature_store.save()
            update_preprocess_progress(
                work_dir, cp,
                total_frames=n_sampled, sampled_frames=n_sampled,
                classified_frames=processed_count,
                kept_frames=len(current_kept), groups_formed=0,
                kept_frame_indices=[f.index for f in current_kept],
                kept_frame_timestamps=[f.timestamp for f in current_kept],
            )

        if already_done >= n_sampled and already_done > 0:
            # All frames were processed in a prior run that was stopped before classify_done
            # was saved (e.g. killed during grouping). Treat as classify complete.
            all_kept = _rebuild_kept(
                cp.preprocess.get("kept_frame_indices", []),
                cp.preprocess.get("kept_frame_timestamps", []),
            )
        elif 0 < already_done < n_sampled:
            kept_so_far = _rebuild_kept(
                cp.preprocess.get("kept_frame_indices", []),
                cp.preprocess.get("kept_frame_timestamps", []),
            )
            remaining = frame_paths[already_done:]
            new_kept, _ = _classify_frames(
                remaining,
                sample_seconds=sample_seconds,
                stop=stop,
                on_progress=on_progress,
                on_checkpoint=_mid_classify_checkpoint,
                job_id=job_id,
                already_classified=already_done,
            )
            all_kept = kept_so_far + new_kept
        else:
            all_kept, _ = _classify_frames(
                frame_paths,
                sample_seconds=sample_seconds,
                stop=stop,
                on_progress=on_progress,
                on_checkpoint=_mid_classify_checkpoint,
                job_id=job_id,
            )

        if StopQueue.is_stop(stop):
            for f in all_kept:
                feature_store.add(f.index, f.cnn_feat)
            feature_store.save()
            update_preprocess_progress(
                work_dir, cp,
                total_frames=n_sampled, sampled_frames=n_sampled,
                classified_frames=n_sampled,
                kept_frames=len(all_kept), groups_formed=0,
                kept_frame_indices=[f.index for f in all_kept],
                kept_frame_timestamps=[f.timestamp for f in all_kept],
            )
            raise StopIteration("stopped during classification")

        # Checkpoint 2: classify complete — persist all features, then save before grouping
        for f in all_kept:
            feature_store.add(f.index, f.cnn_feat)
        feature_store.save()
        update_preprocess_classify_done(
            work_dir, cp,
            classified_frames=n_sampled,
            kept_frames=len(all_kept),
            kept_frame_indices=[f.index for f in all_kept],
            kept_frame_timestamps=[f.timestamp for f in all_kept],
        )

    # Step 3: CNN-cosine grouping (in-memory, fast)
    groups = _group_by_cnn_cosine(all_kept, cnn_dedup_threshold=cnn_dedup_threshold)
    n_groups = len(groups)

    on_progress(job_id, "preprocess", 0,
                f"formed {n_groups} groups from {len(all_kept)} slide frames")

    update_preprocess_progress(
        work_dir, cp,
        total_frames=n_sampled, sampled_frames=n_sampled,
        classified_frames=n_sampled, kept_frames=len(all_kept), groups_formed=n_groups,
        kept_frame_indices=[f.index for f in all_kept],
        kept_frame_timestamps=[f.timestamp for f in all_kept],
        groups=[[f.index for f in g] for g in groups],
    )
    mark_stage_done(work_dir, cp, "preprocess", next_stage="extract")
    on_progress(job_id, "preprocess", 0, "preprocess complete")
    return groups
