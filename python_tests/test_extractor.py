"""Tests for the new pipeline-based extractor orchestrator."""
from __future__ import annotations

import sys
import threading
from pathlib import Path
from unittest.mock import patch
import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))

from engine.extractor import run_extraction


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
