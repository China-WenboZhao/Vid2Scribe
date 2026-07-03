"""Tests for engine/pipeline/extract.py — OCR+pHash boundary merging and keyframe extraction."""
from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from engine.pipeline.checkpoint import PipelineCheckpoint
from engine.pipeline.extract import (
    _belongs_to_same_slide,
    _hamming,
    _ocr_tokens,
    cleanup_work_dir,
    run_extract,
)
from engine.pipeline.ocr.backend import OcrLine
from engine.pipeline.preprocess import _Frame
from engine.pipeline.stop_queue import StopQueue


# ---------------------------------------------------------------------------
# _ocr_tokens tests
# ---------------------------------------------------------------------------


class TestOcrTokens:
    def test_ocr_tokens_filters_low_confidence(self, tmp_path: Path):
        """Lines below confidence_min are excluded from the token set."""
        frame = tmp_path / "frame.png"
        frame.touch()

        mock_backend = MagicMock()
        mock_backend.recognize.return_value = [
            OcrLine(text="Hello World", confidence=0.9),
            OcrLine(text="faint noise", confidence=0.3),
            OcrLine(text="Another Line", confidence=0.75),
        ]

        with patch("engine.pipeline.ocr.get_backend", return_value=mock_backend):
            tokens = _ocr_tokens(frame, confidence_min=0.7)

        # "hello", "world", "another", "line" should be present
        assert "hello" in tokens
        assert "world" in tokens
        assert "another" in tokens
        assert "line" in tokens
        # "faint" and "noise" should be excluded (confidence=0.3 < 0.7)
        assert "faint" not in tokens
        assert "noise" not in tokens

    def test_ocr_tokens_extracts_words(self, tmp_path: Path):
        """Tokenization lowercases and extracts only alphanumeric/CJK tokens."""
        frame = tmp_path / "frame.png"
        frame.touch()

        mock_backend = MagicMock()
        mock_backend.recognize.return_value = [
            OcrLine(text="Python 3.12 is GREAT!", confidence=1.0),
            OcrLine(text="CJK: 中文测试", confidence=1.0),
        ]

        with patch("engine.pipeline.ocr.get_backend", return_value=mock_backend):
            tokens = _ocr_tokens(frame)

        # Alphanumeric tokens lowercased
        assert "python" in tokens
        assert "3" in tokens
        assert "12" in tokens
        assert "is" in tokens
        assert "great" in tokens
        # CJK characters form a single token
        assert "中文测试" in tokens
        # Punctuation not included as token
        assert "!" not in tokens
        assert ":" not in tokens


# ---------------------------------------------------------------------------
# _hamming tests
# ---------------------------------------------------------------------------


class TestHamming:
    def test_hamming_identical(self):
        """Identical bit lists have hamming distance 0."""
        bits = [1, 0, 1, 1, 0, 0, 1, 0]
        assert _hamming(bits, bits) == 0

    def test_hamming_all_different(self):
        """Completely different bit lists have hamming distance equal to length."""
        a = [1, 1, 1, 1, 0, 0, 0, 0]
        b = [0, 0, 0, 0, 1, 1, 1, 1]
        assert _hamming(a, b) == 8

    def test_hamming_partial_difference(self):
        """Partial differences produce expected count."""
        a = [1, 0, 1, 0, 1, 0]
        b = [1, 1, 1, 0, 0, 0]
        # differences at positions 1, 4 → distance = 2
        assert _hamming(a, b) == 2

    def test_hamming_empty(self):
        """Empty lists have distance 0."""
        assert _hamming([], []) == 0


# ---------------------------------------------------------------------------
# _belongs_to_same_slide tests
# ---------------------------------------------------------------------------


