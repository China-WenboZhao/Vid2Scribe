"""Tests for sidecar.py — IPC protocol (mock stdin/stdout)."""
from __future__ import annotations

import io
import json
import sys
import threading
import time
from pathlib import Path
from unittest.mock import patch, MagicMock

import pytest

from sidecar import emit, main, handle_start, _export_pdf


class TestEmit:
    def test_emit_outputs_json_line(self):
        """emit() writes a JSON line to stdout."""
        buf = io.StringIO()
        with patch.object(sys, "stdout", buf):
            emit({"type": "progress", "jobId": "j1", "stage": "download", "pct": 50, "detail": "half"})

        output = buf.getvalue().strip()
        parsed = json.loads(output)
        assert parsed["type"] == "progress"
        assert parsed["jobId"] == "j1"
        assert parsed["pct"] == 50


class TestMainLoop:
    def test_main_handles_start_command(self):
        """main() dispatches a start command without crashing."""
        # We use a minimal start command that will fail gracefully
        # (no actual video) but won't crash the main loop.
        cmd = json.dumps({
            "type": "start",
            "jobId": "test-job",
            "stage": "download",
            "workDir": "/tmp/nonexistent-vid2scribe-test",
            "url": "http://example.com/video",
        })
        stdin = io.StringIO(cmd + "\n")
        events: list[dict] = []

        with patch("sidecar.emit", side_effect=lambda e: events.append(e)):
            main(stdin=stdin)

        # Give the background thread a moment to run
        time.sleep(0.3)

        # The command should have been dispatched (thread started).
        # We don't assert specific events since download will fail,
        # but main() should not raise.

    def test_main_handles_pause_command(self):
        """main() handles a pause command for a running job."""
        # Start a job then immediately pause it
        start_cmd = json.dumps({
            "type": "start",
            "jobId": "pause-job",
            "stage": "download",
            "workDir": "/tmp/nonexistent-vid2scribe-pause",
            "url": "http://example.com/video",
        })
        pause_cmd = json.dumps({"type": "pause", "jobId": "pause-job"})
        stdin = io.StringIO(start_cmd + "\n" + pause_cmd + "\n")
        events: list[dict] = []

        with patch("sidecar.emit", side_effect=lambda e: events.append(e)):
            main(stdin=stdin)

        # main should process both commands without error
        time.sleep(0.3)

    def test_main_handles_delete_command(self):
        """main() handles a delete command (no running thread case)."""
        import tempfile
        import os

        # Create a temp dir to delete
        tmpdir = tempfile.mkdtemp(prefix="vid2scribe_test_delete_")
        assert os.path.isdir(tmpdir)

        delete_cmd = json.dumps({
            "type": "delete",
            "jobId": "del-job",
            "workDir": tmpdir,
        })
        stdin = io.StringIO(delete_cmd + "\n")

        with patch("sidecar.emit"):
            main(stdin=stdin)

        time.sleep(0.2)
        # The directory should have been removed
        assert not os.path.exists(tmpdir)

    def test_main_ignores_malformed_json(self):
        """main() skips malformed JSON lines without crashing."""
        lines = "not json at all\n{\"type\": \"unknown_command\"}\n\n"
        stdin = io.StringIO(lines)

        # Should not raise
        main(stdin=stdin)


