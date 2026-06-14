"""Tests for the real extractor wrapper.

These tests mock lazy_ocr so they don't require the actual model or a
real video URL — they verify the wrapping logic: stage events, checkpoint
writes, stop_event handling, and title extraction.
"""
from __future__ import annotations

import sys
import tempfile
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))

from engine.checkpoint import CheckpointData, read_checkpoint
from engine.extractor import run_extraction


@pytest.fixture
def work_dir(tmp_path):
    return tmp_path


def _make_mock_result(timestamps=None, keyframes=None, title="Test Video"):
    result = MagicMock()
    result.timestamps = timestamps or [1.0, 5.0, 10.0]
    result.keyframes = keyframes or []
    result.metadata = {"title": title}
    return result


def test_stage_events_emitted(work_dir):
    """on_stage is called for each pipeline stage."""
    events = []

    with patch("engine.extractor._run_lazy_ocr") as mock_run:
        mock_run.return_value = _make_mock_result()
        run_extraction("job-1", "https://example.com", lambda jid, s: events.append(s), work_dir=work_dir)

    assert "download" in events
    assert "preprocess" in events
    assert "extract" in events


def test_checkpoint_written_after_each_stage(work_dir):
    """Checkpoint file is created and updated as stages complete."""
    with patch("engine.extractor._run_lazy_ocr") as mock_run:
        mock_run.return_value = _make_mock_result()
        run_extraction("job-1", "https://example.com", lambda jid, s: None, work_dir=work_dir)

    cp = read_checkpoint(work_dir)
    assert cp is not None
    assert "extract" in cp.completed_stages


def test_stop_event_halts_before_next_stage(work_dir):
    """If stop_event is set during a stage, subsequent stages are skipped."""
    import threading
    stop = threading.Event()
    events = []

    def on_stage(jid, stage):
        events.append(stage)
        if stage == "download":
            stop.set()

    with patch("engine.extractor._run_lazy_ocr") as mock_run:
        mock_run.return_value = _make_mock_result()
        run_extraction("job-1", "https://example.com", on_stage, stop_event=stop, work_dir=work_dir)

    assert "download" in events
    assert "extract" not in events


def test_title_event_emitted(work_dir):
    """A title event is emitted once the title is known (after download)."""
    title_events = []

    def on_stage(jid, stage):
        pass

    with patch("engine.extractor._run_lazy_ocr") as mock_run:
        mock_run.return_value = _make_mock_result(title="CS229 Lecture 1")
        run_extraction(
            "job-1", "https://example.com", on_stage,
            on_title=lambda jid, t: title_events.append(t),
            work_dir=work_dir,
        )

    assert "CS229 Lecture 1" in title_events


def test_resume_skips_completed_stages(work_dir):
    """If checkpoint shows download already done, download stage is skipped."""
    from engine.checkpoint import CheckpointData, write_checkpoint
    cp = CheckpointData(
        job_id="job-1",
        url="https://example.com",
        completed_stages=["download"],
        current_stage="preprocess",
        title="My Video",
        keyframes=[],
    )
    write_checkpoint(work_dir, cp)

    events = []

    with patch("engine.extractor._run_lazy_ocr") as mock_run:
        mock_run.return_value = _make_mock_result()
        run_extraction("job-1", "https://example.com", lambda jid, s: events.append(s), work_dir=work_dir)

    assert "download" not in events
    assert "preprocess" in events
    assert "extract" in events
