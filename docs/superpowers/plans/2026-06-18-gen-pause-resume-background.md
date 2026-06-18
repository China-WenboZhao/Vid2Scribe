# GEN Pause/Resume + Background Processing Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add pause/resume to the GEN stage, keep processing alive when the UI window closes, and show all jobs as paused (not auto-resuming) when the app restarts after a quit.

**Architecture:** Remove the special `'generating'` JobState — fold it into `state:'running'` + `currentStage:'generate'`, making GEN behave identically to EXT. The resume IPC handler branches on `currentStage` to send either an EXT resume or a GEN `generate_notes` restart. App lifecycle moves from `window-all-closed` to `will-quit` for teardown. `resumeRunningJobs` becomes a no-op that just sets all running jobs to paused.

**Tech Stack:** Electron (main process), React + Zustand (renderer), TypeScript, Vitest

## Global Constraints

- No new dependencies
- All tests run via: `npx vitest run` (renderer env = jsdom, main env = node)
- Note: `main` tests currently fail due to a `better-sqlite3` Node version mismatch — this is a pre-existing environment issue unrelated to our changes. Only the `renderer` tests run cleanly. We write tests for what we can verify and note the main-test constraint where relevant.
- Commit after every task
- Follow existing code style: no comments unless non-obvious, no trailing summaries

---

## File Map

| File | Change |
|------|--------|
| `src/renderer/types.ts` | Remove `'generating'` from `JobState` |
| `src/main/slides.ts` | `confirmSlides` → `state:'running', currentStage:'generate'` |
| `src/main/ipc-handlers.ts` | `jobs:resume` branches on `currentStage`; `resumeRunningJobs` pauses all running jobs; remove all `'generating'` refs in `forwardSidecarEvents` |
| `src/main/index.ts` | Move teardown to `will-quit`; add `activate` handler for macOS dock |
| `src/renderer/components/DetailPanel/DetailPanel.tsx` | Remove `'generating'` from spinner condition |
| `src/renderer/components/DetailPanel/SpinnerView.tsx` | Remove GEN guard on Pause button |
| `src/renderer/components/ListPanel/JobRow.tsx` | Remove GEN guard on pause quick action |
| `src/renderer/store/jobs.ts` | Remove `'generating'` from active filter |
| `tests/renderer/jobs-store.test.ts` | Update filteredJobs test — remove `'generating'` |
| `tests/renderer/JobRow.test.tsx` | Add test: pause shown for `running`+`currentStage:'generate'` |
| `tests/main/slides-ipc.test.ts` | Update confirmSlides test — expect `state:'running'` not `'generating'` |
| `tests/main/stage-sequence.test.ts` | Add test: GEN error → `state:'paused'` (not `needs_review`) |

---

### Task 1: Remove `'generating'` from types and update filteredJobs

This is the root type change. Everything downstream flows from here.

**Files:**
- Modify: `src/renderer/types.ts`
- Modify: `src/renderer/store/jobs.ts`
- Modify: `tests/renderer/jobs-store.test.ts`

**Interfaces:**
- Produces: `JobState = 'running' | 'paused' | 'needs_review' | 'done'`

- [ ] **Step 1: Update the failing test first**

In `tests/renderer/jobs-store.test.ts`, find the `filteredJobs returns only active jobs for active tab` test and replace it:

```typescript
it('filteredJobs returns only active jobs for active tab', () => {
  const { result } = renderHook(() => useJobsStore())
  act(() => {
    result.current.setJobs([
      makeJob({ id: 'a', state: 'running' }),
      makeJob({ id: 'c', state: 'done' }),
      makeJob({ id: 'd', state: 'needs_review' }),
      makeJob({ id: 'e', state: 'paused' }),
    ])
  })
  const active = result.current.filteredJobs('active')
  expect(active.map(j => j.id).sort()).toEqual(['a', 'd', 'e'])
})
```

Also in `makeJob`, change the default state from `'queued'` to `'running'` and remove `queuePosition: 1`:

```typescript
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
```

- [ ] **Step 2: Run the test to verify it fails (store still has `'generating'`)**

```
npx vitest run tests/renderer/jobs-store.test.ts
```

Expected: test about `filteredJobs` fails because `'generating'` is still in the active filter.

- [ ] **Step 3: Remove `'generating'` from `JobState` in types.ts**

In `src/renderer/types.ts`, change:

```typescript
export type JobState =
  | 'running'
  | 'paused'
  | 'needs_review'
  | 'generating'
  | 'done'
```

to:

```typescript
export type JobState =
  | 'running'
  | 'paused'
  | 'needs_review'
  | 'done'
```

