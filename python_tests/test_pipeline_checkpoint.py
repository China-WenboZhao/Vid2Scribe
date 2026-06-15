import json
import sys
from pathlib import Path
import pytest
sys.path.insert(0, str(Path(__file__).parent.parent))

from engine.pipeline.checkpoint import (
    PipelineCheckpoint,
    load_checkpoint,
    save_checkpoint,
    update_download,
    update_preprocess_progress,
    update_extract_progress,
    mark_stage_done,
)


@pytest.fixture
def work_dir(tmp_path):
    return tmp_path


def test_load_returns_fresh_when_missing(work_dir):
    cp = load_checkpoint(work_dir, job_id="j1", url="https://a.com")
    assert cp.job_id == "j1"
    assert cp.stage == "download"
    assert cp.download["done"] is False


def test_save_and_load_roundtrip(work_dir):
    cp = load_checkpoint(work_dir, job_id="j1", url="https://a.com")
    cp.download["title"] = "My Video"
    save_checkpoint(work_dir, cp)
    loaded = load_checkpoint(work_dir, job_id="j1", url="https://a.com")
    assert loaded.download["title"] == "My Video"


def test_update_download_marks_done(work_dir):
    cp = load_checkpoint(work_dir, job_id="j1", url="https://a.com")
    update_download(work_dir, cp, video_path="/tmp/video.mp4", title="My Video")
    loaded = load_checkpoint(work_dir, job_id="j1", url="https://a.com")
    assert loaded.download["done"] is True
    assert loaded.download["video_path"] == "/tmp/video.mp4"
    assert loaded.stage == "preprocess"


def test_update_preprocess_progress(work_dir):
    cp = load_checkpoint(work_dir, job_id="j1", url="https://a.com")
    update_preprocess_progress(work_dir, cp,
        total_frames=100, sampled_frames=100,
        classified_frames=60, kept_frames=40, groups_formed=8,
    )
    loaded = load_checkpoint(work_dir, job_id="j1", url="https://a.com")
    assert loaded.preprocess["classified_frames"] == 60
    assert loaded.preprocess["groups_formed"] == 8


def test_mark_stage_done_advances(work_dir):
    cp = load_checkpoint(work_dir, job_id="j1", url="https://a.com")
    mark_stage_done(work_dir, cp, "download", next_stage="preprocess")
    loaded = load_checkpoint(work_dir, job_id="j1", url="https://a.com")
    assert loaded.download["done"] is True
    assert loaded.stage == "preprocess"


def test_update_extract_progress(work_dir):
    cp = load_checkpoint(work_dir, job_id="j1", url="https://a.com")
    update_extract_progress(work_dir, cp,
        total_boundaries=20, boundaries_processed=5,
        keyframes=["/tmp/slide_001.png"],
    )
    loaded = load_checkpoint(work_dir, job_id="j1", url="https://a.com")
    assert loaded.extract["boundaries_processed"] == 5
    assert "/tmp/slide_001.png" in loaded.extract["keyframes"]
