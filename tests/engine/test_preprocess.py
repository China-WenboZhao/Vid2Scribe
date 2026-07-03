"""Tests for engine/pipeline/preprocess.py — frame classification and CNN-cosine grouping."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from unittest.mock import MagicMock, patch

import numpy as np
import pytest

from engine.pipeline.preprocess import (
    CHECKPOINT_EVERY,
    _Frame,
    _group_by_cnn_cosine,
)
from engine.pipeline.stop_queue import StopQueue


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_frame(index: int, feat: np.ndarray, timestamp: float = 0.0) -> _Frame:
    """Create a _Frame with the given index and CNN feature vector."""
    return _Frame(
        index=index,
        timestamp=timestamp,
        path=Path(f"/tmp/frame_{index:04d}.jpg"),
        cnn_feat=feat,
    )


# ---------------------------------------------------------------------------
# Tests for _group_by_cnn_cosine
# ---------------------------------------------------------------------------

class TestGroupByCnnCosine:
    def test_group_by_cnn_cosine_empty(self):
        """Empty input returns an empty list."""
        assert _group_by_cnn_cosine([]) == []

    def test_group_by_cnn_cosine_single_frame(self):
        """A single frame returns a list containing one group with that frame."""
        frame = _make_frame(0, np.array([1.0, 0.0, 0.0]))
        result = _group_by_cnn_cosine([frame])
        assert len(result) == 1
        assert result[0] == [frame]

    def test_group_by_cnn_cosine_splits_dissimilar(self):
        """Two frames with orthogonal feature vectors produce two separate groups."""
        f1 = _make_frame(0, np.array([1.0, 0.0, 0.0]))
        f2 = _make_frame(1, np.array([0.0, 1.0, 0.0]))
        # cosine similarity = 0 which is < 0.95 threshold
        result = _group_by_cnn_cosine([f1, f2])
        assert len(result) == 2
        assert result[0] == [f1]
        assert result[1] == [f2]

    def test_group_by_cnn_cosine_merges_similar(self):
        """Two frames with identical feature vectors are merged into one group."""
        feat = np.array([1.0, 2.0, 3.0])
        f1 = _make_frame(0, feat.copy())
        f2 = _make_frame(1, feat.copy())
        # cosine similarity = 1.0 which is >= 0.95 threshold
        result = _group_by_cnn_cosine([f1, f2])
        assert len(result) == 1
        assert result[0] == [f1, f2]

    def test_group_by_cnn_cosine_mixed(self):
        """Sequence of similar-similar-different-similar produces correct grouping.

        Frames: A A B B  (A and B are orthogonal)
        Expected groups: [A, A], [B, B]
        """
        feat_a = np.array([1.0, 0.0, 0.0, 0.0])
        feat_b = np.array([0.0, 0.0, 1.0, 0.0])

        frames = [
            _make_frame(0, feat_a.copy()),
            _make_frame(1, feat_a.copy()),
            _make_frame(2, feat_b.copy()),
            _make_frame(3, feat_b.copy()),
        ]

        result = _group_by_cnn_cosine(frames)
        assert len(result) == 2
        assert len(result[0]) == 2
        assert result[0][0].index == 0
        assert result[0][1].index == 1
        assert len(result[1]) == 2
        assert result[1][0].index == 2
        assert result[1][1].index == 3

    def test_group_by_cnn_cosine_zero_vector(self):
        """A frame with a zero feature vector always starts a new group (cosine=0)."""
        feat_nonzero = np.array([1.0, 2.0, 3.0])
        feat_zero = np.zeros(3)

        f1 = _make_frame(0, feat_nonzero)
        f2 = _make_frame(1, feat_zero)

        result = _group_by_cnn_cosine([f1, f2])
        assert len(result) == 2
        assert result[0] == [f1]
        assert result[1] == [f2]

    def test_group_by_cnn_cosine_custom_threshold(self):
        """Custom threshold affects grouping behavior."""
        # Two vectors with cosine similarity ~0.8
        feat_a = np.array([1.0, 0.5, 0.0])
        feat_b = np.array([1.0, 0.0, 0.0])

        f1 = _make_frame(0, feat_a)
        f2 = _make_frame(1, feat_b)

        # With high threshold (default 0.95), these should split
        result_high = _group_by_cnn_cosine([f1, f2], cnn_dedup_threshold=0.95)
        assert len(result_high) == 2

        # With low threshold (0.5), they should merge
        result_low = _group_by_cnn_cosine([f1, f2], cnn_dedup_threshold=0.5)
        assert len(result_low) == 1


# ---------------------------------------------------------------------------
# Tests for _classify_frames
# ---------------------------------------------------------------------------

class TestClassifyFrames:
    """Tests for _classify_frames — require mocking model + inference."""

    def _make_frame_paths(self, tmp_path: Path, n: int) -> list[Path]:
        """Create dummy frame files and return their paths."""
        paths = []
        for i in range(n):
            p = tmp_path / f"sample_{i:04d}.jpg"
            p.write_bytes(b"fake-image-data")
            paths.append(p)
        return paths

    @patch("engine.slide_classifier.model.get_model")
    @patch("engine.slide_classifier.inference.get_prediction")
    @patch("PIL.Image.open")
    def test_classify_frames_keeps_slides(
        self, mock_pil_open, mock_get_prediction, mock_get_model, tmp_path
    ):
        """Frames classified as 'slide' are kept."""
        from engine.pipeline.preprocess import _classify_frames

        mock_get_model.return_value = MagicMock()

        # Mock PIL Image.open as a context manager
        mock_img = MagicMock()
        mock_img.convert.return_value = mock_img
        mock_pil_open.return_value.__enter__ = MagicMock(return_value=mock_img)
        mock_pil_open.return_value.__exit__ = MagicMock(return_value=False)

        features = np.random.randn(1024).astype(np.float32)
        mock_get_prediction.return_value = ("slide", 0, [0.9, 0.1], features)

        paths = self._make_frame_paths(tmp_path, 3)
        kept, labels = _classify_frames(paths, sample_seconds=1.0)

        assert len(kept) == 3
        assert all(isinstance(f, _Frame) for f in kept)
        assert labels == ["slide", "slide", "slide"]
        assert kept[0].index == 0
        assert kept[1].index == 1
        assert kept[2].index == 2

    @patch("engine.slide_classifier.model.get_model")
    @patch("engine.slide_classifier.inference.get_prediction")
    @patch("PIL.Image.open")
    def test_classify_frames_filters_other(
        self, mock_pil_open, mock_get_prediction, mock_get_model, tmp_path
    ):
        """Frames classified as 'other' are not kept."""
        from engine.pipeline.preprocess import _classify_frames

        mock_get_model.return_value = MagicMock()

        mock_img = MagicMock()
        mock_img.convert.return_value = mock_img
        mock_pil_open.return_value.__enter__ = MagicMock(return_value=mock_img)
        mock_pil_open.return_value.__exit__ = MagicMock(return_value=False)

        features = np.random.randn(1024).astype(np.float32)
        mock_get_prediction.return_value = ("other", 1, [0.1, 0.9], features)

        paths = self._make_frame_paths(tmp_path, 5)
        kept, labels = _classify_frames(paths, sample_seconds=1.0)

        assert len(kept) == 0
        assert labels == ["other"] * 5

    @patch("engine.slide_classifier.model.get_model")
    @patch("engine.slide_classifier.inference.get_prediction")
    @patch("PIL.Image.open")
    def test_classify_frames_stops_on_event(
        self, mock_pil_open, mock_get_prediction, mock_get_model, tmp_path
    ):
        """When stop is set before the loop, StopIteration is raised immediately."""
        from engine.pipeline.preprocess import _classify_frames

        mock_get_model.return_value = MagicMock()

        stop = StopQueue()
        stop.set()

        paths = self._make_frame_paths(tmp_path, 3)

        with pytest.raises(StopIteration):
            _classify_frames(paths, sample_seconds=1.0, stop=stop)

    @patch("engine.slide_classifier.model.get_model")
    @patch("engine.slide_classifier.inference.get_prediction")
    @patch("PIL.Image.open")
    def test_classify_frames_checkpoints_every_50(
        self, mock_pil_open, mock_get_prediction, mock_get_model, tmp_path
    ):
        """on_checkpoint is called once when processing 60 frames (at frame 50)."""
        from engine.pipeline.preprocess import _classify_frames

        mock_get_model.return_value = MagicMock()

        mock_img = MagicMock()
        mock_img.convert.return_value = mock_img
        mock_pil_open.return_value.__enter__ = MagicMock(return_value=mock_img)
        mock_pil_open.return_value.__exit__ = MagicMock(return_value=False)

        features = np.random.randn(1024).astype(np.float32)
        mock_get_prediction.return_value = ("slide", 0, [0.9, 0.1], features)

        paths = self._make_frame_paths(tmp_path, 60)
        checkpoint_calls = []
        progress_calls = []

        def on_checkpoint(kept, processed_count):
            checkpoint_calls.append((len(kept), processed_count))

        def on_progress(job_id, stage, pct, detail):
            progress_calls.append((job_id, stage, pct, detail))

        kept, labels = _classify_frames(
            paths,
            sample_seconds=1.0,
            on_checkpoint=on_checkpoint,
            on_progress=on_progress,
            job_id="test-job",
        )

        # CHECKPOINT_EVERY=50, so with 60 frames: checkpoint at frame 50
        assert len(checkpoint_calls) == 1
        assert checkpoint_calls[0][1] == CHECKPOINT_EVERY  # processed_count == 50
        assert len(kept) == 60
        assert len(labels) == 60

    @patch("engine.slide_classifier.model.get_model")
    @patch("engine.slide_classifier.inference.get_prediction")
    @patch("PIL.Image.open")
    def test_classify_frames_keeps_presenter_slide(
        self, mock_pil_open, mock_get_prediction, mock_get_model, tmp_path
    ):
        """Frames classified as 'presenter_slide' are also kept."""
        from engine.pipeline.preprocess import _classify_frames

        mock_get_model.return_value = MagicMock()

        mock_img = MagicMock()
        mock_img.convert.return_value = mock_img
        mock_pil_open.return_value.__enter__ = MagicMock(return_value=mock_img)
        mock_pil_open.return_value.__exit__ = MagicMock(return_value=False)

        features = np.random.randn(1024).astype(np.float32)
        mock_get_prediction.return_value = ("presenter_slide", 2, [0.1, 0.1, 0.8], features)

        paths = self._make_frame_paths(tmp_path, 2)
        kept, labels = _classify_frames(paths, sample_seconds=1.0)

        assert len(kept) == 2
        assert labels == ["presenter_slide", "presenter_slide"]


# ---------------------------------------------------------------------------
# Tests for run_preprocess
# ---------------------------------------------------------------------------

class TestRunPreprocess:
    """Tests for run_preprocess — high-level orchestration."""

    def test_run_preprocess_already_done(self, tmp_path):
        """When checkpoint indicates preprocess is done, returns [] immediately."""
        from engine.pipeline.preprocess import run_preprocess

        mock_cp = MagicMock()
        mock_cp.preprocess = {"done": True}

        on_stage = MagicMock()
        on_progress = MagicMock()

        with patch("engine.pipeline.preprocess.load_checkpoint", return_value=mock_cp):
            result = run_preprocess(
                work_dir=tmp_path,
                video_path=tmp_path / "video.mp4",
                job_id="test-job",
                on_stage=on_stage,
                on_progress=on_progress,
            )

        assert result == []
        on_stage.assert_called_once_with("test-job", "extract")

    def test_run_preprocess_stop_before_start(self, tmp_path):
        """When stop is set before preprocess runs, raises StopIteration."""
        from engine.pipeline.preprocess import run_preprocess

        mock_cp = MagicMock()
        mock_cp.preprocess = {"done": False}

        stop = StopQueue()
        stop.set()

        on_stage = MagicMock()
        on_progress = MagicMock()

        with patch("engine.pipeline.preprocess.load_checkpoint", return_value=mock_cp):
            with pytest.raises(StopIteration, match="stopped before preprocess"):
                run_preprocess(
                    work_dir=tmp_path,
                    video_path=tmp_path / "video.mp4",
                    job_id="test-job",
                    on_stage=on_stage,
                    on_progress=on_progress,
                    stop=stop,
                )

    @patch("engine.pipeline.preprocess.mark_stage_done")
    @patch("engine.pipeline.preprocess.update_preprocess_progress")
    @patch("engine.pipeline.preprocess.update_preprocess_classify_done")
    @patch("engine.pipeline.preprocess.update_preprocess_sampling_done")
    @patch("engine.pipeline.preprocess.FeatureStore")
    @patch("engine.pipeline.preprocess._classify_frames")
    @patch("engine.pipeline.preprocess.sample_frames")
    @patch("engine.pipeline.preprocess.load_checkpoint")
    def test_run_preprocess_full_flow(
        self,
        mock_load_cp,
        mock_sample_frames,
        mock_classify,
        mock_feature_store_cls,
        mock_update_sampling,
        mock_update_classify,
        mock_update_progress,
        mock_mark_done,
        tmp_path,
    ):
        """Full flow: sample -> classify -> group returns correct CNN groups."""
        from engine.pipeline.preprocess import run_preprocess

        # Setup checkpoint: not done, no partial progress
        mock_cp = MagicMock()
        mock_cp.preprocess = {
            "done": False,
            "sampling_done": False,
            "classify_done": False,
            "classified_frames": 0,
        }
        mock_load_cp.return_value = mock_cp

        # Setup sample_frames: return 4 frame paths
        samples_dir = tmp_path / "_samples"
        samples_dir.mkdir()
        frame_paths = []
        for i in range(4):
            p = samples_dir / f"sample_{i:04d}.jpg"
            p.write_bytes(b"fake")
            frame_paths.append(p)
        mock_sample_frames.return_value = frame_paths

        # Setup feature store mock
        mock_fs = MagicMock()
        mock_fs.load.return_value = mock_fs
        mock_feature_store_cls.return_value = mock_fs

        # Setup _classify_frames: return 4 kept frames (all slides) with features
        # Two pairs of identical features to test grouping: [A, A, B, B]
        feat_a = np.array([1.0, 0.0, 0.0], dtype=np.float32)
        feat_b = np.array([0.0, 1.0, 0.0], dtype=np.float32)

        kept_frames = [
            _Frame(index=0, timestamp=0.0, path=frame_paths[0], cnn_feat=feat_a.copy()),
            _Frame(index=1, timestamp=1.0, path=frame_paths[1], cnn_feat=feat_a.copy()),
            _Frame(index=2, timestamp=2.0, path=frame_paths[2], cnn_feat=feat_b.copy()),
            _Frame(index=3, timestamp=3.0, path=frame_paths[3], cnn_feat=feat_b.copy()),
        ]
        mock_classify.return_value = (kept_frames, ["slide", "slide", "slide", "slide"])

        on_stage = MagicMock()
        on_progress = MagicMock()

        result = run_preprocess(
            work_dir=tmp_path,
            video_path=tmp_path / "video.mp4",
            job_id="test-job",
            on_stage=on_stage,
            on_progress=on_progress,
            sample_seconds=1.0,
            cnn_dedup_threshold=0.95,
        )

        # Verify: two groups (A-A and B-B)
        assert len(result) == 2
        assert len(result[0]) == 2
        assert result[0][0].index == 0
        assert result[0][1].index == 1
        assert len(result[1]) == 2
        assert result[1][0].index == 2
        assert result[1][1].index == 3

        # Verify stage was set
        on_stage.assert_called_with("test-job", "extract")

        # Verify sample_frames was called
        mock_sample_frames.assert_called_once()

        # Verify classify was called
        mock_classify.assert_called_once()

        # Verify mark_stage_done was called
        mock_mark_done.assert_called_once()

    @patch("engine.pipeline.preprocess.mark_stage_done")
    @patch("engine.pipeline.preprocess.update_preprocess_progress")
    @patch("engine.pipeline.preprocess.update_preprocess_classify_done")
    @patch("engine.pipeline.preprocess.update_preprocess_sampling_done")
    @patch("engine.pipeline.preprocess.FeatureStore")
    @patch("engine.pipeline.preprocess._classify_frames")
    @patch("engine.pipeline.preprocess.sample_frames")
    @patch("engine.pipeline.preprocess.load_checkpoint")
    def test_run_preprocess_sampling_already_done(
        self,
        mock_load_cp,
        mock_sample_frames,
        mock_classify,
        mock_feature_store_cls,
        mock_update_sampling,
        mock_update_classify,
        mock_update_progress,
        mock_mark_done,
        tmp_path,
    ):
        """When sampling_done=True, reads existing frames from _samples/ without calling sample_frames."""
        from engine.pipeline.preprocess import run_preprocess

        # Create _samples with pre-existing frame files
        samples_dir = tmp_path / "_samples"
        samples_dir.mkdir()
        frame_paths = []
        for i in range(3):
            p = samples_dir / f"sample_{i:05d}.jpg"
            p.write_bytes(b"fake")
            frame_paths.append(p)

        # Checkpoint says sampling is done but classify is not
        mock_cp = MagicMock()
        mock_cp.preprocess = {
            "done": False,
            "sampling_done": True,
            "classify_done": False,
            "classified_frames": 0,
        }
        mock_load_cp.return_value = mock_cp

        # Setup feature store mock
        mock_fs = MagicMock()
        mock_fs.load.return_value = mock_fs
        mock_feature_store_cls.return_value = mock_fs

        # Classify returns all frames as slides
        feat = np.array([1.0, 0.0, 0.0], dtype=np.float32)
        kept_frames = [
            _Frame(index=i, timestamp=float(i), path=frame_paths[i], cnn_feat=feat.copy())
            for i in range(3)
        ]
        mock_classify.return_value = (kept_frames, ["slide"] * 3)

        result = run_preprocess(
            work_dir=tmp_path,
            video_path=tmp_path / "video.mp4",
            job_id="test-job",
            on_stage=MagicMock(),
            on_progress=MagicMock(),
        )

        # sample_frames should NOT have been called
        mock_sample_frames.assert_not_called()
        # update_preprocess_sampling_done should NOT have been called
        mock_update_sampling.assert_not_called()
        # classify was still called
        mock_classify.assert_called_once()
        assert len(result) == 1  # All same features → 1 group

    @patch("engine.pipeline.preprocess.mark_stage_done")
    @patch("engine.pipeline.preprocess.update_preprocess_progress")
    @patch("engine.pipeline.preprocess.update_preprocess_classify_done")
    @patch("engine.pipeline.preprocess.update_preprocess_sampling_done")
    @patch("engine.pipeline.preprocess.FeatureStore")
    @patch("engine.pipeline.preprocess.sample_frames")
    @patch("engine.pipeline.preprocess.load_checkpoint")
    def test_run_preprocess_classify_done_rebuilds_kept(
        self,
        mock_load_cp,
        mock_sample_frames,
        mock_feature_store_cls,
        mock_update_sampling,
        mock_update_classify,
        mock_update_progress,
        mock_mark_done,
        tmp_path,
    ):
        """When classify_done=True, _rebuild_kept reconstructs frames from feature store."""
        from engine.pipeline.preprocess import run_preprocess

        # Create _samples with frame files
        samples_dir = tmp_path / "_samples"
        samples_dir.mkdir()
        frame_paths = []
        for i in range(4):
            p = samples_dir / f"sample_{i:05d}.jpg"
            p.write_bytes(b"fake")
            frame_paths.append(p)

        # Checkpoint says sampling and classify are both done
        mock_cp = MagicMock()
        mock_cp.preprocess = {
            "done": False,
            "sampling_done": True,
            "classify_done": True,
            "classified_frames": 4,
            "kept_frame_indices": [0, 1, 2, 3],
            "kept_frame_timestamps": [0.0, 1.0, 2.0, 3.0],
        }
        mock_load_cp.return_value = mock_cp

        # Setup feature store with two different feature groups
        feat_a = np.array([1.0, 0.0, 0.0], dtype=np.float32)
        feat_b = np.array([0.0, 1.0, 0.0], dtype=np.float32)
        mock_fs = MagicMock()
        mock_fs.load.return_value = mock_fs
        mock_fs.get.side_effect = lambda idx: feat_a.copy() if idx < 2 else feat_b.copy()
        mock_feature_store_cls.return_value = mock_fs

        result = run_preprocess(
            work_dir=tmp_path,
            video_path=tmp_path / "video.mp4",
            job_id="test-job",
            on_stage=MagicMock(),
            on_progress=MagicMock(),
        )

        # Should produce 2 groups: [0,1] (feat_a) and [2,3] (feat_b)
        assert len(result) == 2
        assert len(result[0]) == 2
        assert len(result[1]) == 2
        assert result[0][0].index == 0
        assert result[1][0].index == 2

    @patch("engine.pipeline.preprocess.mark_stage_done")
    @patch("engine.pipeline.preprocess.update_preprocess_progress")
    @patch("engine.pipeline.preprocess.update_preprocess_classify_done")
    @patch("engine.pipeline.preprocess.update_preprocess_sampling_done")
    @patch("engine.pipeline.preprocess.FeatureStore")
    @patch("engine.pipeline.preprocess._classify_frames")
    @patch("engine.pipeline.preprocess.sample_frames")
    @patch("engine.pipeline.preprocess.load_checkpoint")
    def test_run_preprocess_resume_partial_classify(
        self,
        mock_load_cp,
        mock_sample_frames,
        mock_classify,
        mock_feature_store_cls,
        mock_update_sampling,
        mock_update_classify,
        mock_update_progress,
        mock_mark_done,
        tmp_path,
    ):
        """When classified_frames > 0 and < total, resumes classification from offset."""
        from engine.pipeline.preprocess import run_preprocess

        # Create _samples with 4 frame files
        samples_dir = tmp_path / "_samples"
        samples_dir.mkdir()
        frame_paths = []
        for i in range(4):
            p = samples_dir / f"sample_{i:05d}.jpg"
            p.write_bytes(b"fake")
            frame_paths.append(p)

        # Checkpoint: sampling done, 2 of 4 frames classified
        mock_cp = MagicMock()
        mock_cp.preprocess = {
            "done": False,
            "sampling_done": True,
            "classify_done": False,
            "classified_frames": 2,
            "kept_frame_indices": [0, 1],
            "kept_frame_timestamps": [0.0, 1.0],
        }
        mock_load_cp.return_value = mock_cp

        # Setup feature store with features for already-classified frames
        feat_a = np.array([1.0, 0.0, 0.0], dtype=np.float32)
        mock_fs = MagicMock()
        mock_fs.load.return_value = mock_fs
        mock_fs.get.side_effect = lambda idx: feat_a.copy()
        mock_feature_store_cls.return_value = mock_fs

        # _classify_frames will be called for the remaining 2 frames
        new_kept = [
            _Frame(index=2, timestamp=2.0, path=frame_paths[2], cnn_feat=feat_a.copy()),
            _Frame(index=3, timestamp=3.0, path=frame_paths[3], cnn_feat=feat_a.copy()),
        ]
        mock_classify.return_value = (new_kept, ["slide", "slide"])

        result = run_preprocess(
            work_dir=tmp_path,
            video_path=tmp_path / "video.mp4",
            job_id="test-job",
            on_stage=MagicMock(),
            on_progress=MagicMock(),
        )

        # Classify should be called with only the remaining frames (frame_paths[2:])
        mock_classify.assert_called_once()
        call_args = mock_classify.call_args
        assert len(call_args[0][0]) == 2  # remaining = frame_paths[2:]
        assert call_args[1]["already_classified"] == 2
        # All 4 frames have same feature → 1 group
        assert len(result) == 1
        assert len(result[0]) == 4

    @patch("engine.pipeline.preprocess.mark_stage_done")
    @patch("engine.pipeline.preprocess.update_preprocess_progress")
    @patch("engine.pipeline.preprocess.update_preprocess_classify_done")
    @patch("engine.pipeline.preprocess.update_preprocess_sampling_done")
    @patch("engine.pipeline.preprocess.FeatureStore")
    @patch("engine.pipeline.preprocess._classify_frames")
    @patch("engine.pipeline.preprocess.sample_frames")
    @patch("engine.pipeline.preprocess.load_checkpoint")
    def test_run_preprocess_already_done_all_frames_no_classify_done_flag(
        self,
        mock_load_cp,
        mock_sample_frames,
        mock_classify,
        mock_feature_store_cls,
        mock_update_sampling,
        mock_update_classify,
        mock_update_progress,
        mock_mark_done,
        tmp_path,
    ):
        """When classified_frames >= n_sampled but classify_done not flagged, treats as complete."""
        from engine.pipeline.preprocess import run_preprocess

        # Create _samples
        samples_dir = tmp_path / "_samples"
        samples_dir.mkdir()
        frame_paths = []
        for i in range(3):
            p = samples_dir / f"sample_{i:05d}.jpg"
            p.write_bytes(b"fake")
            frame_paths.append(p)

        # Checkpoint: sampling done, classified_frames >= n_sampled, but classify_done is False
        mock_cp = MagicMock()
        mock_cp.preprocess = {
            "done": False,
            "sampling_done": True,
            "classify_done": False,
            "classified_frames": 3,  # equals n_sampled
            "kept_frame_indices": [0, 2],
            "kept_frame_timestamps": [0.0, 2.0],
        }
        mock_load_cp.return_value = mock_cp

        feat = np.array([1.0, 0.0, 0.0], dtype=np.float32)
        mock_fs = MagicMock()
        mock_fs.load.return_value = mock_fs
        mock_fs.get.side_effect = lambda idx: feat.copy()
        mock_feature_store_cls.return_value = mock_fs

        result = run_preprocess(
            work_dir=tmp_path,
            video_path=tmp_path / "video.mp4",
            job_id="test-job",
            on_stage=MagicMock(),
            on_progress=MagicMock(),
        )

        # Should NOT call _classify_frames since already_done >= n_sampled
        mock_classify.assert_not_called()
        # 2 kept frames with same feature → 1 group
        assert len(result) == 1

    @patch("engine.pipeline.preprocess.update_preprocess_progress")
    @patch("engine.pipeline.preprocess.update_preprocess_sampling_done")
    @patch("engine.pipeline.preprocess.FeatureStore")
    @patch("engine.pipeline.preprocess._classify_frames")
    @patch("engine.pipeline.preprocess.sample_frames")
    @patch("engine.pipeline.preprocess.load_checkpoint")
    def test_run_preprocess_stop_during_classify(
        self,
        mock_load_cp,
        mock_sample_frames,
        mock_classify,
        mock_feature_store_cls,
        mock_update_sampling,
        mock_update_progress,
        tmp_path,
    ):
        """When stop is set after classify completes, raises StopIteration and saves state."""
        from engine.pipeline.preprocess import run_preprocess

        samples_dir = tmp_path / "_samples"
        samples_dir.mkdir()
        frame_paths = []
        for i in range(2):
            p = samples_dir / f"sample_{i:05d}.jpg"
            p.write_bytes(b"fake")
            frame_paths.append(p)

        mock_cp = MagicMock()
        mock_cp.preprocess = {
            "done": False,
            "sampling_done": False,
            "classify_done": False,
            "classified_frames": 0,
        }
        mock_load_cp.return_value = mock_cp

        mock_sample_frames.return_value = frame_paths

        mock_fs = MagicMock()
        mock_fs.load.return_value = mock_fs
        mock_feature_store_cls.return_value = mock_fs

        feat = np.array([1.0, 0.0], dtype=np.float32)
        kept = [
            _Frame(index=0, timestamp=0.0, path=frame_paths[0], cnn_feat=feat.copy()),
            _Frame(index=1, timestamp=1.0, path=frame_paths[1], cnn_feat=feat.copy()),
        ]
        mock_classify.return_value = (kept, ["slide", "slide"])

        # Create a stop that triggers after classify but before grouping
        stop = StopQueue()
        call_count = [0]
        original_is_stop = StopQueue.is_stop

        def stop_after_classify(sq):
            if sq is stop:
                call_count[0] += 1
                # First check is before preprocess, second is after sampling,
                # third is after classify
                if call_count[0] >= 3:
                    stop.set()
                return stop.is_set()
            return original_is_stop(sq)

        with patch.object(StopQueue, "is_stop", side_effect=stop_after_classify):
            with pytest.raises(StopIteration, match="stopped during classification"):
                run_preprocess(
                    work_dir=tmp_path,
                    video_path=tmp_path / "video.mp4",
                    job_id="test-job",
                    on_stage=MagicMock(),
                    on_progress=MagicMock(),
                    stop=stop,
                )

        # Feature store save should have been called
        mock_fs.save.assert_called()
        # Progress update should have been called
        mock_update_progress.assert_called()
