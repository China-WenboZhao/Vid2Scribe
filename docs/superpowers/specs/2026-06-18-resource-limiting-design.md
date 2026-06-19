# Resource Limiting + Sidecar Unification Design

**Date:** 2026-06-18

## Overview

Three related changes that prevent CPU saturation and LLM rate-limit failures when multiple jobs run concurrently:

1. **Resource limits per stage** — DL capped at 4, EXT at `cpu_cores/2`, GEN at 2
2. **`waiting` state** — jobs that can't acquire a slot show "Waiting Resource · DL/EXT/GEN"
3. **Sidecar unification** — all stage commands use a single `start` event with a `stage` param; `done` is unified across all stages; each stage runs in its own thread

---

## 1. Type Changes

### JobState

```typescript
export type JobState =
  | 'running'
  | 'waiting'      // new — waiting for a resource slot
  | 'paused'
  | 'needs_review'
  | 'done'
```

`currentStage` already carries which stage the job is waiting for — no new fields needed on `Job`.

### SidecarCommand

Unified to one command type for all stage execution. `generate_notes` and `resume` command types are removed.

```typescript
export interface SidecarCommand {
  type: 'start' | 'pause' | 'delete'
  jobId: string
  stage: 'download' | 'extract' | 'generate'
  workDir: string
  url?: string         // download only
  videoPath?: string   // extract only — passed explicitly, not read from checkpoint
  title?: string       // generate only
  keyframes?: string[] // generate only
}
```

### SidecarEvent

`notes_done` event type removed — unified into `done`. Main process checks `job.currentStage` to interpret which stage completed.

```typescript
export interface SidecarEvent {
  type: 'stage_start' | 'error' | 'done' | 'title' | 'progress' | 'notes_chunk'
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
```

---

## 2. ResourceScheduler (`src/main/resource-scheduler.ts`)

New module. Tracks active slot counts and FIFO waiting queues per stage. CPU core count read once at startup via `os.cpus().length`.

### Limits

```
DL:  4
EXT: max(1, Math.floor(cpuCores / 2))
GEN: 2
```

### API

```typescript
class ResourceScheduler {
  acquire(stage: 'download' | 'extract' | 'generate', job: Job): boolean
  // Returns true if slot acquired (job can start immediately).
  // Returns false if no slot — job added to waiting queue sorted by createdAt ascending.

  release(stage: 'download' | 'extract' | 'generate'): Job | null
  // Decrements active count. Returns next queued job (oldest createdAt) or null.

  remove(jobId: string): void
  // Removes job from any waiting queue (for pause/delete).
  // If job was active (running), calls release() internally to promote next waiter.
}
```

### Initialisation

Scheduler initialises with all counts at 0. `resumeRunningJobs` resets all `running` and `waiting` jobs to `paused` before any dispatch, so the scheduler never needs to reconstruct state from DB.

---

## 3. Stage Lifecycle (Main Process)

Every stage transition goes through main process. Python runs one stage at a time per thread, emits `done` when complete. Main process owns all scheduling decisions.

### `jobs:add`

```
acquire('download', job)
  → true:  state:'running', currentStage:'download', send start{stage:'download'}
  → false: state:'waiting', currentStage:'download'
```

### `done` event handler (unified, replaces done + notes_done)

```
currentStage === 'download':
  release('download') → promote next DL waiter if any
  acquire('extract', job)
    → true:  state:'running', currentStage:'extract',
             videoPath = getVideoPath(workDir), send start{stage:'extract', videoPath}
    → false: state:'waiting', currentStage:'extract'
  // When promoted from waiting: re-derive videoPath via getVideoPath(workDir) — no DB storage needed

currentStage === 'extract':
  release('extract') → promote next EXT waiter if any
  if skipSlidesReview:
    acquire('generate', job)
      → true:  state:'running', currentStage:'generate', send start{stage:'generate', title, keyframes}
      → false: state:'waiting', currentStage:'generate'
  else:
    state:'needs_review', currentStage:'review'

currentStage === 'generate':
  release('generate') → promote next GEN waiter if any
  state:'done', currentStage:null, save notesPath
```

### `jobs:pause`

```
scheduler.remove(jobId)   // pulls from queue or releases active slot + promotes next
state:'paused'
send pause{jobId} to sidecar (stops running thread if active)
```

### `jobs:resume`

```
acquire(job.currentStage, job)
  → true:  state:'running', send start{stage, ...params}
  → false: state:'waiting'
```

### `slides:confirm`

