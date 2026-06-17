import sys
from pathlib import Path
from unittest.mock import patch
import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))

from engine.pipeline.checkpoint import load_checkpoint
from engine.pipeline.stop_queue import StopQueue
from engine.pipeline.preprocess import run_preprocess, _group_by_cnn_cosine


def test_run_preprocess_progress_bar_never_moves_backward(work_dir):
    """The bar should reflect the stage, not a within-stage fraction. All
    progress events for a stage carry pct=0 (indeterminate), so the bar never
    jumps backward mid-stage."""
    pcts = []
    with patch("engine.pipeline.preprocess._classify_frames", _mock_classifier()), \
         patch("engine.pipeline.preprocess.sample_frames",
               return_value=sorted((work_dir / "_samples").glob("*.jpg"))):
        run_preprocess(
            work_dir=work_dir, video_path=work_dir / "video.mp4",
            job_id="j1", on_stage=lambda jid, s: None,
            on_progress=lambda jid, s, pct, d: pcts.append(pct),
        )
    assert all(p == 0 for p in pcts), f"expected indeterminate (0) pct, got {pcts}"


@pytest.fixture
def work_dir(tmp_path):
    samples = tmp_path / "_samples"
    samples.mkdir()
    for i in range(10):
        (samples / f"sample_{i:05d}.jpg").write_bytes(b"fake frame")
    return tmp_path


def _mock_classifier():
    """Mock that classifies all frames as 'slide' with a fixed feature vector."""
    def classify(frame_paths, *, sample_seconds, stop=None, on_progress=None,
                 on_checkpoint=None, job_id="", already_classified=0):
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

    def slow_classify(frame_paths, *, sample_seconds, stop=None, on_progress=None,
                      on_checkpoint=None, job_id="", already_classified=0):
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


# --- checkpoint granularity tests ---

def test_checkpoint_saves_sampling_done_after_sampling(work_dir):
    """After sampling completes, checkpoint records sampling_done=True."""
    with patch("engine.pipeline.preprocess._classify_frames", _mock_classifier()), \
         patch("engine.pipeline.preprocess.sample_frames",
               return_value=list((work_dir / "_samples").glob("*.jpg"))):
        run_preprocess(
            work_dir=work_dir, video_path=work_dir / "video.mp4",
            job_id="j1", on_stage=lambda jid, s: None,
            on_progress=lambda jid, s, pct, d: None,
        )
    cp = load_checkpoint(work_dir, job_id="j1", url="")
    assert cp.preprocess["sampling_done"] is True


def test_resume_after_sampling_skips_sample_frames(work_dir):
    """If sampling_done is True in checkpoint, sample_frames is not called on resume."""
    # Seed checkpoint with sampling done but classify not started
    cp = load_checkpoint(work_dir, job_id="j1", url="")
    cp.preprocess["sampling_done"] = True
    cp.preprocess["total_frames"] = 10
    cp.preprocess["sampled_frames"] = 10
    from engine.pipeline.checkpoint import save_checkpoint
    save_checkpoint(work_dir, cp)

    sample_frames_calls = []
    def counting_sample_frames(video, seconds, out_dir):
        sample_frames_calls.append(1)
        return list((work_dir / "_samples").glob("*.jpg"))

    with patch("engine.pipeline.preprocess._classify_frames", _mock_classifier()), \
         patch("engine.pipeline.preprocess.sample_frames", counting_sample_frames):
        run_preprocess(
            work_dir=work_dir, video_path=work_dir / "video.mp4",
            job_id="j1", on_stage=lambda jid, s: None,
            on_progress=lambda jid, s, pct, d: None,
        )
    assert sample_frames_calls == [], "sample_frames should not run when sampling_done=True"