class TestHandleStart:
    def test_handle_start_download_stage(self, tmp_path):
        """Download stage calls run_download and emits done."""
        work_dir = tmp_path / "work"
        work_dir.mkdir()
        stop_events: dict = {}
        delete_dirs: dict = {}
        events: list[dict] = []

        with patch("sidecar.emit", side_effect=lambda e: events.append(e)), \
             patch("sidecar.run_download") as mock_dl:
            handle_start(
                job_id="dl-job",
                stage="download",
                work_dir=str(work_dir),
                url="http://example.com/video.mp4",
                video_path="",
                title="",
                keyframes=[],
                browser_for_cookies="",
                stop_events=stop_events,
                delete_dirs=delete_dirs,
            )
            time.sleep(0.5)

        mock_dl.assert_called_once()
        # Should have emitted done
        done_events = [e for e in events if e.get("type") == "done"]
        assert len(done_events) == 1
        assert done_events[0]["jobId"] == "dl-job"

    def test_handle_start_extract_stage(self, tmp_path):
        """Extract stage calls preprocess+extract, emits done with keyframes."""
        work_dir = tmp_path / "work"
        work_dir.mkdir()
        stop_events: dict = {}
        delete_dirs: dict = {}
        events: list[dict] = []

        mock_checkpoint = MagicMock()
        mock_checkpoint.extract = {"keyframes": ["/path/kf1.png", "/path/kf2.png"]}

        with patch("sidecar.emit", side_effect=lambda e: events.append(e)), \
             patch("sidecar.run_preprocess", return_value=[{"group": 1}]) as mock_pre, \
             patch("sidecar.run_extract") as mock_ext, \
             patch("sidecar.cleanup_work_dir") as mock_cleanup, \
             patch("sidecar.load_checkpoint", return_value=mock_checkpoint) as mock_cp:
            handle_start(
                job_id="ext-job",
                stage="extract",
                work_dir=str(work_dir),
                url="",
                video_path=str(tmp_path / "video.mp4"),
                title="",
                keyframes=[],
                browser_for_cookies="",
                stop_events=stop_events,
                delete_dirs=delete_dirs,
            )
            time.sleep(0.5)

        mock_pre.assert_called_once()
        mock_ext.assert_called_once()
        mock_cleanup.assert_called_once()
        mock_cp.assert_called_once()

        done_events = [e for e in events if e.get("type") == "done"]
        assert len(done_events) == 1
        assert done_events[0]["keyframes"] == ["/path/kf1.png", "/path/kf2.png"]

    def test_handle_start_generate_stage(self, tmp_path):
        """Generate stage calls generate_notes, emits notes_chunk and done."""
        work_dir = tmp_path / "work"
        work_dir.mkdir()
        stop_events: dict = {}
        delete_dirs: dict = {}
        events: list[dict] = []

        def fake_generate_notes(title, keyframes, work_dir, on_chunk, stop):
            on_chunk("# Hello")
            return str(work_dir / "notes.md")

        with patch("sidecar.emit", side_effect=lambda e: events.append(e)), \
             patch("sidecar.generate_notes", side_effect=fake_generate_notes):
            handle_start(
                job_id="gen-job",
                stage="generate",
                work_dir=str(work_dir),
                url="",
                video_path="",
                title="My Lecture",
                keyframes=["/kf/1.png"],
                browser_for_cookies="",
                stop_events=stop_events,
                delete_dirs=delete_dirs,
            )
            time.sleep(0.5)

        chunk_events = [e for e in events if e.get("type") == "notes_chunk"]
        assert len(chunk_events) == 1
        assert chunk_events[0]["chunk"] == "# Hello"

        done_events = [e for e in events if e.get("type") == "done"]
        assert len(done_events) == 1
        assert "notesPath" in done_events[0]

    def test_handle_start_unknown_stage_emits_error(self, tmp_path):
        """Unknown stage emits an error event."""
        work_dir = tmp_path / "work"
        work_dir.mkdir()
        stop_events: dict = {}
        delete_dirs: dict = {}
        events: list[dict] = []

        with patch("sidecar.emit", side_effect=lambda e: events.append(e)):
            handle_start(
                job_id="bad-job",
                stage="nonexistent_stage",
                work_dir=str(work_dir),
                url="",
                video_path="",
                title="",
                keyframes=[],
                browser_for_cookies="",
                stop_events=stop_events,
                delete_dirs=delete_dirs,
            )
            time.sleep(0.5)

        error_events = [e for e in events if e.get("type") == "error"]
        assert len(error_events) == 1
        assert "nonexistent_stage" in error_events[0]["message"]

    def test_handle_start_stop_event_no_error(self, tmp_path):
        """StopIteration from a stage does not emit error."""
        work_dir = tmp_path / "work"
        work_dir.mkdir()
        stop_events: dict = {}
        delete_dirs: dict = {}
        events: list[dict] = []

        with patch("sidecar.emit", side_effect=lambda e: events.append(e)), \
             patch("sidecar.run_download", side_effect=StopIteration):
            handle_start(
                job_id="stop-job",
                stage="download",
                work_dir=str(work_dir),
                url="http://example.com/v.mp4",
                video_path="",
                title="",
                keyframes=[],
                browser_for_cookies="",
                stop_events=stop_events,
                delete_dirs=delete_dirs,
            )
            time.sleep(0.5)

        error_events = [e for e in events if e.get("type") == "error"]
        assert len(error_events) == 0

    def test_handle_start_cancels_existing_job(self, tmp_path):
        """Starting a new job for same ID sets the old stop event."""
        work_dir = tmp_path / "work"
        work_dir.mkdir()
        stop_events: dict = {}
        delete_dirs: dict = {}

        # Pre-populate stop_events with an existing event for the job
        old_event = threading.Event()
        stop_events["dup-job"] = old_event

        with patch("sidecar.emit"), \
             patch("sidecar.run_download"):
            handle_start(
                job_id="dup-job",
                stage="download",
                work_dir=str(work_dir),
                url="http://example.com/v.mp4",
                video_path="",
                title="",
                keyframes=[],
                browser_for_cookies="",
                stop_events=stop_events,
                delete_dirs=delete_dirs,
            )
            time.sleep(0.3)

        # The old event should have been set (cancelling the old job)
        assert old_event.is_set()