class TestBelongsToSameSlide:
    def test_no_tokens_high_visual(self):
        """Empty tokens_a with high visual similarity returns True."""
        # visual_sim = 1.0 (identical phash) >= 0.85 threshold
        phash = [1] * 100
        result = _belongs_to_same_slide(
            tokens_a=set(),
            phash_a=phash,
            tokens_b={"some", "tokens"},
            phash_b=phash,
            phash_threshold=0.85,
            text_contain_threshold=0.80,
        )
        assert result is True

    def test_no_tokens_low_visual(self):
        """Empty tokens_a with low visual similarity returns False."""
        phash_a = [1] * 100
        phash_b = [0] * 100  # hamming = 100, visual_sim = 0.0
        result = _belongs_to_same_slide(
            tokens_a=set(),
            phash_a=phash_a,
            tokens_b={"some", "tokens"},
            phash_b=phash_b,
            phash_threshold=0.85,
            text_contain_threshold=0.80,
        )
        assert result is False

    def test_few_tokens_visual_decides(self):
        """With < 8 tokens, visual similarity alone decides."""
        tokens_a = {"a", "b", "c", "d", "e"}  # 5 tokens, < 8
        tokens_b = {"x", "y", "z"}  # completely different text

        # High visual → True despite zero text containment
        phash = [1] * 100
        result = _belongs_to_same_slide(
            tokens_a=tokens_a,
            phash_a=phash,
            tokens_b=tokens_b,
            phash_b=phash,
            phash_threshold=0.85,
            text_contain_threshold=0.80,
        )
        assert result is True

        # Low visual → False
        phash_b = [0] * 100
        result = _belongs_to_same_slide(
            tokens_a=tokens_a,
            phash_a=phash,
            tokens_b=tokens_b,
            phash_b=phash_b,
            phash_threshold=0.85,
            text_contain_threshold=0.80,
        )
        assert result is False

    def test_many_tokens_text_decides(self):
        """With >= 16 tokens, text containment alone decides."""
        tokens_a = {f"word{i}" for i in range(20)}  # 20 tokens
        # 90% overlap → containment = 0.9 >= 0.80
        tokens_b = {f"word{i}" for i in range(18)} | {"extra1", "extra2"}

        # Even with low visual sim, high containment → True
        phash_a = [1] * 100
        phash_b = [0] * 100  # visual_sim = 0.0
        result = _belongs_to_same_slide(
            tokens_a=tokens_a,
            phash_a=phash_a,
            tokens_b=tokens_b,
            phash_b=phash_b,
            phash_threshold=0.85,
            text_contain_threshold=0.80,
        )
        assert result is True

        # Low containment → False regardless of visual
        tokens_b_low = {"completely", "different", "text"}
        result = _belongs_to_same_slide(
            tokens_a=tokens_a,
            phash_a=phash_a,
            tokens_b=tokens_b_low,
            phash_b=phash_a,  # identical visual
            phash_threshold=0.85,
            text_contain_threshold=0.80,
        )
        assert result is False

    def test_medium_tokens_both_needed(self):
        """With 8 <= len(tokens_a) < 16, need both containment AND visual."""
        tokens_a = {f"t{i}" for i in range(10)}  # 10 tokens
        tokens_b = {f"t{i}" for i in range(9)} | {"extra"}  # 90% containment
        phash = [1] * 100  # identical visual

        # Both conditions met → True
        result = _belongs_to_same_slide(
            tokens_a=tokens_a,
            phash_a=phash,
            tokens_b=tokens_b,
            phash_b=phash,
            phash_threshold=0.85,
            text_contain_threshold=0.80,
        )
        assert result is True

        # High containment but low visual → False
        phash_b = [0] * 100
        result = _belongs_to_same_slide(
            tokens_a=tokens_a,
            phash_a=phash,
            tokens_b=tokens_b,
            phash_b=phash_b,
            phash_threshold=0.85,
            text_contain_threshold=0.80,
        )
        assert result is False

        # High visual but low containment → False
        tokens_b_low = {"x", "y", "z"}
        result = _belongs_to_same_slide(
            tokens_a=tokens_a,
            phash_a=phash,
            tokens_b=tokens_b_low,
            phash_b=phash,
            phash_threshold=0.85,
            text_contain_threshold=0.80,
        )
        assert result is False


# ---------------------------------------------------------------------------
# run_extract tests
# ---------------------------------------------------------------------------


def _make_frame(tmp_path: Path, index: int, timestamp: float) -> _Frame:
    """Create a _Frame with a dummy path on disk."""
    frame_path = tmp_path / f"sample_{index:05d}.jpg"
    frame_path.touch()
    return _Frame(index=index, timestamp=timestamp, path=frame_path, cnn_feat=None)


