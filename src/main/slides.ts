import { join } from 'path'
import { existsSync, readdirSync, unlinkSync } from 'fs'
import Database from 'better-sqlite3'
import { getJob, updateJobState } from './db'

export function confirmSlides(
  db: Database.Database,
  jobId: string,
  keyframes: string[],
  workDir: string,
): void {
  // Delete any slide PNGs in workDir that the user removed during review.
  const confirmed = new Set(keyframes)
  try {
    const slideFiles = readdirSync(workDir)
      .filter(f => f.startsWith('slide_') && f.endsWith('.png'))
      .map(f => join(workDir, f))
    for (const p of slideFiles) {
      if (!confirmed.has(p)) {
        try { unlinkSync(p) } catch { /* best-effort */ }
      }
    }
  } catch { /* workDir missing or unreadable — skip deletion */ }

  const job = getJob(db, jobId)
  const completedStages = job
    ? [...job.completedStages, ...(job.currentStage && !job.completedStages.includes(job.currentStage) ? [job.currentStage] : [])]
    : []

  updateJobState(db, jobId, {
    state: 'generating',
    keyframes,
    currentStage: 'generate',
    completedStages,
  })
}

export function getVideoPath(workDir: string): string | null {
  for (const ext of ['.mp4', '.mkv', '.webm']) {
    const p = join(workDir, `video${ext}`)
    if (existsSync(p)) return p
  }
  return null
}
