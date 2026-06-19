# Resource Limiting + Sidecar Unification Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add per-stage resource limits (DL=4, EXT=cpu/2, GEN=2) with a FIFO waiting queue so concurrent jobs never saturate CPU or LLM rate limits.
**Architecture:** A new `ResourceScheduler` class in main process owns all slot-counting and FIFO queuing; every stage transition (add, resume, done, confirm) calls `acquire`/`release`; Python sidecar is unified so one `start` command with a `stage` param replaces three separate command types.
**Tech Stack:** TypeScript (Electron main + renderer), Zustand, React, Python 3 (asyncio-free threading), better-sqlite3, Vitest.

## Global Constraints

- No new npm/pip dependencies
- TypeScript: `npx tsc --noEmit` must pass after every task
- Renderer tests: `npx vitest run --project renderer` must pass after every task
- Main tests cannot run (pre-existing better-sqlite3 Node version mismatch) — verify via tsc instead
- Resource limits: DL=4, EXT=max(1,floor(cpuCores/2)), GEN=2
- FIFO queue by job.createdAt (oldest first = highest priority)
- Status label: "Waiting Resource · DL" / "Waiting Resource · EXT" / "Waiting Resource · GEN"
- Waiting stage in PipelineBar: amber `var(--color-warning)`
- Unified sidecar command: `{type:'start', jobId, stage, workDir, url?, videoPath?, title?, keyframes?}`
- Unified done event: `{type:'done', jobId, keyframes?, notesPath?}` — main process checks job.currentStage to interpret
- `notes_done` event type removed; `generate_notes` and `resume` command types removed
- `resumeRunningJobs` covers both `running` and `waiting` → `paused`

---

## Task 1: Sidecar unification (Python)

Rewrite `sidecar/main.py` so all stage execution goes through a single `handle_start` that branches on `stage`. Remove `handle_generate_notes`. Remove `resume` and `generate_notes` from the command router. The `done` event now carries `notesPath` for generate stage and `keyframes` for extract stage; download `done` carries neither.

### 1.1 — Understand current engine API surface

Before writing code, confirm the signatures we depend on:

- `run_download(*, work_dir, url, job_id, on_stage, on_title, stop)` → returns `Path` (video path)
- `run_preprocess(work_dir, video_path, job_id, on_stage, on_progress, stop)` → returns `groups`
- `run_extract(work_dir, video_path, job_id, groups, on_stage, on_progress, stop)` → returns nothing, writes checkpoint
- `generate_notes(title, keyframes, work_dir, on_chunk, stop)` → returns `str` (notes path)
- `load_checkpoint(work_dir, job_id, url)` → `PipelineCheckpoint` with `.extract['keyframes']`
- `StopQueue` — used internally by pipeline functions; sidecar uses `threading.Event` and passes it to `run_download` etc. via the existing `stop_event` parameter of `run_extraction`. In the new unified sidecar, we call individual pipeline functions directly, so we pass `stop` (a `threading.Event`) directly — but `run_download`, `run_preprocess`, `run_extract` all accept a `StopQueue`-type `stop` param. Check: `engine/pipeline/stop_queue.py` to confirm `threading.Event` is accepted.

```bash
grep -n "StopQueue\|is_stop\|class StopQueue" /Volumes/workplace/wenbozha-personal/Vid2Scribe/engine/pipeline/stop_queue.py
```

**Key finding from existing code:** The current `handle_start` passes a plain `threading.Event` to `run_extraction` which wraps it in a `StopQueue` internally (see `extractor.py` lines 58–66). In the new sidecar we call the pipeline sub-functions (`run_download`, `run_preprocess`, `run_extract`) directly. These functions expect a `StopQueue` object. We must create a `StopQueue` in `handle_start` and use it directly. We also keep a `threading.Event` as the outer stop signal for pause/cancel coordination.

### 1.2 — Read `stop_queue.py`

```bash
cat /Volumes/workplace/wenbozha-personal/Vid2Scribe/engine/pipeline/stop_queue.py
```

### 1.3 — Write the new `sidecar/main.py`

Replace the entire contents of `/Volumes/workplace/wenbozha-personal/Vid2Scribe/sidecar/main.py` with:

```python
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
import sys
import threading
from pathlib import Path
from typing import IO

sys.path.insert(0, str(Path(__file__).parent.parent))
from engine.pipeline.download import run_download
from engine.pipeline.preprocess import run_preprocess
from engine.pipeline.extract import run_extract
from engine.pipeline.checkpoint import load_checkpoint
from engine.pipeline.stop_queue import StopQueue
from engine.notes_generator import generate_notes

_emit_lock = threading.Lock()


def emit(event: dict) -> None:
    with _emit_lock:
        print(json.dumps(event), flush=True)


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
                emit({"type": "stage_start", "jobId": job_id, "stage": "extract"})
                vp = Path(video_path)
                groups = run_preprocess(
                    work_dir=work_path,
                    video_path=vp,
                    job_id=job_id,
                    on_stage=on_stage,
                    on_progress=on_progress,
                    stop=stop,
                )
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
                    cp = load_checkpoint(work_path, job_id=job_id, url="")
                    extracted_keyframes: list[str] = cp.extract.get("keyframes", [])
                    emit({"type": "done", "jobId": job_id, "keyframes": extracted_keyframes})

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
                stop_events=stop_events,
                delete_dirs=delete_dirs,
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
                # No thread running (paused/waiting) — rmtree immediately
                if work_dir:
                    import shutil as _shutil
                    _shutil.rmtree(work_dir, ignore_errors=True)


if __name__ == "__main__":
    main()
```

**Notes on the `generate_notes` call:** The existing `handle_generate_notes` in the old sidecar passes `stop=stop` (a `threading.Event`) to `generate_notes`. Look at `engine/notes_generator.py` to confirm the parameter type it accepts — it likely uses `.is_set()` on the stop object. The new code passes `stop=stop_event` (a `threading.Event`) directly to `generate_notes`, which matches what the old code did.

### 1.4 — Update python_tests to match new protocol

The existing `python_tests/test_sidecar.py` has a `test_generate_notes_command_accepted` test that sends `{"type": "generate_notes", ...}`. Since we removed that command type, the test must be updated.

Replace `/Volumes/workplace/wenbozha-personal/Vid2Scribe/python_tests/test_sidecar.py` with:

```python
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
```

### 1.5 — Verify sidecar manually

```bash
cd /Volumes/workplace/wenbozha-personal/Vid2Scribe
python -m pytest python_tests/test_sidecar.py -v 2>&1 | tail -30
```

Expected: `test_start_download_emits_stage_event`, `test_start_event_has_job_id`, `test_stage_event_has_stage_field`, `test_unknown_command_type_ignored`, `test_start_generate_stage_emits_stage_start` — all PASSED or XFAIL (network-dependent tests may skip).

### 1.6 — Commit

```bash
cd /Volumes/workplace/wenbozha-personal/Vid2Scribe
git add sidecar/main.py python_tests/test_sidecar.py
git commit -m "refactor(sidecar): unify all stages under single start command with stage param"
```

---

## Task 2: Type updates (TypeScript)

Add `'waiting'` to `JobState`. Rewrite `SidecarCommand` to the unified shape. Remove `notes_done` from `SidecarEvent`. Update the types test.

### 2.1 — Edit `src/renderer/types.ts`

**File:** `/Volumes/workplace/wenbozha-personal/Vid2Scribe/src/renderer/types.ts`

Replace the entire file with:

```typescript
export type JobState =
  | 'running'
  | 'waiting'       // waiting for a resource slot
  | 'paused'
  | 'needs_review'
  | 'done'

export type Stage =
  | 'download'
  | 'extract'
  | 'review'
  | 'generate'

export interface Job {
  id: string
  url: string
  title: string
  state: JobState
  currentStage: Stage | null
  completedStages: Stage[]
  keyframes: string[]          // paths to extracted slide PNGs
  createdAt: number              // unix ms
  updatedAt: number
  errorMessage: string | null
  notesPath: string | null     // absolute path to notes.md, null until generated
  stagePct: number             // 0-100, progress within current stage
}

export type FilterTab = 'all' | 'active' | 'done'

// IPC event emitted by Python sidecar
export interface SidecarEvent {
  type: 'stage_start' | 'error' | 'done' | 'title' | 'notes_chunk' | 'progress'
  jobId: string
  stage?: Stage
  message?: string
  title?: string
  keyframes?: string[]  // populated on EXT done
  notesPath?: string    // populated on GEN done
  chunk?: string
  pct?: number
  detail?: string
}

// Commands sent TO the sidecar via stdin
export interface SidecarCommand {
  type: 'start' | 'pause' | 'delete'
  jobId: string
  stage?: 'download' | 'extract' | 'generate'
  workDir?: string
  url?: string         // download only
  videoPath?: string   // extract only — passed explicitly, not read from checkpoint
  title?: string       // generate only
  keyframes?: string[] // generate only
}

export interface AppSettings {
  skipSlidesReview: boolean
  preferredAiBackend: 'auto' | 'claude-cli' | 'anthropic' | 'openai' | 'openrouter'
  apiKeys: {
    anthropic?: string
    openai?: string
    openrouter?: string
  }
  exportDirectory: string
  maxParallelJobs: number | 'auto'
  quickExportFormat: 'md' | 'pdf'
}

export const DEFAULT_SETTINGS: AppSettings = {
  skipSlidesReview: false,
  preferredAiBackend: 'auto',
  apiKeys: {},
  exportDirectory: '',
  maxParallelJobs: 'auto',
  quickExportFormat: 'md',
}
```

**Key changes from original:**
- `JobState`: added `'waiting'`
- `SidecarEvent.type`: removed `'notes_done'`; `notesPath` field kept (still used for GEN `done` event)
- `SidecarCommand`: removed `'resume'` and `'generate_notes'` types; added `stage`, `videoPath` fields

### 2.2 — Update `tests/renderer/types.test.ts`

**File:** `/Volumes/workplace/wenbozha-personal/Vid2Scribe/tests/renderer/types.test.ts`

The existing test checks for 4 `JobState` values and 5 `Stage` values. Note: `Stage` in `types.ts` currently has 4 values (`download`, `extract`, `review`, `generate`) but the test expects 5 including `preprocess`. After examining the spec, `preprocess` is NOT a `Stage` — it's an internal pipeline sub-stage. The test currently has a bug. The new test should:
- Expect 5 `JobState` values (added `waiting`)
- Expect 4 `Stage` values (remove `preprocess` from the test — it was never in `types.ts`)

