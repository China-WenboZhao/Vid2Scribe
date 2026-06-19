import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest'
import Database from 'better-sqlite3'
import { createDb, addJob, updateJobState, getJob } from '../../src/main/db'
import { forwardSidecarEvents, resumeRunningJobs } from '../../src/main/ipc-handlers'
import { ResourceScheduler } from '../../src/main/resource-scheduler'
import { mkdtempSync, rmSync, writeFileSync } from 'fs'
import { join } from 'path'
import { tmpdir } from 'os'

vi.mock('electron', () => ({
  ipcMain: { handle: vi.fn() },
  app: { getPath: vi.fn(() => '/tmp/test-userdata') },
  BrowserWindow: vi.fn(),
  dialog: { showSaveDialog: vi.fn(), showOpenDialog: vi.fn() },
  shell: { openExternal: vi.fn() },
}))

let tmpDir: string
let db: Database.Database
let settingsPath: string
let scheduler: ResourceScheduler

const fakeWin = { webContents: { send: () => {} } } as any
const fakeSidecar = { send: vi.fn() } as any

beforeEach(() => {
  tmpDir = mkdtempSync(join(tmpdir(), 'v2s-stages-test-'))
  db = createDb(join(tmpDir, 'test.db'))
  settingsPath = join(tmpDir, 'settings.json')
  scheduler = new ResourceScheduler(4)
  writeFileSync(settingsPath, JSON.stringify({
    skipSlidesReview: false, preferredAiBackend: 'auto',
    apiKeys: {}, exportDirectory: '', maxParallelJobs: 'auto'
  }))
})

afterEach(() => {
  db.close()
  rmSync(tmpDir, { recursive: true })
})

const fire = (db: Database.Database, event: any) =>
  forwardSidecarEvents(fakeWin, db, event, fakeSidecar, settingsPath, scheduler)

describe('stage sequence → completedStages', () => {
  it('full pipeline starting from jobs:add initial state: extract is in completedStages after done', () => {
    const job = addJob(db, { url: 'https://a.com', title: 'Test' })
    // This is exactly what jobs:add does — sets currentStage='download' without setting completedStages
    updateJobState(db, job.id, { state: 'running', currentStage: 'download' })

    // Sidecar emits download → extract (preprocess is internal, never surfaced as a stage_start event)
    fire(db, { type: 'stage_start', jobId: job.id, stage: 'download' })
    fire(db, { type: 'stage_start', jobId: job.id, stage: 'extract' })
    fire(db, { type: 'done', jobId: job.id, keyframes: [] })

    const result = getJob(db, job.id)!
    expect(result.completedStages).toContain('download')
    expect(result.completedStages).toContain('extract')
    expect(result.currentStage).toBe('review')
  })

  it('when stage_start:download fires with currentStage already download, download still ends up completed', () => {
    const job = addJob(db, { url: 'https://a.com', title: 'Test' })
    updateJobState(db, job.id, { state: 'running', currentStage: 'download' })

    fire(db, { type: 'stage_start', jobId: job.id, stage: 'download' })
    fire(db, { type: 'stage_start', jobId: job.id, stage: 'extract' })

    const result = getJob(db, job.id)!
    expect(result.completedStages).toContain('download')
  })

  it('handles null currentStage (after error/restart): all prior stages still marked complete', () => {
    // Job errored or app restarted — currentStage is null, completedStages only has download
    const job = addJob(db, { url: 'https://a.com', title: 'Test' })
    updateJobState(db, job.id, { state: 'paused', currentStage: null, completedStages: ['download'] })
    updateJobState(db, job.id, { state: 'running' }) // resume

    // Sidecar resumes and fires stage_start:extract (skipping already-done stages)
    fire(db, { type: 'stage_start', jobId: job.id, stage: 'extract' })
    fire(db, { type: 'done', jobId: job.id, keyframes: [] })

    const result = getJob(db, job.id)!
    expect(result.completedStages).toContain('download')
    expect(result.completedStages).toContain('extract')
    expect(result.currentStage).toBe('review')
  })

  it('error during generate stage sets state to paused, not needs_review', () => {
    const job = addJob(db, { url: 'https://a.com', title: 'Test' })
    updateJobState(db, job.id, { state: 'running', currentStage: 'generate' })

    fire(db, { type: 'error', jobId: job.id, message: 'LLM API error' })

    const result = getJob(db, job.id)!
    expect(result.state).toBe('paused')
    expect(result.currentStage).toBe('generate')
    expect(result.errorMessage).toBe('LLM API error')
  })

  it('done with skipSlidesReview=true skips needs_review and auto-triggers generate', () => {
    writeFileSync(settingsPath, JSON.stringify({
      skipSlidesReview: true, preferredAiBackend: 'auto',
      apiKeys: {}, exportDirectory: '', maxParallelJobs: 'auto'
    }))
    const sidecarSend = vi.fn()
    const fakeSkipSidecar = { send: sidecarSend } as any
    const job = addJob(db, { url: 'https://a.com', title: 'Test' })
    updateJobState(db, job.id, { state: 'running', currentStage: 'extract', completedStages: ['download', 'extract'] })

    forwardSidecarEvents(fakeWin, db, { type: 'done', jobId: job.id, keyframes: ['/tmp/slide_001.png'] }, fakeSkipSidecar, settingsPath, scheduler)

    const result = getJob(db, job.id)!
    expect(result.state).toBe('running')
    expect(result.currentStage).toBe('generate')
    expect(result.completedStages).toContain('review')
    expect(result.keyframes).toEqual(['/tmp/slide_001.png'])
    expect(sidecarSend).toHaveBeenCalledWith(expect.objectContaining({ type: 'start', stage: 'generate', jobId: job.id }))
  })

  it('title event updates the job title in the db', () => {
    const job = addJob(db, { url: 'https://a.com', title: 'Loading title...' })
    fire(db, { type: 'title', jobId: job.id, title: 'My Great Talk' })
    expect(getJob(db, job.id)!.title).toBe('My Great Talk')
  })

  it('progress event updates stagePct in the db', () => {
    const job = addJob(db, { url: 'https://a.com', title: 'Test' })
    fire(db, { type: 'progress', jobId: job.id, stage: 'extract', pct: 42, detail: '' })
    expect(getJob(db, job.id)!.stagePct).toBe(42)
  })

  it('done event for a nonexistent job does not throw', () => {
    expect(() => fire(db, { type: 'done', jobId: 'nonexistent', keyframes: [] })).not.toThrow()
  })
})

describe('resumeRunningJobs', () => {
  it('transitions all running jobs to paused on startup', () => {
    const a = addJob(db, { url: 'https://a.com', title: 'A' })
    const b = addJob(db, { url: 'https://b.com', title: 'B' })
    updateJobState(db, b.id, { state: 'paused' })

    resumeRunningJobs(db, fakeSidecar)

    expect(getJob(db, a.id)!.state).toBe('paused')
    expect(getJob(db, b.id)!.state).toBe('paused')
  })

  it('does not affect done or needs_review jobs', () => {
    const a = addJob(db, { url: 'https://a.com', title: 'A' })
    const b = addJob(db, { url: 'https://b.com', title: 'B' })
    updateJobState(db, a.id, { state: 'done' })
    updateJobState(db, b.id, { state: 'needs_review' })

    resumeRunningJobs(db, fakeSidecar)

    expect(getJob(db, a.id)!.state).toBe('done')
    expect(getJob(db, b.id)!.state).toBe('needs_review')
  })
})
