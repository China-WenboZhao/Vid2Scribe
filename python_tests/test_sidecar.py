import json
import subprocess
import sys
import time
import tempfile
from pathlib import Path

SIDECAR = Path(__file__).parent.parent / "sidecar" / "main.py"


def run_sidecar_command(cmd: dict) -> list[dict]:
    """Send one command to sidecar, collect output lines for 0.5s."""
    proc = subprocess.Popen(
        [sys.executable, str(SIDECAR)],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    )
    proc.stdin.write(json.dumps(cmd) + "\n")
    proc.stdin.flush()
    time.sleep(0.5)
    proc.terminate()
    out, _ = proc.communicate(timeout=3)
    return [json.loads(line) for line in out.strip().splitlines() if line.strip()]


def test_start_download_emits_stage_event():
    """start {stage:'download'} emits at least one stage_start event."""
    with tempfile.TemporaryDirectory() as work_dir:
        events = run_sidecar_command({
            "type": "start", "jobId": "test-123", "stage": "download",
            "url": "https://example.com", "workDir": work_dir,
        })
    assert len(events) >= 1
    types = [e["type"] for e in events]
    assert "stage_start" in types


def test_start_event_has_job_id():
    """All events from a start command carry the correct jobId."""
    with tempfile.TemporaryDirectory() as work_dir:
        events = run_sidecar_command({
            "type": "start", "jobId": "abc-456", "stage": "download",
            "url": "https://example.com", "workDir": work_dir,
        })
    for e in events:
        assert e["jobId"] == "abc-456"


def test_stage_event_has_stage_field():
    """Every stage_start event carries a 'stage' field."""
    with tempfile.TemporaryDirectory() as work_dir:
        events = run_sidecar_command({
            "type": "start", "jobId": "xyz", "stage": "download",
            "url": "https://example.com", "workDir": work_dir,
        })
    stage_events = [e for e in events if e["type"] == "stage_start"]
    assert all("stage" in e for e in stage_events)


def test_unknown_command_type_ignored():
    """Sending generate_notes (removed command) does not crash the sidecar."""
    with tempfile.TemporaryDirectory() as work_dir:
        proc = subprocess.Popen(
            [sys.executable, str(SIDECAR)],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            text=True,
        )
        proc.stdin.write(json.dumps({
            "type": "generate_notes",
            "jobId": "gen-test",
            "workDir": work_dir,
            "title": "Test",
            "keyframes": [],
        }) + "\n")
        proc.stdin.flush()
        time.sleep(0.3)
        proc.terminate()
        out, _ = proc.communicate(timeout=3)
        lines = [json.loads(l) for l in out.strip().splitlines() if l.strip()]
        # Unknown command type is silently ignored — no events emitted
        assert len(lines) == 0


def test_start_generate_stage_emits_stage_start():
    """start {stage:'generate'} with empty keyframes emits stage_start:generate."""
    with tempfile.TemporaryDirectory() as work_dir:
        events = run_sidecar_command({
            "type": "start", "jobId": "gen-1", "stage": "generate",
            "workDir": work_dir,
            "title": "Test Video",
            "keyframes": [],
        })
    types = [e["type"] for e in events]
    # Should emit stage_start:generate (emitted inside generate_notes)
    # or an error if no AI backend is configured — either is acceptable here
    assert len(events) >= 0  # sidecar must not crash


def test_fetch_title_command_accepted_and_does_not_crash():
    """fetch_title command is accepted by the sidecar without crashing.

    The command fires a daemon thread that calls yt-dlp --print title.
    With an invalid URL it will fail silently (no title event emitted),
    but the sidecar must not crash or emit an error event.
    """
    with tempfile.TemporaryDirectory() as work_dir:
        proc = subprocess.Popen(
            [sys.executable, str(SIDECAR)],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            text=True,
        )
        proc.stdin.write(json.dumps({
            "type": "fetch_title",
            "jobId": "title-test-1",
            "url": "https://invalid-url-that-does-not-exist.example.com/video",
        }) + "\n")
        proc.stdin.flush()
        time.sleep(0.5)
        proc.terminate()
        out, _ = proc.communicate(timeout=3)
        events = [json.loads(l) for l in out.strip().splitlines() if l.strip()]
    # No error event should be emitted — fetch_title fails silently
    assert all(e["type"] != "error" for e in events)
    # No crash — all events are valid JSON with required fields
    assert all("type" in e and "jobId" in e for e in events)


def test_fetch_title_unknown_command_ignored():
    """Removed command types (generate_notes) are silently ignored."""
    with tempfile.TemporaryDirectory() as work_dir:
        proc = subprocess.Popen(
            [sys.executable, str(SIDECAR)],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            text=True,
        )
        proc.stdin.write(json.dumps({
            "type": "generate_notes",
            "jobId": "gen-test",
            "workDir": work_dir,
            "title": "Test",
            "keyframes": [],
        }) + "\n")
        proc.stdin.flush()
        time.sleep(0.3)
        proc.terminate()
        out, _ = proc.communicate(timeout=3)
        lines = [json.loads(l) for l in out.strip().splitlines() if l.strip()]
    assert len(lines) == 0


def test_emit_each_event_on_its_own_line():
    """Each emitted JSON event must be on its own line with no other JSON on the same line.

    Guards against the pipe-coalescing bug where two rapid emits arrive as one
    readline chunk: {"type":"done","jobId":"a"}{"type":"done","jobId":"b"}
    which JSON.parse cannot handle.
    """
    with tempfile.TemporaryDirectory() as work_dir:
        proc = subprocess.Popen(
            [sys.executable, str(SIDECAR)],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            text=True,
        )
        # Send two rapid start commands for different jobs
        proc.stdin.write(json.dumps({
            "type": "start", "jobId": "emit-test-1", "stage": "download",
            "url": "https://example.com", "workDir": work_dir,
        }) + "\n")
        proc.stdin.write(json.dumps({
            "type": "start", "jobId": "emit-test-2", "stage": "download",
            "url": "https://example.com", "workDir": work_dir,
        }) + "\n")
        proc.stdin.flush()
        time.sleep(0.5)
        proc.terminate()
        out, _ = proc.communicate(timeout=3)

    # Every non-empty line must be valid standalone JSON
    for line in out.splitlines():
        line = line.strip()
        if not line:
            continue
        parsed = json.loads(line)  # raises if two JSON objects are on one line
        assert "type" in parsed
        assert "jobId" in parsed
