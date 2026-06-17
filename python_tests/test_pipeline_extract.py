import sys
from pathlib import Path
from unittest.mock import patch
import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))

from engine.pipeline.checkpoint import load_checkpoint
from engine.pipeline.stop_queue import StopQueue
from engine.pipeline.extract import run_extract, _belongs_to_same_slide


@pytest.fixture
def work_dir(tmp_path):
    samples = tmp_path / "_samples"
    samples.mkdir()
    for i in range(6):
        (samples / f"sample_{i:05d}.jpg").write_bytes(b"fake")
    return tmp_path


def _make_fake_groups(work_dir, n_groups=3):
    samples = work_dir / "_samples"
    from engine.pipeline.preprocess import _Frame
    groups = []
    for g in range(n_groups):
        group_frames = []
        for f in range(2):
            idx = g * 2 + f
            p = samples / f"sample_{idx:05d}.jpg"
            if not p.exists():
                p.write_bytes(b"fake")
            frame = _Frame.__new__(_Frame)
            frame.index = idx
            frame.timestamp = float(idx)
            frame.path = p
            frame.cnn_feat = np.zeros(1, dtype=np.float32)
            group_frames.append(frame)
        groups.append(group_frames)
    return groups


def test_run_extract_emits_stage_event(work_dir):
    stages = []
    groups = _make_fake_groups(work_dir)
    with patch("engine.pipeline.extract._ocr_tokens", return_value=set()), \
         patch("engine.pipeline.extract._phash_bits", return_value=[0] * 1024), \
         patch("engine.pipeline.extract.extract_frame"):
        run_extract(
            work_dir=work_dir, video_path=work_dir / "video.mp4",
            job_id="j1", groups=groups,
            on_stage=lambda jid, s: stages.append(s),
            on_progress=lambda jid, s, pct, d: None,
        )
    assert "extract" in stages


def test_run_extract_writes_checkpoint(work_dir):
    groups = _make_fake_groups(work_dir)
    with patch("engine.pipeline.extract._ocr_tokens", return_value=set()), \
         patch("engine.pipeline.extract._phash_bits", return_value=[0] * 1024), \
         patch("engine.pipeline.extract.extract_frame"):
        run_extract(
            work_dir=work_dir, video_path=work_dir / "video.mp4",
            job_id="j1", groups=groups,
            on_stage=lambda jid, s: None,
            on_progress=lambda jid, s, pct, d: None,
        )
    cp = load_checkpoint(work_dir, job_id="j1", url="")
    assert cp.extract["done"] is True


def test_run_extract_stops_on_stop_event(work_dir):
    stop = StopQueue()
    groups = _make_fake_groups(work_dir, n_groups=10)
    pair_count = [0]

    def mock_ocr(path, *, confidence_min=0.7):
        pair_count[0] += 1
        if pair_count[0] >= 3:
            stop.set()
        return set()

    try:
        with patch("engine.pipeline.extract._ocr_tokens", mock_ocr), \
             patch("engine.pipeline.extract._phash_bits", return_value=[0] * 1024), \
             patch("engine.pipeline.extract.extract_frame"):
            run_extract(
                work_dir=work_dir, video_path=work_dir / "video.mp4",
                job_id="j1", groups=groups,
                on_stage=lambda jid, s: None,
                on_progress=lambda jid, s, pct, d: None,
                stop=stop,
            )
    except StopIteration:
        pass
    assert stop.is_set()


def test_belongs_to_same_slide_merges_identical():
    assert _belongs_to_same_slide(
        tokens_a={"hello", "world"}, phash_a=[0] * 1024,
        tokens_b={"hello", "world"}, phash_b=[0] * 1024,
        phash_threshold=0.85, text_contain_threshold=0.80,
    ) is True


# --- resume correctness tests ---

def _fake_extract_frame(video, t, out):
    """Mock that actually writes the keyframe file so phase-2 resume can detect it."""
    Path(out).write_bytes(b"png")


