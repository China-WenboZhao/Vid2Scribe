import sys
from pathlib import Path
from unittest.mock import patch
import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))

from engine.pipeline.checkpoint import load_checkpoint
from engine.pipeline.stop_queue import StopQueue
from engine.pipeline.preprocess import run_preprocess, _group_by_cnn_cosine


@pytest.fixture
def work_dir(tmp_path):
    samples = tmp_path / "_samples"
    samples.mkdir()
    for i in range(10):
        (samples / f"sample_{i:05d}.jpg").write_bytes(b"fake frame")
    return tmp_path


def _mock_classifier():
    """Mock that classifies all frames as 'slide' with a fixed feature vector."""
    def classify(frame_paths, *, sample_seconds, stop=None, on_progress=None, job_id="", already_classified=0):
        from engine.pipeline.preprocess import _Frame
        frames = []
        for i, p in enumerate(frame_paths):
            frames.append(_Frame(
                index=i + already_classified,
                timestamp=float(i + already_classified),
                path=p,
                cnn_feat=np.ones(512, dtype=np.float32) / np.sqrt(512),
            ))
        return frames, ["slide"] * len(frame_paths)
    return classify


def test_run_preprocess_emits_stage_event(work_dir):
    stages = []
    with patch("engine.pipeline.preprocess._classify_frames", _mock_classifier()), \
         patch("engine.pipeline.preprocess.sample_frames",
               return_value=list((work_dir / "_samples").glob("*.jpg"))), \
         patch("engine.pipeline.preprocess.ffprobe_duration", return_value=10.0):
        run_preprocess(
            work_dir=work_dir, video_path=work_dir / "video.mp4",
            job_id="j1", on_stage=lambda jid, s: stages.append(s),
            on_progress=lambda jid, s, pct, d: None,
        )
    assert "preprocess" in stages


def test_run_preprocess_writes_checkpoint(work_dir):
    with patch("engine.pipeline.preprocess._classify_frames", _mock_classifier()), \
         patch("engine.pipeline.preprocess.sample_frames",
               return_value=list((work_dir / "_samples").glob("*.jpg"))), \
         patch("engine.pipeline.preprocess.ffprobe_duration", return_value=10.0):
        run_preprocess(
            work_dir=work_dir, video_path=work_dir / "video.mp4",
            job_id="j1", on_stage=lambda jid, s: None,
            on_progress=lambda jid, s, pct, d: None,
        )
    cp = load_checkpoint(work_dir, job_id="j1", url="")
    assert cp.preprocess["done"] is True
    assert cp.preprocess["sampled_frames"] == 10


def test_run_preprocess_stops_on_stop_event(work_dir):
    stop = StopQueue()

    def slow_classify(frame_paths, *, sample_seconds, stop=None, on_progress=None, job_id="", already_classified=0):
        from engine.pipeline.preprocess import _Frame
        stop.set()  # set stop immediately
        frames = []
        for i, p in enumerate(frame_paths):
            frames.append(_Frame(
                index=i, timestamp=float(i), path=p,
                cnn_feat=np.zeros(1, dtype=np.float32)
            ))
        return frames, ["slide"] * len(frame_paths)

    try:
        with patch("engine.pipeline.preprocess._classify_frames", slow_classify), \
             patch("engine.pipeline.preprocess.sample_frames",
                   return_value=list((work_dir / "_samples").glob("*.jpg"))), \
             patch("engine.pipeline.preprocess.ffprobe_duration", return_value=10.0):
            run_preprocess(
                work_dir=work_dir, video_path=work_dir / "video.mp4",
                job_id="j1", on_stage=lambda jid, s: None,
                on_progress=lambda jid, s, pct, d: None,
                stop=stop,
            )
    except StopIteration:
        pass
    assert stop.is_set()


def test_group_by_cnn_cosine_groups_similar_frames():
    feat = np.ones(512, dtype=np.float32)
    feat /= np.linalg.norm(feat)

    from engine.pipeline.preprocess import _Frame
    frames = []
    for i in range(5):
        f = _Frame.__new__(_Frame)
        f.index = i
        f.timestamp = float(i)
        f.path = Path(f"/fake/{i}.jpg")
        f.cnn_feat = feat.copy()
        frames.append(f)

    groups = _group_by_cnn_cosine(frames, cnn_dedup_threshold=0.95)
    assert len(groups) == 1
    assert len(groups[0]) == 5