class TestExportPdf:
    def test_export_pdf_rewrites_urls(self, tmp_path):
        """vid2scribe:// URLs are rewritten to file:// before rendering."""
        notes = tmp_path / "notes.md"
        notes.write_text(
            "# Title\n\n"
            "![slide](vid2scribe://file/Users/me/slides/img1.png)\n"
            "![slide](vid2scribe://file/Users/me/slides/img%202.png)\n",
            encoding="utf-8",
        )
        output = tmp_path / "output.pdf"

        # Create mock modules for the lazy imports inside _export_pdf
        mock_markdown_mod = MagicMock()
        mock_markdown_mod.markdown = MagicMock(return_value="<p>rendered</p>")

        mock_html_instance = MagicMock()
        mock_weasyprint_mod = MagicMock()
        mock_weasyprint_mod.HTML = MagicMock(return_value=mock_html_instance)

        with patch.dict(sys.modules, {
            "markdown": mock_markdown_mod,
            "weasyprint": mock_weasyprint_mod,
        }):
            _export_pdf(str(notes), str(output))

        # Verify markdown was called with rewritten URLs
        call_args = mock_markdown_mod.markdown.call_args[0][0]
        assert "vid2scribe://" not in call_args
        assert "file://Users/me/slides/img1.png" in call_args
        # %20 should have been decoded back to a space
        assert "file://Users/me/slides/img 2.png" in call_args

        # Verify weasyprint was called
        mock_weasyprint_mod.HTML.assert_called_once()
        mock_html_instance.write_pdf.assert_called_once_with(str(output))

    def test_export_pdf_raises_on_missing_deps(self, tmp_path):
        """Raises RuntimeError if markdown/weasyprint not installed."""
        notes = tmp_path / "notes.md"
        notes.write_text("# Hello\n", encoding="utf-8")
        output = tmp_path / "out.pdf"

        # Remove both modules from sys.modules so the import inside _export_pdf fails
        with patch.dict(sys.modules, {"markdown": None, "weasyprint": None}):
            with pytest.raises((RuntimeError, ImportError, ModuleNotFoundError)):
                _export_pdf(str(notes), str(output))


class TestMakeStopQueue:
    def test_make_stop_queue_bridges_already_set_event(self):
        """When stop_event is already set, the StopQueue is immediately set."""
        from sidecar import _make_stop_queue

        stop_event = threading.Event()
        stop_event.set()  # pre-set

        sq = _make_stop_queue(stop_event)
        # Should be set immediately since stop_event was pre-set
        assert sq.is_set()


class TestHandleStartTranscribe:
    def test_handle_start_transcribe_stage(self, tmp_path):
        """Transcribe stage calls run_transcribe and emits done."""
        work_dir = tmp_path / "work"
        work_dir.mkdir()
        stop_events: dict = {}
        delete_dirs: dict = {}
        events: list[dict] = []

        with patch("sidecar.emit", side_effect=lambda e: events.append(e)), \
             patch("sidecar.run_transcribe", return_value=Path("/path/transcript.json")) as mock_tr:
            handle_start(
                job_id="tr-job",
                stage="transcribe",
                work_dir=str(work_dir),
                url="http://example.com/video",
                video_path="",
                title="",
                keyframes=[],
                browser_for_cookies="chrome",
                stop_events=stop_events,
                delete_dirs=delete_dirs,
            )
            time.sleep(0.5)

        mock_tr.assert_called_once()
        done_events = [e for e in events if e.get("type") == "done"]
        assert len(done_events) == 1
        assert done_events[0]["transcriptPath"] == "/path/transcript.json"

    def test_handle_start_transcribe_no_transcript(self, tmp_path):
        """Transcribe stage emits done with None transcriptPath when no transcript."""
        work_dir = tmp_path / "work"
        work_dir.mkdir()
        stop_events: dict = {}
        delete_dirs: dict = {}
        events: list[dict] = []

        with patch("sidecar.emit", side_effect=lambda e: events.append(e)), \
             patch("sidecar.run_transcribe", return_value=None):
            handle_start(
                job_id="tr-job2",
                stage="transcribe",
                work_dir=str(work_dir),
                url="http://example.com/video",
                video_path="",
                title="",
                keyframes=[],
                browser_for_cookies="",
                stop_events=stop_events,
                delete_dirs=delete_dirs,
            )
            time.sleep(0.5)

        done_events = [e for e in events if e.get("type") == "done"]
        assert len(done_events) == 1
        assert done_events[0]["transcriptPath"] is None


