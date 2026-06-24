# Error State Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a first-class `'error'` job state with visible error messaging, a dedicated "Errors" filter tab, and a Retry button that continues from checkpoint.

**Architecture:** Add `'error'` to the `JobState` union and `FilterTab` type, wire `ipc-handlers.ts` to set `state: 'error'` on error events, update all list-panel components to handle the new state, and add a new `ErrorView` detail component.

**Tech Stack:** TypeScript, React, Electron, Vitest, @testing-library/react

## Global Constraints

- Retry = `resumeJob` IPC (continue from checkpoint) — no new IPC handler needed
- `'error'` jobs survive app restarts (startup reset SQL only touches `running`/`waiting`)
- No DB schema changes — `error_message` column already exists
- Follow existing component patterns: inline styles, `var(--color-*)` tokens, `useJobsStore` for state
- Test framework: Vitest + @testing-library/react; run with `npm test`

---

### Task 1: Add `'error'` to types and store

**Files:**
- Modify: `src/renderer/types.ts`
- Modify: `src/renderer/store/jobs.ts`
- Test: `tests/renderer/jobs-store.test.ts`

**Interfaces:**
- Produces: `JobState` union includes `'error'`; `FilterTab` includes `'error'`; `filteredJobs('error')` returns jobs with `state === 'error'`

- [ ] **Step 1: Write the failing test**

Add to `tests/renderer/jobs-store.test.ts`:

```typescript
it('filteredJobs returns error jobs for error tab', () => {
  const { result } = renderHook(() => useJobsStore())
  act(() => {
    result.current.setJobs([
      makeJob({ id: 'a', state: 'running' }),
      makeJob({ id: 'b', state: 'error' as any }),
      makeJob({ id: 'c', state: 'paused' }),
    ])
  })
  expect(result.current.filteredJobs('error' as any).map((j: Job) => j.id)).toEqual(['b'])
})
```

- [ ] **Step 2: Run test to verify it fails**

```bash
npm test -- --reporter=verbose tests/renderer/jobs-store.test.ts
```

Expected: FAIL — `'error'` not assignable to `JobState`

- [ ] **Step 3: Add `'error'` to `JobState` and `FilterTab` in `types.ts`**

```typescript
export type JobState =
  | 'running'
  | 'waiting'
  | 'paused'
  | 'error'
  | 'needs_review'
  | 'done'

// ...

export type FilterTab = 'all' | 'active' | 'review' | 'paused' | 'error' | 'done'
```

- [ ] **Step 4: Add `'error'` case to `filteredJobs` in `src/renderer/store/jobs.ts`**

```typescript
filteredJobs: (tab) => {
  const { jobs } = get()
  switch (tab) {
    case 'active':  return jobs.filter(j => ['running', 'waiting'].includes(j.state))
    case 'review':  return jobs.filter(j => j.state === 'needs_review')
    case 'paused':  return jobs.filter(j => j.state === 'paused')
    case 'error':   return jobs.filter(j => j.state === 'error')
    case 'done':    return jobs.filter(j => j.state === 'done')
    default:        return jobs
  }
},
```

- [ ] **Step 5: Run test to verify it passes**

```bash
npm test -- --reporter=verbose tests/renderer/jobs-store.test.ts
```

Expected: all tests PASS

- [ ] **Step 6: Commit**

```bash
git add src/renderer/types.ts src/renderer/store/jobs.ts tests/renderer/jobs-store.test.ts
git commit -m "feat: add 'error' to JobState, FilterTab, and filteredJobs"
```

---

### Task 2: Wire backend — error event sets `state: 'error'`

**Files:**
- Modify: `src/main/ipc-handlers.ts:459-461`

**Interfaces:**
- Consumes: `JobState` union now includes `'error'` (Task 1)
- Produces: error sidecar events persist `state: 'error'` in DB instead of `state: 'paused'`

Note: No automated test for this handler — it requires a running Electron + sidecar. Verify manually after the full feature is wired in Task 5.

- [ ] **Step 1: Change `state: 'paused'` to `state: 'error'` in the error event handler**