def _make_checkpoint(done: bool = False, keyframes=None, boundaries_processed=0, boundary_merges=None):
    """Create a PipelineCheckpoint with customizable extract state."""
    cp = PipelineCheckpoint(job_id="test-job", url="http://test.url")
    cp.stage = "extract"
    cp.preprocess["done"] = True
    cp.extract["done"] = done
    cp.extract["keyframes"] = keyframes or []
    cp.extract["boundaries_processed"] = boundaries_processed
    cp.extract["boundary_merges"] = boundary_merges or []
    return cp


class TestRunExtract:
    def test_run_extract_already_done(self, tmp_path: Path):
        """When checkpoint says extract is done, return cached keyframes without processing."""
        cached_paths = ["/tmp/slide_000.png", "/tmp/slide_001.png"]
        cp = _make_checkpoint(done=True, keyframes=cached_paths)

        on_stage = MagicMock()
        on_progress = MagicMock()

        with patch("engine.pipeline.extract.load_checkpoint", return_value=cp):
            result = run_extract(
                work_dir=tmp_path,
                video_path=tmp_path / "video.mp4",
                job_id="test-job",
                groups=[],
                on_stage=on_stage,
                on_progress=on_progress,
            )

        assert result == [Path("/tmp/slide_000.png"), Path("/tmp/slide_001.png")]
        on_stage.assert_called_once_with("test-job", "extract")

    def test_run_extract_stop_before_start(self, tmp_path: Path):
        """When stop is set before processing begins, raises StopIteration."""
        cp = _make_checkpoint(done=False)
        stop = StopQueue()
        stop.set()

        with patch("engine.pipeline.extract.load_checkpoint", return_value=cp):
            with pytest.raises(StopIteration, match="stopped before extract"):
                run_extract(
                    work_dir=tmp_path,
                    video_path=tmp_path / "video.mp4",
                    job_id="test-job",
                    groups=[],
                    on_stage=MagicMock(),
                    on_progress=MagicMock(),
                    stop=stop,
                )

    def test_run_extract_emits_keyframes(self, tmp_path: Path):
        """With 2 different groups, should emit 2 keyframe PNGs."""
        samples_dir = tmp_path / "_samples"
        samples_dir.mkdir()

        frame_a = _make_frame(samples_dir, 0, 1.0)
        frame_b = _make_frame(samples_dir, 1, 2.0)
        frame_c = _make_frame(samples_dir, 2, 3.0)
        frame_d = _make_frame(samples_dir, 3, 4.0)

        groups = [[frame_a, frame_b], [frame_c, frame_d]]
        cp = _make_checkpoint(done=False)

        video_path = tmp_path / "video.mp4"
        video_path.touch()

        def mock_extract_frame(video, timestamp, output):
            output.parent.mkdir(parents=True, exist_ok=True)
            output.touch()

        with (
            patch("engine.pipeline.extract.load_checkpoint", return_value=cp),
            patch("engine.pipeline.extract._ocr_tokens", return_value={"different", "tokens", "here", "alpha", "beta", "gamma", "delta", "epsilon"}),
            patch("engine.pipeline.extract._phash_bits", side_effect=lambda f, **kw: [0] * 1024 if f == frame_b.path else [1] * 1024),
            patch("engine.pipeline.extract.extract_frame", side_effect=mock_extract_frame),
            patch("engine.pipeline.extract.mark_stage_done"),
            patch("engine.pipeline.extract.update_extract_progress"),
        ):
            result = run_extract(
                work_dir=tmp_path,
                video_path=video_path,
                job_id="test-job",
                groups=groups,
                on_stage=MagicMock(),
                on_progress=MagicMock(),
            )

        # 2 groups that are different → 2 keyframes
        assert len(result) == 2
        assert all(isinstance(p, Path) for p in result)
        # Keyframe filenames contain timestamps
        assert "2.00s" in result[0].name
        assert "4.00s" in result[1].name

    def test_run_extract_merges_similar_groups(self, tmp_path: Path):
        """When boundary pairs are detected as same slide, groups merge into one."""
        samples_dir = tmp_path / "_samples"
        samples_dir.mkdir()

        frame_a = _make_frame(samples_dir, 0, 1.0)
        frame_b = _make_frame(samples_dir, 1, 2.0)
        frame_c = _make_frame(samples_dir, 2, 3.0)

        groups = [[frame_a], [frame_b], [frame_c]]
        cp = _make_checkpoint(done=False)

        video_path = tmp_path / "video.mp4"
        video_path.touch()

        # Same tokens and same phash → always same slide
        shared_tokens = {f"word{i}" for i in range(20)}
        same_phash = [1] * 1024

        def mock_extract_frame(video, timestamp, output):
            output.parent.mkdir(parents=True, exist_ok=True)
            output.touch()

        with (
            patch("engine.pipeline.extract.load_checkpoint", return_value=cp),
            patch("engine.pipeline.extract._ocr_tokens", return_value=shared_tokens),
            patch("engine.pipeline.extract._phash_bits", return_value=same_phash),
            patch("engine.pipeline.extract.extract_frame", side_effect=mock_extract_frame),
            patch("engine.pipeline.extract.mark_stage_done"),
            patch("engine.pipeline.extract.update_extract_progress"),
        ):
            result = run_extract(
                work_dir=tmp_path,
                video_path=video_path,
                job_id="test-job",
                groups=groups,
                on_stage=MagicMock(),
                on_progress=MagicMock(),
            )

        # All 3 groups merged into 1 → only 1 keyframe
        assert len(result) == 1
        # The timestamp should be from the last frame in the merged group
        assert "3.00s" in result[0].name