class TestHandleStartDownloadWithBrowser:
    def test_handle_start_download_with_browser_cookies(self, tmp_path):
        """Download stage sets YT_DLP_COOKIES_BROWSER env when browser_for_cookies is set."""
        import os
        work_dir = tmp_path / "work"
        work_dir.mkdir()
        stop_events: dict = {}
        delete_dirs: dict = {}
        events: list[dict] = []
        captured_env = {}

        def capture_env_download(**kwargs):
            captured_env["YT_DLP_COOKIES_BROWSER"] = os.environ.get("YT_DLP_COOKIES_BROWSER")

        with patch("sidecar.emit", side_effect=lambda e: events.append(e)), \
             patch("sidecar.run_download", side_effect=capture_env_download):
            handle_start(
                job_id="dl-browser-job",
                stage="download",
                work_dir=str(work_dir),
                url="http://example.com/video.mp4",
                video_path="",
                title="",
                keyframes=[],
                browser_for_cookies="firefox",
                stop_events=stop_events,
                delete_dirs=delete_dirs,
            )
            time.sleep(0.5)

        assert captured_env.get("YT_DLP_COOKIES_BROWSER") == "firefox"


class TestHandleStartCallbacks:
    def test_handle_start_on_title_called(self, tmp_path):
        """Download stage emits title event via on_title callback."""
        work_dir = tmp_path / "work"
        work_dir.mkdir()
        stop_events: dict = {}
        delete_dirs: dict = {}
        events: list[dict] = []

        def fake_download(**kwargs):
            # Simulate on_title being called by download stage
            kwargs["on_title"](kwargs["job_id"], "Video Title")

        with patch("sidecar.emit", side_effect=lambda e: events.append(e)), \
             patch("sidecar.run_download", side_effect=fake_download):
            handle_start(
                job_id="title-job",
                stage="download",
                work_dir=str(work_dir),
                url="http://example.com/video.mp4",
                video_path="",
                title="",
                keyframes=[],
                browser_for_cookies="",
                stop_events=stop_events,
                delete_dirs=delete_dirs,
            )
            time.sleep(0.5)

        title_events = [e for e in events if e.get("type") == "title"]
        assert len(title_events) == 1
        assert title_events[0]["title"] == "Video Title"

    def test_handle_start_on_progress_called(self, tmp_path):
        """Extract stage emits progress events via on_progress callback."""
        work_dir = tmp_path / "work"
        work_dir.mkdir()
        stop_events: dict = {}
        delete_dirs: dict = {}
        events: list[dict] = []

        mock_checkpoint = MagicMock()
        mock_checkpoint.extract = {"keyframes": []}

        def fake_preprocess(**kwargs):
            kwargs["on_progress"](kwargs["job_id"], "extract", 50, "half done")
            return []

        with patch("sidecar.emit", side_effect=lambda e: events.append(e)), \
             patch("sidecar.run_preprocess", side_effect=fake_preprocess), \
             patch("sidecar.run_extract"), \
             patch("sidecar.cleanup_work_dir"), \
             patch("sidecar.load_checkpoint", return_value=mock_checkpoint):
            handle_start(
                job_id="prog-job",
                stage="extract",
                work_dir=str(work_dir),
                url="",
                video_path=str(tmp_path / "video.mp4"),
                title="",
                keyframes=[],
                browser_for_cookies="",
                stop_events=stop_events,
                delete_dirs=delete_dirs,
            )
            time.sleep(0.5)

        progress_events = [e for e in events if e.get("type") == "progress"]
        assert len(progress_events) >= 1
        assert progress_events[0]["pct"] == 50
        assert progress_events[0]["detail"] == "half done"


class TestMaybeWipe:
    def test_maybe_wipe_deletes_dir(self, tmp_path):
        """_maybe_wipe removes directory when job_id is in delete_dirs."""
        from sidecar import _maybe_wipe

        work_dir = tmp_path / "to_delete"
        work_dir.mkdir()
        (work_dir / "file.txt").write_text("data")

        stop_events = {"wipe-job": threading.Event()}
        delete_dirs = {"wipe-job": str(work_dir)}

        _maybe_wipe("wipe-job", stop_events, stop_events["wipe-job"], delete_dirs)

        assert not work_dir.exists()
        assert "wipe-job" not in stop_events
        assert "wipe-job" not in delete_dirs


