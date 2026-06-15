import sys
from pathlib import Path
from unittest.mock import patch
import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))

from engine.pipeline.checkpoint import PipelineCheckpoint, load_checkpoint, save_checkpoint
from engine.pipeline.stop_queue import StopQueue
from engine.pipeline.download import run_download


@pytest.fixture
def work_dir(tmp_path):
    return tmp_path


def _make_fake_video(work_dir):
    p = work_dir / "video.mp4"
    p.write_bytes(b"fake video")
    return p


def test_run_download_calls_on_stage(work_dir):
    stages = []
    with patch("engine.pipeline.download.download_video") as mock_dl:
        mock_dl.return_value = _make_fake_video(work_dir)
        with patch("engine.pipeline.download._extract_title", return_value="My Video"):
            run_download(
                work_dir=work_dir,
                url="https://example.com",
                on_stage=lambda jid, s: stages.append(s),
                job_id="j1",
            )
    assert "download" in stages


def test_run_download_writes_checkpoint(work_dir):
    with patch("engine.pipeline.download.download_video") as mock_dl:
        mock_dl.return_value = _make_fake_video(work_dir)
        with patch("engine.pipeline.download._extract_title", return_value="Test"):
            run_download(
                work_dir=work_dir,
                url="https://example.com",
                on_stage=lambda jid, s: None,
                job_id="j1",
            )
    cp = load_checkpoint(work_dir, job_id="j1", url="https://example.com")
    assert cp.download["done"] is True
    assert cp.stage == "preprocess"


def test_run_download_skips_if_already_done(work_dir):
    cp = PipelineCheckpoint(job_id="j1", url="https://example.com")
    cp.download["done"] = True
    cp.download["video_path"] = str(work_dir / "video.mp4")
    cp.stage = "preprocess"
    _make_fake_video(work_dir)
    save_checkpoint(work_dir, cp)

    with patch("engine.pipeline.download.download_video") as mock_dl:
        run_download(
            work_dir=work_dir,
            url="https://example.com",
            on_stage=lambda jid, s: None,
            job_id="j1",
        )
    mock_dl.assert_not_called()


def test_run_download_emits_title_event(work_dir):
    titles = []
    with patch("engine.pipeline.download.download_video") as mock_dl:
        mock_dl.return_value = _make_fake_video(work_dir)
        with patch("engine.pipeline.download._extract_title", return_value="CS229 Lec 1"):
            run_download(
                work_dir=work_dir,
                url="https://example.com",
                on_stage=lambda jid, s: None,
                on_title=lambda jid, t: titles.append(t),
                job_id="j1",
            )
    assert "CS229 Lec 1" in titles
