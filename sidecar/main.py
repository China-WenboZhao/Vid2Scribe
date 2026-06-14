"""IPC bridge between Electron main process and the Python engine.

Protocol:
  stdin  <- JSON commands (one per line): {"type": "start"|"pause"|"resume"|"cancel", "jobId": "...", "url": "..."}
  stdout -> JSON events  (one per line): {"type": "stage_start"|"done"|"error", "jobId": "...", "stage": "..."}
"""
from __future__ import annotations

import json
import sys
import threading
from pathlib import Path
from typing import IO

sys.path.insert(0, str(Path(__file__).parent.parent))
from engine.extractor import run_extraction

_emit_lock = threading.Lock()


def emit(event: dict) -> None:
    with _emit_lock:
        print(json.dumps(event), flush=True)


def handle_start(job_id: str, url: str, stop_events: dict) -> None:
    # Stop any existing thread for this job first
    existing = stop_events.get(job_id)
    if existing:
        existing.set()

    stop = threading.Event()
    stop_events[job_id] = stop

    def on_stage(jid: str, stage: str) -> None:
        emit({"type": "stage_start", "jobId": jid, "stage": stage})

    def run() -> None:
        try:
            run_extraction(job_id, url, on_stage, stop_event=stop)
            if not stop.is_set():
                emit({"type": "done", "jobId": job_id})
        except Exception as exc:
            emit({"type": "error", "jobId": job_id, "message": str(exc)})
        finally:
            if stop_events.get(job_id) is stop:
                stop_events.pop(job_id, None)

    threading.Thread(target=run, daemon=True).start()


def main(stdin: IO[str] = sys.stdin) -> None:
    stop_events: dict[str, threading.Event] = {}
    for raw in stdin:
        raw = raw.strip()
        if not raw:
            continue
        try:
            cmd = json.loads(raw)
        except json.JSONDecodeError:
            continue

        t = cmd.get("type")
        job_id = cmd.get("jobId", "")

        if t == "start":
            handle_start(job_id, cmd.get("url", ""), stop_events)
        elif t in ("pause", "cancel"):
            ev = stop_events.get(job_id)
            if ev:
                ev.set()
        # resume: re-issue start (Plan 2 adds checkpoint logic)
        elif t == "resume":
            handle_start(job_id, cmd.get("url", ""), stop_events)


if __name__ == "__main__":
    main()