# ---------------------------------------------------------------------------
# _phash_bits tests
# ---------------------------------------------------------------------------


class TestPhashBits:
    def test_phash_bits_returns_1024_bits(self, tmp_path: Path):
        """_phash_bits runs ffmpeg and returns a 1024-int list from PGM pixel data."""
        from engine.pipeline.extract import _phash_bits

        frame = tmp_path / "frame.png"
        frame.touch()

        # Build a valid PGM (P5 format): header + 1024 bytes of pixel data
        size = 32
        # Pixel data: half above 128, half below → predictable hash
        pixels = bytes([200] * 512 + [50] * 512)
        pgm_data = f"P5\n{size} {size}\n255\n".encode() + pixels

        def mock_run_cmd(cmd, **kwargs):
            # ffmpeg writes to the last argument (the output file)
            out_path = Path(cmd[-1])
            out_path.write_bytes(pgm_data)
            from unittest.mock import MagicMock
            return MagicMock(returncode=0)

        with patch("engine.pipeline.extract.run_cmd", side_effect=mock_run_cmd):
            bits = _phash_bits(frame, size=32)

        assert len(bits) == 1024
        assert all(b in (0, 1) for b in bits)
        # Average of pixels is (200*512 + 50*512) / 1024 = 125
        # First 512 pixels (200) > 125 → 1, last 512 (50) < 125 → 0
        assert bits[:512] == [1] * 512
        assert bits[512:] == [0] * 512

    def test_phash_bits_short_data_returns_zeros(self, tmp_path: Path):
        """When PGM pixel data is too short, returns all zeros."""
        from engine.pipeline.extract import _phash_bits

        frame = tmp_path / "frame.png"
        frame.touch()

        # PGM with only 10 bytes of pixel data (needs 1024)
        pgm_data = b"P5\n32 32\n255\n" + b"\x80" * 10

        def mock_run_cmd(cmd, **kwargs):
            out_path = Path(cmd[-1])
            out_path.write_bytes(pgm_data)
            from unittest.mock import MagicMock
            return MagicMock(returncode=0)

        with patch("engine.pipeline.extract.run_cmd", side_effect=mock_run_cmd):
            bits = _phash_bits(frame, size=32)

        assert bits == [0] * 1024


# ---------------------------------------------------------------------------
# _reconstruct_groups tests
# ---------------------------------------------------------------------------


