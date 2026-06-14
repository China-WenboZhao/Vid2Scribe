"""IPC bridge between Electron main process and the Python engine.

Protocol:
  stdin  <- JSON commands (one per line):
    {"type": "start",   "jobId": "...", "url": "...", "workDir": "..."}
    {"type": "pause",   "jobId": "..."}
    {"type": "resume",  "jobId": "...", "url": "...", "workDir": "..."}
    {"type": "cancel",  "jobId": "..."}

  stdout -> JSON events (one per line):
    {"type": "stage_start", "jobId": "...", "stage": "..."}
    {"type": "title",       "jobId": "...", "title": "..."}
    {"type": "done",        "jobId": "...", "keyframes": [...]}
    {"type": "error",       "jobId": "...", "message": "..."}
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


def handle_start(job_id: str, url: str, work_dir: str, stop_events: dict) -> None:
    # Stop any existing thread for this job first
    existing = stop_events.get(job_id)
    if existing:
        existing.set()

    stop = threading.Event()
    stop_events[job_id] = stop
    work_path = Path(work_dir) if work_dir else None

    def on_stage(jid: str, stage: str) -> None:
        emit({"type": "stage_start", "jobId": jid, "stage": stage})

    def on_title(jid: str, title: str) -> None:
        emit({"type": "title", "jobId": jid, "title": title})

    def run() -> None:
        try:
            run_extraction(
                job_id, url, on_stage,
                stop_event=stop,
                on_title=on_title,
                work_dir=work_path,
            )
            if not stop.is_set():
                from engine.checkpoint import read_checkpoint
                keyframes: list[str] = []
                if work_path:
                    cp = read_checkpoint(work_path)
                    if cp:
                        keyframes = cp.keyframes
                emit({"type": "done", "jobId": job_id, "keyframes": keyframes})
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

        if t in ("start", "resume"):
            handle_start(
                job_id,
                cmd.get("url", ""),
                cmd.get("workDir", ""),
                stop_events,
            )
        elif t in ("pause", "cancel"):
            ev = stop_events.get(job_id)
            if ev:
                ev.set()


if __name__ == "__main__":
    main()
