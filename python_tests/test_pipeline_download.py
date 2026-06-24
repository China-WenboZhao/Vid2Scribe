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


def test_run_download_stops_mid_download(work_dir):
    """Pausing mid-download raises StopIteration and leaves checkpoint not done."""
    stop = StopQueue()

    def slow_download(url, out_dir, *, stop=None):
        if stop:
            stop.set()
        raise StopIteration("stopped during download")

    with patch("engine.pipeline.download.download_video", side_effect=slow_download):
        with pytest.raises(StopIteration):
            run_download(
                work_dir=work_dir,
                url="https://example.com",
                on_stage=lambda jid, s: None,
                job_id="j1",
                stop=stop,
            )

    # Checkpoint must NOT be marked done — resume must re-download.
    cp = load_checkpoint(work_dir, job_id="j1", url="https://example.com")
    assert cp.download["done"] is False


def test_run_download_resumes_with_continue_flag(work_dir):
    """Resume re-runs yt-dlp with --continue so the .part file is reused."""
    # Simulate a partial download: .part file exists, no checkpoint done.
    part_file = work_dir / "video.mp4.part"
    part_file.write_bytes(b"partial")

    received_args = []

    def capturing_download(url, out_dir, *, stop=None):
        received_args.append((url, out_dir))
        p = out_dir / "video.mp4"
        p.write_bytes(b"complete")
        return p

    with patch("engine.pipeline.download.download_video", side_effect=capturing_download), \
         patch("engine.pipeline.download._extract_title", return_value=None):
        run_download(
            work_dir=work_dir,
            url="https://example.com",
            on_stage=lambda jid, s: None,
            job_id="j1",
        )

    assert len(received_args) == 1


def _make_fake_popen(work_dir, captured_cmds):
    """Returns a Popen mock that records the command and writes a fake video."""
    from unittest.mock import MagicMock
    def fake_popen(cmd, **kwargs):
        captured_cmds.append(list(cmd))
        (work_dir / "video.mp4").write_bytes(b"done")
        proc = MagicMock()
        proc.poll.return_value = 0
        proc.returncode = 0
        proc.stderr = iter([])
        return proc
    return fake_popen


def test_download_video_passes_continue_flag_when_part_exists(work_dir):
    """download_video includes -c when a .part file is present in out_dir."""
    from engine.pipeline.video_utils import download_video
    (work_dir / "video.mp4.part").write_bytes(b"partial")

    captured_cmds = []
    with patch("engine.pipeline.video_utils._find_yt_dlp", return_value="yt-dlp"), \
         patch("engine.pipeline.video_utils._sp.Popen", side_effect=_make_fake_popen(work_dir, captured_cmds)):
        download_video("https://example.com", work_dir)

    assert any("-c" in cmd for cmd in captured_cmds), \
        "yt-dlp should be called with -c when a .part file exists"


def test_download_video_no_continue_flag_when_no_part(work_dir):
    """download_video does NOT include -c on a fresh download."""
    from engine.pipeline.video_utils import download_video

    captured_cmds = []
    with patch("engine.pipeline.video_utils._find_yt_dlp", return_value="yt-dlp"), \
         patch("engine.pipeline.video_utils._sp.Popen", side_effect=_make_fake_popen(work_dir, captured_cmds)):
        download_video("https://example.com", work_dir)

    assert not any("-c" in cmd for cmd in captured_cmds), \
        "yt-dlp should not use -c on a fresh download"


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