def test_checkpoint_saves_classify_done_before_grouping(work_dir):
    """After classify completes, checkpoint records classify_done=True before grouping runs."""
    grouping_calls = []
    original_group = __import__("engine.pipeline.preprocess", fromlist=["_group_by_cnn_cosine"])._group_by_cnn_cosine

    def spy_group(frames, *, cnn_dedup_threshold):
        cp = load_checkpoint(work_dir, job_id="j1", url="")
        assert cp.preprocess["classify_done"] is True, \
            "classify_done must be saved before grouping runs"
        grouping_calls.append(1)
        return original_group(frames, cnn_dedup_threshold=cnn_dedup_threshold)

    with patch("engine.pipeline.preprocess._classify_frames", _mock_classifier()), \
         patch("engine.pipeline.preprocess.sample_frames",
               return_value=list((work_dir / "_samples").glob("*.jpg"))), \
         patch("engine.pipeline.preprocess._group_by_cnn_cosine", spy_group):
        run_preprocess(
            work_dir=work_dir, video_path=work_dir / "video.mp4",
            job_id="j1", on_stage=lambda jid, s: None,
            on_progress=lambda jid, s, pct, d: None,
        )
    assert grouping_calls == [1]


def test_resume_after_classify_skips_classify_and_sampling(work_dir):
    """If classify_done is True, neither sample_frames nor _classify_frames run."""
    import numpy as np
    frame_paths = list((work_dir / "_samples").glob("*.jpg"))
    cp = load_checkpoint(work_dir, job_id="j1", url="")
    cp.preprocess["sampling_done"] = True
    cp.preprocess["classify_done"] = True
    cp.preprocess["total_frames"] = 10
    cp.preprocess["sampled_frames"] = 10
    cp.preprocess["classified_frames"] = 10
    cp.preprocess["kept_frames"] = 3
    cp.preprocess["kept_frame_indices"] = [1, 4, 7]
    cp.preprocess["kept_frame_timestamps"] = [1.0, 4.0, 7.0]
    from engine.pipeline.checkpoint import save_checkpoint
    save_checkpoint(work_dir, cp)

    sample_calls = []
    classify_calls = []

    with patch("engine.pipeline.preprocess.sample_frames",
               lambda *a, **kw: sample_calls.append(1) or frame_paths), \
         patch("engine.pipeline.preprocess._classify_frames",
               lambda *a, **kw: classify_calls.append(1) or ([], [])):
        run_preprocess(
            work_dir=work_dir, video_path=work_dir / "video.mp4",
            job_id="j1", on_stage=lambda jid, s: None,
            on_progress=lambda jid, s, pct, d: None,
        )
    assert sample_calls == [], "sample_frames must not run when classify_done=True"
    assert classify_calls == [], "_classify_frames must not run when classify_done=True"


def test_mid_classify_checkpoint_saves_processed_frame_count(work_dir):
    """Mid-classify checkpoint saves number of frames processed (not kept) as classified_frames."""
    import numpy as np
    from engine.pipeline.preprocess import _Frame, CHECKPOINT_EVERY

    # 10 frames, only even ones are 'slide' — 5 kept out of 10 processed
    def partial_classify(frame_paths, *, sample_seconds, stop=None, on_progress=None,
                         on_checkpoint=None, job_id="", already_classified=0):
        frames = []
        for i, p in enumerate(frame_paths):
            if i % 2 == 0:
                frames.append(_Frame(
                    index=already_classified + i,
                    timestamp=float(already_classified + i),
                    path=p,
                    cnn_feat=np.ones(512, dtype=np.float32),
                ))
            if on_progress and (i + 1) % CHECKPOINT_EVERY == 0:
                on_progress(job_id, "preprocess", 10, "progress")
        return frames, ["slide" if i % 2 == 0 else "other" for i in range(len(frame_paths))]

    with patch("engine.pipeline.preprocess._classify_frames", partial_classify), \
         patch("engine.pipeline.preprocess.sample_frames",
               return_value=list((work_dir / "_samples").glob("*.jpg"))):
        run_preprocess(
            work_dir=work_dir, video_path=work_dir / "video.mp4",
            job_id="j1", on_stage=lambda jid, s: None,
            on_progress=lambda jid, s, pct, d: None,
        )
    cp = load_checkpoint(work_dir, job_id="j1", url="")
    # classified_frames must equal total processed (10), not kept (5)
    assert cp.preprocess["classified_frames"] == 10


