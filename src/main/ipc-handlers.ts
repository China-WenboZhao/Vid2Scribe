import { ipcMain, BrowserWindow } from 'electron'
import Database from 'better-sqlite3'
import {
  addJob, getAllJobs, getJob, updateJobState, deleteJob
} from './db'
import { SidecarManager } from './sidecar'
import type { SidecarEvent } from '../renderer/types'

export function registerIpcHandlers(
  db: Database.Database,
  _win: BrowserWindow,
  sidecar: SidecarManager
): void {
  ipcMain.handle('jobs:getAll', () => getAllJobs(db))

  ipcMain.handle('jobs:add', (_e, url: string) => {
    // Derive title from URL as placeholder; Plan 2 updates after yt-dlp fetch
    let title: string
    try {
      title = new URL(url).searchParams.get('v') ?? url
    } catch {
      title = url
    }
    const job = addJob(db, { url, title })
    sidecar.send({ type: 'start', jobId: job.id, url })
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
    sidecar.send({ type: 'resume', jobId: id, url: job.url })
    updateJobState(db, id, { state: 'running' })
  })

  ipcMain.handle('jobs:moveToTop', (_e, id: string) => {
    updateJobState(db, id, { queuePosition: 0 })
  })
}

export function forwardSidecarEvents(
  win: BrowserWindow,
  db: Database.Database,
  event: SidecarEvent
): void {
  // Update DB state based on sidecar event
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
  } else if (event.type === 'done') {
    updateJobState(db, event.jobId, { state: 'needs_review', currentStage: null })
  } else if (event.type === 'error') {
    updateJobState(db, event.jobId, { state: 'paused', errorMessage: event.message })
  }
  // Forward raw event to renderer
  win.webContents.send('job:event', event)
}