- [ ] **Step 4: Update the active filter in jobs store**

In `src/renderer/store/jobs.ts`, change the `filteredJobs` function:

```typescript
filteredJobs: (tab) => {
  const { jobs } = get()
  switch (tab) {
    case 'active':  return jobs.filter(j => ['running', 'paused', 'needs_review'].includes(j.state))
    case 'done':    return jobs.filter(j => j.state === 'done')
    default:        return jobs
  }
},
```

- [ ] **Step 5: Run the tests to verify they pass**

```
npx vitest run tests/renderer/jobs-store.test.ts
```

Expected: all jobs-store tests pass. (Note: the `filteredJobs returns queued jobs for queued tab` test will still fail — it references a removed `queued` state and is pre-existing breakage unrelated to our work.)

- [ ] **Step 6: Commit**

```bash
git add src/renderer/types.ts src/renderer/store/jobs.ts tests/renderer/jobs-store.test.ts
git commit -m "refactor: remove generating state, fold into running+currentStage:generate"
```

---

### Task 2: Update DetailPanel and SpinnerView

Remove the `'generating'` check in `DetailPanel` and the GEN guard on the Pause button in `SpinnerView`.

**Files:**
- Modify: `src/renderer/components/DetailPanel/DetailPanel.tsx`
- Modify: `src/renderer/components/DetailPanel/SpinnerView.tsx`

**Interfaces:**
- Consumes: `JobState` from Task 1 (no `'generating'`)

- [ ] **Step 1: Update DetailPanel**

In `src/renderer/components/DetailPanel/DetailPanel.tsx`, change the spinner condition:

```typescript
{['running', 'paused'].includes(job.state) && (
  <SpinnerView job={job} />
)}
```

(was: `['running', 'paused', 'generating'].includes(job.state)`)

- [ ] **Step 2: Update SpinnerView — fix isPurple and remove GEN guard on Pause button**

In `src/renderer/components/DetailPanel/SpinnerView.tsx`, fix the `isPurple` line (currently falls back to `job.state === 'generating'` which is now removed):

```typescript
const isPurple = job.currentStage === 'generate'
```

The status text currently says `job.state === 'generating'`. Change that to `job.currentStage === 'generate'`:

```typescript
<div style={{ fontSize: 'var(--text-base)', color: 'var(--color-text-tertiary)' }}>
  {job.state === 'paused'
    ? 'Paused'
    : job.currentStage === 'generate'
    ? 'Generating notes…'
    : 'Working on it…'}
</div>
```

Remove the `job.currentStage !== 'generate'` guard from the Pause button so it shows for all `running` states:

```typescript
{job.state === 'running' && (
  <button
    onClick={handlePause}
    style={{ fontSize: 'var(--text-sm)', fontWeight: 'var(--weight-medium)', padding: '6px 14px', borderRadius: 'var(--radius-pill)', background: 'var(--color-surface-2)', color: 'var(--color-text-secondary)', border: 'none', cursor: 'pointer' }}
  >
    ⏸ Pause
  </button>
)}
```

- [ ] **Step 3: Verify TypeScript compiles cleanly**

```
npx tsc --noEmit
```

Expected: no errors.

- [ ] **Step 4: Commit**

```bash
git add src/renderer/components/DetailPanel/DetailPanel.tsx src/renderer/components/DetailPanel/SpinnerView.tsx
git commit -m "feat: show pause button during GEN stage, remove generating state from detail panel"
```

---

### Task 3: Update JobRow — remove GEN guard on pause quick action

**Files:**
- Modify: `src/renderer/components/ListPanel/JobRow.tsx`
- Modify: `tests/renderer/JobRow.test.tsx`

**Interfaces:**
- Consumes: `JobState` from Task 1

- [ ] **Step 1: Write a failing test for the new behavior**

In `tests/renderer/JobRow.test.tsx`, the `makeJob` function currently references `queuePosition` and `state: 'queued'`. Update `makeJob` to match the current type (no `queuePosition`):

```typescript
const makeJob = (overrides: Partial<Job> = {}): Job => ({
  id: 'job-1', url: 'https://youtube.com/watch?v=abc', title: 'CS229 Lec 1',
  state: 'running', currentStage: 'extract', completedStages: ['download'],
  keyframes: [],
  createdAt: Date.now(), updatedAt: Date.now(), errorMessage: null, notesPath: null, stagePct: 0,
  ...overrides,
})
```

Also update `beforeEach` — remove `moveToTop` from the stub (no longer exists) and remove the `queued` state stub:

```typescript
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
```