class TestReconstructGroups:
    def test_reconstruct_groups_builds_frames(self, tmp_path: Path):
        """_reconstruct_groups rebuilds _Frame objects from checkpoint data."""
        from engine.pipeline.extract import _reconstruct_groups

        # Create the _samples directory with expected sample files
        samples_dir = tmp_path / "_samples"
        samples_dir.mkdir()
        (samples_dir / "sample_00000.jpg").touch()
        (samples_dir / "sample_00001.jpg").touch()
        (samples_dir / "sample_00002.jpg").touch()

        # Mock checkpoint with preprocess data
        cp = MagicMock()
        cp.preprocess = {
            "groups": [[0, 1], [2]],
            "kept_frame_indices": [0, 1, 2],
            "kept_frame_timestamps": [0.0, 1.0, 2.0],
        }

        groups = _reconstruct_groups(tmp_path, cp)

        assert len(groups) == 2
        assert len(groups[0]) == 2
        assert len(groups[1]) == 1
        # Verify frame attributes
        assert groups[0][0].index == 0
        assert groups[0][0].timestamp == 0.0
        assert groups[0][0].path == samples_dir / "sample_00000.jpg"
        assert groups[0][0].cnn_feat is None
        assert groups[0][1].index == 1
        assert groups[0][1].timestamp == 1.0
        assert groups[1][0].index == 2
        assert groups[1][0].timestamp == 2.0

    def test_reconstruct_groups_empty_data(self, tmp_path: Path):
        """_reconstruct_groups returns [] when checkpoint has no group data."""
        from engine.pipeline.extract import _reconstruct_groups

        cp = MagicMock()
        cp.preprocess = {
            "groups": [],
            "kept_frame_indices": [],
            "kept_frame_timestamps": [],
        }

        groups = _reconstruct_groups(tmp_path, cp)
        assert groups == []

    def test_reconstruct_groups_missing_timestamp_uses_index(self, tmp_path: Path):
        """When a kept index has no matching timestamp, falls back to float(idx)."""
        from engine.pipeline.extract import _reconstruct_groups

        samples_dir = tmp_path / "_samples"
        samples_dir.mkdir()
        (samples_dir / "sample_00005.jpg").touch()

        cp = MagicMock()
        cp.preprocess = {
            "groups": [[5]],
            "kept_frame_indices": [],  # no indices → no match for idx=5
            "kept_frame_timestamps": [],
        }

        groups = _reconstruct_groups(tmp_path, cp)
        assert len(groups) == 1
        assert groups[0][0].index == 5
        assert groups[0][0].timestamp == 5.0  # fallback: float(idx)


# ---------------------------------------------------------------------------
# run_extract resume / stop tests
# ---------------------------------------------------------------------------


