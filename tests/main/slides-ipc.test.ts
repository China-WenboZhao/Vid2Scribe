import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest'
import Database from 'better-sqlite3'
import { createDb, addJob, updateJobState, getJob } from '../../src/main/db'
import { existsSync, mkdtempSync, rmSync, writeFileSync } from 'fs'
import { join } from 'path'
import { tmpdir } from 'os'

// We test the pure logic functions extracted from ipc-handlers
import { confirmSlides, getVideoPath } from '../../src/main/slides'
import { ResourceScheduler } from '../../src/main/resource-scheduler'

let tmpDir: string
let db: Database.Database
let scheduler: ResourceScheduler
const fakeSidecar = { send: vi.fn() } as any

beforeEach(() => {
  tmpDir = mkdtempSync(join(tmpdir(), 'vid2scribe-slides-test-'))
  db = createDb(join(tmpDir, 'test.db'))
  scheduler = new ResourceScheduler(4)
})

afterEach(() => {
  db.close()
  rmSync(tmpDir, { recursive: true })
})

describe('confirmSlides', () => {
  it('transitions job to running state at generate stage with confirmed keyframes', () => {
    const job = addJob(db, { url: 'https://a.com', title: 'A' })
    updateJobState(db, job.id, { state: 'needs_review', keyframes: ['/tmp/s1.png', '/tmp/s2.png', '/tmp/s3.png'] })

    const confirmed = ['/tmp/s1.png', '/tmp/s3.png']
    confirmSlides(db, job.id, confirmed, tmpDir, fakeSidecar, scheduler)

    const updated = getJob(db, job.id)!
    expect(updated.state).toBe('running')
    expect(updated.currentStage).toBe('generate')
    expect(updated.keyframes).toEqual(confirmed)
  })

  it('preserves order of confirmed keyframes', () => {
    const job = addJob(db, { url: 'https://a.com', title: 'A' })
    updateJobState(db, job.id, { state: 'needs_review', keyframes: ['/s1.png', '/s2.png', '/s3.png'] })

    confirmSlides(db, job.id, ['/s3.png', '/s1.png'], tmpDir, fakeSidecar, scheduler)
    expect(getJob(db, job.id)!.keyframes).toEqual(['/s3.png', '/s1.png'])
  })

  it('deletes slide PNGs not in the confirmed list', () => {
    const s1 = join(tmpDir, 'slide_000_1.00s.png')
    const s2 = join(tmpDir, 'slide_001_2.00s.png')
    const s3 = join(tmpDir, 'slide_002_3.00s.png')
    writeFileSync(s1, 'png')
    writeFileSync(s2, 'png')
    writeFileSync(s3, 'png')

    const job = addJob(db, { url: 'https://a.com', title: 'A' })
    updateJobState(db, job.id, { state: 'needs_review', keyframes: [s1, s2, s3] })

    confirmSlides(db, job.id, [s1, s3], tmpDir, fakeSidecar, scheduler)

    expect(existsSync(s1)).toBe(true)
    expect(existsSync(s2)).toBe(false)  // deleted — user removed it
    expect(existsSync(s3)).toBe(true)
  })

  it('deletes user-captured slides (slide_x_) not in confirmed list', () => {
    const s1 = join(tmpDir, 'slide_000_1.00s.png')
    const captured = join(tmpDir, 'slide_x_5.00s.png')
    writeFileSync(s1, 'png')
    writeFileSync(captured, 'png')

    const job = addJob(db, { url: 'https://a.com', title: 'A' })
    updateJobState(db, job.id, { state: 'needs_review', keyframes: [s1, captured] })

    confirmSlides(db, job.id, [s1], tmpDir, fakeSidecar, scheduler)

    expect(existsSync(captured)).toBe(false)  // explicitly removed by user
  })
})

describe('getVideoPath', () => {
  it('returns path to video.mp4 if it exists', () => {
    const videoPath = join(tmpDir, 'video.mp4')
    writeFileSync(videoPath, 'fake')
    expect(getVideoPath(tmpDir)).toBe(videoPath)
  })

  it('returns path to video.mkv if mp4 not found', () => {
    const videoPath = join(tmpDir, 'video.mkv')
    writeFileSync(videoPath, 'fake')
    expect(getVideoPath(tmpDir)).toBe(videoPath)
  })

  it('returns null if no video found', () => {
    expect(getVideoPath(tmpDir)).toBeNull()
  })
})