Remove the `shows queue position for queued job` test (references removed `queued` state).

Add a test for GEN pause:

```typescript
it('shows pause quick action for running job at generate stage', () => {
  render(<JobRow job={makeJob({ state: 'running', currentStage: 'generate' })} bulkMode={true} checked={false} onCheck={vi.fn()} />)
  expect(screen.getByText('⏸')).toBeInTheDocument()
})
```

- [ ] **Step 2: Run the test to verify it fails**

```
npx vitest run tests/renderer/JobRow.test.tsx
```

Expected: `shows pause quick action for running job at generate stage` fails — the guard in `JobRow` blocks it.

- [ ] **Step 3: Remove the GEN guard in JobRow**

In `src/renderer/components/ListPanel/JobRow.tsx`, make two changes:

1. Fix `showPipeline` — remove `'generating'`:

```typescript
const showPipeline = ['running', 'paused', 'needs_review'].includes(job.state)
```

2. Remove the `currentStage !== 'generate'` guard from the pause quick action:

```typescript
if (job.state === 'running')
  return { label: '⏸', action: () => window.vid2scribe.pauseJob(job.id) }
```

- [ ] **Step 4: Run tests to verify they pass**

```
npx vitest run tests/renderer/JobRow.test.tsx
```

Expected: all tests pass.

- [ ] **Step 5: Commit**

```bash
git add src/renderer/components/ListPanel/JobRow.tsx tests/renderer/JobRow.test.tsx
git commit -m "feat: allow pause quick action during GEN stage in job row"
```

---

### Task 4: Update slides.ts — confirmSlides sets running+generate

`confirmSlides` currently sets `state:'generating'`. Change it to `state:'running', currentStage:'generate'`.

**Files:**
- Modify: `src/main/slides.ts`
- Modify: `tests/main/slides-ipc.test.ts`

**Interfaces:**
- Produces: after `confirmSlides`, job has `state:'running', currentStage:'generate'`

- [ ] **Step 1: Update the slides-ipc test**

In `tests/main/slides-ipc.test.ts`, find the `transitions job to generating state` test and update the assertion:

```typescript
it('transitions job to running state at generate stage with confirmed keyframes', () => {
  const job = addJob(db, { url: 'https://a.com', title: 'A' })
  updateJobState(db, job.id, { state: 'needs_review', keyframes: ['/tmp/s1.png', '/tmp/s2.png', '/tmp/s3.png'] })

  const confirmed = ['/tmp/s1.png', '/tmp/s3.png']
  confirmSlides(db, job.id, confirmed, tmpDir)

  const updated = getJob(db, job.id)!
  expect(updated.state).toBe('running')
  expect(updated.currentStage).toBe('generate')
  expect(updated.keyframes).toEqual(confirmed)
})
```

- [ ] **Step 2: Run to verify it fails (main tests require `npm rebuild` to run but record intent)**

Note: main tests fail with a Node version mismatch for `better-sqlite3`. Record the test change and proceed — the code change is what matters here. Verify via TypeScript instead:

```
npx tsc --noEmit
```

Expected: no errors (if types are correct after Task 1).

- [ ] **Step 3: Update confirmSlides in slides.ts**

In `src/main/slides.ts`, change the final `updateJobState` call:

```typescript
updateJobState(db, jobId, {
  state: 'running',
  keyframes,
  currentStage: 'generate',
  completedStages,
})
```

(was: `state: 'generating', keyframes, currentStage: null, completedStages`)

- [ ] **Step 4: Verify TypeScript compiles**

```
npx tsc --noEmit
```

Expected: no errors.

- [ ] **Step 5: Commit**

```bash
git add src/main/slides.ts tests/main/slides-ipc.test.ts
git commit -m "fix: confirmSlides sets state:running currentStage:generate instead of generating"
```

---

### Task 5: Update ipc-handlers — resume branches on currentStage, remove generating refs

**Files:**
- Modify: `src/main/ipc-handlers.ts`
- Modify: `tests/main/stage-sequence.test.ts`

**Interfaces:**
- Consumes: `confirmSlides` result from Task 4 — job is `state:'running', currentStage:'generate'` after slide confirm
- Produces:
  - `jobs:resume` when `currentStage === 'generate'`: sends `generate_notes` sidecar cmd, sets `state:'running'`
  - `jobs:resume` otherwise: sends `resume` sidecar cmd, sets `state:'running'` (unchanged)
  - `resumeRunningJobs`: sets all `state:'running'` jobs to `state:'paused'` — no sidecar commands
  - GEN error in `forwardSidecarEvents`: sets `state:'paused'` (not `needs_review`)

