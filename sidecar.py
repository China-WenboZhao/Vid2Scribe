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


def _export_pdf(notes_path: str, output_path: str) -> None:
    """Convert markdown notes to PDF using weasyprint for high-quality output."""
    import re
    from pathlib import Path as _Path
    from urllib.parse import unquote

    md_content = _Path(notes_path).read_text(encoding="utf-8")

    # Convert vid2scribe://file/ URLs to local file paths for image embedding
    def _fix_url(m):
        path = unquote(m.group(1))
        return f"file://{path}"
    md_content = re.sub(r"vid2scribe://file/([^\s)]+)", _fix_url, md_content)

    try:
        import markdown
        from weasyprint import HTML
    except ImportError:
        raise RuntimeError("PDF export requires: pip install markdown weasyprint")

    html = markdown.markdown(md_content, extensions=["tables", "fenced_code", "toc"])
    full_html = f"""<!DOCTYPE html>
<html><head><meta charset="utf-8"/>
<style>
@page {{ size: A4; margin: 2cm; }}
body {{ font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Helvetica, Arial, sans-serif;
        font-size: 10.5pt; line-height: 1.6; color: #1a1a1a; }}
h1 {{ font-size: 20pt; margin: 0.8em 0 0.4em; border-bottom: 1px solid #eee; padding-bottom: 0.3em; }}
h2 {{ font-size: 16pt; margin: 0.7em 0 0.3em; border-bottom: 1px solid #eee; padding-bottom: 0.2em; }}
h3 {{ font-size: 13pt; margin: 0.6em 0 0.2em; }}
p {{ margin: 0.4em 0; }}
ul, ol {{ margin: 0.3em 0; padding-left: 1.5em; }}
li {{ margin: 0.15em 0; }}
img {{ max-width: 100%; height: auto; margin: 0.5em 0; border-radius: 4px; }}
code {{ background: #f6f8fa; padding: 0.15em 0.3em; border-radius: 3px; font-size: 9.5pt;
        font-family: "SF Mono", Menlo, monospace; }}
pre {{ background: #f6f8fa; padding: 12px; border-radius: 6px; overflow-x: auto;
       font-size: 9pt; line-height: 1.4; }}
pre code {{ background: none; padding: 0; }}
table {{ border-collapse: collapse; width: 100%; margin: 0.5em 0; }}
th, td {{ border: 1px solid #ddd; padding: 6px 10px; text-align: left; font-size: 9.5pt; }}
th {{ background: #f6f8fa; font-weight: 600; }}
hr {{ border: none; border-top: 1px solid #eee; margin: 1em 0; }}
blockquote {{ border-left: 3px solid #ddd; margin: 0.5em 0; padding: 0.3em 1em; color: #555; }}
</style></head><body>{html}</body></html>"""

    HTML(string=full_html, base_url=str(_Path(notes_path).parent)).write_pdf(output_path)


def emit(event: dict) -> None:
    with _emit_lock:
        # Write with explicit newline on both sides to prevent two rapid emits
        # from being read as one line by Node.js readline.
        sys.stdout.write("\n" + json.dumps(event) + "\n")
        sys.stdout.flush()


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
) -> None:
    """Unified stage launcher. Branches on `stage` param."""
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
                    stop=stop_event,  # generate_notes accepts threading.Event directly (not StopQueue)
                )
                if not stop_event.is_set():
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
                stop_events=stop_events,
                delete_dirs=delete_dirs,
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
        elif t == "pause":
            ev = stop_events.get(job_id)
            if ev:
                ev.set()
        elif t == "export_pdf":
            notes_path = cmd.get("notesPath", "")
            output_path = cmd.get("outputPath", "")
            def _do_export(jid=job_id, np=notes_path, op=output_path):
                try:
                    _export_pdf(np, op)
                    emit({"type": "export_result", "jobId": jid, "success": True})
                except Exception as exc:
                    emit({"type": "export_result", "jobId": jid, "success": False, "message": str(exc)})
            threading.Thread(target=_do_export, daemon=True).start()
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
    main()
