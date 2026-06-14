import { join } from 'path'
import { existsSync } from 'fs'
import Database from 'better-sqlite3'
import { updateJobState } from './db'

export function confirmSlides(
  db: Database.Database,
  jobId: string,
  keyframes: string[]
): void {
  updateJobState(db, jobId, {
    state: 'generating',
    keyframes,
    currentStage: 'generate',
  })
}

export function getVideoPath(workDir: string): string | null {
  for (const ext of ['.mp4', '.mkv', '.webm']) {
    const p = join(workDir, `video${ext}`)
    if (existsSync(p)) return p
  }
  return null
}
