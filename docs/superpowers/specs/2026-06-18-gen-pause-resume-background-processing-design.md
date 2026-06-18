# GEN Pause/Resume + Background Processing Design

**Date:** 2026-06-18

## Overview

Three related changes that make job lifecycle consistent across all pipeline stages:

1. **GEN pause/resume** — the Generate Notes stage gains pause/resume like the Extract stage already has
2. **Window close = background** — closing the UI window does not stop processing; only quitting the app does
3. **Quit → paused on restart** — after an app quit, all previously-running jobs show as paused; user manually resumes each

---

## 1. State Machine Simplification

### Remove `generating` from `JobState`

Currently `JobState` has a special `'generating'` value used only for the GEN stage. This creates asymmetry with EXT, which uses `state:'running'` + `currentStage:'extract'`.

**After this change:**

| Stage  | Running state                          | Paused state                          |
|--------|----------------------------------------|---------------------------------------|
| DL     | `state:'running', currentStage:'download'` | `state:'paused', currentStage:'download'` |
| EXT    | `state:'running', currentStage:'extract'`  | `state:'paused', currentStage:'extract'`  |
| GEN    | `state:'running', currentStage:'generate'` | `state:'paused', currentStage:'generate'` |

`JobState` becomes: `'running' | 'paused' | 'needs_review' | 'done'`

### What triggers each state

- `confirmSlides` (slides.ts): sets `state:'running', currentStage:'generate'` (was `state:'generating'`)
- Pause during GEN: `state:'paused', currentStage:'generate'` (currentStage preserved, same as EXT pause)
- Resume during GEN: sends `generate_notes` command to sidecar, sets `state:'running'`
- GEN complete (`notes_done`): sets `state:'done', currentStage:null`
- GEN error: sets `state:'paused'` (same as EXT error behavior, not back to `needs_review`)

---

## 2. Pause/Resume for GEN

### Pause

No sidecar-side changes needed. The existing `jobs:pause` IPC handler sends `{type:'pause', jobId}` to the sidecar, which sets the stop event — this already interrupts `generate_notes` mid-stream. The handler preserves `currentStage`, so pausing at GEN leaves `currentStage:'generate'`.

The `SpinnerView` Pause button currently hides when `currentStage === 'generate'`. That guard is removed — Pause is shown for all `running` states.

### Resume

The `jobs:resume` IPC handler currently always sends a sidecar `{type:'resume'}` command (which re-runs EXT from checkpoint). After this change, it branches on `currentStage`:

- `currentStage === 'generate'`: send `{type:'generate_notes', jobId, workDir, title, keyframes}` and set `state:'running'`
- anything else: send `{type:'resume', jobId, url, workDir}` and set `state:'running'` (unchanged)

GEN has no checkpoints — resume always restarts note generation from scratch. This is acceptable because GEN is fast compared to DL/EXT.

### JobRow quick action

`JobRow` currently suppresses the pause quick action for `currentStage === 'generate'`. That guard is removed — pause shows for all `running` states.

---

## 3. Window Close = Background Processing

### Current behavior

`window-all-closed` → `sidecar.stop()` + `db.close()` → on macOS, app quits if only one window.

### New behavior

- **Window close**: sidecar keeps running, DB stays open. On macOS the app stays alive in the dock (no dock icon quit). Window re-opens when user clicks the dock icon.
- **App quit** (`will-quit`): sidecar stops, DB closes. This is the only time processing halts.

### Implementation

In `index.ts`:

```
// Remove: sidecar.stop() / db.close() from window-all-closed
app.on('window-all-closed', () => {
  if (process.platform !== 'darwin') {
    sidecar?.stop()
    db?.close()
    app.quit()
  }
  // On macOS: do nothing — app stays alive in dock
})

app.on('activate', () => {
  // Re-open window when dock icon is clicked
  if (!win || win.isDestroyed()) createWindow()
  else win.show()
})

app.on('will-quit', () => {
  sidecar?.stop()
  db?.close()
})
```

---

## 4. Quit → Paused on Restart

### Current behavior

`resumeRunningJobs` auto-resumes all `state:'running'` jobs via the EXT `resume` sidecar command. `state:'generating'` jobs are reset to `needs_review`.

### New behavior

On app start, `resumeRunningJobs` sets **all** `state:'running'` jobs to `state:'paused'` — no auto-resumption, no sidecar commands sent. User sees each job as paused and clicks Resume.

- DL jobs: resume sends `{type:'resume'}` → yt-dlp resumes from `.part` file
- EXT jobs: resume sends `{type:'resume'}` → engine resumes from checkpoint
- GEN jobs: resume sends `{type:'generate_notes'}` → restarts from scratch

This is consistent and predictable. No stage auto-restarts silently on startup.

---

## 5. UI Changes

### SpinnerView

- Remove `job.currentStage !== 'generate'` guard from Pause button — show Pause for all `running` states
- Status text: `currentStage === 'generate'` → "Generating notes…", else "Working on it…"
- Spinner color: purple when `currentStage === 'generate'`, accent otherwise (unchanged logic, just driven by `currentStage` instead of `state === 'generating'`)

### DetailPanel

- Remove `'generating'` from the `SpinnerView` render condition — `['running', 'paused']` covers all active states

### JobRow

- Remove `job.currentStage !== 'generate'` guard from pause quick action

### jobs store (filteredJobs)

- Remove `'generating'` from the `active` filter — `['running', 'paused', 'needs_review']` covers all active states

---

## Files Changed

| File | Change |
|------|--------|
| `src/renderer/types.ts` | Remove `'generating'` from `JobState` |
| `src/main/slides.ts` | `confirmSlides` sets `state:'running', currentStage:'generate'` |
| `src/main/ipc-handlers.ts` | Resume branches on `currentStage`; `resumeRunningJobs` pauses all running jobs |
| `src/main/index.ts` | Move cleanup to `will-quit`; add `activate` handler |
| `src/renderer/components/DetailPanel/DetailPanel.tsx` | Remove `'generating'` from spinner condition |
| `src/renderer/components/DetailPanel/SpinnerView.tsx` | Remove GEN guard on Pause button |
| `src/renderer/components/ListPanel/JobRow.tsx` | Remove GEN guard on pause quick action |
| `src/renderer/store/jobs.ts` | Remove `'generating'` from active filter |

No sidecar changes required.
