# Error State Design

**Date:** 2026-06-23  
**Status:** Approved

## Problem

When the Python sidecar throws an exception, the job silently transitions to `'paused'` with `errorMessage` stored in the DB but never surfaced. From the user's perspective, an error looks identical to a manual pause — no explanation, no distinct action.

## Goal

Add a first-class `'error'` state with visible error messaging, a dedicated filter tab, and a Retry button that continues from checkpoint.

---

## Section 1: State & Data Layer

- `JobState` union (`types.ts`) gains `'error'`
- `FilterTab` type gains `'error'`
- `ipc-handlers.ts` error event handler: `state: 'paused'` → `state: 'error'`
- Startup reset SQL unchanged — only resets `running`/`waiting` to `paused`; `error` jobs survive app restarts and retain their error message
- No DB schema changes — `error_message` column already exists

## Section 2: List Panel

### FilterTabs
- New `'error'` tab with label "Errors"
- Tab count shows `filteredJobs('error').length`
- `filteredJobs('error')` in the store filters `state === 'error'`

### JobRow
- Status text: `⚠ Error` in `var(--color-danger)`
- Quick action button: label "Retry", calls `resumeJob` IPC (continue from checkpoint)
- `showPipeline`: `'error'` added to the list so `PipelineBar` renders

### PipelineBar
- New `isErrorStage` condition: `isCurrent && jobState === 'error'`
- Bar color → `var(--color-danger)`
- Label color → `var(--color-danger)`
- No spinner suffix (job is stopped)
- Completed stages remain green as normal

## Section 3: Detail Panel

### DetailPanel
- New branch: `job.state === 'error'` → renders `ErrorView`

### ErrorView (new component)
- Job title
- Red error indicator + "Processing Failed" heading
- `job.errorMessage` displayed in a muted/monospace block
- "Retry" button: calls `resumeJob` IPC
- "Delete" button: calls `deleteJob` IPC
- No spinner

---

## Retry Behavior

Retry = continue from checkpoint (identical to `resumeJob` flow). The checkpoint system already tracks sub-stage progress, so the job picks up exactly where it failed. If the user suspects a corrupt checkpoint they can delete the job and start fresh.

---

## Files Changed

| File | Change |
|------|--------|
| `src/renderer/types.ts` | Add `'error'` to `JobState` and `FilterTab` |
| `src/renderer/store/jobs.ts` | Add `'error'` case to `filteredJobs` |
| `src/renderer/components/ListPanel/FilterTabs.tsx` | Add Errors tab |
| `src/renderer/components/ListPanel/JobRow.tsx` | Error status text, Retry quick action, add `'error'` to `showPipeline` |
| `src/renderer/components/ListPanel/PipelineBar.tsx` | Add `isErrorStage` color variant |
| `src/renderer/components/DetailPanel/DetailPanel.tsx` | Add `'error'` branch → `ErrorView` |
| `src/renderer/components/DetailPanel/ErrorView.tsx` | New component |
| `src/main/ipc-handlers.ts` | Error event: `state: 'error'` instead of `'paused'` |