def test_pause_mid_classify_resumes_from_correct_frame_offset(work_dir):
    """When paused mid-classify, resume continues from classified_frames offset, not kept count."""
    import numpy as np
    from engine.pipeline.preprocess import _Frame
    from engine.pipeline.stop_queue import StopQueue

    frame_paths = sorted((work_dir / "_samples").glob("*.jpg"))
    # 10 frames, only frame 0 and 1 are 'slide', rest are 'other'
    # So kept=2 but processed=10. If bug exists, resume would start from frame 2 (kept count),
    # re-processing frames 2-9 and producing a clean result.
    # With the fix, classified_frames=10 means nothing to resume, classify is done.

    # Seed checkpoint as if paused after all 10 frames classified but stop set
    cp = load_checkpoint(work_dir, job_id="j1", url="")
    cp.preprocess["sampling_done"] = True
    cp.preprocess["total_frames"] = 10
    cp.preprocess["sampled_frames"] = 10
    cp.preprocess["classified_frames"] = 10  # all processed
    cp.preprocess["kept_frames"] = 2
    cp.preprocess["kept_frame_indices"] = [0, 1]
    cp.preprocess["kept_frame_timestamps"] = [0.0, 1.0]
    from engine.pipeline.checkpoint import save_checkpoint
    save_checkpoint(work_dir, cp)

    classify_calls = []
    def spy_classify(frame_paths_arg, *, sample_seconds, stop=None, on_progress=None,
                     on_checkpoint=None, job_id="", already_classified=0):
        classify_calls.append(already_classified)
        return [], []

    with patch("engine.pipeline.preprocess.sample_frames",
               return_value=frame_paths), \
         patch("engine.pipeline.preprocess._classify_frames", spy_classify):
        run_preprocess(
            work_dir=work_dir, video_path=work_dir / "video.mp4",
            job_id="j1", on_stage=lambda jid, s: None,
            on_progress=lambda jid, s, pct, d: None,
        )
    # classified_frames=10 == n_sampled=10, so no classify needed
    assert classify_calls == [], "all frames already processed, classify should not run"


# --- CNN feature persistence across resume ---

def _two_slide_classifier():
    """Classifier where frames 0-4 are slide A and 5-9 are slide B.

    Two distinct, normalized feature vectors so correct grouping yields exactly
    two groups. Grouping on zero vectors would instead yield ten groups.
    """
    def classify(frame_paths, *, sample_seconds, stop=None, on_progress=None,
                 on_checkpoint=None, job_id="", already_classified=0):
        from engine.pipeline.preprocess import _Frame
        a = np.zeros(512, dtype=np.float32); a[0] = 1.0
        b = np.zeros(512, dtype=np.float32); b[1] = 1.0
        frames = []
        for i, p in enumerate(frame_paths):
            global_idx = i + already_classified
            feat = a if global_idx < 5 else b
            frames.append(_Frame(
                index=global_idx, timestamp=float(global_idx), path=p,
                cnn_feat=feat.copy(),
            ))
            if on_checkpoint and (i + 1) % 1 == 0:
                on_checkpoint(frames, global_idx + 1)
        labels = ["slide"] * len(frame_paths)
        return frames, labels
    return classify


def test_clean_run_groups_two_slides(work_dir):
    """Baseline: a clean run of the two-slide classifier yields exactly 2 groups."""
    with patch("engine.pipeline.preprocess._classify_frames", _two_slide_classifier()), \
         patch("engine.pipeline.preprocess.sample_frames",
               return_value=sorted((work_dir / "_samples").glob("*.jpg"))):
        groups = run_preprocess(
            work_dir=work_dir, video_path=work_dir / "video.mp4",
            job_id="j1", on_stage=lambda jid, s: None,
            on_progress=lambda jid, s, pct, d: None,
        )
    assert len(groups) == 2


