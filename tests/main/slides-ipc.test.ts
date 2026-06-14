import { describe, it, expect, beforeEach, afterEach } from 'vitest'
import Database from 'better-sqlite3'
import { createDb, addJob, updateJobState, getJob } from '../../src/main/db'
import { mkdtempSync, rmSync, writeFileSync } from 'fs'
import { join } from 'path'
import { tmpdir } from 'os'

// We test the pure logic functions extracted from ipc-handlers
import { confirmSlides, getVideoPath } from '../../src/main/slides'

let tmpDir: string
let db: Database.Database

beforeEach(() => {
  tmpDir = mkdtempSync(join(tmpdir(), 'vid2scribe-slides-test-'))
  db = createDb(join(tmpDir, 'test.db'))
})

afterEach(() => {
  db.close()
  rmSync(tmpDir, { recursive: true })
})

describe('confirmSlides', () => {
  it('transitions job to generating state with confirmed keyframes', () => {
    const job = addJob(db, { url: 'https://a.com', title: 'A' })
    updateJobState(db, job.id, { state: 'needs_review', keyframes: ['/tmp/s1.png', '/tmp/s2.png', '/tmp/s3.png'] })

    const confirmed = ['/tmp/s1.png', '/tmp/s3.png']
    confirmSlides(db, job.id, confirmed)

    const updated = getJob(db, job.id)!
    expect(updated.state).toBe('generating')
    expect(updated.keyframes).toEqual(confirmed)
    expect(updated.currentStage).toBe('generate')
  })

  it('preserves order of confirmed keyframes', () => {
    const job = addJob(db, { url: 'https://a.com', title: 'A' })
    updateJobState(db, job.id, { state: 'needs_review', keyframes: ['/s1.png', '/s2.png', '/s3.png'] })

    confirmSlides(db, job.id, ['/s3.png', '/s1.png'])
    expect(getJob(db, job.id)!.keyframes).toEqual(['/s3.png', '/s1.png'])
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
