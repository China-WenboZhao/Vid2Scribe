"""IPC bridge between Electron main process and the Python engine.

Protocol:
  stdin  <- JSON commands (one per line):
    {"type": "start",  "jobId": "...", "stage": "download|extract|generate",
     "workDir": "...",
     "url": "...",          # download only
     "videoPath": "...",    # extract only (passed explicitly, not from checkpoint)
     "title": "...",        # generate only
     "keyframes": [...]}    # generate only
    {"type": "pause",  "jobId": "..."}
    {"type": "delete", "jobId": "...", "workDir": "..."}

  stdout -> JSON events (one per line):
    {"type": "stage_start", "jobId": "...", "stage": "..."}
    {"type": "title",       "jobId": "...", "title": "..."}
    {"type": "progress",    "jobId": "...", "stage": "...", "pct": 0-100, "detail": "..."}
    {"type": "done",        "jobId": "...", "keyframes": [...]}   # extract stage only
    {"type": "done",        "jobId": "...", "notesPath": "..."}   # generate stage only
    {"type": "done",        "jobId": "..."}                        # download stage only
    {"type": "notes_chunk", "jobId": "...", "chunk": "..."}
    {"type": "error",       "jobId": "...", "message": "..."}
"""
from __future__ import annotations

import json
import os
import sys
import threading
from pathlib import Path
from typing import IO

sys.path.insert(0, str(Path(__file__).parent))
from engine.pipeline.download import run_download
from engine.pipeline.preprocess import run_preprocess
from engine.pipeline.extract import run_extract, cleanup_work_dir
from engine.pipeline.transcribe import run_transcribe
from engine.pipeline.checkpoint import load_checkpoint
from engine.pipeline.stop_queue import StopQueue
from engine.notes_generator import generate_notes

_emit_lock = threading.Lock()




def emit(event: dict) -> None:
    with _emit_lock:
        try:
            sys.stdout.write("\n" + json.dumps(event) + "\n")
            sys.stdout.flush()
        except (BrokenPipeError, OSError):
            pass


def _make_stop_queue(stop_event: threading.Event) -> StopQueue:
    """Create a StopQueue bridged to a threading.Event."""
    sq = StopQueue()
    if stop_event.is_set():
        sq.set()

    def _bridge() -> None:
        stop_event.wait()
        sq.set()

    threading.Thread(target=_bridge, daemon=True).start()
    return sq


def _cleanup_artifacts(work_dir: Path) -> None:
    """Remove intermediate files after notes generation completes.

    Keeps: notes.md, slide_*.png, transcript.json (for future re-generation).
    """
    for pattern in ["video.*", "*.srt", "*.vtt", "pipeline_checkpoint.json", "*.wav"]:
        for f in work_dir.glob(pattern):
            if f.is_file():
                f.unlink(missing_ok=True)