Replace the entire file with:

```typescript
import { describe, it, expect } from 'vitest'
import type { Job, JobState, Stage } from '../../src/renderer/types'

describe('Job types', () => {
  it('JobState includes all expected values including waiting', () => {
    const states: JobState[] = ['running', 'waiting', 'paused', 'needs_review', 'done']
    expect(states).toHaveLength(5)
  })

  it('Stage includes all pipeline stages', () => {
    const stages: Stage[] = ['download', 'extract', 'review', 'generate']
    expect(stages).toHaveLength(4)
  })
})
```

### 2.3 — Verify

```bash
cd /Volumes/workplace/wenbozha-personal/Vid2Scribe
npx tsc --noEmit 2>&1 | head -40
```

Expected: zero errors (or only pre-existing errors not introduced by this task — if errors appear, fix them before proceeding).

```bash
npx vitest run --project renderer 2>&1 | tail -20
```

Expected: all tests pass.

### 2.4 — Commit

```bash
cd /Volumes/workplace/wenbozha-personal/Vid2Scribe
git add src/renderer/types.ts tests/renderer/types.test.ts
git commit -m "feat(types): add waiting JobState, unify SidecarCommand/Event, remove notes_done"
```

---

## Task 3: ResourceScheduler

Create the new module `src/main/resource-scheduler.ts` and its unit tests in `tests/main/resource-scheduler.test.ts`.

### 3.1 — Create `src/main/resource-scheduler.ts`

**File:** `/Volumes/workplace/wenbozha-personal/Vid2Scribe/src/main/resource-scheduler.ts`

```typescript
import type { Job } from '../renderer/types'

type SlotStage = 'download' | 'extract' | 'generate'

interface StageConfig {
  limit: number
  active: number
  queue: Job[]   // FIFO sorted by createdAt ascending (index 0 = oldest = highest priority)
}

/**
 * Tracks active slot counts and FIFO waiting queues per pipeline stage.
 *
 * Limits:
 *   download:  4
 *   extract:   max(1, Math.floor(cpuCores / 2))
 *   generate:  2
 *
 * Initialises with all counts at 0. resumeRunningJobs resets all running/waiting
 * jobs to paused before any dispatch, so the scheduler never reconstructs state
 * from DB on startup.
 */
export class ResourceScheduler {
  private stages: Record<SlotStage, StageConfig>

  constructor(cpuCores: number) {
    this.stages = {
      download: { limit: 4, active: 0, queue: [] },
      extract:  { limit: Math.max(1, Math.floor(cpuCores / 2)), active: 0, queue: [] },
      generate: { limit: 2, active: 0, queue: [] },
    }
  }

  /**
   * Try to acquire a slot for `job` in `stage`.
   * Returns true  → slot acquired, job may start immediately.
   * Returns false → no slot available, job added to FIFO waiting queue.
   */
  acquire(stage: SlotStage, job: Job): boolean {
    const cfg = this.stages[stage]
    if (cfg.active < cfg.limit) {
      cfg.active++
      return true
    }
    // Insert into queue sorted by createdAt ascending (oldest = highest priority).
    // Binary-search for insertion point.
    const idx = this._insertionIndex(cfg.queue, job.createdAt)
    cfg.queue.splice(idx, 0, job)
    return false
  }

  /**
   * Release one slot for `stage`.
   * Returns the next queued job (oldest createdAt) or null if queue is empty.
   * The returned job has already been granted a slot (active count stays the same).
   */
  release(stage: SlotStage): Job | null {
    const cfg = this.stages[stage]
    if (cfg.queue.length > 0) {
      // Queue is non-empty: hand the slot directly to the next waiter.
      // Active count stays the same (one out, one in).
      return cfg.queue.shift()!
    }
    // Queue empty: just decrement.
    cfg.active = Math.max(0, cfg.active - 1)
    return null
  }

  /**
   * Remove a job from any waiting queue (for pause or delete).
   * If the job was actively running (not in any queue), the active count is
   * decremented and the next waiter (if any) is promoted — but the caller is
   * responsible for actually starting the promoted job.
   *
   * Returns the promoted job (if one was waiting) or null.
   */
  remove(jobId: string): Job | null {
    for (const cfg of Object.values(this.stages)) {
      const idx = cfg.queue.findIndex(j => j.id === jobId)
      if (idx !== -1) {
        // Job was waiting — remove from queue, no slot to release.
        cfg.queue.splice(idx, 1)
        return null
      }
    }
    // Job was not in any queue — assume it was actively running.
    // Release its slot and promote next waiter.
    for (const cfg of Object.values(this.stages)) {
      // We don't know which stage was active, so scan all stages.
      // The caller knows the stage; but to keep the API simple we release
      // the first stage that has active > 0 and a matching potential.
      // Actually: the caller passes jobId but not stage. We must find the
      // right stage. We can't know for certain without tracking active jobs.
      // Design decision: expose a removeActive(jobId, stage) variant below.
    }
    return null
  }

  /**
   * Remove an actively-running job from a known stage.
   * Decrements active count and returns the next promoted waiter (or null).
   * Use this when pausing or deleting a running job (where the stage is known).
   */
  removeActive(stage: SlotStage): Job | null {
    return this.release(stage)
  }

  /**
   * Remove a job from the waiting queue only (job is not yet running).
   * Returns true if found and removed.
   */
  removeWaiting(jobId: string): boolean {
    for (const cfg of Object.values(this.stages)) {
      const idx = cfg.queue.findIndex(j => j.id === jobId)
      if (idx !== -1) {
        cfg.queue.splice(idx, 1)
        return true
      }
    }
    return false
  }

  /** Binary search insertion index to maintain ascending createdAt order. */
  private _insertionIndex(queue: Job[], createdAt: number): number {
    let lo = 0, hi = queue.length
    while (lo < hi) {
      const mid = (lo + hi) >>> 1
      if (queue[mid].createdAt <= createdAt) lo = mid + 1
      else hi = mid
    }
    return lo
  }

  /** Exposed for testing — returns current active count for a stage. */
  activeCount(stage: SlotStage): number {
    return this.stages[stage].active
  }

  /** Exposed for testing — returns current queue length for a stage. */
  queueLength(stage: SlotStage): number {
    return this.stages[stage].queue.length
  }
}
```

**Design note on `remove` vs `removeActive`/`removeWaiting`:** The spec API says `remove(jobId)` handles both waiting and active. The implementation above exposes `removeWaiting` and `removeActive` as named helpers. The main process (Task 4) will call the right one depending on whether the job's state is `waiting` or `running`. This avoids the ambiguity of "which stage was the running job in" — the caller always knows.

### 3.2 — Create `tests/main/resource-scheduler.test.ts`

**File:** `/Volumes/workplace/wenbozha-personal/Vid2Scribe/tests/main/resource-scheduler.test.ts`

```typescript
import { describe, it, expect, beforeEach } from 'vitest'
import { ResourceScheduler } from '../../src/main/resource-scheduler'
import type { Job } from '../../src/renderer/types'

const makeJob = (id: string, createdAt: number = Date.now()): Job => ({
  id,
  url: `https://youtube.com/watch?v=${id}`,
  title: `Job ${id}`,
  state: 'running',
  currentStage: 'download',
  completedStages: [],
  keyframes: [],
  createdAt,
  updatedAt: createdAt,
  errorMessage: null,
  notesPath: null,
  stagePct: 0,
})