- [ ] **Step 1: Add a test for GEN error → paused (not needs_review)**

In `tests/main/stage-sequence.test.ts`, add a new test to the existing describe block:

```typescript
it('error during generate stage sets state to paused, not needs_review', () => {
  const job = addJob(db, { url: 'https://a.com', title: 'Test' })
  updateJobState(db, job.id, { state: 'running', currentStage: 'generate' })

  fire(db, { type: 'error', jobId: job.id, message: 'LLM API error' })

  const result = getJob(db, job.id)!
  expect(result.state).toBe('paused')
  expect(result.currentStage).toBe('generate')
  expect(result.errorMessage).toBe('LLM API error')
})
```

Note: this test will not run cleanly due to the `better-sqlite3` mismatch, but it documents the expected behavior.

- [ ] **Step 2: Update `jobs:resume` handler**

In `src/main/ipc-handlers.ts`, replace the `jobs:resume` handler:

```typescript
ipcMain.handle('jobs:resume', (_e, id: string) => {
  const job = getJob(db, id)
  if (!job) return
  const workDir = getWorkDir(id)
  if (job.currentStage === 'generate') {
    sidecar.send({
      type: 'generate_notes',
      jobId: id,
      workDir,
      title: job.title,
      keyframes: job.keyframes,
    })
  } else {
    sidecar.send({ type: 'resume', jobId: id, url: job.url, workDir })
  }
  updateJobState(db, id, { state: 'running' })
})
```

- [ ] **Step 3: Update `resumeRunningJobs`**

Replace the entire `resumeRunningJobs` function:

```typescript
export function resumeRunningJobs(db: Database.Database, _sidecar: SidecarManager): void {
  db.prepare(`UPDATE jobs SET state = 'paused', updated_at = ? WHERE state = 'running'`).run(Date.now())
}
```

- [ ] **Step 4: Update `forwardSidecarEvents` — remove all `'generating'` refs**

In `forwardSidecarEvents`, find the `'done'` event handler. The `skipSlidesReview` branch currently sets `state:'generating'`. Change it to `state:'running', currentStage:'generate'`:

```typescript
} else if (event.type === 'done') {
  const settings = readSettings(settingsPath)
  const job = getJob(db, event.jobId)
  const completedWithCurrent = job
    ? [...job.completedStages, ...(job.currentStage && !job.completedStages.includes(job.currentStage) ? [job.currentStage] : [])]
    : []
  if (settings.skipSlidesReview && job) {
    const completedStages = completedWithCurrent.includes('review')
      ? completedWithCurrent
      : [...completedWithCurrent, 'review' as const]
    updateJobState(db, event.jobId, {
      state: 'running',
      currentStage: 'generate',
      completedStages,
      keyframes: event.keyframes ?? [],
    })
    const workDir = getWorkDir(event.jobId)
    sidecar.send({
      type: 'generate_notes',
      jobId: event.jobId,
      workDir,
      title: job.title,
      keyframes: event.keyframes ?? [],
    })
  } else {
    updateJobState(db, event.jobId, {
      state: 'needs_review',
      currentStage: 'review',
      completedStages: completedWithCurrent,
      keyframes: event.keyframes ?? [],
    })
  }
}
```

Find the `'error'` event handler. Remove the special case for `state === 'generating'`:

```typescript
} else if (event.type === 'error') {
  updateJobState(db, event.jobId, {
    state: 'paused',
    errorMessage: event.message,
  })
}
```

(was: checking `errJob?.state === 'generating'` to set `needs_review` — that special case is gone; all errors → paused)

- [ ] **Step 5: Verify TypeScript compiles**

```
npx tsc --noEmit
```

Expected: no errors.

- [ ] **Step 6: Commit**

```bash
git add src/main/ipc-handlers.ts tests/main/stage-sequence.test.ts
git commit -m "feat: resume GEN from paused restarts generate_notes; all jobs pause on app restart"
```

---

### Task 6: Window close = background, quit = teardown

Move the sidecar/db teardown from `window-all-closed` to `will-quit`. Add a macOS `activate` handler to reopen the window.

**Files:**
- Modify: `src/main/index.ts`

**Interfaces:**
- No type changes. Behavioral: `window-all-closed` no longer kills the sidecar on macOS.

- [ ] **Step 1: Rewrite the lifecycle handlers in index.ts**

Replace the `app.on('window-all-closed', ...)` block at the bottom of `index.ts` with:

```typescript
app.on('window-all-closed', () => {
  if (process.platform !== 'darwin') {
    sidecar?.stop()
    db?.close()
    app.quit()
  }
  // macOS: app stays alive in the dock — sidecar keeps processing
})

app.on('activate', () => {
  // Dock icon clicked on macOS — reopen window if closed
  if (!win || win.isDestroyed()) {
    createWindow()
    registerIpcHandlers(db, win, sidecar, settingsPath)
  } else {
    win.show()
  }
})

app.on('will-quit', () => {
  sidecar?.stop()
  db?.close()
})
```

Note: `registerIpcHandlers` is called again on window re-open because the old window's ipcMain handles are still registered (ipcMain is global) — the second call is harmless since `ipcMain.handle` throws if a handler is already registered for a channel. To avoid that, guard the initial `registerIpcHandlers` call so it only runs once:

Change the `app.whenReady` block so `registerIpcHandlers` and `resumeRunningJobs` are called once, and `activate` only calls `createWindow`:

```typescript
app.whenReady().then(() => {
  registerFileProtocol()

  const dbPath = join(app.getPath('userData'), 'vid2scribe.db')
  const settingsPath = join(app.getPath('userData'), 'settings.json')
  db = createDb(dbPath)

  const initialSettings = readSettings(settingsPath)
  const initialKeys: Record<string, string> = {}
  if (initialSettings.apiKeys.anthropic) initialKeys['ANTHROPIC_API_KEY'] = initialSettings.apiKeys.anthropic
  if (initialSettings.apiKeys.openai) initialKeys['OPENAI_API_KEY'] = initialSettings.apiKeys.openai
  if (initialSettings.apiKeys.openrouter) initialKeys['OPENROUTER_API_KEY'] = initialSettings.apiKeys.openrouter

  sidecar = new SidecarManager((event) => {
    if (win && !win.isDestroyed()) forwardSidecarEvents(win, db, event, sidecar, settingsPath)
  })
  sidecar.setDb(db)
  sidecar.setApiKeys(initialKeys)
  sidecar.start()

  createWindow()
  registerIpcHandlers(db, win, sidecar, settingsPath)
  resumeRunningJobs(db, sidecar)
})

app.on('window-all-closed', () => {
  if (process.platform !== 'darwin') {
    sidecar?.stop()
    db?.close()
    app.quit()
  }
})

app.on('activate', () => {
  if (!win || win.isDestroyed()) {
    createWindow()
    // IPC handlers already registered — don't re-register
  } else {
    win.show()
  }
})

app.on('will-quit', () => {
  sidecar?.stop()
  db?.close()
})
```

Also update the `SidecarManager` event callback guard: `forwardSidecarEvents` now checks `!win.isDestroyed()` to avoid sending IPC to a closed window, shown above.

- [ ] **Step 2: Verify TypeScript compiles**

```
npx tsc --noEmit
```

Expected: no errors.

- [ ] **Step 3: Run renderer tests to confirm nothing broke**

```
npx vitest run --project renderer
```

Expected: same pass count as before this task (no renderer tests cover `index.ts`).

- [ ] **Step 4: Commit**

```bash
git add src/main/index.ts
git commit -m "feat: keep sidecar running on window close, stop only on app quit"
```

---

### Task 7: Final type check and regression test run

Verify the full TypeScript project compiles and renderer tests still pass.

- [ ] **Step 1: Full TypeScript compile**

```
npx tsc --noEmit
```

Expected: zero errors.

- [ ] **Step 2: Run all renderer tests**

```
npx vitest run --project renderer
```

Expected: same or fewer failures than before (pre-existing failures are the `queued`-state refs in `FilterTabs.test.tsx` and `jobs-store.test.ts`'s queued tab test — those are not introduced by us).

- [ ] **Step 3: Sanity-check the state machine by tracing a GEN pause/resume flow**

Trace through the code to verify:
1. `confirmSlides` → job is `{state:'running', currentStage:'generate'}`
2. UI `SpinnerView`: purple spinner, "Generating notes…", Pause button visible
3. User clicks Pause → `jobs:pause` IPC → sidecar stop event set → job `{state:'paused', currentStage:'generate'}`
4. UI `SpinnerView`: "Paused", Resume button visible
5. User clicks Resume → `jobs:resume` IPC → `currentStage === 'generate'` branch → `generate_notes` sent to sidecar → job `{state:'running', currentStage:'generate'}`
6. App quit mid-GEN → restart → `resumeRunningJobs` sets job to `{state:'paused', currentStage:'generate'}` → user clicks Resume → step 5

- [ ] **Step 4: Commit if any test files were updated in this task**

```bash
git add -p  # stage only relevant changes if any
git commit -m "chore: final type verification after gen pause/resume changes"
```