```
acquire('generate', job)
  → true:  state:'running', currentStage:'generate', send start{stage:'generate', title, keyframes}
  → false: state:'waiting', currentStage:'generate'
```

(Was: always sent generate_notes immediately, set state:'running')

### App restart (`resumeRunningJobs`)

```sql
UPDATE jobs SET state = 'paused', updated_at = ? WHERE state IN ('running', 'waiting')
```

---

## 4. Sidecar (Python)

Each stage runs in its own thread. `handle_start` branches on `stage` param. `handle_generate_notes` is removed — folded into `handle_start`. `resume` command type removed.

```python
def handle_start(job_id, stage, work_dir, url, title, keyframes, stop_events, delete_dirs):
    # Cancel any existing thread for this job
    existing = stop_events.get(job_id)
    if existing: existing.set()

    stop = threading.Event()
    stop_events[job_id] = stop

    def run():
        try:
            if stage == 'download':
                run_download(work_dir, url, job_id, on_stage, on_title, stop)
                if not stop.is_set():
                    emit({'type': 'done', 'jobId': job_id})

            elif stage == 'extract':
                emit({'type': 'stage_start', 'jobId': job_id, 'stage': 'extract'})
                # video_path passed explicitly via command — checkpoint not used for path resolution
                groups = run_preprocess(work_dir, video_path, job_id, on_stage, on_progress, stop)
                run_extract(work_dir, video_path, job_id, groups, on_stage, on_progress, stop)
                if not stop.is_set():
                    keyframes = load_keyframes_from_checkpoint(work_dir)
                    emit({'type': 'done', 'jobId': job_id, 'keyframes': keyframes})

            elif stage == 'generate':
                notes_path = generate_notes(title, keyframes, work_dir, on_chunk, stop)
                if not stop.is_set():
                    emit({'type': 'done', 'jobId': job_id, 'notesPath': notes_path})

        except Exception as exc:
            if not stop.is_set():
                emit({'type': 'error', 'jobId': job_id, 'message': str(exc)})
        finally:
            _maybe_wipe(job_id, stop_events, stop, delete_dirs)

    threading.Thread(target=run, daemon=True).start()
```

`stage_start:'download'` is emitted inside `run_download` as before. `stage_start:'extract'` is emitted explicitly in `handle_start` before running preprocess+extract (since they were previously one combined thread). `stage_start:'generate'` is emitted inside `generate_notes` as before.

---

## 5. UI Changes

### New `'waiting'` state

**`JobRow`** — status label:
```
state === 'waiting' → "Waiting Resource · DL" / "Waiting Resource · EXT" / "Waiting Resource · GEN"
```
(based on `currentStage`)

Quick actions for `waiting` jobs: **pause** (⏸) and **delete** (🗑) only. No resume button — it's not paused, it's queued.

**`PipelineBar`** — waiting stage shown in amber (`var(--color-warning)`), distinct from running (accent blue) and done (green).

**`DetailPanel`** — `waiting` jobs do NOT show `SpinnerView`. They are represented only in the job list row.

**`filteredJobs('active')`** — includes `'waiting'`:
```typescript
['running', 'waiting', 'paused', 'needs_review'].includes(j.state)
```

**`SpinnerView`** — no changes needed (only shown for `running`/`paused`).

---

## 6. Files Changed

| File | Change |
|------|--------|
| `src/renderer/types.ts` | Add `'waiting'` to `JobState`; unify `SidecarCommand`/`SidecarEvent` |
| `src/main/resource-scheduler.ts` | New file — `ResourceScheduler` class |
| `src/main/ipc-handlers.ts` | All stage transitions go through scheduler; unified `done` handler; `resumeRunningJobs` covers `waiting` |
| `src/main/slides.ts` | `confirmSlides` uses `acquire('generate')` |
| `src/main/notes.ts` | `applyNotesDone` updated (no longer needs separate `notes_done` path) |
| `src/main/index.ts` | Pass `os.cpus().length` to `ResourceScheduler` at startup |
| `sidecar/main.py` | `handle_start` branches on `stage`; `handle_generate_notes` removed; `resume` command removed |
| `src/renderer/components/ListPanel/JobRow.tsx` | `waiting` status label + quick actions |
| `src/renderer/components/ListPanel/PipelineBar.tsx` | Amber colour for waiting stage |
| `src/renderer/components/DetailPanel/DetailPanel.tsx` | Exclude `waiting` from spinner condition |
| `src/renderer/store/jobs.ts` | Add `'waiting'` to active filter |
| `tests/` | Update affected tests |
