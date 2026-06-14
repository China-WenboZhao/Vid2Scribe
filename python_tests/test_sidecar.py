import json
import subprocess
import sys
import time
import tempfile
from pathlib import Path

SIDECAR = Path(__file__).parent.parent / "sidecar" / "main.py"


def run_sidecar_command(cmd: dict) -> list[dict]:
    """Send one command to sidecar, collect output lines for 2s."""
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


def test_start_emits_stage_events():
    with tempfile.TemporaryDirectory() as work_dir:
        events = run_sidecar_command({
            "type": "start", "jobId": "test-123",
            "url": "https://example.com", "workDir": work_dir,
        })
    assert len(events) >= 1
    types = [e["type"] for e in events]
    assert "stage_start" in types


def test_start_event_has_job_id():
    with tempfile.TemporaryDirectory() as work_dir:
        events = run_sidecar_command({
            "type": "start", "jobId": "abc-456",
            "url": "https://example.com", "workDir": work_dir,
        })
    for e in events:
        assert e["jobId"] == "abc-456"


def test_stage_event_has_stage_field():
    with tempfile.TemporaryDirectory() as work_dir:
        events = run_sidecar_command({
            "type": "start", "jobId": "xyz",
            "url": "https://example.com", "workDir": work_dir,
        })
    stage_events = [e for e in events if e["type"] == "stage_start"]
    assert all("stage" in e for e in stage_events)


def test_generate_notes_command_accepted():
    """generate_notes command is accepted without crashing the sidecar."""
    import tempfile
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
        # Should not emit stage_start for generate_notes
        stage_starts = [l for l in lines if l.get("type") == "stage_start"]
        assert len(stage_starts) == 0