In `src/main/ipc-handlers.ts`, find the `} else if (event.type === 'error') {` block (around line 453) and change:

```typescript
  } else if (event.type === 'error') {
    const job = getJob(db, event.jobId)
    if (job?.currentStage && ['download', 'extract', 'generate'].includes(job.currentStage)) {
      const promoted = scheduler.release(job.currentStage as SlotStage)
      if (promoted) promoteWaiter(db, sidecar, job.currentStage as SlotStage, promoted)
    }
    updateJobState(db, event.jobId, {
      state: 'error',
      errorMessage: event.message,
    })
```

- [ ] **Step 2: Commit**

```bash
git add src/main/ipc-handlers.ts
git commit -m "feat: error sidecar event sets state to 'error' instead of 'paused'"
```

---

### Task 3: Update `PipelineBar` — red variant for error state

**Files:**
- Modify: `src/renderer/components/ListPanel/PipelineBar.tsx`

**Interfaces:**
- Consumes: `JobState` union includes `'error'` (Task 1)
- Produces: `PipelineBar` renders current stage segment in `var(--color-danger)` when `jobState === 'error'`; no spinner suffix on error stage

- [ ] **Step 1: Add `isErrorStage` to `PipelineBar`**

In `src/renderer/components/ListPanel/PipelineBar.tsx`, replace the existing component body with:

```typescript
export function PipelineBar({ completedStages, currentStage, jobState }: Props) {
  const isWaiting = jobState === 'waiting'
  const isPaused = jobState === 'paused'
  const isNeedsReview = jobState === 'needs_review'
  const isError = jobState === 'error'

  return (
    <div data-testid="pipeline-bar" style={{ display: 'flex', marginTop: 5 }}>
      {STAGES.map((stage, i) => {
        const isDone = completedStages.includes(stage)
        const isCurrent = currentStage === stage
        const isWaitingStage = isCurrent && isWaiting
        const isPausedStage = isCurrent && isPaused
        const isNeedsReviewStage = isCurrent && isNeedsReview
        const isErrorStage = isCurrent && isError

        const barColor = isErrorStage
          ? 'var(--color-danger)'
          : isWaitingStage
          ? 'var(--color-purple)'
          : isPausedStage
          ? 'rgba(0, 113, 227, 0.4)'
          : isNeedsReviewStage
          ? 'var(--color-warning)'
          : isCurrent
          ? 'var(--color-accent)'
          : isDone
          ? 'var(--color-success)'
          : 'var(--color-surface-3)'

        const labelColor = isErrorStage
          ? 'var(--color-danger)'
          : isWaitingStage
          ? 'var(--color-purple)'
          : isPausedStage
          ? 'var(--color-text-disabled)'
          : isNeedsReviewStage
          ? 'var(--color-warning)'
          : isCurrent
          ? 'var(--color-accent)'
          : 'var(--color-text-disabled)'

        const spinnerSuffix = isCurrent && !isWaiting && !isPaused && !isNeedsReview && !isError ? '⟳' : ''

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

- [ ] **Step 2: Run all tests to confirm no regressions**

```bash
npm test
```

Expected: all tests PASS

- [ ] **Step 3: Commit**

```bash
git add src/renderer/components/ListPanel/PipelineBar.tsx
git commit -m "feat: add red error variant to PipelineBar"
```

---

### Task 4: Update `JobRow` — error status text, Retry quick action, pipeline bar

**Files:**
- Modify: `src/renderer/components/ListPanel/JobRow.tsx`
- Test: `tests/renderer/JobRow.test.tsx`

**Interfaces:**
- Consumes: `JobState` includes `'error'` (Task 1); `PipelineBar` renders error variant (Task 3)
- Produces: `JobRow` shows `⚠ Error` status in danger color; Retry quick action calls `resumeJob`; pipeline bar shown for `error` state

- [ ] **Step 1: Write the failing tests**

Add to `tests/renderer/JobRow.test.tsx`:

```typescript
it('shows error status for error job', () => {
  render(<JobRow job={makeJob({ state: 'error', currentStage: 'extract', errorMessage: 'ffmpeg failed' })} bulkMode={false} checked={false} onCheck={vi.fn()} />)
  expect(screen.getByText(/⚠ Error/)).toBeInTheDocument()
})