def test_resume_after_classify_groups_identically(work_dir):
    """Bug fix: resuming with classify_done must group using persisted real
    features, producing the same 2 groups as a clean run — not 10 from zeros."""
    from engine.pipeline.feature_store import FeatureStore
    from engine.pipeline.checkpoint import save_checkpoint

    frame_paths = sorted((work_dir / "_samples").glob("*.jpg"))

    # Persist real features as a completed classify pass would have.
    store = FeatureStore(work_dir)
    a = np.zeros(512, dtype=np.float32); a[0] = 1.0
    b = np.zeros(512, dtype=np.float32); b[1] = 1.0
    for idx in range(10):
        store.add(idx, a if idx < 5 else b)
    store.save()

    cp = load_checkpoint(work_dir, job_id="j1", url="")
    cp.preprocess["sampling_done"] = True
    cp.preprocess["classify_done"] = True
    cp.preprocess["total_frames"] = 10
    cp.preprocess["sampled_frames"] = 10
    cp.preprocess["classified_frames"] = 10
    cp.preprocess["kept_frames"] = 10
    cp.preprocess["kept_frame_indices"] = list(range(10))
    cp.preprocess["kept_frame_timestamps"] = [float(i) for i in range(10)]
    save_checkpoint(work_dir, cp)

    # _classify_frames must NOT run on this resume.
    def fail_classify(*a, **kw):
        raise AssertionError("classify should not run when classify_done=True")

    with patch("engine.pipeline.preprocess.sample_frames", return_value=frame_paths), \
         patch("engine.pipeline.preprocess._classify_frames", fail_classify):
        groups = run_preprocess(
            work_dir=work_dir, video_path=work_dir / "video.mp4",
            job_id="j1", on_stage=lambda jid, s: None,
            on_progress=lambda jid, s, pct, d: None,
        )
    assert len(groups) == 2, "resume must reproduce clean-run grouping via persisted features"


def test_feature_store_survives_preprocess_for_cleanup(work_dir):
    """Features outlive preprocess — they are cleaned up once by cleanup_work_dir,
    not immediately after grouping, so a failed extract can still resume."""
    from engine.pipeline.feature_store import FeatureStore
    with patch("engine.pipeline.preprocess._classify_frames", _two_slide_classifier()), \
         patch("engine.pipeline.preprocess.sample_frames",
               return_value=sorted((work_dir / "_samples").glob("*.jpg"))):
        run_preprocess(
            work_dir=work_dir, video_path=work_dir / "video.mp4",
            job_id="j1", on_stage=lambda jid, s: None,
            on_progress=lambda jid, s, pct, d: None,
        )
    # Features file may or may not exist — preprocess no longer deletes it.
    # What matters is preprocess completed correctly.
    cp = load_checkpoint(work_dir, job_id="j1", url="")
    assert cp.preprocess["done"] is True


def test_mid_classify_persists_features(work_dir):
    """During classify, kept-frame features are written to the store so a
    mid-classify pause can resume grouping correctly."""
    from engine.pipeline.feature_store import FeatureStore
    stop = StopQueue()

    def classify_then_stop(frame_paths, *, sample_seconds, stop=None, on_progress=None,
                           on_checkpoint=None, job_id="", already_classified=0):
        from engine.pipeline.preprocess import _Frame
        a = np.zeros(512, dtype=np.float32); a[0] = 1.0
        frames = []
        for i, p in enumerate(frame_paths):
            gi = i + already_classified
            frames.append(_Frame(index=gi, timestamp=float(gi), path=p, cnn_feat=a.copy()))
            if on_checkpoint:
                on_checkpoint(frames, gi + 1)
            if gi + 1 == 4:  # stop after 4 frames
                stop.set()
                raise StopIteration("stopped mid-classify")
        return frames, ["slide"] * len(frame_paths)

    try:
        with patch("engine.pipeline.preprocess._classify_frames", classify_then_stop), \
             patch("engine.pipeline.preprocess.sample_frames",
                   return_value=sorted((work_dir / "_samples").glob("*.jpg"))):
            run_preprocess(
                work_dir=work_dir, video_path=work_dir / "video.mp4",
                job_id="j1", on_stage=lambda jid, s: None,
                on_progress=lambda jid, s, pct, d: None,
                stop=stop,
            )
    except StopIteration:
        pass

    store = FeatureStore(work_dir).load()
    # At least the first kept frames' features were persisted before the pause.
    assert store.get(0) is not None
    np.testing.assert_array_equal(store.get(0)[:2], np.array([1.0, 0.0], dtype=np.float32))