def test_resume_preserves_merge_decisions(work_dir):
    """Bug A: on resume, already-processed boundaries must keep their merge/split
    decision, not be blindly treated as splits."""
    groups = _make_fake_groups(work_dir, n_groups=4)  # A,B,C,D — all 'same slide'

    # Seed checkpoint: pair 0 was processed and decided MERGE (same slide).
    cp = load_checkpoint(work_dir, job_id="j1", url="")
    cp.extract["boundary_merges"] = [True]
    cp.extract["boundaries_processed"] = 1
    cp.stage = "extract"
    from engine.pipeline.checkpoint import save_checkpoint
    save_checkpoint(work_dir, cp)

    with patch("engine.pipeline.extract._ocr_tokens", return_value=set()), \
         patch("engine.pipeline.extract._phash_bits", return_value=[0] * 1024), \
         patch("engine.pipeline.extract._belongs_to_same_slide", return_value=True), \
         patch("engine.pipeline.extract.extract_frame", _fake_extract_frame):
        keyframes = run_extract(
            work_dir=work_dir, video_path=work_dir / "video.mp4",
            job_id="j1", groups=groups,
            on_stage=lambda jid, s: None,
            on_progress=lambda jid, s, pct, d: None,
        )
    # All four groups are the same slide → exactly one keyframe.
    # Old (buggy) code splits pair 0 on resume → 2 keyframes.
    assert len(keyframes) == 1


def test_resume_reconstructs_groups_from_checkpoint(work_dir):
    """When preprocess is already done, the orchestrator passes groups=[].
    Extract must rebuild groups from the preprocess checkpoint."""
    real_groups = _make_fake_groups(work_dir, n_groups=3)

    # Persist preprocess group data the way run_preprocess does.
    cp = load_checkpoint(work_dir, job_id="j1", url="")
    cp.preprocess["done"] = True
    cp.preprocess["groups"] = [[f.index for f in g] for g in real_groups]
    cp.preprocess["kept_frame_indices"] = [f.index for g in real_groups for f in g]
    cp.preprocess["kept_frame_timestamps"] = [f.timestamp for g in real_groups for f in g]
    cp.stage = "extract"
    from engine.pipeline.checkpoint import save_checkpoint
    save_checkpoint(work_dir, cp)

    with patch("engine.pipeline.extract._ocr_tokens", return_value=set()), \
         patch("engine.pipeline.extract._phash_bits", return_value=[0] * 1024), \
         patch("engine.pipeline.extract._belongs_to_same_slide", return_value=False), \
         patch("engine.pipeline.extract.extract_frame", _fake_extract_frame):
        keyframes = run_extract(
            work_dir=work_dir, video_path=work_dir / "video.mp4",
            job_id="j1", groups=[],  # caller has no groups on resume
            on_stage=lambda jid, s: None,
            on_progress=lambda jid, s, pct, d: None,
        )
    # 3 distinct groups, none merge → 3 keyframes.
    assert len(keyframes) == 3


def test_phase2_skips_already_emitted_keyframes(work_dir):
    """Bug B: keyframes already written to disk must not be re-extracted on resume."""
    groups = _make_fake_groups(work_dir, n_groups=3)

    # Pre-create the first slide's PNG as if it was emitted before a pause.
    # Timestamps: groups are [0,1],[2,3],[4,5] → merged group last-frame timestamps
    # with no merge = 1.0, 3.0, 5.0. First slide file:
    (work_dir / "slide_000_1.00s.png").write_bytes(b"png")

    emit_calls = []

    def counting_extract_frame(video, t, out):
        emit_calls.append(t)
        Path(out).write_bytes(b"png")

    with patch("engine.pipeline.extract._ocr_tokens", return_value=set()), \
         patch("engine.pipeline.extract._phash_bits", return_value=[0] * 1024), \
         patch("engine.pipeline.extract._belongs_to_same_slide", return_value=False), \
         patch("engine.pipeline.extract.extract_frame", counting_extract_frame):
        keyframes = run_extract(
            work_dir=work_dir, video_path=work_dir / "video.mp4",
            job_id="j1", groups=groups,
            on_stage=lambda jid, s: None,
            on_progress=lambda jid, s, pct, d: None,
        )
    assert len(keyframes) == 3
    assert 1.0 not in emit_calls, "already-emitted slide should be skipped"
    assert 3.0 in emit_calls and 5.0 in emit_calls


def test_full_run_persists_boundary_merges(work_dir):
    """A completed run records its per-boundary merge decisions for safe resume."""
    groups = _make_fake_groups(work_dir, n_groups=3)
    with patch("engine.pipeline.extract._ocr_tokens", return_value=set()), \
         patch("engine.pipeline.extract._phash_bits", return_value=[0] * 1024), \
         patch("engine.pipeline.extract._belongs_to_same_slide", return_value=False), \
         patch("engine.pipeline.extract.extract_frame", _fake_extract_frame):
        run_extract(
            work_dir=work_dir, video_path=work_dir / "video.mp4",
            job_id="j1", groups=groups,
            on_stage=lambda jid, s: None,
            on_progress=lambda jid, s, pct, d: None,
        )
    cp = load_checkpoint(work_dir, job_id="j1", url="")
    assert cp.extract["boundary_merges"] == [False, False]