def handle_start(
    job_id: str,
    stage: str,
    work_dir: str,
    url: str,
    video_path: str,
    title: str,
    keyframes: list,
    browser_for_cookies: str,
    stop_events: dict,
    delete_dirs: dict,
    advanced_notes_generation: bool = False,
    preferred_ai_backend: str = "",
    anthropic_api_key: str = "",
    openai_api_key: str = "",
) -> None:
    """Unified stage launcher. Branches on `stage` param."""
    if preferred_ai_backend:
        os.environ["PREFERRED_AI_BACKEND"] = preferred_ai_backend
    if anthropic_api_key:
        os.environ["ANTHROPIC_API_KEY"] = anthropic_api_key
    if openai_api_key:
        os.environ["OPENAI_API_KEY"] = openai_api_key
    # Cancel any existing thread for this job
    existing = stop_events.get(job_id)
    if existing:
        existing.set()

    stop_event = threading.Event()
    stop_events[job_id] = stop_event
    work_path = Path(work_dir) if work_dir else None

    def on_stage(jid: str, stg: str) -> None:
        emit({"type": "stage_start", "jobId": jid, "stage": stg})

    def on_title(jid: str, t: str) -> None:
        emit({"type": "title", "jobId": jid, "title": t})

    def on_progress(jid: str, stg: str, pct: int, detail: str) -> None:
        emit({"type": "progress", "jobId": jid, "stage": stg, "pct": pct, "detail": detail})

    def run() -> None:
        try:
            if work_path is None:
                raise ValueError("workDir is required")

            stop = _make_stop_queue(stop_event)

            if stage == "download":
                if browser_for_cookies:
                    os.environ["YT_DLP_COOKIES_BROWSER"] = browser_for_cookies
                run_download(
                    work_dir=work_path,
                    url=url,
                    job_id=job_id,
                    on_stage=on_stage,
                    on_title=on_title,
                    stop=stop,
                )
                if not stop_event.is_set():
                    emit({"type": "done", "jobId": job_id})

            elif stage == "extract":
                vp = Path(video_path)
                groups = run_preprocess(
                    work_dir=work_path,
                    video_path=vp,
                    job_id=job_id,
                    on_stage=on_stage,
                    on_progress=on_progress,
                    stop=stop,
                )
                if groups is None:
                    raise ValueError("run_preprocess returned None — checkpoint may be corrupt")
                if not stop_event.is_set():
                    run_extract(
                        work_dir=work_path,
                        video_path=vp,
                        job_id=job_id,
                        groups=groups,
                        on_stage=on_stage,
                        on_progress=on_progress,
                        stop=stop,
                    )
                if not stop_event.is_set():
                    cleanup_work_dir(work_path)
                    cp = load_checkpoint(work_path, job_id=job_id, url="")
                    extracted_keyframes: list[str] = cp.extract.get("keyframes", [])
                    emit({"type": "done", "jobId": job_id, "keyframes": extracted_keyframes})

            elif stage == "transcribe":
                if browser_for_cookies:
                    os.environ["YT_DLP_COOKIES_BROWSER"] = browser_for_cookies
                transcript_path = run_transcribe(
                    work_dir=work_path,
                    url=url,
                    job_id=job_id,
                    on_stage=on_stage,
                    on_progress=on_progress,
                    stop=stop,
                )
                if not stop_event.is_set():
                    emit({
                        "type": "done", "jobId": job_id,
                        "transcriptPath": str(transcript_path) if transcript_path else None,
                    })

            elif stage == "generate":
                def on_chunk(chunk: str) -> None:
                    if not stop_event.is_set():
                        emit({"type": "notes_chunk", "jobId": job_id, "chunk": chunk})

                notes_path = generate_notes(
                    title=title,
                    keyframes=keyframes,
                    work_dir=work_path,
                    on_chunk=on_chunk,
                    stop=stop_event,
                    advanced=advanced_notes_generation,
                )
                if not stop_event.is_set():
                    _cleanup_artifacts(work_path)
                    emit({"type": "done", "jobId": job_id, "notesPath": notes_path})

            else:
                raise ValueError(f"Unknown stage: {stage!r}")

        except StopIteration:
            pass  # Clean stop — not an error
        except Exception as exc:
            if not stop_event.is_set():
                emit({"type": "error", "jobId": job_id, "message": str(exc)})
        finally:
            _maybe_wipe(job_id, stop_events, stop_event, delete_dirs)

    threading.Thread(target=run, daemon=True).start()


def _maybe_wipe(job_id: str, stop_events: dict, stop_event: threading.Event, delete_dirs: dict) -> None:
    """Called from finally blocks — rmtree work dir if this job was deleted."""
    if stop_events.get(job_id) is stop_event:
        stop_events.pop(job_id, None)
    wipe = delete_dirs.pop(job_id, None)
    if wipe:
        import shutil as _shutil
        _shutil.rmtree(wipe, ignore_errors=True)


