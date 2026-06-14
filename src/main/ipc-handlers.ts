import { ipcMain, BrowserWindow, app } from 'electron'
import { mkdirSync } from 'fs'
import { join } from 'path'
import Database from 'better-sqlite3'
import {
  addJob, getAllJobs, getJob, updateJobState, updateTitle,
  deleteJob, getRunningJobs,
} from './db'
import { SidecarManager } from './sidecar'
import type { SidecarEvent } from '../renderer/types'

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
}

export function resumeRunningJobs(db: Database.Database, sidecar: SidecarManager): void {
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
    updateJobState(db, event.jobId, { state: 'paused', errorMessage: event.message })
  }
  win.webContents.send('job:event', event)
}