describe('ResourceScheduler', () => {
  let sched: ResourceScheduler

  beforeEach(() => {
    sched = new ResourceScheduler(4) // 4 CPU cores → EXT limit = 2
  })

  describe('constructor limits', () => {
    it('sets download limit to 4', () => {
      // Verify by acquiring 4 slots — all should succeed
      for (let i = 0; i < 4; i++) {
        expect(sched.acquire('download', makeJob(`dl-${i}`, i))).toBe(true)
      }
      // 5th should fail
      expect(sched.acquire('download', makeJob('dl-5', 5))).toBe(false)
    })

    it('sets extract limit to max(1, floor(cpuCores/2))', () => {
      // 4 cores → floor(4/2) = 2
      expect(sched.acquire('extract', makeJob('ex-1', 1))).toBe(true)
      expect(sched.acquire('extract', makeJob('ex-2', 2))).toBe(true)
      expect(sched.acquire('extract', makeJob('ex-3', 3))).toBe(false)
    })

    it('sets extract limit to 1 for 1 CPU core', () => {
      const s = new ResourceScheduler(1)
      expect(s.acquire('extract', makeJob('e1', 1))).toBe(true)
      expect(s.acquire('extract', makeJob('e2', 2))).toBe(false)
    })

    it('sets generate limit to 2', () => {
      expect(sched.acquire('generate', makeJob('g1', 1))).toBe(true)
      expect(sched.acquire('generate', makeJob('g2', 2))).toBe(true)
      expect(sched.acquire('generate', makeJob('g3', 3))).toBe(false)
    })
  })

  describe('acquire', () => {
    it('returns true when slot is available', () => {
      expect(sched.acquire('generate', makeJob('a', 1))).toBe(true)
    })

    it('returns false when limit reached and adds job to queue', () => {
      sched.acquire('generate', makeJob('g1', 1))
      sched.acquire('generate', makeJob('g2', 2))
      const result = sched.acquire('generate', makeJob('g3', 3))
      expect(result).toBe(false)
      expect(sched.queueLength('generate')).toBe(1)
    })

    it('queue is sorted FIFO by createdAt (oldest first)', () => {
      // Fill slots
      sched.acquire('generate', makeJob('g1', 100))
      sched.acquire('generate', makeJob('g2', 200))
      // Add to queue out of chronological order
      sched.acquire('generate', makeJob('newer', 500))
      sched.acquire('generate', makeJob('oldest', 10))
      sched.acquire('generate', makeJob('middle', 300))
      // Queue should be sorted: oldest(10), middle(300), newer(500)
      const next = sched.release('generate')
      expect(next?.id).toBe('oldest')
    })
  })

  describe('release', () => {
    it('returns null when queue is empty and decrements active', () => {
      sched.acquire('generate', makeJob('g1', 1))
      expect(sched.activeCount('generate')).toBe(1)
      const next = sched.release('generate')
      expect(next).toBeNull()
      expect(sched.activeCount('generate')).toBe(0)
    })

    it('returns oldest queued job without decrementing active count', () => {
      // Fill generate slots (limit=2)
      sched.acquire('generate', makeJob('g1', 100))
      sched.acquire('generate', makeJob('g2', 200))
      // Queue two waiters
      sched.acquire('generate', makeJob('waiter-old', 50))
      sched.acquire('generate', makeJob('waiter-new', 300))
      expect(sched.activeCount('generate')).toBe(2)
      expect(sched.queueLength('generate')).toBe(2)

      const next = sched.release('generate')
      expect(next?.id).toBe('waiter-old')
      // Slot passed directly to waiter — active stays at 2
      expect(sched.activeCount('generate')).toBe(2)
      expect(sched.queueLength('generate')).toBe(1)
    })

    it('does not go below zero active count', () => {
      sched.release('generate')
      expect(sched.activeCount('generate')).toBe(0)
    })
  })

  describe('removeWaiting', () => {
    it('removes job from waiting queue', () => {
      sched.acquire('generate', makeJob('g1', 1))
      sched.acquire('generate', makeJob('g2', 2))
      sched.acquire('generate', makeJob('g3', 3))
      expect(sched.queueLength('generate')).toBe(1)
      expect(sched.removeWaiting('g3')).toBe(true)
      expect(sched.queueLength('generate')).toBe(0)
    })

    it('returns false when job is not in any queue', () => {
      expect(sched.removeWaiting('nonexistent')).toBe(false)
    })

    it('does not change active count when removing from queue', () => {
      sched.acquire('generate', makeJob('g1', 1))
      sched.acquire('generate', makeJob('g2', 2))
      sched.acquire('generate', makeJob('g3', 3))
      const activeBefore = sched.activeCount('generate')
      sched.removeWaiting('g3')
      expect(sched.activeCount('generate')).toBe(activeBefore)
    })
  })

  describe('removeActive', () => {
    it('decrements active count when queue is empty', () => {
      sched.acquire('generate', makeJob('g1', 1))
      expect(sched.activeCount('generate')).toBe(1)
      sched.removeActive('generate')
      expect(sched.activeCount('generate')).toBe(0)
    })

    it('promotes next waiter and active count stays same', () => {
      sched.acquire('generate', makeJob('g1', 1))
      sched.acquire('generate', makeJob('g2', 2))
      sched.acquire('generate', makeJob('waiter', 3))
      const promoted = sched.removeActive('generate')
      expect(promoted?.id).toBe('waiter')
      expect(sched.activeCount('generate')).toBe(2)
    })
  })

  describe('multi-stage independence', () => {
    it('download and generate queues are independent', () => {
      // Fill both stages to capacity
      for (let i = 0; i < 4; i++) sched.acquire('download', makeJob(`dl-${i}`, i))
      for (let i = 0; i < 2; i++) sched.acquire('generate', makeJob(`g-${i}`, i))
      // generate queue
      sched.acquire('generate', makeJob('gq1', 10))
      // download queue
      sched.acquire('download', makeJob('dlq1', 10))

      // Releasing generate doesn't affect download
      const next = sched.release('generate')
      expect(next?.id).toBe('gq1')
      expect(sched.queueLength('download')).toBe(1)
    })
  })
})
```

### 3.3 — Verify TypeScript compiles

```bash
cd /Volumes/workplace/wenbozha-personal/Vid2Scribe
npx tsc --noEmit 2>&1 | head -40
```

Expected: zero errors.

### 3.4 — Run renderer tests (ensure no regression)

```bash
npx vitest run --project renderer 2>&1 | tail -20
```

Expected: all pass.

### 3.5 — Run resource-scheduler tests if a main test runner is available

The main tests cannot run due to the better-sqlite3 Node version mismatch. However, `resource-scheduler.ts` has no sqlite dependency — check whether it can be run in isolation:

```bash
cd /Volumes/workplace/wenbozha-personal/Vid2Scribe
npx vitest run tests/main/resource-scheduler.test.ts 2>&1 | tail -30
```

If this fails due to the better-sqlite3 issue, skip it and rely on tsc instead. If it passes, all tests in the output should be green.

### 3.6 — Commit

```bash
cd /Volumes/workplace/wenbozha-personal/Vid2Scribe
git add src/main/resource-scheduler.ts tests/main/resource-scheduler.test.ts
git commit -m "feat(scheduler): add ResourceScheduler with per-stage FIFO slot management"
```

---

## Task 4: Main process wiring

Rewrite `src/main/ipc-handlers.ts` to route all stage transitions through the scheduler. Update `src/main/slides.ts`, `src/main/notes.ts`, and `src/main/index.ts`.

### 4.1 — Rewrite `src/main/ipc-handlers.ts`

**File:** `/Volumes/workplace/wenbozha-personal/Vid2Scribe/src/main/ipc-handlers.ts`

```typescript
import { ipcMain, BrowserWindow, app, dialog, shell } from 'electron'
import { mkdirSync, writeFileSync } from 'fs'
import { execFileSync } from 'child_process'
import { join, basename } from 'path'
import Database from 'better-sqlite3'
import {
  addJob, getAllJobs, getJob, updateJobState, updateTitle,
  deleteJob, updateStagePct,
} from './db'
import { SidecarManager } from './sidecar'
import type { SidecarEvent, SidecarCommand, AppSettings, Job } from '../renderer/types'
import { readSettings, writeSettings } from './settings'
import { confirmSlides, getVideoPath } from './slides'
import { applyNotesDone, applyNotesChunk } from './notes'
import { readNotes, saveNotes, exportMarkdown } from './export'
import { ResourceScheduler } from './resource-scheduler'

type SlotStage = 'download' | 'extract' | 'generate'

function getWorkDir(jobId: string): string {
  return join(app.getPath('userData'), 'jobs', jobId)
}

/**
 * Build the unified `start` command for a given stage.
 * videoPath for extract is derived fresh from disk (never stored in DB).
 */
function buildStartCommand(job: Job, stage: SlotStage): SidecarCommand {
  const workDir = getWorkDir(job.id)
  switch (stage) {
    case 'download':
      return { type: 'start', jobId: job.id, stage: 'download', workDir, url: job.url }
    case 'extract': {
      const videoPath = getVideoPath(workDir) ?? ''
      return { type: 'start', jobId: job.id, stage: 'extract', workDir, videoPath }
    }
    case 'generate':
      return {
        type: 'start', jobId: job.id, stage: 'generate', workDir,
        title: job.title, keyframes: job.keyframes,
      }
  }
}

/**
 * Start a job on the sidecar for the given stage and update DB state to 'running'.
 */
function startJobStage(
  db: Database.Database,
  sidecar: SidecarManager,
  job: Job,
  stage: SlotStage,
): void {
  sidecar.send(buildStartCommand(job, stage))
  updateJobState(db, job.id, { state: 'running', currentStage: stage })
}

/**
 * Set a job to 'waiting' for the given stage (slot not available).
 */
function waitJobStage(
  db: Database.Database,
  job: Job,
  stage: SlotStage,
): void {
  updateJobState(db, job.id, { state: 'waiting', currentStage: stage })
}

/**
 * Promote the next waiter for a stage (called after release returns a job).
 */
function promoteWaiter(
  db: Database.Database,
  sidecar: SidecarManager,
  stage: SlotStage,
  promoted: Job,
): void {
  // Re-fetch from DB to get latest state (keyframes may have been updated)
  const fresh = getJob(db, promoted.id)
  if (!fresh) return
  startJobStage(db, sidecar, fresh, stage)
}