class TestRunExtractResume:
    def test_run_extract_reconstructs_groups_from_checkpoint(self, tmp_path: Path):
        """When groups=[] on entry, _reconstruct_groups is called from checkpoint."""
        samples_dir = tmp_path / "_samples"
        samples_dir.mkdir()
        (samples_dir / "sample_00000.jpg").touch()
        (samples_dir / "sample_00001.jpg").touch()

        cp = _make_checkpoint(done=False)
        cp.preprocess = {
            "groups": [[0], [1]],
            "kept_frame_indices": [0, 1],
            "kept_frame_timestamps": [0.0, 1.0],
        }

        video_path = tmp_path / "video.mp4"
        video_path.touch()

        def mock_extract_frame(video, timestamp, output):
            output.parent.mkdir(parents=True, exist_ok=True)
            output.touch()

        with (
            patch("engine.pipeline.extract.load_checkpoint", return_value=cp),
            patch("engine.pipeline.extract._ocr_tokens", return_value=set()),
            patch("engine.pipeline.extract._phash_bits", side_effect=lambda f, **kw: [0] * 1024 if "00000" in str(f) else [1] * 1024),
            patch("engine.pipeline.extract.extract_frame", side_effect=mock_extract_frame),
            patch("engine.pipeline.extract.mark_stage_done"),
            patch("engine.pipeline.extract.update_extract_progress"),
        ):
            result = run_extract(
                work_dir=tmp_path,
                video_path=video_path,
                job_id="test-job",
                groups=[],  # empty → triggers reconstruction
                on_stage=MagicMock(),
                on_progress=MagicMock(),
            )

        # Two dissimilar groups → 2 keyframes
        assert len(result) == 2

    def test_run_extract_empty_groups_after_reconstruct_returns_empty(self, tmp_path: Path):
        """When groups is empty after reconstruction, returns [] and marks done."""
        cp = _make_checkpoint(done=False)
        cp.preprocess = {
            "groups": [],
            "kept_frame_indices": [],
            "kept_frame_timestamps": [],
        }

        with (
            patch("engine.pipeline.extract.load_checkpoint", return_value=cp),
            patch("engine.pipeline.extract.mark_stage_done") as mock_done,
        ):
            result = run_extract(
                work_dir=tmp_path,
                video_path=tmp_path / "video.mp4",
                job_id="test-job",
                groups=[],
                on_stage=MagicMock(),
                on_progress=MagicMock(),
            )

        assert result == []
        mock_done.assert_called_once()

    def test_run_extract_stop_mid_boundary(self, tmp_path: Path):
        """Stop set after first boundary pair raises StopIteration and saves progress."""
        samples_dir = tmp_path / "_samples"
        samples_dir.mkdir()

        frame_a = _make_frame(samples_dir, 0, 1.0)
        frame_b = _make_frame(samples_dir, 1, 2.0)
        frame_c = _make_frame(samples_dir, 2, 3.0)

        groups = [[frame_a], [frame_b], [frame_c]]
        cp = _make_checkpoint(done=False)

        video_path = tmp_path / "video.mp4"
        video_path.touch()

        # Stop after first pair is processed (stop triggers on second pair)
        call_count = [0]
        stop = StopQueue()

        original_is_stop = StopQueue.is_stop

        def delayed_stop(sq):
            if sq is stop:
                call_count[0] += 1
                # First call is line 137, second is pair_idx=0, third is pair_idx=1
                if call_count[0] >= 3:
                    stop.set()
                return stop.is_set()
            return original_is_stop(sq)

        with (
            patch("engine.pipeline.extract.load_checkpoint", return_value=cp),
            patch("engine.pipeline.extract._ocr_tokens", return_value={"a", "b", "c", "d", "e"}),
            patch("engine.pipeline.extract._phash_bits", return_value=[1] * 1024),
            patch("engine.pipeline.extract.extract_frame"),
            patch("engine.pipeline.extract.mark_stage_done"),
            patch("engine.pipeline.extract.update_extract_progress") as mock_update,
            patch.object(StopQueue, "is_stop", side_effect=delayed_stop),
        ):
            with pytest.raises(StopIteration, match="stopped at boundary pair"):
                run_extract(
                    work_dir=tmp_path,
                    video_path=video_path,
                    job_id="test-job",
                    groups=groups,
                    on_stage=MagicMock(),
                    on_progress=MagicMock(),
                    stop=stop,
                )

        # Progress should have been saved
        assert mock_update.call_count >= 1

    def test_run_extract_stop_during_keyframe_emit(self, tmp_path: Path):
        """Stop set during keyframe emit phase raises StopIteration and saves progress."""
        samples_dir = tmp_path / "_samples"
        samples_dir.mkdir()

        frame_a = _make_frame(samples_dir, 0, 1.0)
        frame_b = _make_frame(samples_dir, 1, 2.0)

        # Two distinct groups to produce 2 keyframes
        groups = [[frame_a], [frame_b]]
        cp = _make_checkpoint(done=False)

        video_path = tmp_path / "video.mp4"
        video_path.touch()

        # Let boundary processing complete, stop at keyframe emit phase
        emit_count = [0]
        stop = StopQueue()

        def mock_extract_frame(video, timestamp, output):
            output.parent.mkdir(parents=True, exist_ok=True)
            output.touch()
            emit_count[0] += 1
            if emit_count[0] >= 1:
                stop.set()

        with (
            patch("engine.pipeline.extract.load_checkpoint", return_value=cp),
            patch("engine.pipeline.extract._ocr_tokens", return_value=set()),
            patch("engine.pipeline.extract._phash_bits", side_effect=lambda f, **kw: [0] * 1024 if "00000" in str(f) else [1] * 1024),
            patch("engine.pipeline.extract.extract_frame", side_effect=mock_extract_frame),
            patch("engine.pipeline.extract.mark_stage_done"),
            patch("engine.pipeline.extract.update_extract_progress") as mock_update,
        ):
            with pytest.raises(StopIteration, match="stopped during keyframe emit"):
                run_extract(
                    work_dir=tmp_path,
                    video_path=video_path,
                    job_id="test-job",
                    groups=groups,
                    on_stage=MagicMock(),
                    on_progress=MagicMock(),
                    stop=stop,
                )

        # update_extract_progress should be called with the partial keyframe list
        assert mock_update.call_count >= 1

    def test_run_extract_skips_existing_keyframe(self, tmp_path: Path):
        """When a keyframe PNG already exists on disk, it is reused without extract_frame."""
        samples_dir = tmp_path / "_samples"
        samples_dir.mkdir()

        frame_a = _make_frame(samples_dir, 0, 1.0)
        groups = [[frame_a]]
        cp = _make_checkpoint(done=False)

        video_path = tmp_path / "video.mp4"
        video_path.touch()

        # Pre-create the expected keyframe file
        expected_keyframe = tmp_path / "slide_000_1.00s.png"
        expected_keyframe.write_bytes(b"existing keyframe")

        with (
            patch("engine.pipeline.extract.load_checkpoint", return_value=cp),
            patch("engine.pipeline.extract.extract_frame") as mock_ef,
            patch("engine.pipeline.extract.mark_stage_done"),
            patch("engine.pipeline.extract.update_extract_progress"),
        ):
            result = run_extract(
                work_dir=tmp_path,
                video_path=video_path,
                job_id="test-job",
                groups=groups,
                on_stage=MagicMock(),
                on_progress=MagicMock(),
            )

        # extract_frame should NOT have been called (file existed)
        mock_ef.assert_not_called()
        assert len(result) == 1
        assert result[0] == expected_keyframe

    def test_run_extract_resumes_from_partial_boundaries(self, tmp_path: Path):
        """When boundaries_processed > 0, skips already-processed pairs."""
        samples_dir = tmp_path / "_samples"
        samples_dir.mkdir()

        frame_a = _make_frame(samples_dir, 0, 1.0)
        frame_b = _make_frame(samples_dir, 1, 2.0)
        frame_c = _make_frame(samples_dir, 2, 3.0)

        groups = [[frame_a], [frame_b], [frame_c]]
        # Already processed 1 boundary pair with merge=True
        cp = _make_checkpoint(done=False, boundaries_processed=1, boundary_merges=[True])

        video_path = tmp_path / "video.mp4"
        video_path.touch()

        def mock_extract_frame(video, timestamp, output):
            output.parent.mkdir(parents=True, exist_ok=True)
            output.touch()

        with (
            patch("engine.pipeline.extract.load_checkpoint", return_value=cp),
            patch("engine.pipeline.extract._ocr_tokens", return_value=set()),
            patch("engine.pipeline.extract._phash_bits", side_effect=lambda f, **kw: [0] * 1024 if "00001" in str(f) else [1] * 1024),
            patch("engine.pipeline.extract.extract_frame", side_effect=mock_extract_frame),
            patch("engine.pipeline.extract.mark_stage_done"),
            patch("engine.pipeline.extract.update_extract_progress"),
        ):
            result = run_extract(
                work_dir=tmp_path,
                video_path=video_path,
                job_id="test-job",
                groups=groups,
                on_stage=MagicMock(),
                on_progress=MagicMock(),
            )

        # First pair was merged (boundary_merges=[True]): groups[0]+groups[1] = merged
        # Second pair: groups[1] boundary with groups[2] → check _belongs_to_same_slide
        # empty tokens → visual only. Phash [0]*1024 vs [1]*1024 → not same
        # So final: [merged_AB], [C] → 2 keyframes
        assert len(result) == 2


