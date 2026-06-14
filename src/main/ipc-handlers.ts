import { ipcMain, BrowserWindow, app } from 'electron'
import { mkdirSync } from 'fs'
import { execFileSync } from 'child_process'
import { join } from 'path'
import Database from 'better-sqlite3'
import {
  addJob, getAllJobs, getJob, updateJobState, updateTitle,
  deleteJob, getRunningJobs,
} from './db'
import { SidecarManager } from './sidecar'
import type { SidecarEvent } from '../renderer/types'
import { confirmSlides, getVideoPath } from './slides'
import { applyNotesDone, applyNotesChunk } from './notes'

function getWorkDir(jobId: string): string {
  return join(app.getPath('userData'), 'jobs', jobId)
}

export function registerIpcHandlers(
  db: Database.Database,
  _win: BrowserWindow,
  sidecar: SidecarManager
): void {
  ipcMain.handle('jobs:getAll', () => getAllJobs(db))

  ipcMain.handle('jobs:add', (_e, url: string) => {
    let title: string
    try {
      title = new URL(url).searchParams.get('v') ?? url
    } catch {
      title = url
    }
    const job = addJob(db, { url, title })
    const workDir = getWorkDir(job.id)
    mkdirSync(workDir, { recursive: true })
    sidecar.send({ type: 'start', jobId: job.id, url, workDir })
    updateJobState(db, job.id, { state: 'running', currentStage: 'download' })
    return getJob(db, job.id)
  })

  ipcMain.handle('jobs:delete', (_e, id: string) => {
    sidecar.send({ type: 'cancel', jobId: id })
    deleteJob(db, id)
  })

  ipcMain.handle('jobs:pause', (_e, id: string) => {
    sidecar.send({ type: 'pause', jobId: id })
    const job = getJob(db, id)
    if (job) updateJobState(db, id, { state: 'paused' })
  })

  ipcMain.handle('jobs:resume', (_e, id: string) => {
    const job = getJob(db, id)
    if (!job) return
    const workDir = getWorkDir(id)
    sidecar.send({ type: 'resume', jobId: id, url: job.url, workDir })
    updateJobState(db, id, { state: 'running' })
  })

  ipcMain.handle('jobs:moveToTop', (_e, id: string) => {
    updateJobState(db, id, { queuePosition: 0 })
  })

  ipcMain.handle('slides:getVideoPath', (_e, jobId: string) => {
    const workDir = getWorkDir(jobId)
    const videoPath = getVideoPath(workDir)
    if (!videoPath) return null
    // Return as vid2scribe:// URL so the renderer can use it in <video src>
    return `vid2scribe://file/${encodeURIComponent(videoPath).replace(/%2F/g, '/')}`
  })

  ipcMain.handle('slides:confirm', (_e, jobId: string, keyframes: string[]) => {
    confirmSlides(db, jobId, keyframes)
    return getJob(db, jobId)
  })

  ipcMain.handle('notes:generate', (_e, jobId: string) => {
    const job = getJob(db, jobId)
    if (!job) throw new Error(`Job ${jobId} not found`)
    const workDir = getWorkDir(jobId)
    sidecar.send({
      type: 'generate_notes',
      jobId,
      workDir,
      title: job.title,
      keyframes: job.keyframes,
    })
  })

  ipcMain.handle('slides:captureFrame', (_e, jobId: string, timestampSec: number) => {
    const workDir = getWorkDir(jobId)
    const videoPath = getVideoPath(workDir)
    if (!videoPath) throw new Error('Video file not found')

    const outPath = join(workDir, `slide_x_${timestampSec.toFixed(2)}s.png`)
    try {
      execFileSync('ffmpeg', [
        '-ss', String(timestampSec),
        '-i', videoPath,
        '-frames:v', '1',
        '-q:v', '2',
        '-y',
        outPath,
      ], { timeout: 10000 })
    } catch (err) {
      throw new Error(`ffmpeg failed: ${(err as Error).message}`)
    }
    return outPath
  })
}

export function resumeRunningJobs(db: Database.Database, sidecar: SidecarManager): void {
  // Reset jobs stuck in generating state back to needs_review
  // (generating = notes LLM call was in-flight when app closed; user must re-confirm slides)
  db.prepare(`UPDATE jobs SET state = 'needs_review', current_stage = NULL, updated_at = ? WHERE state = 'generating'`).run(Date.now())

  const running = getRunningJobs(db)
  for (const job of running) {
    const workDir = getWorkDir(job.id)
    sidecar.send({ type: 'resume', jobId: job.id, url: job.url, workDir })
  }
}

export function forwardSidecarEvents(
  win: BrowserWindow,
  db: Database.Database,
  event: SidecarEvent
): void {
  if (event.type === 'stage_start' && event.stage) {
    const job = getJob(db, event.jobId)
    if (!job) return
    const completed = [...job.completedStages]
    if (job.currentStage && job.currentStage !== event.stage && !completed.includes(job.currentStage)) {
      completed.push(job.currentStage)
    }
    updateJobState(db, event.jobId, {
      state: 'running',
      currentStage: event.stage,
      completedStages: completed,
    })
  } else if (event.type === 'title' && event.title) {
    updateTitle(db, event.jobId, event.title)
  } else if (event.type === 'done') {
    updateJobState(db, event.jobId, {
      state: 'needs_review',
      currentStage: null,
      keyframes: event.keyframes ?? [],
    })
  } else if (event.type === 'error') {
    const errJob = getJob(db, event.jobId)
    // Jobs that error during notes generation return to needs_review
    // so the user can re-confirm slides and retry. Other errors pause the job.
    const nextState = errJob?.state === 'generating' ? 'needs_review' : 'paused'
    updateJobState(db, event.jobId, {
      state: nextState,
      currentStage: nextState === 'needs_review' ? null : undefined,
      errorMessage: event.message,
    })
  } else if (event.type === 'notes_chunk' && event.chunk !== undefined) {
    applyNotesChunk(event.jobId, event.chunk)
  } else if (event.type === 'notes_done' && event.notesPath) {
    applyNotesDone(db, event.jobId, event.notesPath)
  }
  win.webContents.send('job:event', event)
}
