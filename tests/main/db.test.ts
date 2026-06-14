import { describe, it, expect, beforeEach, afterEach } from 'vitest'
import Database from 'better-sqlite3'
import { createDb, addJob, getJob, getAllJobs, updateJobState, deleteJob, getRunningJobs, updateTitle, updateNotesPath } from '../../src/main/db'
import { mkdtempSync, rmSync } from 'fs'
import { join } from 'path'
import { tmpdir } from 'os'

let tmpDir: string
let db: Database.Database

beforeEach(() => {
  tmpDir = mkdtempSync(join(tmpdir(), 'vid2scribe-test-'))
  db = createDb(join(tmpDir, 'test.db'))
})

afterEach(() => {
  db.close()
  rmSync(tmpDir, { recursive: true })
})

describe('addJob', () => {
  it('inserts a job and returns it with queued state', () => {
    const job = addJob(db, { url: 'https://youtube.com/watch?v=abc', title: 'Test' })
    expect(job.id).toMatch(/^[a-f0-9-]{36}$/)
    expect(job.state).toBe('queued')
    expect(job.url).toBe('https://youtube.com/watch?v=abc')
    expect(job.completedStages).toEqual([])
    expect(job.currentStage).toBeNull()
  })
})

describe('getJob', () => {
  it('returns null for unknown id', () => {
    expect(getJob(db, 'nonexistent')).toBeNull()
  })

  it('returns the job for a known id', () => {
    const inserted = addJob(db, { url: 'https://youtube.com/watch?v=xyz', title: 'X' })
    const fetched = getJob(db, inserted.id)
    expect(fetched?.id).toBe(inserted.id)
  })
})

describe('getAllJobs', () => {
  it('returns empty array when no jobs', () => {
    expect(getAllJobs(db)).toEqual([])
  })

  it('returns queued jobs ordered by queue_position asc, non-queued by createdAt desc', async () => {
    const a = addJob(db, { url: 'https://a.com', title: 'A' })
    // Small delay to ensure distinct timestamps
    await new Promise(r => setTimeout(r, 2))
    const b = addJob(db, { url: 'https://b.com', title: 'B' })
    // Both are queued — should appear in queue_position order (A first, B second)
    const jobs = getAllJobs(db)
    expect(jobs).toHaveLength(2)
    expect(jobs[0].title).toBe('A')  // earlier queue_position
    expect(jobs[1].title).toBe('B')
    // Non-queued jobs appear after queued, sorted by createdAt desc
    updateJobState(db, a.id, { state: 'running' })
    updateJobState(db, b.id, { state: 'running' })
    const runningJobs = getAllJobs(db)
    expect(runningJobs[0].title).toBe('B')  // more recent createdAt first
    expect(runningJobs[1].title).toBe('A')
  })
})

describe('updateJobState', () => {
  it('transitions queued → running with currentStage', () => {
    const job = addJob(db, { url: 'https://a.com', title: 'A' })
    updateJobState(db, job.id, { state: 'running', currentStage: 'download' })
    const updated = getJob(db, job.id)!
    expect(updated.state).toBe('running')
    expect(updated.currentStage).toBe('download')
  })

  it('adds to completedStages', () => {
    const job = addJob(db, { url: 'https://a.com', title: 'A' })
    updateJobState(db, job.id, { state: 'running', currentStage: 'preprocess', completedStages: ['download'] })
    const updated = getJob(db, job.id)!
    expect(updated.completedStages).toContain('download')
  })
})

describe('deleteJob', () => {
  it('removes the job', () => {
    const job = addJob(db, { url: 'https://a.com', title: 'A' })
    deleteJob(db, job.id)
    expect(getJob(db, job.id)).toBeNull()
  })
})

describe('keyframes', () => {
  it('stores and retrieves keyframe paths', () => {
    const job = addJob(db, { url: 'https://a.com', title: 'A' })
    updateJobState(db, job.id, { keyframes: ['/tmp/slide_001.png', '/tmp/slide_002.png'] })
    const updated = getJob(db, job.id)!
    expect(updated.keyframes).toEqual(['/tmp/slide_001.png', '/tmp/slide_002.png'])
  })
})

describe('getRunningJobs', () => {
  it('returns only running jobs', () => {
    const a = addJob(db, { url: 'https://a.com', title: 'A' })
    const b = addJob(db, { url: 'https://b.com', title: 'B' })
    updateJobState(db, a.id, { state: 'running', currentStage: 'extract' })
    const running = getRunningJobs(db)
    expect(running.map(j => j.id)).toContain(a.id)
    expect(running.map(j => j.id)).not.toContain(b.id)
  })

  it('returns empty array when no running jobs', () => {
    expect(getRunningJobs(db)).toEqual([])
  })
})

describe('updateTitle', () => {
  it('updates the job title', () => {
    const job = addJob(db, { url: 'https://a.com', title: 'placeholder' })
    updateTitle(db, job.id, 'Real Title From yt-dlp')
    expect(getJob(db, job.id)!.title).toBe('Real Title From yt-dlp')
  })
})

describe('updateNotesPath', () => {
  it('stores the notes path for a job', () => {
    const job = addJob(db, { url: 'https://a.com', title: 'A' })
    updateNotesPath(db, job.id, '/work/abc/notes.md')
    expect(getJob(db, job.id)!.notesPath).toBe('/work/abc/notes.md')
  })

  it('updates an existing notes path', () => {
    const job = addJob(db, { url: 'https://a.com', title: 'A' })
    updateNotesPath(db, job.id, '/work/abc/notes.md')
    updateNotesPath(db, job.id, '/work/abc/notes-v2.md')
    expect(getJob(db, job.id)!.notesPath).toBe('/work/abc/notes-v2.md')
  })
})