it('shows pipeline bar for error job', () => {
  render(<JobRow job={makeJob({ state: 'error', currentStage: 'extract' })} bulkMode={false} checked={false} onCheck={vi.fn()} />)
  expect(screen.getByTestId('pipeline-bar')).toBeInTheDocument()
})

it('shows Retry quick action for error job (bulkMode)', () => {
  render(<JobRow job={makeJob({ state: 'error', currentStage: 'extract', errorMessage: 'oops' })} bulkMode={true} checked={false} onCheck={vi.fn()} />)
  expect(screen.getByText('Retry')).toBeInTheDocument()
})
```

- [ ] **Step 2: Run tests to verify they fail**

```bash
npm test -- --reporter=verbose tests/renderer/JobRow.test.tsx
```

Expected: 3 new tests FAIL

- [ ] **Step 3: Update `JobRow.tsx`**

Replace the `statusText` function and `quickAction` / `showPipeline` logic:

```typescript
function statusText(job: Job): ReactNode {
  if (job.state === 'running') {
    const stageLabel = job.currentStage ? (STAGE_LABEL[job.currentStage] ?? '') : ''
    const label = stageLabel ? `In Progress · ${stageLabel}` : 'In Progress'
    return <span style={{ color: 'var(--color-accent)', fontSize: 10 }}>⟳ {label}</span>
  }
  if (job.state === 'waiting') {
    const stageLabel = job.currentStage ? (STAGE_LABEL[job.currentStage] ?? '') : ''
    const label = stageLabel ? `Waiting Resource · ${stageLabel}` : 'Waiting Resource'
    return <span style={{ color: 'var(--color-purple)', fontSize: 10 }}>⏳ {label}</span>
  }
  if (job.state === 'paused')       return <span style={{ color: 'var(--color-text-disabled)', fontSize: 10 }}>▶ Paused</span>
  if (job.state === 'error')        return <span style={{ color: 'var(--color-danger)', fontSize: 10 }}>⚠ Error</span>
  if (job.state === 'needs_review') return <span style={{ color: 'var(--color-warning)', fontSize: 10 }}>✎ Review slides</span>
  if (job.state === 'done')         return <span style={{ color: 'var(--color-success)', fontSize: 10 }}>✓ Done</span>
  return null
}
```

Update `showPipeline`:

```typescript
const showPipeline = ['running', 'waiting', 'paused', 'error', 'needs_review'].includes(job.state)
```

Update `quickAction` — add the error case before the `done` case:

```typescript
if (job.state === 'error')
  return { label: 'Retry', action: () => window.vid2scribe.resumeJob(job.id) }
```

- [ ] **Step 4: Run tests to verify they pass**

```bash
npm test -- --reporter=verbose tests/renderer/JobRow.test.tsx
```

Expected: all tests PASS

- [ ] **Step 5: Commit**

```bash
git add src/renderer/components/ListPanel/JobRow.tsx tests/renderer/JobRow.test.tsx
git commit -m "feat: add error status, Retry action, and pipeline bar to JobRow"
```

---

### Task 5: Add `ErrorView` component and wire `DetailPanel`

**Files:**
- Create: `src/renderer/components/DetailPanel/ErrorView.tsx`
- Modify: `src/renderer/components/DetailPanel/DetailPanel.tsx`

**Interfaces:**
- Consumes: `Job` with `state === 'error'` and `errorMessage: string | null`; `resumeJob` and `deleteJob` IPC via `window.vid2scribe`
- Produces: `ErrorView` renders error heading, message, Retry and Delete buttons; `DetailPanel` routes `error` state to `ErrorView`

- [ ] **Step 1: Create `ErrorView.tsx`**

```typescript
import type { Job } from '../../types'
import { useJobsStore } from '../../store/jobs'

interface Props { job: Job }

