import { join } from 'path'
import { existsSync, readdirSync, unlinkSync } from 'fs'
import Database from 'better-sqlite3'
import { getJob, updateJobState } from './db'
import type { Job } from '../renderer/types'
import { SidecarManager } from './sidecar'
import { ResourceScheduler } from './resource-scheduler'

export function confirmSlides(
  db: Database.Database,
  jobId: string,
  keyframes: string[],
  workDir: string,
  sidecar: SidecarManager,
  scheduler: ResourceScheduler,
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

  // Use a temporary job object with updated keyframes for acquire
  const jobForScheduler: Job = {
    ...(job ?? { id: jobId, url: '', title: '', state: 'paused' as const, currentStage: null, completedStages: [], keyframes: [], createdAt: 0, updatedAt: 0, errorMessage: null, notesPath: null, stagePct: 0 }),
    keyframes,
  }

  const acquired = scheduler.acquire('generate', jobForScheduler)
  if (acquired) {
    updateJobState(db, jobId, {
      state: 'running',
      keyframes,
      currentStage: 'generate',
      completedStages,
    })
    sidecar.send({
      type: 'start',
      jobId,
      stage: 'generate',
      workDir,
      title: job?.title ?? '',
      keyframes,
    })
  } else {
    updateJobState(db, jobId, {
      state: 'waiting',
      keyframes,
      currentStage: 'generate',
      completedStages,
    })
  }
}

export function getVideoPath(workDir: string): string | null {
  for (const ext of ['.mp4', '.mkv', '.webm']) {
    const p = join(workDir, `video${ext}`)
    if (existsSync(p)) return p
  }
  return null
}