def use_ytdlp_override() -> str | None:
    """Put a user-installed yt-dlp ahead of the bundled one on sys.path."""
    override = os.environ.get("YTDLP_OVERRIDE_DIR")
    if not override:
        from engine.ytdlp_updater import current_dir
        d = current_dir()
        override = str(d) if d else None
    if override and os.path.isdir(os.path.join(override, "yt_dlp")):
        sys.path.insert(0, override)
        return override
    return None


def main(stdin: IO[str] = sys.stdin) -> None:
    stop_events: dict[str, threading.Event] = {}
    delete_dirs: dict[str, str] = {}  # jobId -> workDir pending rmtree on thread exit
    if getattr(sys, "frozen", False):
        try:
            from engine import ytdlp_updater
            ytdlp_updater.prune_stale()
        except Exception:
            pass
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
            handle_start(
                job_id=job_id,
                stage=cmd.get("stage", ""),
                work_dir=cmd.get("workDir", ""),
                url=cmd.get("url", ""),
                video_path=cmd.get("videoPath", ""),
                title=cmd.get("title", ""),
                keyframes=cmd.get("keyframes", []),
                browser_for_cookies=cmd.get("browserForCookies", ""),
                advanced_notes_generation=cmd.get("advancedNotesGeneration", False),
                stop_events=stop_events,
                delete_dirs=delete_dirs,
                preferred_ai_backend=cmd.get("preferredAiBackend", ""),
                anthropic_api_key=cmd.get("anthropicApiKey") or "",
                openai_api_key=cmd.get("openaiApiKey") or "",
            )
        elif t == "fetch_title":
            url = cmd.get("url", "")
            browser = cmd.get("browserForCookies", "")
            def _fetch(jid=job_id, u=url, b=browser):
                try:
                    from engine.pipeline.download import _fetch_title
                    title = _fetch_title(u, browser=b or None)
                    if title:
                        emit({"type": "title", "jobId": jid, "title": title})
                except Exception:
                    pass
            threading.Thread(target=_fetch, daemon=True).start()
        elif t == "check_ytdlp_update":
            def _check():
                from engine import ytdlp_updater
                info = ytdlp_updater.check()
                if info:
                    emit({"type": "ytdlp_update_available", **info})
            threading.Thread(target=_check, daemon=True).start()
        elif t == "install_ytdlp_update":
            version = cmd.get("version", "")
            def _install(v=version):
                from engine import ytdlp_updater
                try:
                    installed = ytdlp_updater.install(v)
                    emit({"type": "ytdlp_update_result", "ok": True, "version": installed, "error": ""})
                except Exception as exc:
                    emit({"type": "ytdlp_update_result", "ok": False, "version": v, "error": str(exc)})
            threading.Thread(target=_install, daemon=True).start()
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
                # No thread running (paused/waiting) — rmtree immediately
                if work_dir:
                    import shutil as _shutil
                    _shutil.rmtree(work_dir, ignore_errors=True)


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--yt-dlp":
        sys.argv = ["yt-dlp"] + sys.argv[2:]
        use_ytdlp_override()
        import yt_dlp
        yt_dlp.main()
    elif len(sys.argv) > 1 and sys.argv[1] == "--check":
        import shutil, os
        print(f"PATH: {os.environ.get('PATH', 'NOT SET')}")
        print(f"MODELS_DIR: {os.environ.get('MODELS_DIR', 'NOT SET')}")
        for binary in ["whisper-cli", "ffmpeg", "qjs"]:
            found = shutil.which(binary)
            print(f"{binary}: {found or 'NOT FOUND'}")
        models_dir = os.environ.get("MODELS_DIR", "")
        ggml = os.path.join(models_dir, "ggml-base.bin") if models_dir else ""
        print(f"ggml-base.bin: {'EXISTS' if os.path.isfile(ggml) else 'MISSING'} ({ggml})")
    else:
        main()