export function ErrorView({ job }: Props) {
  const { setJobs } = useJobsStore()

  const handleRetry = async () => {
    await window.vid2scribe.resumeJob(job.id)
    window.vid2scribe.getJobs().then(setJobs)
  }

  const handleDelete = async () => {
    await window.vid2scribe.deleteJob(job.id)
    window.vid2scribe.getJobs().then(setJobs)
  }

  return (
    <div style={{ flex: 1, display: 'flex', flexDirection: 'column', alignItems: 'center', justifyContent: 'center', gap: 14, background: 'var(--color-surface)', padding: '0 24px' }}>
      <div style={{ fontSize: 28, color: 'var(--color-danger)' }}>⚠</div>
      <div style={{ fontSize: 'var(--text-lg)', fontWeight: 'var(--weight-semibold)', color: 'var(--color-text-primary)' }}>
        {job.title}
      </div>
      <div style={{ fontSize: 'var(--text-base)', fontWeight: 'var(--weight-medium)', color: 'var(--color-danger)' }}>
        Processing Failed
      </div>
      {job.errorMessage && (
        <div style={{
          fontSize: 'var(--text-sm)',
          color: 'var(--color-text-secondary)',
          background: 'var(--color-surface-2)',
          borderRadius: 'var(--radius-md)',
          padding: '10px 14px',
          fontFamily: 'monospace',
          maxWidth: 480,
          width: '100%',
          wordBreak: 'break-word',
          whiteSpace: 'pre-wrap',
        }}>
          {job.errorMessage}
        </div>
      )}
      <div style={{ display: 'flex', gap: 8, marginTop: 4 }}>
        <button
          onClick={handleRetry}
          style={{ fontSize: 'var(--text-sm)', fontWeight: 'var(--weight-medium)', padding: '6px 14px', borderRadius: 'var(--radius-pill)', background: 'var(--color-accent)', color: 'white', border: 'none', cursor: 'pointer' }}
        >
          ↺ Retry
        </button>
        <button
          onClick={handleDelete}
          style={{ fontSize: 'var(--text-sm)', fontWeight: 'var(--weight-medium)', padding: '6px 14px', borderRadius: 'var(--radius-pill)', background: 'var(--color-surface-2)', color: 'var(--color-danger)', border: 'none', cursor: 'pointer' }}
        >
          🗑 Delete
        </button>
      </div>
    </div>
  )
}
```

- [ ] **Step 2: Wire `DetailPanel` to render `ErrorView` for `error` state**

Replace `src/renderer/components/DetailPanel/DetailPanel.tsx` with:

```typescript
import { useJobsStore } from '../../store/jobs'
import { EmptyState } from './EmptyState'
import { SpinnerView } from './SpinnerView'
import { SlidesReviewView } from './SlidesReviewView'
import { NotesEditorView } from './NotesEditorView'
import { ErrorView } from './ErrorView'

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
      {['running', 'waiting', 'paused'].includes(job.state) && (
        <SpinnerView job={job} />
      )}
      {job.state === 'error' && (
        <ErrorView job={job} />
      )}
      {job.state === 'needs_review' && (
        <SlidesReviewView job={job} />
      )}
      {job.state === 'done' && (
        <NotesEditorView job={job} />
      )}
    </div>
  )
}
```

- [ ] **Step 3: Run all tests to confirm no regressions**

```bash
npm test
```

Expected: all tests PASS

- [ ] **Step 4: Commit**

```bash
git add src/renderer/components/DetailPanel/ErrorView.tsx src/renderer/components/DetailPanel/DetailPanel.tsx
git commit -m "feat: add ErrorView component and wire DetailPanel for error state"
```

---

### Task 6: Add "Errors" filter tab

**Files:**
- Modify: `src/renderer/components/ListPanel/FilterTabs.tsx`
- Test: `tests/renderer/FilterTabs.test.tsx`

**Interfaces:**
- Consumes: `FilterTab` includes `'error'` (Task 1); `filteredJobs('error')` (Task 1)
- Produces: "Errors" tab visible in the tab bar with a count badge

- [ ] **Step 1: Write the failing tests**

In `tests/renderer/FilterTabs.test.tsx`, update the store setup in `beforeEach` to include an error job and update the affected tests:

```typescript
beforeEach(() => {
  useJobsStore.setState({
    jobs: [
      makeJob('running'), makeJob('paused'),
      makeJob('done'), makeJob('needs_review'),
      makeJob('error'),
    ],
    activeFilter: 'all',
  })
})
```

Add new tests:

```typescript
it('renders all 6 tabs', () => {
  render(<FilterTabs />)
  expect(screen.getByText(/All/)).toBeInTheDocument()
  expect(screen.getByText(/Active/)).toBeInTheDocument()
  expect(screen.getByText(/Review/)).toBeInTheDocument()
  expect(screen.getByText(/Paused/)).toBeInTheDocument()
  expect(screen.getByText(/Errors/)).toBeInTheDocument()
  expect(screen.getByText(/Done/)).toBeInTheDocument()
})

