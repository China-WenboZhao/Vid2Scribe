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