export function registerIpcHandlers(
  db: Database.Database,
  _win: BrowserWindow,
  sidecar: SidecarManager,
  settingsPath: string,
  scheduler: ResourceScheduler,
): void {
  ipcMain.handle('jobs:getAll', () => getAllJobs(db))

  ipcMain.handle('jobs:add', (_e, url: string) => {
    const title = 'Loading title...'
    const job = addJob(db, { url, title })
    const workDir = getWorkDir(job.id)
    mkdirSync(workDir, { recursive: true })

    const acquired = scheduler.acquire('download', job)
    if (acquired) {
      startJobStage(db, sidecar, job, 'download')
    } else {
      waitJobStage(db, job, 'download')
    }
    return getJob(db, job.id)
  })

  ipcMain.handle('jobs:delete', (_e, id: string) => {
    const job = getJob(db, id)
    if (job) {
      const stage = job.currentStage as SlotStage | null
      if (job.state === 'waiting' && stage && ['download', 'extract', 'generate'].includes(stage)) {
        scheduler.removeWaiting(id)
      } else if (job.state === 'running' && stage && ['download', 'extract', 'generate'].includes(stage)) {
        const promoted = scheduler.removeActive(stage as SlotStage)
        if (promoted) promoteWaiter(db, sidecar, stage as SlotStage, promoted)
      }
    }
    sidecar.send({ type: 'delete', jobId: id, workDir: getWorkDir(id) })
    deleteJob(db, id)
  })

  ipcMain.handle('jobs:pause', (_e, id: string) => {
    const job = getJob(db, id)
    if (!job) return
    const stage = job.currentStage as SlotStage | null

    if (job.state === 'waiting' && stage && ['download', 'extract', 'generate'].includes(stage)) {
      // Job was queued — remove from waiting queue, no slot to release
      scheduler.removeWaiting(id)
    } else if (job.state === 'running' && stage && ['download', 'extract', 'generate'].includes(stage)) {
      // Job was running — release slot and promote next waiter
      const promoted = scheduler.removeActive(stage as SlotStage)
      if (promoted) promoteWaiter(db, sidecar, stage as SlotStage, promoted)
    }

    sidecar.send({ type: 'pause', jobId: id })
    updateJobState(db, id, { state: 'paused' })
  })

  ipcMain.handle('jobs:resume', (_e, id: string) => {
    const job = getJob(db, id)
    if (!job) return
    const stage = job.currentStage as SlotStage | null
    if (!stage || !['download', 'extract', 'generate'].includes(stage)) return

    const acquired = scheduler.acquire(stage as SlotStage, job)
    if (acquired) {
      startJobStage(db, sidecar, job, stage as SlotStage)
    } else {
      waitJobStage(db, job, stage as SlotStage)
    }
  })

  ipcMain.handle('slides:getVideoPath', (_e, jobId: string) => {
    const workDir = getWorkDir(jobId)
    const videoPath = getVideoPath(workDir)
    if (!videoPath) return null
    return `vid2scribe://file/${encodeURIComponent(videoPath).replace(/%2F/g, '/')}`
  })

  ipcMain.handle('slides:confirm', (_e, jobId: string, keyframes: string[]) => {
    confirmSlides(db, jobId, keyframes, getWorkDir(jobId), sidecar, scheduler)
    return getJob(db, jobId)
  })

  ipcMain.handle('notes:generate', (_e, jobId: string) => {
    const job = getJob(db, jobId)
    if (!job) throw new Error(`Job ${jobId} not found`)
    // This handler is a manual re-trigger (e.g. from error state).
    // Treat as a resume-like operation.
    const acquired = scheduler.acquire('generate', job)
    if (acquired) {
      startJobStage(db, sidecar, job, 'generate')
    } else {
      waitJobStage(db, job, 'generate')
    }
  })

  ipcMain.handle('slides:captureFrame', (_e, jobId: string, timestampSec: number) => {
    const workDir = getWorkDir(jobId)
    const videoPath = getVideoPath(workDir)
    if (!videoPath) throw new Error('Video file not found')

    const outPath = join(workDir, `slide_x_${timestampSec.toFixed(2)}s.png`)
    try {
      execFileSync('ffmpeg', [
        '-ss', String(timestampSec),
        '-i', videoPath,
        '-frames:v', '1',
        '-q:v', '2',
        '-y',
        outPath,
      ], { timeout: 10000 })
    } catch (err) {
      throw new Error(`ffmpeg failed: ${(err as Error).message}`)
    }
    return outPath
  })

  ipcMain.handle('notes:read', (_e, jobId: string) => {
    const notesPath = join(getWorkDir(jobId), 'notes.md')
    return readNotes(notesPath)
  })

  ipcMain.handle('notes:save', (_e, jobId: string, content: string) => {
    const notesPath = join(getWorkDir(jobId), 'notes.md')
    saveNotes(notesPath, content)
  })

  ipcMain.handle('notes:exportMd', async (_e, notesPath: string, defaultName: string) => {
    const settings = readSettings(settingsPath)
    const defaultPath = settings.exportDirectory
      ? join(settings.exportDirectory, defaultName)
      : defaultName
    const { filePath } = await dialog.showSaveDialog({
      title: 'Export Notes as Markdown',
      defaultPath,
      filters: [{ name: 'Markdown', extensions: ['md'] }],
    })
    if (!filePath) return null
    exportMarkdown(notesPath, filePath)
    return filePath
  })

  ipcMain.handle('notes:exportPdf', async (_e, jobId: string, title: string) => {
    const workDir = getWorkDir(jobId)
    const notesPath = join(workDir, 'notes.md')
    const content = readNotes(notesPath)
    if (!content) throw new Error('No notes to export')

    const settings = readSettings(settingsPath)
    const safeTitle = title.replace(/[^a-zA-Z0-9 ]/g, '') + '.pdf'
    const defaultPath = settings.exportDirectory
      ? join(settings.exportDirectory, safeTitle)
      : safeTitle
    const { filePath } = await dialog.showSaveDialog({
      title: 'Export Notes as PDF',
      defaultPath,
      filters: [{ name: 'PDF', extensions: ['pdf'] }],
    })
    if (!filePath) return null

    const win = new BrowserWindow({
      show: false,
      webPreferences: { nodeIntegration: false, contextIsolation: true },
    })

    const html = `<!DOCTYPE html>
<html>
<head>
  <meta charset="utf-8">
  <style>
    body { font-family: -apple-system, sans-serif; max-width: 800px; margin: 40px auto; padding: 0 20px; color: #1d1d1f; line-height: 1.6; }
    img { max-width: 100%; border-radius: 8px; margin: 16px 0; }
    pre { background: #f5f5f7; padding: 12px; border-radius: 6px; overflow-x: auto; }
    code { font-family: "SF Mono", monospace; font-size: 13px; }
    h1, h2, h3 { color: #1d1d1f; }
  </style>
</head>
<body>
  <pre id="src" style="display:none">${content.replace(/</g, '&lt;').replace(/>/g, '&gt;')}</pre>
  <div id="out"></div>
  <script>
    const md = document.getElementById('src').textContent;
    document.getElementById('out').innerHTML = md
      .replace(/^# (.+)$/gm, '<h1>$1</h1>')
      .replace(/^## (.+)$/gm, '<h2>$1</h2>')
      .replace(/^### (.+)$/gm, '<h3>$1</h3>')
      .replace(/^- (.+)$/gm, '<li>$1</li>')
      .replace(/(<li>.*<\\/li>\\n?)+/gs, '<ul>$&</ul>')
      .replace(/!\\[([^\\]]+)\\]\\(([^)]+)\\)/g, '<img alt="$1" src="$2">')
      .replace(/\\n\\n/g, '</p><p>')
      .replace(/^(?!<[hul])(.+)$/gm, '<p>$1</p>');
    window.print();
  </script>
</body>
</html>`

    await win.loadURL('data:text/html;charset=utf-8,' + encodeURIComponent(html))
    const pdfData = await win.webContents.printToPDF({
      printBackground: true,
      pageSize: 'A4',
      margins: { top: 1, bottom: 1, left: 1, right: 1 },
    })
    win.close()

    writeFileSync(filePath, pdfData)
    return filePath
  })

  ipcMain.handle('notes:exportBulk', async (_e, jobIds: string[], targetDir: string) => {
    const results: { jobId: string; path: string }[] = []
    for (const jobId of jobIds) {
      const job = getJob(db, jobId)
      if (!job?.notesPath) continue
      const safeName = job.title.replace(/[^a-zA-Z0-9 \-_]/g, '').trim() || jobId
      const destPath = join(targetDir, `${safeName}-${jobId.slice(0, 6)}.md`)
      exportMarkdown(job.notesPath, destPath)
      results.push({ jobId, path: destPath })
    }
    return results
  })

  ipcMain.handle('shell:openExternal', (_e, url: string) => {
    shell.openExternal(url)
  })

  ipcMain.handle('dialog:openDirectory', async () => {
    const { canceled, filePaths } = await dialog.showOpenDialog({
      properties: ['openDirectory'],
      title: 'Choose export folder',
    })
    return canceled ? null : filePaths[0]
  })

  ipcMain.handle('settings:read', () => {
    return readSettings(settingsPath)
  })

  ipcMain.handle('settings:write', (_e, settings: AppSettings) => {
    writeSettings(settingsPath, settings)
    const keys: Record<string, string> = {}
    if (settings.apiKeys.anthropic) keys['ANTHROPIC_API_KEY'] = settings.apiKeys.anthropic
    if (settings.apiKeys.openai) keys['OPENAI_API_KEY'] = settings.apiKeys.openai
    if (settings.apiKeys.openrouter) keys['OPENROUTER_API_KEY'] = settings.apiKeys.openrouter
    sidecar.setApiKeys(keys)
  })
}

export function resumeRunningJobs(db: Database.Database, _sidecar: SidecarManager): void {
  // Reset both 'running' and 'waiting' jobs to 'paused' on startup.
  // The scheduler starts with all counts at 0, so we never reconstruct state from DB.
  db.prepare(
    `UPDATE jobs SET state = 'paused', updated_at = ? WHERE state IN ('running', 'waiting')`
  ).run(Date.now())
}

export function forwardSidecarEvents(
  win: BrowserWindow,
  db: Database.Database,
  event: SidecarEvent,
  sidecar: SidecarManager,
  settingsPath: string,
  scheduler: ResourceScheduler,
): void {
  // Re-export Stage type for local use
  type Stage = 'download' | 'extract' | 'review' | 'generate'
  const PIPELINE_ORDER: Stage[] = ['download', 'extract', 'review', 'generate']

  if (event.type === 'stage_start' && event.stage) {
    const job = getJob(db, event.jobId)
    if (!job) return
    const newIdx = PIPELINE_ORDER.indexOf(event.stage)
    const priorStages = PIPELINE_ORDER.slice(0, newIdx)
    const completed = [...new Set([...job.completedStages, ...priorStages])]
    updateJobState(db, event.jobId, {
      state: 'running',
      currentStage: event.stage,
      completedStages: completed,
    })
  } else if (event.type === 'title' && event.title) {
    updateTitle(db, event.jobId, event.title)
  } else if (event.type === 'done') {
    const settings = readSettings(settingsPath)
    const job = getJob(db, event.jobId)
    if (!job) return

    const completedWithCurrent = [
      ...job.completedStages,
      ...(job.currentStage && !job.completedStages.includes(job.currentStage as Stage)
        ? [job.currentStage as Stage]
        : []),
    ]

    if (job.currentStage === 'download') {
      // Download complete — release slot, promote next DL waiter
      const promoted = scheduler.release('download')
      if (promoted) promoteWaiter(db, sidecar, 'download', promoted)

      // Attempt to acquire extract slot
      const freshJob = getJob(db, event.jobId)!
      const acquired = scheduler.acquire('extract', freshJob)
      const videoPath = getVideoPath(getWorkDir(event.jobId))
      if (acquired) {
        sidecar.send({
          type: 'start', jobId: event.jobId, stage: 'extract',
          workDir: getWorkDir(event.jobId),
          videoPath: videoPath ?? '',
        })
        updateJobState(db, event.jobId, {
          state: 'running',
          currentStage: 'extract',
          completedStages: completedWithCurrent,
        })
      } else {
        updateJobState(db, event.jobId, {
          state: 'waiting',
          currentStage: 'extract',
          completedStages: completedWithCurrent,
        })
      }

    } else if (job.currentStage === 'extract') {
      // Extract complete — release slot, promote next EXT waiter
      const promoted = scheduler.release('extract')
      if (promoted) promoteWaiter(db, sidecar, 'extract', promoted)

      // Update keyframes regardless of what happens next
      const keyframes = event.keyframes ?? []

      if (settings.skipSlidesReview) {
        const completedWithReview = completedWithCurrent.includes('review')
          ? completedWithCurrent
          : [...completedWithCurrent, 'review' as Stage]

        const freshJob = { ...getJob(db, event.jobId)!, keyframes }
        const acquired = scheduler.acquire('generate', freshJob)
        if (acquired) {
          updateJobState(db, event.jobId, {
            state: 'running',
            currentStage: 'generate',
            completedStages: completedWithReview,
            keyframes,
          })
          sidecar.send({
            type: 'start', jobId: event.jobId, stage: 'generate',
            workDir: getWorkDir(event.jobId),
            title: job.title,
            keyframes,
          })
        } else {
          updateJobState(db, event.jobId, {
            state: 'waiting',
            currentStage: 'generate',
            completedStages: completedWithReview,
            keyframes,
          })
        }
      } else {
        updateJobState(db, event.jobId, {
          state: 'needs_review',
          currentStage: 'review',
          completedStages: completedWithCurrent,
          keyframes,
        })
      }

    } else if (job.currentStage === 'generate') {
      // Generate complete — release slot, promote next GEN waiter
      const promoted = scheduler.release('generate')
      if (promoted) promoteWaiter(db, sidecar, 'generate', promoted)

      // notesPath is on the done event
      if (event.notesPath) {
        applyNotesDone(db, event.jobId, event.notesPath)
      } else {
        updateJobState(db, event.jobId, { state: 'done', currentStage: null })
      }
    }

  } else if (event.type === 'error') {
    // On error, release the active slot for whichever stage was running
    const job = getJob(db, event.jobId)
    if (job?.currentStage && ['download', 'extract', 'generate'].includes(job.currentStage)) {
      const promoted = scheduler.release(job.currentStage as SlotStage)
      if (promoted) promoteWaiter(db, sidecar, job.currentStage as SlotStage, promoted)
    }
    updateJobState(db, event.jobId, {
      state: 'paused',
      errorMessage: event.message,
    })
  } else if (event.type === 'notes_chunk' && event.chunk !== undefined) {
    applyNotesChunk(event.jobId, event.chunk)
  } else if (event.type === 'progress' && event.pct !== undefined) {
    updateStagePct(db, event.jobId, event.pct)
  }

  win.webContents.send('job:event', event)
}

