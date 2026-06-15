import Database from 'better-sqlite3'
import { randomUUID } from 'crypto'
import type { Job, JobState, Stage } from '../renderer/types'

export function createDb(dbPath: string): Database.Database {
  const db = new Database(dbPath)
  db.pragma('journal_mode = WAL')
  db.exec(`
    CREATE TABLE IF NOT EXISTS jobs (
      id              TEXT PRIMARY KEY,
      url             TEXT NOT NULL,
      title           TEXT NOT NULL,
      state           TEXT NOT NULL DEFAULT 'queued',
      current_stage   TEXT,
      completed_stages TEXT NOT NULL DEFAULT '[]',
      keyframes       TEXT NOT NULL DEFAULT '[]',
      queue_position  INTEGER,
      created_at      INTEGER NOT NULL,
      updated_at      INTEGER NOT NULL,
      error_message   TEXT,
      notes_path      TEXT,
      stage_pct       INTEGER NOT NULL DEFAULT 0
    );
  `)
  return db
}

function rowToJob(row: Record<string, unknown>): Job {
  return {
    id: row.id as string,
    url: row.url as string,
    title: row.title as string,
    state: row.state as JobState,
    currentStage: (row.current_stage as Stage | null) ?? null,
    completedStages: JSON.parse(row.completed_stages as string) as Stage[],
    keyframes: JSON.parse((row.keyframes as string) ?? '[]') as string[],
    queuePosition: (row.queue_position as number | null) ?? null,
    createdAt: row.created_at as number,
    updatedAt: row.updated_at as number,
    errorMessage: (row.error_message as string | null) ?? null,
    notesPath: (row.notes_path as string | null) ?? null,
    stagePct: (row.stage_pct as number) ?? 0,
  }
}

export function addJob(db: Database.Database, input: { url: string; title: string }): Job {
  const id = randomUUID()
  const now = Date.now()
  const maxPos = (db.prepare('SELECT MAX(queue_position) as m FROM jobs WHERE state = ?').get('queued') as { m: number | null }).m
  const position = (maxPos ?? 0) + 1
  db.prepare(`
    INSERT INTO jobs (id, url, title, state, completed_stages, keyframes, queue_position, created_at, updated_at, stage_pct)
    VALUES (?, ?, ?, 'queued', '[]', '[]', ?, ?, ?, 0)
  `).run(id, input.url, input.title, position, now, now)
  return getJob(db, id)!
}

export function getJob(db: Database.Database, id: string): Job | null {
  const row = db.prepare('SELECT * FROM jobs WHERE id = ?').get(id) as Record<string, unknown> | undefined
  return row ? rowToJob(row) : null
}

export function getAllJobs(db: Database.Database): Job[] {
  const rows = db.prepare(`
    SELECT * FROM jobs
    ORDER BY
      CASE WHEN state = 'queued' THEN 0 ELSE 1 END ASC,
      CASE WHEN state = 'queued' THEN queue_position ELSE NULL END ASC NULLS LAST,
      created_at DESC
  `).all() as Record<string, unknown>[]
  return rows.map(rowToJob)
}

export function getRunningJobs(db: Database.Database): Job[] {
  const rows = db.prepare(`SELECT * FROM jobs WHERE state = 'running'`).all() as Record<string, unknown>[]
  return rows.map(rowToJob)
}

export function updateJobState(
  db: Database.Database,
  id: string,
  patch: {
    state?: JobState
    currentStage?: Stage | null
    completedStages?: Stage[]
    keyframes?: string[]
    errorMessage?: string | null
    queuePosition?: number | null
  }
): void {
  const job = getJob(db, id)
  if (!job) return
  const updated = {
    state: patch.state ?? job.state,
    currentStage: patch.currentStage !== undefined ? patch.currentStage : job.currentStage,
    completedStages: patch.completedStages ?? job.completedStages,
    keyframes: patch.keyframes ?? job.keyframes,
    errorMessage: patch.errorMessage !== undefined ? patch.errorMessage : job.errorMessage,
    queuePosition: patch.queuePosition !== undefined ? patch.queuePosition : job.queuePosition,
  }
  db.prepare(`
    UPDATE jobs SET
      state = ?,
      current_stage = ?,
      completed_stages = ?,
      keyframes = ?,
      error_message = ?,
      queue_position = ?,
      updated_at = ?
    WHERE id = ?
  `).run(
    updated.state,
    updated.currentStage,
    JSON.stringify(updated.completedStages),
    JSON.stringify(updated.keyframes),
    updated.errorMessage,
    updated.queuePosition,
    Date.now(),
    id
  )
}

export function updateTitle(db: Database.Database, id: string, title: string): void {
  db.prepare(`UPDATE jobs SET title = ?, updated_at = ? WHERE id = ?`).run(title, Date.now(), id)
}

export function updateNotesPath(db: Database.Database, id: string, notesPath: string): void {
  db.prepare(`UPDATE jobs SET notes_path = ?, updated_at = ? WHERE id = ?`).run(notesPath, Date.now(), id)
}

export function deleteJob(db: Database.Database, id: string): void {
  db.prepare('DELETE FROM jobs WHERE id = ?').run(id)
}

export function updateStagePct(db: Database.Database, id: string, pct: number): void {
  db.prepare(`UPDATE jobs SET stage_pct = ?, updated_at = ? WHERE id = ?`).run(pct, Date.now(), id)
}