it('clicking Errors tab updates the active filter', () => {
  render(<FilterTabs />)
  fireEvent.click(screen.getByText(/Errors/))
  expect(useJobsStore.getState().activeFilter).toBe('error')
})
```

Also update the existing "renders all 5 tabs" test to "renders all 6 tabs" and add the Errors assertion, and update the badge count test to account for 5 jobs total (All=5, each other tab=1).

- [ ] **Step 2: Run tests to verify the new ones fail**

```bash
npm test -- --reporter=verbose tests/renderer/FilterTabs.test.tsx
```

Expected: new tests FAIL, existing "renders all 5 tabs" FAIL

- [ ] **Step 3: Update `FilterTabs.tsx`**

```typescript
import { useJobsStore } from '../../store/jobs'
import type { FilterTab } from '../../types'

const TABS: { key: FilterTab; label: string }[] = [
  { key: 'all',    label: 'All' },
  { key: 'active', label: 'Active' },
  { key: 'review', label: 'Review' },
  { key: 'paused', label: 'Paused' },
  { key: 'error',  label: 'Errors' },
  { key: 'done',   label: 'Done' },
]

export function FilterTabs() {
  const { jobs, activeFilter, setActiveFilter, filteredJobs } = useJobsStore()

  const counts: Record<FilterTab, number> = {
    all:    jobs.length,
    active: filteredJobs('active').length,
    review: filteredJobs('review').length,
    paused: filteredJobs('paused').length,
    error:  filteredJobs('error').length,
    done:   filteredJobs('done').length,
  }

  return (
    <div style={{ display: 'flex', gap: 4, flexWrap: 'wrap', paddingBottom: 6 }}>
      {TABS.map(({ key, label }) => {
        const isActive = activeFilter === key
        return (
          <button
            key={key}
            onClick={() => setActiveFilter(key)}
            style={{
              fontSize: 'var(--text-xs)',
              fontWeight: 'var(--weight-medium)',
              padding: '4px 10px',
              borderRadius: 'var(--radius-pill)',
              border: 'none',
              cursor: 'pointer',
              background: isActive ? 'var(--color-text-primary)' : 'var(--color-surface)',
              color: isActive ? 'white' : 'var(--color-text-tertiary)',
              boxShadow: 'var(--shadow-sm)',
              transition: 'all 0.12s',
              display: 'flex',
              alignItems: 'center',
              gap: 4,
            }}
          >
            {label}
            <span style={{
              background: isActive ? 'rgba(255,255,255,0.2)' : 'var(--color-surface-3)',
              color: isActive ? 'white' : 'var(--color-text-disabled)',
              borderRadius: 8,
              padding: '0 5px',
              fontSize: 9,
            }}>
              {counts[key]}
            </span>
          </button>
        )
      })}
    </div>
  )
}
```

- [ ] **Step 4: Run all tests to verify everything passes**

```bash
npm test
```

Expected: all tests PASS

- [ ] **Step 5: Commit**

```bash
git add src/renderer/components/ListPanel/FilterTabs.tsx tests/renderer/FilterTabs.test.tsx
git commit -m "feat: add Errors filter tab"
```