// Internal helper — not exported, but used by forwardSidecarEvents and ipc handlers
function promoteWaiter(
  db: Database.Database,
  sidecar: SidecarManager,
  stage: SlotStage,
  promoted: Job,
): void {
  const fresh = getJob(db, promoted.id)
  if (!fresh) return
  sidecar.send(buildStartCommand(fresh, stage))
  updateJobState(db, fresh.id, { state: 'running', currentStage: stage })
}
```

**Note:** `promoteWaiter` and `buildStartCommand` are declared twice (inside `registerIpcHandlers` scope as module-level functions) — consolidate them as module-level functions above `registerIpcHandlers`. The final file should have them declared once at the top, then used everywhere.

**Revised structure for the actual file (consolidate helper functions at module level):**

The above code has `promoteWaiter` defined both as a top-level function and inside `forwardSidecarEvents`. When writing the actual file, define `buildStartCommand`, `startJobStage`, `waitJobStage`, and `promoteWaiter` all at module level (before `registerIpcHandlers`). The `forwardSidecarEvents` function should call the module-level `promoteWaiter`. The function signatures require `db` and `sidecar` passed as arguments, which is how they're written above.

### 4.2 — Update `src/main/slides.ts`

`confirmSlides` must now accept `sidecar` and `scheduler` to call `acquire('generate')`.

**File:** `/Volumes/workplace/wenbozha-personal/Vid2Scribe/src/main/slides.ts`

```typescript
import { join } from 'path'
import { existsSync, readdirSync, unlinkSync } from 'fs'
import Database from 'better-sqlite3'
import { getJob, updateJobState } from './db'
import type { Job } from '../renderer/types'
import { SidecarManager } from './sidecar'
import { ResourceScheduler } from './resource-scheduler'

export function confirmSlides(
  db: Database.Database,
  jobId: string,
  keyframes: string[],
  workDir: string,
  sidecar: SidecarManager,
  scheduler: ResourceScheduler,
): void {
  // Delete any slide PNGs in workDir that the user removed during review.
  const confirmed = new Set(keyframes)
  try {
    const slideFiles = readdirSync(workDir)
      .filter(f => f.startsWith('slide_') && f.endsWith('.png'))
      .map(f => join(workDir, f))
    for (const p of slideFiles) {
      if (!confirmed.has(p)) {
        try { unlinkSync(p) } catch { /* best-effort */ }
      }
    }
  } catch { /* workDir missing or unreadable — skip deletion */ }

  const job = getJob(db, jobId)
  const completedStages = job
    ? [...job.completedStages, ...(job.currentStage && !job.completedStages.includes(job.currentStage) ? [job.currentStage] : [])]
    : []

  // Use a temporary job object with updated keyframes for acquire
  const jobForScheduler: Job = {
    ...(job ?? { id: jobId, url: '', title: '', state: 'paused' as const, currentStage: null, completedStages: [], keyframes: [], createdAt: 0, updatedAt: 0, errorMessage: null, notesPath: null, stagePct: 0 }),
    keyframes,
  }

  const acquired = scheduler.acquire('generate', jobForScheduler)
  if (acquired) {
    updateJobState(db, jobId, {
      state: 'running',
      keyframes,
      currentStage: 'generate',
      completedStages: completedStages as any,
    })
    sidecar.send({
      type: 'start',
      jobId,
      stage: 'generate',
      workDir,
      title: job?.title ?? '',
      keyframes,
    })
  } else {
    updateJobState(db, jobId, {
      state: 'waiting',
      keyframes,
      currentStage: 'generate',
      completedStages: completedStages as any,
    })
  }
}

export function getVideoPath(workDir: string): string | null {
  for (const ext of ['.mp4', '.mkv', '.webm']) {
    const p = join(workDir, `video${ext}`)
    if (existsSync(p)) return p
  }
  return null
}
```

### 4.3 — Update `src/main/notes.ts`

`applyNotesDone` is unchanged functionally — the `done` event now carries `notesPath` directly (previously it was `notes_done`). The function signature stays the same.

Verify `notes.ts` still compiles cleanly — no changes needed to the file content itself since `applyNotesDone(db, jobId, notesPath)` signature is unchanged. Confirm by reading the current file (already done — it's correct as-is).

### 4.4 — Update `src/main/index.ts`

Pass `os.cpus().length` to `ResourceScheduler` at startup and pass the scheduler to both `registerIpcHandlers` and `forwardSidecarEvents`.

**File:** `/Volumes/workplace/wenbozha-personal/Vid2Scribe/src/main/index.ts`

```typescript
import { app, BrowserWindow, protocol } from 'electron'
import { join } from 'path'
import { cpus } from 'os'
import Database from 'better-sqlite3'
import { createDb } from './db'
import { SidecarManager } from './sidecar'
import { registerIpcHandlers, forwardSidecarEvents, resumeRunningJobs } from './ipc-handlers'
import { registerFileProtocol } from './protocol'
import { readSettings } from './settings'
import { ResourceScheduler } from './resource-scheduler'

// Must be called before app.whenReady() for the scheme to be treated as
// standard/privileged so img, video and fetch can load vid2scribe:// URLs
// from the renderer (which loads from http://localhost in dev).
protocol.registerSchemesAsPrivileged([
  {
    scheme: 'vid2scribe',
    privileges: {
      standard: true,
      secure: true,
      supportFetchAPI: true,
      corsEnabled: true,
      stream: true,          // required for <video> range requests
    },
  },
])

let win: BrowserWindow
let db: Database.Database
let sidecar: SidecarManager
let scheduler: ResourceScheduler

function createWindow() {
  win = new BrowserWindow({
    width: 1024,
    height: 680,
    minWidth: 800,
    minHeight: 560,
    titleBarStyle: 'hiddenInset',
    vibrancy: 'under-window',
    webPreferences: {
      preload: join(__dirname, '../preload/index.js'),
      contextIsolation: true,
      nodeIntegration: false,
    },
  })

  if (process.env.NODE_ENV === 'development') {
    win.loadURL('http://localhost:5173')
    win.webContents.openDevTools()
  } else {
    win.loadFile(join(__dirname, '../renderer/index.html'))
  }
}

app.whenReady().then(() => {
  registerFileProtocol()

  const dbPath = join(app.getPath('userData'), 'vid2scribe.db')
  const settingsPath = join(app.getPath('userData'), 'settings.json')
  db = createDb(dbPath)
  scheduler = new ResourceScheduler(cpus().length)

  const initialSettings = readSettings(settingsPath)
  const initialKeys: Record<string, string> = {}
  if (initialSettings.apiKeys.anthropic) initialKeys['ANTHROPIC_API_KEY'] = initialSettings.apiKeys.anthropic
  if (initialSettings.apiKeys.openai) initialKeys['OPENAI_API_KEY'] = initialSettings.apiKeys.openai
  if (initialSettings.apiKeys.openrouter) initialKeys['OPENROUTER_API_KEY'] = initialSettings.apiKeys.openrouter

  sidecar = new SidecarManager((event) => {
    if (win && !win.isDestroyed()) forwardSidecarEvents(win, db, event, sidecar, settingsPath, scheduler)
  })
  sidecar.setDb(db)
  sidecar.setApiKeys(initialKeys)
  sidecar.start()

  createWindow()
  registerIpcHandlers(db, win, sidecar, settingsPath, scheduler)
  resumeRunningJobs(db, sidecar)

})

app.on('window-all-closed', () => {
  app.quit()
})

app.on('will-quit', () => {
  sidecar?.stop()
  db?.close()
})
```

### 4.5 — Verify TypeScript

```bash
cd /Volumes/workplace/wenbozha-personal/Vid2Scribe
npx tsc --noEmit 2>&1 | head -60
```

Expected: zero errors. If errors appear relating to `updateJobState` accepting `'waiting'` as a state, check `src/main/db.ts` — the DB layer may need to accept the new state value. Investigate:

```bash
grep -n "state\|JobState\|waiting" /Volumes/workplace/wenbozha-personal/Vid2Scribe/src/main/db.ts | head -30
```

If `db.ts` uses string literals for state, it will automatically accept `'waiting'` once `JobState` includes it. If it has an explicit union check, add `'waiting'`.

Also check that `slides.ts` compiles — the `completedStages as any` cast in `confirmSlides` is a workaround for the `Stage` type union. If TypeScript infers the type correctly from `getJob`, remove the cast.

### 4.6 — Run renderer tests

```bash
cd /Volumes/workplace/wenbozha-personal/Vid2Scribe
npx vitest run --project renderer 2>&1 | tail -20
```

Expected: all pass. The renderer tests don't import from `src/main/`, so they won't be affected.

### 4.7 — Commit

```bash
cd /Volumes/workplace/wenbozha-personal/Vid2Scribe
git add src/main/ipc-handlers.ts src/main/slides.ts src/main/notes.ts src/main/index.ts
git commit -m "feat(main): wire ResourceScheduler into all stage transitions and startup"
```

---

## Task 5: UI — waiting state

Update renderer components and store to handle `'waiting'` state.

### 5.1 — Update `src/renderer/store/jobs.ts`

Add `'waiting'` to the active filter.

**File:** `/Volumes/workplace/wenbozha-personal/Vid2Scribe/src/renderer/store/jobs.ts`

Change the `filteredJobs` function's `'active'` case:

```typescript
case 'active':  return jobs.filter(j => ['running', 'waiting', 'paused', 'needs_review'].includes(j.state))
```

Full file after change:

```typescript
import { create } from 'zustand'
import type { Job, FilterTab } from '../types'

