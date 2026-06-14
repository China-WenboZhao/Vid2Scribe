import { describe, it, expect, beforeEach, afterEach } from 'vitest'
import Database from 'better-sqlite3'
import { createDb, addJob, updateJobState, getJob } from '../../src/main/db'
import { mkdtempSync, rmSync } from 'fs'
import { join } from 'path'
import { tmpdir } from 'os'
import { applyNotesDone, applyNotesChunk } from '../../src/main/notes'

let tmpDir: string
let db: Database.Database

beforeEach(() => {
  tmpDir = mkdtempSync(join(tmpdir(), 'vid2scribe-notes-test-'))
  db = createDb(join(tmpDir, 'test.db'))
})

afterEach(() => {
  db.close()
  rmSync(tmpDir, { recursive: true })
})

describe('applyNotesDone', () => {
  it('transitions job to done and stores notes path', () => {
    const job = addJob(db, { url: 'https://a.com', title: 'A' })
    updateJobState(db, job.id, { state: 'generating', currentStage: 'generate' })

    applyNotesDone(db, job.id, '/work/notes.md')

    const updated = getJob(db, job.id)!
    expect(updated.state).toBe('done')
    expect(updated.currentStage).toBeNull()
    expect(updated.notesPath).toBe('/work/notes.md')
  })
})

describe('applyNotesChunk', () => {
  it('accumulates chunks in memory (no DB writes)', () => {
    expect(() => applyNotesChunk('job-1', 'some chunk text')).not.toThrow()
  })
})
