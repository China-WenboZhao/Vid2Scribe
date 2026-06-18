import { describe, it, expect, beforeEach, afterEach } from 'vitest'
import Database from 'better-sqlite3'
import { createDb, addJob, updateJobState, getJob } from '../../src/main/db'
import { forwardSidecarEvents } from '../../src/main/ipc-handlers'
import { mkdtempSync, rmSync, writeFileSync } from 'fs'
import { join } from 'path'
import { tmpdir } from 'os'

let tmpDir: string
let db: Database.Database
let settingsPath: string

const fakeWin = { webContents: { send: () => {} } } as any
const fakeSidecar = { send: () => {} } as any

beforeEach(() => {
  tmpDir = mkdtempSync(join(tmpdir(), 'v2s-stages-test-'))
  db = createDb(join(tmpDir, 'test.db'))
  settingsPath = join(tmpDir, 'settings.json')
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
  forwardSidecarEvents(fakeWin, db, event, fakeSidecar, settingsPath)

describe('stage sequence → completedStages', () => {
  it('full pipeline starting from jobs:add initial state: extract is in completedStages after done', () => {
    const job = addJob(db, { url: 'https://a.com', title: 'Test' })
    // This is exactly what jobs:add does — sets currentStage='download' without setting completedStages
    updateJobState(db, job.id, { state: 'running', currentStage: 'download' })

    // stage_start:download fires when currentStage is already 'download' — no-op for completedStages
    fire(db, { type: 'stage_start', jobId: job.id, stage: 'download' })
    fire(db, { type: 'stage_start', jobId: job.id, stage: 'preprocess' })
    fire(db, { type: 'stage_start', jobId: job.id, stage: 'extract' })
    fire(db, { type: 'done', jobId: job.id, keyframes: [] })

    const result = getJob(db, job.id)!
    expect(result.completedStages).toContain('download')
    expect(result.completedStages).toContain('preprocess')
    expect(result.completedStages).toContain('extract')
    expect(result.currentStage).toBe('review')
  })

  it('when stage_start:download fires with currentStage already download, download still ends up completed', () => {
    const job = addJob(db, { url: 'https://a.com', title: 'Test' })
    updateJobState(db, job.id, { state: 'running', currentStage: 'download' })

    fire(db, { type: 'stage_start', jobId: job.id, stage: 'download' })
    fire(db, { type: 'stage_start', jobId: job.id, stage: 'preprocess' })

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
    expect(result.completedStages).toContain('preprocess')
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
})