# ---------------------------------------------------------------------------
# cleanup_work_dir tests
# ---------------------------------------------------------------------------


class TestCleanupWorkDir:
    def test_cleanup_work_dir(self, tmp_path: Path):
        """cleanup_work_dir removes _samples/ and _features.npz."""
        work = tmp_path / "work"
        work.mkdir()

        # Create artifacts that should be removed
        samples = work / "_samples"
        samples.mkdir()
        (samples / "sample_00000.jpg").touch()
        (samples / "sample_00001.jpg").touch()
        features = work / "_features.npz"
        features.write_bytes(b"fake numpy data")

        # Create artifacts that should remain
        slide = work / "slide_000_1.00s.png"
        slide.touch()
        checkpoint = work / "pipeline_checkpoint.json"
        checkpoint.write_text("{}")

        cleanup_work_dir(work)

        # Removed
        assert not samples.exists()
        assert not features.exists()
        # Preserved
        assert slide.exists()
        assert checkpoint.exists()

    def test_cleanup_work_dir_missing_artifacts(self, tmp_path: Path):
        """cleanup_work_dir does not raise when artifacts don't exist."""
        work = tmp_path / "work"
        work.mkdir()

        # Should not raise even if _samples/ and _features.npz don't exist
        cleanup_work_dir(work)
