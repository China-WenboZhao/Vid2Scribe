"""IPC bridge between Electron main process and the Python engine.

Protocol:
  stdin  <- JSON commands (one per line):
    {"type": "start",         "jobId": "...", "url": "...", "workDir": "..."}
    {"type": "pause",         "jobId": "..."}
    {"type": "resume",        "jobId": "...", "url": "...", "workDir": "..."}
    {"type": "delete",        "jobId": "...", "workDir": "..."}
    {"type": "generate_notes","jobId": "...", "workDir": "...", "title": "...", "keyframes": [...]}

  stdout -> JSON events (one per line):
    {"type": "stage_start",  "jobId": "...", "stage": "..."}
    {"type": "title",        "jobId": "...", "title": "..."}
    {"type": "progress",     "jobId": "...", "stage": "...", "pct": 0-100, "detail": "..."}
    {"type": "done",         "jobId": "...", "keyframes": [...]}
    {"type": "notes_chunk",  "jobId": "...", "chunk": "..."}
    {"type": "notes_done",   "jobId": "...", "notesPath": "..."}
    {"type": "error",        "jobId": "...", "message": "..."}
"""
from __future__ import annotations

import json
import sys
import threading
from pathlib import Path
from typing import IO

sys.path.insert(0, str(Path(__file__).parent.parent))
from engine.extractor import run_extraction
from engine.notes_generator import generate_notes

_emit_lock = threading.Lock()


def emit(event: dict) -> None:
    with _emit_lock:
        print(json.dumps(event), flush=True)


def handle_start(job_id: str, url: str, work_dir: str, stop_events: dict, delete_dirs: dict) -> None:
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

    def on_progress(jid: str, stage: str, pct: int, detail: str) -> None:
        emit({"type": "progress", "jobId": jid, "stage": stage, "pct": pct, "detail": detail})

    def run() -> None:
        try:
            run_extraction(
                job_id, url, on_stage,
                stop_event=stop,
                on_title=on_title,
                on_progress=on_progress,
                work_dir=work_path,
            )
            if not stop.is_set():
                from engine.pipeline.checkpoint import load_checkpoint
                keyframes: list[str] = []
                if work_path:
                    cp = load_checkpoint(work_path, job_id=job_id, url="")
                    keyframes = cp.extract.get("keyframes", [])
                emit({"type": "done", "jobId": job_id, "keyframes": keyframes})
        except Exception as exc:
            emit({"type": "error", "jobId": job_id, "message": str(exc)})
        finally:
            _maybe_wipe(job_id, stop_events, stop, delete_dirs)

    threading.Thread(target=run, daemon=True).start()


def _maybe_wipe(job_id: str, stop_events: dict, stop: threading.Event, delete_dirs: dict) -> None:
    """Called from finally blocks — rmtree work dir if this job was deleted."""
    if stop_events.get(job_id) is stop:
        stop_events.pop(job_id, None)
    wipe = delete_dirs.pop(job_id, None)
    if wipe:
        import shutil as _shutil
        _shutil.rmtree(wipe, ignore_errors=True)


def handle_generate_notes(
    job_id: str, work_dir: str, title: str, keyframes: list, stop_events: dict, delete_dirs: dict
) -> None:
    existing = stop_events.get(job_id)
    if existing:
        existing.set()

    stop = threading.Event()
    stop_events[job_id] = stop
    work_path = Path(work_dir) if work_dir else None

    def run() -> None:
        try:
            if work_path is None:
                raise ValueError("workDir is required for generate_notes")

            emit({"type": "stage_start", "jobId": job_id, "stage": "generate"})

            def on_chunk(chunk: str) -> None:
                if not stop.is_set():
                    emit({"type": "notes_chunk", "jobId": job_id, "chunk": chunk})

            notes_path = generate_notes(
                title=title,
                keyframes=keyframes,
                work_dir=work_path,
                on_chunk=on_chunk,
                stop=stop,
            )
            if not stop.is_set():
                emit({"type": "notes_done", "jobId": job_id, "notesPath": notes_path})
        except Exception as exc:
            if not stop.is_set():
                emit({"type": "error", "jobId": job_id, "message": str(exc)})
        finally:
            _maybe_wipe(job_id, stop_events, stop, delete_dirs)

    threading.Thread(target=run, daemon=True).start()


def main(stdin: IO[str] = sys.stdin) -> None:
    stop_events: dict[str, threading.Event] = {}
    delete_dirs: dict[str, str] = {}  # jobId -> workDir pending rmtree on thread exit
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
                delete_dirs,
            )
        elif t == "generate_notes":
            handle_generate_notes(
                job_id,
                cmd.get("workDir", ""),
                cmd.get("title", ""),
                cmd.get("keyframes", []),
                stop_events,
                delete_dirs,
            )
        elif t == "pause":
            ev = stop_events.get(job_id)
            if ev:
                ev.set()
        elif t == "delete":
            work_dir = cmd.get("workDir", "")
            ev = stop_events.get(job_id)
            if ev:
                # Thread is running — mark for cleanup, thread's finally will rmtree
                if work_dir:
                    delete_dirs[job_id] = work_dir
                ev.set()
            else:
                # No thread running (paused/queued) — rmtree immediately
                if work_dir:
                    import shutil as _shutil
                    _shutil.rmtree(work_dir, ignore_errors=True)


if __name__ == "__main__":
    main()
