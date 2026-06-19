import Database from 'better-sqlite3'
import { updateJobState, updateNotesPath } from './db'

export function applyNotesDone(
  db: Database.Database,
  jobId: string,
  notesPath: string
): void {
  updateNotesPath(db, jobId, notesPath)
  updateJobState(db, jobId, { state: 'done', currentStage: null })
}

export function applyNotesChunk(_jobId: string, _chunk: string): void {
  // Chunks are forwarded directly to the renderer via IPC —
  // no DB write needed per-chunk. This function exists for testability.
}