class TestMainFetchTitle:
    def test_main_handles_fetch_title_command(self, tmp_path):
        """main() dispatches a fetch_title command."""
        cmd = json.dumps({
            "type": "fetch_title",
            "jobId": "ft-job",
            "url": "http://example.com/video",
            "browserForCookies": "",
        })
        stdin = io.StringIO(cmd + "\n")
        events: list[dict] = []

        with patch("sidecar.emit", side_effect=lambda e: events.append(e)):
            with patch("engine.pipeline.download._fetch_title", return_value="Fetched Title"):
                main(stdin=stdin)
                time.sleep(0.5)

        title_events = [e for e in events if e.get("type") == "title"]
        assert len(title_events) == 1
        assert title_events[0]["title"] == "Fetched Title"


class TestMainExportPdf:
    def test_main_handles_export_pdf_command(self, tmp_path):
        """main() dispatches an export_pdf command."""
        notes_path = tmp_path / "notes.md"
        notes_path.write_text("# Hello\n")
        output_path = tmp_path / "output.pdf"

        cmd = json.dumps({
            "type": "export_pdf",
            "jobId": "pdf-job",
            "notesPath": str(notes_path),
            "outputPath": str(output_path),
        })
        stdin = io.StringIO(cmd + "\n")
        events: list[dict] = []

        with patch("sidecar.emit", side_effect=lambda e: events.append(e)):
            with patch("sidecar._export_pdf") as mock_export:
                main(stdin=stdin)
                time.sleep(0.5)

        mock_export.assert_called_once_with(str(notes_path), str(output_path))
        result_events = [e for e in events if e.get("type") == "export_result"]
        assert len(result_events) == 1
        assert result_events[0]["success"] is True

    def test_main_export_pdf_failure_emits_error(self, tmp_path):
        """export_pdf failure emits export_result with success=False."""
        cmd = json.dumps({
            "type": "export_pdf",
            "jobId": "pdf-fail-job",
            "notesPath": "/nonexistent/notes.md",
            "outputPath": "/tmp/out.pdf",
        })
        stdin = io.StringIO(cmd + "\n")
        events: list[dict] = []

        with patch("sidecar.emit", side_effect=lambda e: events.append(e)):
            with patch("sidecar._export_pdf", side_effect=RuntimeError("PDF error")):
                main(stdin=stdin)
                time.sleep(0.5)

        result_events = [e for e in events if e.get("type") == "export_result"]
        assert len(result_events) == 1
        assert result_events[0]["success"] is False
        assert "PDF error" in result_events[0]["message"]


class TestMainDeleteWithRunningThread:
    def test_main_delete_with_running_thread(self, tmp_path):
        """Delete command with a running thread sets stop and marks for cleanup."""
        work_dir = tmp_path / "work"
        work_dir.mkdir()
        (work_dir / "data.txt").write_text("keep")

        # Start a job that blocks, then delete it
        start_cmd = json.dumps({
            "type": "start",
            "jobId": "del-thread-job",
            "stage": "download",
            "workDir": str(work_dir),
            "url": "http://example.com/video",
        })
        delete_cmd = json.dumps({
            "type": "delete",
            "jobId": "del-thread-job",
            "workDir": str(work_dir),
        })
        stdin = io.StringIO(start_cmd + "\n" + delete_cmd + "\n")
        events: list[dict] = []

        # Use a download that blocks until stopped
        def blocking_download(**kwargs):
            stop = kwargs.get("stop")
            if stop:
                # Wait for stop signal (will come from delete command)
                import time as _time
                for _ in range(100):
                    if stop.is_set():
                        raise StopIteration("stopped")
                    _time.sleep(0.01)

        with patch("sidecar.emit", side_effect=lambda e: events.append(e)), \
             patch("sidecar.run_download", side_effect=blocking_download):
            main(stdin=stdin)
            time.sleep(1.0)

        # The work_dir should have been deleted by _maybe_wipe
        assert not work_dir.exists()


class TestHandleStartNoWorkDir:
    def test_handle_start_no_work_dir_emits_error(self):
        """handle_start with empty workDir emits an error."""
        stop_events: dict = {}
        delete_dirs: dict = {}
        events: list[dict] = []

        with patch("sidecar.emit", side_effect=lambda e: events.append(e)):
            handle_start(
                job_id="nowd-job",
                stage="download",
                work_dir="",  # empty
                url="http://example.com/v.mp4",
                video_path="",
                title="",
                keyframes=[],
                browser_for_cookies="",
                stop_events=stop_events,
                delete_dirs=delete_dirs,
            )
            time.sleep(0.5)

        error_events = [e for e in events if e.get("type") == "error"]
        assert len(error_events) == 1
        assert "workDir" in error_events[0]["message"]