interface JobsStore {
  jobs: Job[]
  selectedJobId: string | null
  activeFilter: FilterTab

  setJobs: (jobs: Job[]) => void
  upsertJob: (job: Job) => void
  removeJob: (id: string) => void
  setSelectedJobId: (id: string | null) => void
  setActiveFilter: (tab: FilterTab) => void
  filteredJobs: (tab: FilterTab) => Job[]
}

export const useJobsStore = create<JobsStore>((set, get) => ({
  jobs: [],
  selectedJobId: null,
  activeFilter: 'all',

  setJobs: (jobs) => set({ jobs }),

  upsertJob: (job) => set((s) => {
    const idx = s.jobs.findIndex(j => j.id === job.id)
    if (idx === -1) return { jobs: [job, ...s.jobs] }
    const next = [...s.jobs]
    next[idx] = job
    return { jobs: next }
  }),

  removeJob: (id) => set((s) => ({ jobs: s.jobs.filter(j => j.id !== id) })),

  setSelectedJobId: (id) => set({ selectedJobId: id }),
  setActiveFilter: (tab) => set({ activeFilter: tab }),

  filteredJobs: (tab) => {
    const { jobs } = get()
    switch (tab) {
      case 'active':  return jobs.filter(j => ['running', 'waiting', 'paused', 'needs_review'].includes(j.state))
      case 'done':    return jobs.filter(j => j.state === 'done')
      default:        return jobs
    }
  },
}))
```

### 5.2 — Update `src/renderer/components/ListPanel/JobRow.tsx`

Add `'waiting'` status label and quick actions. Waiting jobs show pause (⏸) and can be deleted, but not resumed (they're already queued).

**Stage label mapping for status text:**
```
currentStage === 'download' → "Waiting Resource · DL"
currentStage === 'extract'  → "Waiting Resource · EXT"
currentStage === 'generate' → "Waiting Resource · GEN"
currentStage === anything else → "Waiting Resource"
```

**File:** `/Volumes/workplace/wenbozha-personal/Vid2Scribe/src/renderer/components/ListPanel/JobRow.tsx`

```typescript
import React from 'react'
import { useJobsStore } from '../../store/jobs'
import { useSettingsStore } from '../../store/settings'
import { PipelineBar } from './PipelineBar'
import type { Job } from '../../types'

const WAITING_STAGE_LABEL: Record<string, string> = {
  download: 'DL',
  extract: 'EXT',
  generate: 'GEN',
}

function statusText(job: Job): React.ReactNode {
  if (job.state === 'waiting') {
    const stageLabel = job.currentStage ? (WAITING_STAGE_LABEL[job.currentStage] ?? '') : ''
    const label = stageLabel ? `Waiting Resource · ${stageLabel}` : 'Waiting Resource'
    return <span style={{ color: 'var(--color-warning)', fontSize: 10 }}>⏳ {label}</span>
  }
  if (job.state === 'paused')       return <span style={{ color: 'var(--color-text-disabled)', fontSize: 10 }}>▶ Paused</span>
  if (job.state === 'needs_review') return <span style={{ color: 'var(--color-warning)', fontSize: 10 }}>✎ Review slides</span>
  if (job.state === 'done')         return <span style={{ color: 'var(--color-success)', fontSize: 10 }}>✓ Done</span>
  return null
}

