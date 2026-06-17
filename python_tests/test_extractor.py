"""Tests for the new pipeline-based extractor orchestrator."""
from __future__ import annotations

import sys
import threading
from pathlib import Path
from unittest.mock import patch
import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))

from engine.extractor import run_extraction, cleanup_work_dir


@pytest.fixture
def work_dir(tmp_path):
    return tmp_path


def _noop_stage(jid, s): pass
def _noop_progress(jid, s, pct, d): pass


def test_run_extraction_calls_all_three_stages(work_dir):
    with patch("engine.extractor.run_download") as mock_dl, \
         patch("engine.extractor.run_preprocess") as mock_pre, \
         patch("engine.extractor.run_extract") as mock_ext:
        mock_dl.return_value = work_dir / "video.mp4"
        mock_pre.return_value = []
        mock_ext.return_value = []
        run_extraction("job-1", "https://example.com", _noop_stage, work_dir=work_dir)

    assert mock_dl.called
    assert mock_pre.called
    assert mock_ext.called


def test_run_extraction_forwards_stop_event(work_dir):
    stop_event = threading.Event()
    stop_event.set()

    stops_received = []

    def mock_dl(**kwargs):
        stops_received.append(kwargs.get("stop"))
        raise StopIteration("stopped")

    with patch("engine.extractor.run_download", side_effect=mock_dl):
        run_extraction("job-1", "https://example.com", _noop_stage,
                       stop_event=stop_event, work_dir=work_dir)

    assert len(stops_received) == 1
    assert stops_received[0] is not None  # StopQueue was created and passed


def test_run_extraction_forwards_title_callback(work_dir):
    titles = []

    def mock_dl(**kwargs):
        if kwargs.get("on_title"):
            kwargs["on_title"]("job-1", "CS229 Lecture 1")
        return work_dir / "video.mp4"

    with patch("engine.extractor.run_download", side_effect=mock_dl), \
         patch("engine.extractor.run_preprocess", return_value=[]), \
         patch("engine.extractor.run_extract", return_value=[]):
        run_extraction("job-1", "https://example.com", _noop_stage,
                       on_title=lambda jid, t: titles.append(t),
                       work_dir=work_dir)

    assert "CS229 Lecture 1" in titles


def test_run_extraction_handles_stop_iteration_gracefully(work_dir):
    """StopIteration from any stage should not propagate as exception."""
    with patch("engine.extractor.run_download", side_effect=StopIteration("stopped")):
        # Should NOT raise
        run_extraction("job-1", "https://example.com", _noop_stage, work_dir=work_dir)


def test_cleanup_removes_temp_artifacts_keeps_slides_and_video(work_dir):
    """cleanup_work_dir removes _samples/ and _features.npz but keeps
    slide PNGs, the checkpoint, and the video (needed for notes generation)."""
    (work_dir / "video.mp4").write_bytes(b"video")
    (work_dir / "pipeline_checkpoint.json").write_bytes(b"{}")
    (work_dir / "_features.npz").write_bytes(b"features")
    samples = work_dir / "_samples"
    samples.mkdir()
    (samples / "sample_00001.jpg").write_bytes(b"frame")
    (work_dir / "slide_000_1.00s.png").write_bytes(b"png")
    (work_dir / "slide_001_3.00s.png").write_bytes(b"png")

    cleanup_work_dir(work_dir)

    # Temp intermediates gone.
    assert not (work_dir / "_samples").exists()
    assert not (work_dir / "_features.npz").exists()
    # Video kept for notes generation.
    assert (work_dir / "video.mp4").exists()
    # Deliverables survive.
    assert (work_dir / "slide_000_1.00s.png").exists()
    assert (work_dir / "slide_001_3.00s.png").exists()
    assert (work_dir / "pipeline_checkpoint.json").exists()


def test_cleanup_tolerates_missing_files(work_dir):
    """cleanup_work_dir is safe to call even when some artifacts don't exist."""
    # Should not raise even on a nearly-empty work_dir.
    cleanup_work_dir(work_dir)


def test_cleanup_keeps_all_video_variants(work_dir):
    (work_dir / "video.mkv").write_bytes(b"video")
    (work_dir / "video.webm").write_bytes(b"video")
    cleanup_work_dir(work_dir)
    assert (work_dir / "video.mkv").exists()
    assert (work_dir / "video.webm").exists()


def test_run_extraction_cleans_up_after_extract(work_dir):
    """After all stages complete, temp artifacts are removed automatically."""
    # Pre-populate temp artifacts.
    (work_dir / "video.mp4").write_bytes(b"v")
    samples = work_dir / "_samples"
    samples.mkdir()
    (samples / "sample_00001.jpg").write_bytes(b"f")
    (work_dir / "_features.npz").write_bytes(b"f")

    keyframe = work_dir / "slide_000_1.00s.png"
    keyframe.write_bytes(b"png")

    with patch("engine.extractor.run_download", return_value=work_dir / "video.mp4"), \
         patch("engine.extractor.run_preprocess", return_value=[]), \
         patch("engine.extractor.run_extract", return_value=[keyframe]):
        run_extraction("job-1", "https://example.com", _noop_stage, work_dir=work_dir)

    assert (work_dir / "video.mp4").exists()
    assert not (work_dir / "_samples").exists()
    assert not (work_dir / "_features.npz").exists()
    assert keyframe.exists()


def test_run_extraction_skips_cleanup_on_stop(work_dir):
    """If extraction is paused/stopped mid-run, temp artifacts are kept for resume."""
    (work_dir / "video.mp4").write_bytes(b"v")

    with patch("engine.extractor.run_download", side_effect=StopIteration("paused")):
        run_extraction("job-1", "https://example.com", _noop_stage, work_dir=work_dir)

    assert (work_dir / "video.mp4").exists()


def test_run_extraction_passes_work_dir_to_stages(work_dir):
    received_dirs = []

    def mock_dl(**kwargs):
        received_dirs.append(kwargs.get("work_dir"))
        return work_dir / "video.mp4"

    with patch("engine.extractor.run_download", side_effect=mock_dl), \
         patch("engine.extractor.run_preprocess", return_value=[]), \
         patch("engine.extractor.run_extract", return_value=[]):
        run_extraction("job-1", "https://example.com", _noop_stage, work_dir=work_dir)

    assert received_dirs[0] == work_dir
