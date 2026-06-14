import json
import tempfile
from pathlib import Path

import pytest

import sys
sys.path.insert(0, str(Path(__file__).parent.parent))

from engine.checkpoint import (
    CheckpointData,
    write_checkpoint,
    read_checkpoint,
    mark_stage_complete,
)


@pytest.fixture
def work_dir(tmp_path):
    return tmp_path


def test_write_and_read_roundtrip(work_dir):
    cp = CheckpointData(
        job_id="job-1",
        url="https://example.com",
        completed_stages=[],
        current_stage="download",
        title=None,
        keyframes=[],
    )
    write_checkpoint(work_dir, cp)
    loaded = read_checkpoint(work_dir)
    assert loaded is not None
    assert loaded.job_id == "job-1"
    assert loaded.current_stage == "download"
    assert loaded.completed_stages == []


def test_read_returns_none_when_missing(work_dir):
    assert read_checkpoint(work_dir) is None


def test_mark_stage_complete(work_dir):
    cp = CheckpointData(
        job_id="job-1",
        url="https://example.com",
        completed_stages=["download"],
        current_stage="preprocess",
        title=None,
        keyframes=[],
    )
    write_checkpoint(work_dir, cp)
    mark_stage_complete(work_dir, "preprocess", next_stage="extract")
    loaded = read_checkpoint(work_dir)
    assert "preprocess" in loaded.completed_stages
    assert loaded.current_stage == "extract"


def test_mark_stage_complete_final_stage(work_dir):
    cp = CheckpointData(
        job_id="job-1",
        url="https://example.com",
        completed_stages=["download", "preprocess"],
        current_stage="extract",
        title="My Lecture",
        keyframes=[],
    )
    write_checkpoint(work_dir, cp)
    mark_stage_complete(work_dir, "extract", next_stage=None)
    loaded = read_checkpoint(work_dir)
    assert "extract" in loaded.completed_stages
    assert loaded.current_stage is None


def test_title_and_keyframes_persist(work_dir):
    cp = CheckpointData(
        job_id="job-1",
        url="https://example.com",
        completed_stages=[],
        current_stage="download",
        title="CS229 Lecture 1",
        keyframes=["/tmp/slide_001.png", "/tmp/slide_002.png"],
    )
    write_checkpoint(work_dir, cp)
    loaded = read_checkpoint(work_dir)
    assert loaded.title == "CS229 Lecture 1"
    assert loaded.keyframes == ["/tmp/slide_001.png", "/tmp/slide_002.png"]