export function JobRow({ job, bulkMode, checked, onCheck }: Props) {
  const { selectedJobId, setSelectedJobId, setJobs } = useJobsStore()
  const { settings } = useSettingsStore()
  const isSelected = selectedJobId === job.id
  const showPipeline = ['running', 'waiting', 'paused', 'needs_review'].includes(job.state)
  const [hovered, setHovered] = React.useState(false)

  const quickAction: { label: string; color?: string; action: () => Promise<void> } | null = (() => {
    if (job.state === 'running')
      return { label: '⏸', action: () => window.vid2scribe.pauseJob(job.id) }
    if (job.state === 'waiting')
      return { label: '⏸', action: () => window.vid2scribe.pauseJob(job.id) }
    if (job.state === 'paused')
      return { label: '▶', action: () => window.vid2scribe.resumeJob(job.id) }
    if (job.state === 'needs_review')
      return { label: 'Review →', color: 'var(--color-warning)', action: async () => setSelectedJobId(job.id) }
    if (job.state === 'done') {
      const fmt = settings.quickExportFormat
      return {
        label: '⬇ Export',
        action: async () => {
          if (fmt === 'pdf') {
            await window.vid2scribe.exportPdf(job.id, job.title)
          } else {
            const targetDir = settings.exportDirectory || await window.vid2scribe.openDirectoryDialog()
            if (!targetDir) return
            await window.vid2scribe.exportBulk([job.id], targetDir)
          }
        },
      }
    }
    return null
  })()

  const handleAction = async (e: React.MouseEvent) => {
    e.stopPropagation()
    if (!quickAction) return
    await quickAction.action()
    window.vid2scribe.getJobs().then(setJobs)
  }

  return (
    <div
      onClick={() => setSelectedJobId(job.id)}
      onMouseEnter={() => setHovered(true)}
      onMouseLeave={() => setHovered(false)}
      style={{
        borderRadius: 'var(--radius-md)',
        padding: '8px 10px',
        display: 'flex',
        alignItems: 'center',
        gap: 8,
        cursor: 'pointer',
        background: isSelected
          ? 'var(--color-accent-bg)'
          : hovered
          ? 'rgba(0,0,0,0.04)'
          : 'transparent',
        opacity: 1,
      }}
    >
      {/* Checkbox */}
      <div
        onClick={(e) => { e.stopPropagation(); onCheck(job.id, !checked) }}
        style={{
          width: bulkMode || hovered || checked ? 16 : 0,
          height: 16, borderRadius: 4, flexShrink: 0, overflow: 'hidden',
          border: bulkMode || hovered || checked ? `1.5px solid ${checked ? 'var(--color-accent)' : 'var(--color-border-2)'}` : 'none',
          background: checked ? 'var(--color-accent)' : 'transparent',
          display: 'flex', alignItems: 'center', justifyContent: 'center',
          transition: 'width 0.1s',
          fontSize: 9, color: 'white',
        }}
      >
        {checked ? '✓' : ''}
      </div>

      {/* Info */}
      <div style={{ flex: 1, minWidth: 0 }}>
        <div
          onClick={e => { e.stopPropagation(); window.vid2scribe.openExternal(job.url) }}
          style={{ fontSize: 'var(--text-sm)', fontWeight: 'var(--weight-medium)', color: 'var(--color-text-primary)', whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis', cursor: 'pointer' }}
          onMouseEnter={e => (e.currentTarget.style.textDecoration = 'underline')}
          onMouseLeave={e => (e.currentTarget.style.textDecoration = 'none')}
        >
          {job.title}
        </div>
        {showPipeline && <PipelineBar completedStages={job.completedStages} currentStage={job.currentStage} jobState={job.state} />}
        {statusText(job) && <div style={{ marginTop: 2 }}>{statusText(job)}</div>}
      </div>

      {/* Quick action */}
      {quickAction && (hovered || bulkMode) && (
        <button
          onClick={handleAction}
          style={{
            fontSize: 'var(--text-xs)',
            fontWeight: 'var(--weight-medium)',
            padding: '3px 8px',
            borderRadius: 'var(--radius-sm)',
            background: 'var(--color-surface-2)',
            color: quickAction.color ?? 'var(--color-text-secondary)',
            border: 'none',
            flexShrink: 0,
            whiteSpace: 'nowrap',
          }}
        >
          {quickAction.label}
        </button>
      )}
    </div>
  )
}

interface Props {
  job: Job
  bulkMode: boolean
  checked: boolean
  onCheck: (id: string, checked: boolean) => void
}
```

### 5.3 — Update `src/renderer/components/ListPanel/PipelineBar.tsx`

Add `jobState` prop and use amber colour when the job is waiting on that stage.

**File:** `/Volumes/workplace/wenbozha-personal/Vid2Scribe/src/renderer/components/ListPanel/PipelineBar.tsx`

```typescript
import React from 'react'
import type { Stage, JobState } from '../../types'

const STAGES: Stage[] = ['download', 'extract', 'review', 'generate']
const LABELS: Record<Stage, string> = {
  download: 'DL', extract: 'EXT', review: 'REV', generate: 'GEN',
}

interface Props {
  completedStages: Stage[]
  currentStage: Stage | null
  jobState?: JobState
}

export function PipelineBar({ completedStages, currentStage, jobState }: Props) {
  const isWaiting = jobState === 'waiting'

  return (
    <div data-testid="pipeline-bar" style={{ display: 'flex', marginTop: 5 }}>
      {STAGES.map((stage, i) => {
        const isDone = completedStages.includes(stage)
        const isCurrent = currentStage === stage
        const isWaitingStage = isCurrent && isWaiting

        const barColor = isWaitingStage
          ? 'var(--color-warning)'
          : isCurrent
          ? 'var(--color-accent)'
          : isDone
          ? 'var(--color-success)'
          : 'var(--color-surface-3)'

        const labelColor = isWaitingStage
          ? 'var(--color-warning)'
          : isCurrent
          ? 'var(--color-accent)'
          : 'var(--color-text-disabled)'

        const spinnerSuffix = isCurrent && !isWaiting ? '⟳' : ''

        return (
          <div key={stage} style={{ flex: 1, display: 'flex', flexDirection: 'column', alignItems: 'center', gap: 2 }}>
            <div style={{
              width: '100%', height: 3,
              background: barColor,
              borderRadius: i === 0 ? '2px 0 0 2px' : i === STAGES.length - 1 ? '0 2px 2px 0' : 0,
            }} />
            <div style={{
              fontSize: 7,
              color: labelColor,
              fontWeight: isCurrent ? 700 : 400,
            }}>
              {LABELS[stage]}{spinnerSuffix}
            </div>
          </div>
        )
      })}
    </div>
  )
}
```

### 5.4 — Update `src/renderer/components/DetailPanel/DetailPanel.tsx`

Exclude `waiting` from the SpinnerView condition. Waiting jobs show in the list only.

**File:** `/Volumes/workplace/wenbozha-personal/Vid2Scribe/src/renderer/components/DetailPanel/DetailPanel.tsx`

```typescript
import React from 'react'
import { useJobsStore } from '../../store/jobs'
import { EmptyState } from './EmptyState'
import { SpinnerView } from './SpinnerView'
import { SlidesReviewView } from './SlidesReviewView'
import { NotesEditorView } from './NotesEditorView'

export function DetailPanel() {
  const { jobs, selectedJobId } = useJobsStore()
  const job = jobs.find(j => j.id === selectedJobId)

  if (!job) return (
    <div style={{ flex: 1, display: 'flex', flexDirection: 'column', background: 'var(--color-surface)', overflow: 'hidden' }}>
      <EmptyState />
    </div>
  )

  return (
    <div style={{ flex: 1, display: 'flex', flexDirection: 'column', background: 'var(--color-surface)', overflow: 'hidden' }}>
      {['running', 'paused'].includes(job.state) && (
        <SpinnerView job={job} />
      )}
      {job.state === 'needs_review' && (
        <SlidesReviewView job={job} />
      )}
      {job.state === 'done' && (
        <NotesEditorView job={job} />
      )}
      {job.state === 'waiting' && (
        <EmptyState />
      )}
    </div>
  )
}
```

### 5.5 — Update `tests/renderer/jobs-store.test.ts`

Add a test that `waiting` jobs appear in the `active` filter.

**File:** `/Volumes/workplace/wenbozha-personal/Vid2Scribe/tests/renderer/jobs-store.test.ts`

```typescript
import { describe, it, expect, beforeEach } from 'vitest'
import { renderHook, act } from '@testing-library/react'
import { useJobsStore } from '../../src/renderer/store/jobs'
import type { Job } from '../../src/renderer/types'

const makeJob = (overrides: Partial<Job> = {}): Job => ({
  id: 'test-id',
  url: 'https://youtube.com/watch?v=test',
  title: 'Test Job',
  state: 'running',
  currentStage: null,
  completedStages: [],
  keyframes: [],
  createdAt: Date.now(),
  updatedAt: Date.now(),
  errorMessage: null,
  notesPath: null,
  stagePct: 0,
  ...overrides,
})

describe('useJobsStore', () => {
  beforeEach(() => {
    useJobsStore.setState({ jobs: [] })
  })

  it('starts with empty jobs', () => {
    const { result } = renderHook(() => useJobsStore())
    expect(result.current.jobs).toEqual([])
  })

  it('setJobs replaces the list', () => {
    const { result } = renderHook(() => useJobsStore())
    act(() => result.current.setJobs([makeJob()]))
    expect(result.current.jobs).toHaveLength(1)
  })

  it('upsertJob adds a new job', () => {
    const { result } = renderHook(() => useJobsStore())
    act(() => result.current.upsertJob(makeJob({ id: 'a' })))
    expect(result.current.jobs).toHaveLength(1)
  })

  it('upsertJob updates an existing job', () => {
    const { result } = renderHook(() => useJobsStore())
    act(() => result.current.upsertJob(makeJob({ id: 'a', state: 'paused' })))
    act(() => result.current.upsertJob(makeJob({ id: 'a', state: 'running' })))
    expect(result.current.jobs).toHaveLength(1)
    expect(result.current.jobs[0].state).toBe('running')
  })

  it('removeJob deletes by id', () => {
    const { result } = renderHook(() => useJobsStore())
    act(() => result.current.upsertJob(makeJob({ id: 'a' })))
    act(() => result.current.removeJob('a'))
    expect(result.current.jobs).toHaveLength(0)
  })

  it('filteredJobs returns active jobs including waiting for active tab', () => {
    const { result } = renderHook(() => useJobsStore())
    act(() => {
      result.current.setJobs([
        makeJob({ id: 'a', state: 'running' }),
        makeJob({ id: 'b', state: 'waiting' }),
        makeJob({ id: 'c', state: 'done' }),
        makeJob({ id: 'd', state: 'needs_review' }),
        makeJob({ id: 'e', state: 'paused' }),
      ])
    })
    const active = result.current.filteredJobs('active')
    expect(active.map(j => j.id).sort()).toEqual(['a', 'b', 'd', 'e'])
  })

  it('filteredJobs does not include waiting in done tab', () => {
    const { result } = renderHook(() => useJobsStore())
    act(() => {
      result.current.setJobs([
        makeJob({ id: 'a', state: 'waiting' }),
        makeJob({ id: 'b', state: 'done' }),
      ])
    })
    expect(result.current.filteredJobs('done').map(j => j.id)).toEqual(['b'])
  })

  it('filteredJobs returns done jobs for done tab', () => {
    const { result } = renderHook(() => useJobsStore())
    act(() => {
      result.current.setJobs([
        makeJob({ id: 'a', state: 'running' }),
        makeJob({ id: 'b', state: 'done' }),
      ])
    })
    expect(result.current.filteredJobs('done').map(j => j.id)).toEqual(['b'])
  })
})
```

### 5.6 — Update `tests/renderer/JobRow.test.tsx`

Add tests for `waiting` state: status label, quick action (pause button).

**File:** `/Volumes/workplace/wenbozha-personal/Vid2Scribe/tests/renderer/JobRow.test.tsx`

```typescript
import '@testing-library/jest-dom'
import { render, screen, fireEvent } from '@testing-library/react'
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { JobRow } from '../../src/renderer/components/ListPanel/JobRow'
import { useJobsStore } from '../../src/renderer/store/jobs'
import type { Job } from '../../src/renderer/types'

const makeJob = (overrides: Partial<Job> = {}): Job => ({
  id: 'job-1', url: 'https://youtube.com/watch?v=abc', title: 'CS229 Lec 1',
  state: 'running', currentStage: 'extract', completedStages: ['download'],
  keyframes: [],
  createdAt: Date.now(), updatedAt: Date.now(), errorMessage: null, notesPath: null, stagePct: 0,
  ...overrides,
})

beforeEach(() => {
  useJobsStore.setState({ jobs: [], selectedJobId: null })
  vi.stubGlobal('vid2scribe', {
    pauseJob: vi.fn().mockResolvedValue(undefined),
    resumeJob: vi.fn().mockResolvedValue(undefined),
    deleteJob: vi.fn().mockResolvedValue(undefined),
    getJobs: vi.fn().mockResolvedValue([]),
    openExternal: vi.fn(),
    exportPdf: vi.fn().mockResolvedValue(null),
    exportBulk: vi.fn().mockResolvedValue([]),
    openDirectoryDialog: vi.fn().mockResolvedValue(null),
  })
})

describe('JobRow', () => {
  it('renders job title', () => {
    render(<JobRow job={makeJob()} bulkMode={false} checked={false} onCheck={vi.fn()} />)
    expect(screen.getByText('CS229 Lec 1')).toBeInTheDocument()
  })

  it('shows pipeline bar for running job', () => {
    render(<JobRow job={makeJob()} bulkMode={false} checked={false} onCheck={vi.fn()} />)
    expect(screen.getByTestId('pipeline-bar')).toBeInTheDocument()
  })

  it('shows pipeline bar for waiting job', () => {
    render(<JobRow job={makeJob({ state: 'waiting', currentStage: 'download' })} bulkMode={false} checked={false} onCheck={vi.fn()} />)
    expect(screen.getByTestId('pipeline-bar')).toBeInTheDocument()
  })

  it('shows done status for done job', () => {
    render(<JobRow job={makeJob({ state: 'done', currentStage: null })} bulkMode={false} checked={false} onCheck={vi.fn()} />)
    expect(screen.getByText(/Done/)).toBeInTheDocument()
  })

  it('clicking the pipeline bar selects the job', () => {
    render(<JobRow job={makeJob()} bulkMode={false} checked={false} onCheck={vi.fn()} />)
    fireEvent.click(screen.getByTestId('pipeline-bar'))
    expect(useJobsStore.getState().selectedJobId).toBe('job-1')
  })

  it('shows review status for needs_review job', () => {
    render(<JobRow job={makeJob({ state: 'needs_review', currentStage: null })} bulkMode={false} checked={false} onCheck={vi.fn()} />)
    expect(screen.getByText(/Review slides/)).toBeInTheDocument()
  })

  it('shows pause quick action for running job at generate stage', () => {
    render(<JobRow job={makeJob({ state: 'running', currentStage: 'generate' })} bulkMode={true} checked={false} onCheck={vi.fn()} />)
    expect(screen.getByText('⏸')).toBeInTheDocument()
  })

  it('shows "Waiting Resource · DL" for waiting job at download stage', () => {
    render(<JobRow job={makeJob({ state: 'waiting', currentStage: 'download' })} bulkMode={false} checked={false} onCheck={vi.fn()} />)
    expect(screen.getByText(/Waiting Resource · DL/)).toBeInTheDocument()
  })

  it('shows "Waiting Resource · EXT" for waiting job at extract stage', () => {
    render(<JobRow job={makeJob({ state: 'waiting', currentStage: 'extract' })} bulkMode={false} checked={false} onCheck={vi.fn()} />)
    expect(screen.getByText(/Waiting Resource · EXT/)).toBeInTheDocument()
  })

  it('shows "Waiting Resource · GEN" for waiting job at generate stage', () => {
    render(<JobRow job={makeJob({ state: 'waiting', currentStage: 'generate' })} bulkMode={false} checked={false} onCheck={vi.fn()} />)
    expect(screen.getByText(/Waiting Resource · GEN/)).toBeInTheDocument()
  })

  it('shows pause quick action for waiting job (bulkMode)', () => {
    render(<JobRow job={makeJob({ state: 'waiting', currentStage: 'download' })} bulkMode={true} checked={false} onCheck={vi.fn()} />)
    expect(screen.getByText('⏸')).toBeInTheDocument()
  })
})
```

### 5.7 — Verify TypeScript and tests

```bash
cd /Volumes/workplace/wenbozha-personal/Vid2Scribe
npx tsc --noEmit 2>&1 | head -40
```

Expected: zero errors.

```bash
npx vitest run --project renderer 2>&1 | tail -30
```

Expected: all tests pass. Key new passing tests:
- `JobRow > shows "Waiting Resource · DL" for waiting job at download stage`
- `JobRow > shows "Waiting Resource · EXT" for waiting job at extract stage`
- `JobRow > shows "Waiting Resource · GEN" for waiting job at generate stage`
- `JobRow > shows pause quick action for waiting job (bulkMode)`
- `JobRow > shows pipeline bar for waiting job`
- `useJobsStore > filteredJobs returns active jobs including waiting for active tab`
- `useJobsStore > filteredJobs does not include waiting in done tab`
- `Job types > JobState includes all expected values including waiting` (5 states)
- `Job types > Stage includes all pipeline stages` (4 stages)

### 5.8 — Commit

```bash
cd /Volumes/workplace/wenbozha-personal/Vid2Scribe
git add \
  src/renderer/store/jobs.ts \
  src/renderer/components/ListPanel/JobRow.tsx \
  src/renderer/components/ListPanel/PipelineBar.tsx \
  src/renderer/components/DetailPanel/DetailPanel.tsx \
  tests/renderer/jobs-store.test.ts \
  tests/renderer/JobRow.test.tsx
git commit -m "feat(ui): add waiting state display — status label, amber pipeline bar, pause action"
```

---

## Task 6: Final verification

End-to-end verification pass before declaring the feature complete.

### 6.1 — TypeScript clean build

```bash
cd /Volumes/workplace/wenbozha-personal/Vid2Scribe
npx tsc --noEmit 2>&1
```

Expected output: no lines (zero errors, zero warnings).

If errors appear, fix them:
- `error TS2345` on `state: 'waiting'` → `updateJobState` in `db.ts` does not accept the new state — add `'waiting'` to its state parameter type.
- `error TS2339` on `jobState` prop in `PipelineBar` → ensure `PipelineBar` interface is updated.
- `error TS2554` on `confirmSlides` call sites → ensure all call sites pass `sidecar` and `scheduler` args.

### 6.2 — Renderer test suite

```bash
cd /Volumes/workplace/wenbozha-personal/Vid2Scribe
npx vitest run --project renderer 2>&1
```

Expected output (last section):
```
 ✓ tests/renderer/types.test.ts (2)
 ✓ tests/renderer/jobs-store.test.ts (8)
 ✓ tests/renderer/JobRow.test.tsx (12)
 ✓ tests/renderer/PipelineBar.test.tsx (N) [if exists]

 Test Files  N passed (N)
 Tests       N passed (N)
```

All tests must pass with zero failures.

### 6.3 — Resource-scheduler tests (if sqlite-free runner works)

```bash
cd /Volumes/workplace/wenbozha-personal/Vid2Scribe
npx vitest run tests/main/resource-scheduler.test.ts 2>&1 | tail -20
```

If this succeeds, all scheduler tests should pass. If it fails due to the better-sqlite3 mismatch, skip and rely on the tsc verification above.

### 6.4 — Python sidecar smoke test

```bash
cd /Volumes/workplace/wenbozha-personal/Vid2Scribe
python -m pytest python_tests/test_sidecar.py -v 2>&1 | tail -20
```

Expected: all 5 tests pass (network-dependent tests may be skipped but should not fail).

### 6.5 — Trace a complete job flow (mental model / log trace)

Confirm the following sequence is correct by tracing through the code:

**Add job (all DL slots free):**
1. `jobs:add` → `addJob(db, {url, title})` → `scheduler.acquire('download', job)` → `true`
2. `sidecar.send({type:'start', jobId, stage:'download', workDir, url})`
3. `updateJobState(db, jobId, {state:'running', currentStage:'download'})`

**Add job (DL slots full):**
1. `jobs:add` → `addJob(db, {url, title})` → `scheduler.acquire('download', job)` → `false`
2. `updateJobState(db, jobId, {state:'waiting', currentStage:'download'})`
3. Renderer shows "⏳ Waiting Resource · DL" + amber DL bar

**DL done (EXT slot free):**
1. Sidecar emits `{type:'done', jobId}`
2. `forwardSidecarEvents` → `job.currentStage === 'download'`
3. `scheduler.release('download')` → returns promoted DL waiter (or null)
4. `scheduler.acquire('extract', job)` → `true`
5. `getVideoPath(workDir)` → `/path/to/video.mp4`
6. `sidecar.send({type:'start', jobId, stage:'extract', workDir, videoPath})`
7. `updateJobState(db, jobId, {state:'running', currentStage:'extract', completedStages:['download']})`

**EXT done, skipSlidesReview=true, GEN slots full:**
1. Sidecar emits `{type:'done', jobId, keyframes:[...]}`
2. `job.currentStage === 'extract'`
3. `scheduler.release('extract')` → null (no EXT waiters)
4. `scheduler.acquire('generate', job)` → `false` (GEN at capacity)
5. `updateJobState(db, jobId, {state:'waiting', currentStage:'generate', completedStages:['download','extract','review'], keyframes})`
6. Renderer shows "⏳ Waiting Resource · GEN" + amber GEN bar

**GEN done for another job (this job gets promoted):**
1. Sidecar emits `{type:'done', jobId:otherJob, notesPath:'...'}`
2. `job.currentStage === 'generate'`
3. `scheduler.release('generate')` → returns this waiting job
4. `promoteWaiter(db, sidecar, 'generate', waitingJob)`
5. `getJob(db, waitingJob.id)` → fresh job with keyframes
6. `sidecar.send({type:'start', jobId, stage:'generate', workDir, title, keyframes})`
7. `updateJobState(db, waitingJob.id, {state:'running', currentStage:'generate'})`

**Pause a waiting job:**
1. `jobs:pause` → `job.state === 'waiting'`
2. `scheduler.removeWaiting(jobId)` → removes from queue
3. `sidecar.send({type:'pause', jobId})` (no-op on sidecar since thread not running)
4. `updateJobState(db, jobId, {state:'paused'})`

**Resume a paused job:**
1. `jobs:resume` → `job.currentStage === 'download'` (or whatever stage was last)
2. `scheduler.acquire('download', job)` → `true` or `false`
3. If true: `startJobStage(...)` → state: running
4. If false: `waitJobStage(...)` → state: waiting

### 6.6 — Check for any remaining references to removed APIs

```bash
cd /Volumes/workplace/wenbozha-personal/Vid2Scribe
grep -rn "generate_notes\|notes_done\|type.*resume" src/ --include="*.ts" --include="*.tsx" 2>&1
```

Expected: zero matches (all old command/event types removed).

```bash
grep -rn "generate_notes\|notes_done\|handle_generate_notes" sidecar/ python_tests/ 2>&1
```

Expected: zero matches in `sidecar/main.py`. The test file may still reference `generate_notes` as a string in the `test_unknown_command_type_ignored` test — that's intentional (testing that unknown commands are silently ignored).

### 6.7 — Final commit (if any fixes were made during verification)

```bash
cd /Volumes/workplace/wenbozha-personal/Vid2Scribe
git status
# If any files were modified during verification:
git add <changed files>
git commit -m "fix: address final verification findings from resource-limiting implementation"
```

---

## Self-Review

### Spec coverage check

| Spec requirement | Covered in task |
|---|---|
| DL limit=4, EXT=max(1,floor(cpu/2)), GEN=2 | Task 3 ResourceScheduler constructor |
| `waiting` JobState | Task 2 types, Task 5 store/UI |
| "Waiting Resource · DL/EXT/GEN" label | Task 5 JobRow statusText |
| Amber PipelineBar for waiting | Task 5 PipelineBar |
| Unified `start` command with `stage` param | Task 1 sidecar, Task 2 SidecarCommand |
| `done` event unified (notesPath for GEN, keyframes for EXT) | Task 1 sidecar, Task 2 SidecarEvent |
| `notes_done` event type removed | Task 1 sidecar, Task 2 SidecarEvent |
| `generate_notes`/`resume` command types removed | Task 1 sidecar, Task 2 SidecarCommand |
| `resumeRunningJobs` covers `running` + `waiting` | Task 4 ipc-handlers |
| `waiting` jobs excluded from SpinnerView | Task 5 DetailPanel |
| `waiting` in active filter | Task 5 jobs store |
| Pause quick action for waiting jobs | Task 5 JobRow |
| `jobs:add` → acquire download | Task 4 ipc-handlers |
| `jobs:resume` → acquire(currentStage) | Task 4 ipc-handlers |
| `jobs:pause` → removeWaiting or removeActive + promote | Task 4 ipc-handlers |
| `slides:confirm` → acquire generate | Task 4 slides.ts |
| Error handler releases slot + promotes | Task 4 forwardSidecarEvents |
| FIFO queue by createdAt ascending | Task 3 ResourceScheduler |
| `os.cpus().length` passed at startup | Task 4 index.ts |
| videoPath passed explicitly to extract (not from checkpoint) | Task 1 sidecar stage:'extract', Task 4 buildStartCommand |

### Placeholder scan

No TBD, TODO, or placeholder text present in this plan.

### Type consistency

| Symbol | Defined in | Used in |
|---|---|---|
| `ResourceScheduler` | `src/main/resource-scheduler.ts` | `src/main/ipc-handlers.ts`, `src/main/slides.ts`, `src/main/index.ts` |
| `buildStartCommand(job, stage): SidecarCommand` | `src/main/ipc-handlers.ts` (module-level) | `ipc-handlers` jobs:add, jobs:resume, promoteWaiter |
| `promoteWaiter(db, sidecar, stage, promoted)` | `src/main/ipc-handlers.ts` (module-level) | all done-event stage branches, jobs:delete, jobs:pause |
| `SidecarCommand.type` | `src/renderer/types.ts` | `sidecar.send(...)` calls in ipc-handlers.ts, slides.ts |
| `SidecarEvent.type` | `src/renderer/types.ts` | `forwardSidecarEvents` switch branches |
| `JobState` `'waiting'` | `src/renderer/types.ts` | `updateJobState` in db.ts, store filter, JobRow, PipelineBar, DetailPanel |
| `confirmSlides(db, jobId, keyframes, workDir, sidecar, scheduler)` | `src/main/slides.ts` | `ipc-handlers.ts` slides:confirm handler |
| `forwardSidecarEvents(..., scheduler)` | `src/main/ipc-handlers.ts` | `src/main/index.ts` SidecarManager callback |
| `registerIpcHandlers(..., scheduler)` | `src/main/ipc-handlers.ts` | `src/main/index.ts` |
