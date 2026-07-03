"""Tests for engine/pipeline/checkpoint.py — atomic checkpointing system."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from engine.pipeline.checkpoint import (
    PipelineCheckpoint,
    load_checkpoint,
    mark_stage_done,
    save_checkpoint,
    update_extract_progress,
    update_preprocess_classify_done,
    update_preprocess_sampling_done,
)


@pytest.fixture
def work(tmp_path: Path) -> Path:
    return tmp_path


class TestLoadCheckpoint:
    def test_fresh_checkpoint(self, work: Path):
        """load_checkpoint on nonexistent file returns defaults."""
        cp = load_checkpoint(work, job_id="j1", url="http://example.com")
        assert cp.job_id == "j1"
        assert cp.url == "http://example.com"
        assert cp.stage == "download"
        assert cp.preprocess["done"] is False
        assert cp.preprocess["sampling_done"] is False
        assert cp.preprocess["classify_done"] is False
        assert cp.preprocess["total_frames"] == 0
        assert cp.extract["done"] is False
        assert cp.extract["total_boundaries"] == 0
        assert cp.extract["keyframes"] == []

    def test_corrupt_checkpoint_returns_fresh(self, work: Path):
        """Invalid JSON returns a fresh default checkpoint."""
        (work / "pipeline_checkpoint.json").write_text("not valid json {{{")
        cp = load_checkpoint(work, job_id="j2", url="http://bad.com")
        assert cp.job_id == "j2"
        assert cp.stage == "download"
        assert cp.preprocess["done"] is False


class TestSaveAndLoad:
    def test_save_and_load_roundtrip(self, work: Path):
        """save then load preserves all fields."""
        cp = PipelineCheckpoint(job_id="j3", url="http://round.trip")
        cp.stage = "extract"
        cp.preprocess["done"] = True
        cp.preprocess["total_frames"] = 100
        cp.preprocess["kept_frame_indices"] = [1, 5, 10]
        cp.extract["total_boundaries"] = 5
        cp.extract["keyframes"] = ["/a/b.png", "/c/d.png"]

        save_checkpoint(work, cp)
        loaded = load_checkpoint(work, job_id="j3", url="http://round.trip")

        assert loaded.job_id == "j3"
        assert loaded.url == "http://round.trip"
        assert loaded.stage == "extract"
        assert loaded.preprocess["done"] is True
        assert loaded.preprocess["total_frames"] == 100
        assert loaded.preprocess["kept_frame_indices"] == [1, 5, 10]
        assert loaded.extract["total_boundaries"] == 5
        assert loaded.extract["keyframes"] == ["/a/b.png", "/c/d.png"]

    def test_atomic_write(self, work: Path):
        """Verify that save creates a tmp file and renames (no partial writes)."""
        cp = PipelineCheckpoint(job_id="j4", url="http://atomic.test")
        save_checkpoint(work, cp)

        # After save, the final file should exist and no .tmp file should remain
        assert (work / "pipeline_checkpoint.json").exists()
        assert not (work / "pipeline_checkpoint.json.tmp").exists()

        # Content should be valid JSON
        data = json.loads((work / "pipeline_checkpoint.json").read_text())
        assert data["job_id"] == "j4"


class TestUpdateFunctions:
    def test_update_preprocess_sampling_done(self, work: Path):
        """Updates correct fields for sampling completion."""
        cp = PipelineCheckpoint(job_id="j5", url="http://sample.done")
        update_preprocess_sampling_done(work, cp, total_frames=200)

        assert cp.preprocess["sampling_done"] is True
        assert cp.preprocess["total_frames"] == 200
        assert cp.preprocess["sampled_frames"] == 200

        # Verify it was persisted
        loaded = load_checkpoint(work, job_id="j5", url="http://sample.done")
        assert loaded.preprocess["sampling_done"] is True
        assert loaded.preprocess["total_frames"] == 200

    def test_update_preprocess_classify_done(self, work: Path):
        """Marks classify as done with correct metadata."""
        cp = PipelineCheckpoint(job_id="j6", url="http://classify.done")
        update_preprocess_classify_done(
            work, cp,
            classified_frames=150,
            kept_frames=30,
            kept_frame_indices=[2, 10, 20, 50],
            kept_frame_timestamps=[2.0, 10.0, 20.0, 50.0],
        )

        assert cp.preprocess["classify_done"] is True
        assert cp.preprocess["classified_frames"] == 150
        assert cp.preprocess["kept_frames"] == 30
        assert cp.preprocess["kept_frame_indices"] == [2, 10, 20, 50]
        assert cp.preprocess["kept_frame_timestamps"] == [2.0, 10.0, 20.0, 50.0]

    def test_update_extract_progress(self, work: Path):
        """Updates boundary count and keyframes."""
        cp = PipelineCheckpoint(job_id="j7", url="http://extract.prog")
        update_extract_progress(
            work, cp,
            total_boundaries=10,
            boundaries_processed=5,
            keyframes=["/tmp/slide_000.png", "/tmp/slide_001.png"],
            boundary_merges=[True, False, True, False, True],
        )

        assert cp.extract["total_boundaries"] == 10
        assert cp.extract["boundaries_processed"] == 5
        assert cp.extract["keyframes"] == ["/tmp/slide_000.png", "/tmp/slide_001.png"]
        assert cp.extract["boundary_merges"] == [True, False, True, False, True]

    def test_mark_stage_done(self, work: Path):
        """Advances stage and sets done=True."""
        cp = PipelineCheckpoint(job_id="j8", url="http://mark.done")
        mark_stage_done(work, cp, "preprocess", next_stage="extract")

        assert cp.preprocess["done"] is True
        assert cp.stage == "extract"

        # Verify persistence
        loaded = load_checkpoint(work, job_id="j8", url="http://mark.done")
        assert loaded.preprocess["done"] is True
        assert loaded.stage == "extract"
