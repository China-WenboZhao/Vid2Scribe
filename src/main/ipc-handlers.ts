import { ipcMain, BrowserWindow, app, dialog, shell } from 'electron'
import { mkdirSync, writeFileSync, symlinkSync, existsSync } from 'fs'
import { execFileSync } from 'child_process'
import { join, extname, basename } from 'path'
import Database from 'better-sqlite3'
import {
  addJob, getAllJobs, getJob, updateJobState, updateTitle,
  deleteJob, updateStagePct,
} from './db'
import { SidecarManager } from './sidecar'
import type { SidecarEvent, SidecarCommand, AppSettings, Job } from '../renderer/types'
import { readSettings, writeSettings } from './settings'
import { confirmSlides, getVideoPath } from './slides'
import { applyNotesDone, applyNotesChunk } from './notes'
import { readNotes, saveNotes, exportMarkdown } from './export'
import { ResourceScheduler } from './resource-scheduler'

type SlotStage = 'download' | 'extract' | 'transcribe' | 'generate'

function getWorkDir(jobId: string): string {
  return join(app.getPath('userData'), 'jobs', jobId)
}

/**
 * Build the unified `start` command for a given stage.
 * videoPath for extract is derived fresh from disk (never stored in DB).
 */
function buildStartCommand(job: Job, stage: SlotStage, settings: AppSettings): SidecarCommand {
  const workDir = getWorkDir(job.id)
  switch (stage) {
    case 'download':
      return { type: 'start', jobId: job.id, stage: 'download', workDir, url: job.url, browserForCookies: settings.browserForCookies }
    case 'extract': {
      const videoPath = getVideoPath(workDir) ?? ''
      return { type: 'start', jobId: job.id, stage: 'extract', workDir, videoPath }
    }
    case 'transcribe':
      return { type: 'start', jobId: job.id, stage: 'transcribe', workDir, url: job.url, browserForCookies: settings.browserForCookies }
    case 'generate':
      return {
        type: 'start', jobId: job.id, stage: 'generate', workDir,
        title: job.title, keyframes: job.keyframes,
      }
  }
}

/**
 * Start a job on the sidecar for the given stage and update DB state to 'running'.
 */
function startJobStage(
  db: Database.Database,
  sidecar: SidecarManager,
  job: Job,
  stage: SlotStage,
  settingsPath: string,
): void {
  updateJobState(db, job.id, { state: 'running', currentStage: stage })
  sidecar.send(buildStartCommand(job, stage, readSettings(settingsPath)))
}

/**
 * Set a job to 'waiting' for the given stage (slot not available).
 */
function waitJobStage(
  db: Database.Database,
  job: Job,
  stage: SlotStage,
): void {
  updateJobState(db, job.id, { state: 'waiting', currentStage: stage })
}

/**
 * Promote the next waiter for a stage (called after release returns a job).
 * Sends a synthetic job:event so the renderer refreshes the promoted job's state.
 */
function promoteWaiter(
  db: Database.Database,
  sidecar: SidecarManager,
  stage: SlotStage,
  promoted: Job,
  settingsPath: string,
): void {
  const fresh = getJob(db, promoted.id)
  if (!fresh) return
  startJobStage(db, sidecar, fresh, stage, settingsPath)
  // No renderer notification here — the caller's forwardSidecarEvents sends one
  // broadcast at the end after all DB writes (current job + promoted waiter) are done.
}

export function registerIpcHandlers(
  db: Database.Database,
  sidecar: SidecarManager,
  settingsPath: string,
  scheduler: ResourceScheduler,
): void {
  ipcMain.handle('jobs:getAll', () => getAllJobs(db))

  ipcMain.handle('jobs:add', (_e, url: string) => {
    const title = 'Loading title...'
    const job = addJob(db, { url, title })
    const workDir = getWorkDir(job.id)
    mkdirSync(workDir, { recursive: true })

    const acquired = scheduler.acquire('download', job)
    if (acquired) {
      startJobStage(db, sidecar, job, 'download', settingsPath)
    } else {
      waitJobStage(db, job, 'download')
      // Fetch title eagerly for waiting jobs — DL won't start until a slot is free
      sidecar.send({ type: 'fetch_title', jobId: job.id, url, browserForCookies: readSettings(settingsPath).browserForCookies })
    }
    return getJob(db, job.id)
  })

  ipcMain.handle('jobs:addLocal', async () => {
    const win = BrowserWindow.getFocusedWindow()
    const result = await dialog.showOpenDialog(win!, {
      properties: ['openFile'],
      filters: [{ name: 'Video', extensions: ['mp4', 'mkv', 'webm', 'mov', 'avi'] }],
    })
    if (result.canceled || result.filePaths.length === 0) return null

    const filePath = result.filePaths[0]
    const ext = extname(filePath).toLowerCase()
    const titleFromFile = basename(filePath, ext)
    const title = titleFromFile

    const job = addJob(db, { url: `file://${filePath}`, title })
    const workDir = getWorkDir(job.id)
    mkdirSync(workDir, { recursive: true })

    const linkName = `video${ext}`
    symlinkSync(filePath, join(workDir, linkName))

    updateJobState(db, job.id, {
      state: 'running',
      currentStage: 'extract',
      completedStages: ['download'],
    })

    const fresh = getJob(db, job.id)!
    const acquired = scheduler.acquire('extract', fresh)
    if (acquired) {
      sidecar.send(buildStartCommand(fresh, 'extract', readSettings(settingsPath)))
    } else {
      updateJobState(db, job.id, { state: 'waiting', currentStage: 'extract' })
    }
    return getJob(db, job.id)
  })

  ipcMain.handle('jobs:delete', (_e, id: string) => {
    const job = getJob(db, id)
    if (job) {
      const stage = job.currentStage as SlotStage | null
      if (job.state === 'waiting' && stage && ['download', 'extract', 'transcribe', 'generate'].includes(stage)) {
        scheduler.removeWaiting(id)
      } else if (job.state === 'running' && stage && ['download', 'extract', 'transcribe', 'generate'].includes(stage)) {
        const promoted = scheduler.removeActive(stage as SlotStage)
        if (promoted) promoteWaiter(db, sidecar, stage as SlotStage, promoted, settingsPath)
      }
    }
    sidecar.send({ type: 'delete', jobId: id, workDir: getWorkDir(id) })
    deleteJob(db, id)
  })

  ipcMain.handle('jobs:pause', (_e, id: string) => {
    const job = getJob(db, id)
    if (!job) return
    const stage = job.currentStage as SlotStage | null

    if (job.state === 'waiting' && stage && ['download', 'extract', 'transcribe', 'generate'].includes(stage)) {
      // Job was queued — remove from waiting queue, no slot to release
      scheduler.removeWaiting(id)
    } else if (job.state === 'running' && stage && ['download', 'extract', 'transcribe', 'generate'].includes(stage)) {
      // Job was running — release slot and promote next waiter
      const promoted = scheduler.removeActive(stage as SlotStage)
      if (promoted) promoteWaiter(db, sidecar, stage as SlotStage, promoted, settingsPath)
    }

    sidecar.send({ type: 'pause', jobId: id })
    updateJobState(db, id, { state: 'paused' })
  })

  ipcMain.handle('jobs:resume', (_e, id: string) => {
    const job = getJob(db, id)
    if (!job) return
    if (job.state !== 'paused' && job.state !== 'error') return
    const stage = job.currentStage as SlotStage | null
    if (!stage || !['download', 'extract', 'transcribe', 'generate'].includes(stage)) return

    const acquired = scheduler.acquire(stage as SlotStage, job)
    if (acquired) {
      startJobStage(db, sidecar, job, stage as SlotStage, settingsPath)
    } else {
      waitJobStage(db, job, stage as SlotStage)
    }
  })

  ipcMain.handle('slides:getVideoPath', (_e, jobId: string) => {
    const workDir = getWorkDir(jobId)
    const videoPath = getVideoPath(workDir)
    if (!videoPath) return null
    return `vid2scribe://file/${encodeURIComponent(videoPath).replace(/%2F/g, '/')}`
  })

  ipcMain.handle('slides:confirm', (_e, jobId: string, keyframes: string[]) => {
    confirmSlides(db, jobId, keyframes, getWorkDir(jobId), sidecar, scheduler)
    return getJob(db, jobId)
  })

  ipcMain.handle('notes:generate', (_e, jobId: string) => {
    const job = getJob(db, jobId)
    if (!job) throw new Error(`Job ${jobId} not found`)
    // This handler is a manual re-trigger (e.g. from error state).
    // Treat as a resume-like operation.
    const acquired = scheduler.acquire('generate', job)
    if (acquired) {
      startJobStage(db, sidecar, job, 'generate', settingsPath)
    } else {
      waitJobStage(db, job, 'generate')
    }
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

  ipcMain.handle('notes:read', (_e, jobId: string) => {
    const notesPath = join(getWorkDir(jobId), 'notes.md')
    return readNotes(notesPath)
  })

  ipcMain.handle('notes:save', (_e, jobId: string, content: string) => {
    const notesPath = join(getWorkDir(jobId), 'notes.md')
    saveNotes(notesPath, content)
  })

  ipcMain.handle('notes:exportMd', async (_e, notesPath: string, defaultName: string) => {
    const settings = readSettings(settingsPath)
    const defaultPath = settings.exportDirectory
      ? join(settings.exportDirectory, defaultName)
      : defaultName
    const { filePath } = await dialog.showSaveDialog({
      title: 'Export Notes as Markdown',
      defaultPath,
      filters: [{ name: 'Markdown', extensions: ['md'] }],
    })
    if (!filePath) return null
    exportMarkdown(notesPath, filePath)
    return filePath
  })

  ipcMain.handle('notes:exportPdf', async (_e, jobId: string, title: string) => {
    const workDir = getWorkDir(jobId)
    const notesPath = join(workDir, 'notes.md')
    const content = readNotes(notesPath)
    if (!content) throw new Error('No notes to export')

    const settings = readSettings(settingsPath)
    const safeTitle = title.replace(/[^a-zA-Z0-9 ]/g, '') + '.pdf'
    const defaultPath = settings.exportDirectory
      ? join(settings.exportDirectory, safeTitle)
      : safeTitle
    const { filePath } = await dialog.showSaveDialog({
      title: 'Export Notes as PDF',
      defaultPath,
      filters: [{ name: 'PDF', extensions: ['pdf'] }],
    })
    if (!filePath) return null

    const win = new BrowserWindow({
      show: false,
      webPreferences: { nodeIntegration: false, contextIsolation: true },
    })

    const html = `<!DOCTYPE html>
<html>
<head>
  <meta charset="utf-8">
  <style>
    body { font-family: -apple-system, sans-serif; max-width: 800px; margin: 40px auto; padding: 0 20px; color: #1d1d1f; line-height: 1.6; }
    img { max-width: 100%; border-radius: 8px; margin: 16px 0; }
    pre { background: #f5f5f7; padding: 12px; border-radius: 6px; overflow-x: auto; }
    code { font-family: "SF Mono", monospace; font-size: 13px; }
    h1, h2, h3 { color: #1d1d1f; }
  </style>
</head>
<body>
  <pre id="src" style="display:none">${content.replace(/</g, '&lt;').replace(/>/g, '&gt;')}</pre>
  <div id="out"></div>
  <script>
    const md = document.getElementById('src').textContent;
    document.getElementById('out').innerHTML = md
      .replace(/^# (.+)$/gm, '<h1>$1</h1>')
      .replace(/^## (.+)$/gm, '<h2>$1</h2>')
      .replace(/^### (.+)$/gm, '<h3>$1</h3>')
      .replace(/^- (.+)$/gm, '<li>$1</li>')
      .replace(/(<li>.*<\\/li>\\n?)+/gs, '<ul>$&</ul>')
      .replace(/!\\[([^\\]]+)\\]\\(([^)]+)\\)/g, '<img alt="$1" src="$2">')
      .replace(/\\n\\n/g, '</p><p>')
      .replace(/^(?!<[hul])(.+)$/gm, '<p>$1</p>');
    window.print();
  </script>
</body>
</html>`

    await win.loadURL('data:text/html;charset=utf-8,' + encodeURIComponent(html))
    const pdfData = await win.webContents.printToPDF({
      printBackground: true,
      pageSize: 'A4',
      margins: { top: 1, bottom: 1, left: 1, right: 1 },
    })
    win.close()

    writeFileSync(filePath, pdfData)
    return filePath
  })

  ipcMain.handle('notes:exportBulk', async (_e, jobIds: string[], targetDir: string) => {
    const results: { jobId: string; path: string }[] = []
    for (const jobId of jobIds) {
      const job = getJob(db, jobId)
      if (!job?.notesPath) continue
      const safeName = job.title.replace(/[^a-zA-Z0-9 \-_]/g, '').trim() || jobId
      const destPath = join(targetDir, `${safeName}-${jobId.slice(0, 6)}.md`)
      exportMarkdown(job.notesPath, destPath)
      results.push({ jobId, path: destPath })
    }
    return results
  })

  ipcMain.handle('shell:openExternal', (_e, url: string) => {
    shell.openExternal(url)
  })

  ipcMain.handle('dialog:openDirectory', async () => {
    const { canceled, filePaths } = await dialog.showOpenDialog({
      properties: ['openDirectory'],
      title: 'Choose export folder',
    })
    return canceled ? null : filePaths[0]
  })

  ipcMain.handle('settings:read', () => {
    return readSettings(settingsPath)
  })

  ipcMain.handle('settings:write', (_e, settings: AppSettings) => {
    writeSettings(settingsPath, settings)
    const keys: Record<string, string> = {}
    if (settings.apiKeys.anthropic) keys['ANTHROPIC_API_KEY'] = settings.apiKeys.anthropic
    if (settings.apiKeys.openai) keys['OPENAI_API_KEY'] = settings.apiKeys.openai
    if (settings.apiKeys.openrouter) keys['OPENROUTER_API_KEY'] = settings.apiKeys.openrouter
    keys['PREFERRED_AI_BACKEND'] = settings.preferredAiBackend
    sidecar.setApiKeys(keys)
    sidecar.setBrowserForCookies(settings.browserForCookies)
  })
}

export function resumeRunningJobs(db: Database.Database, _sidecar: SidecarManager): void {
  // Reset both 'running' and 'waiting' jobs to 'paused' on startup.
  // The scheduler starts with all counts at 0, so we never reconstruct state from DB.
  db.prepare(
    `UPDATE jobs SET state = 'paused', updated_at = ? WHERE state IN ('running', 'waiting')`
  ).run(Date.now())
}

export function forwardSidecarEvents(
  win: BrowserWindow,
  db: Database.Database,
  event: SidecarEvent,
  sidecar: SidecarManager,
  settingsPath: string,
  scheduler: ResourceScheduler,
): void {
  // Re-export Stage type for local use
  type Stage = 'download' | 'extract' | 'review' | 'transcribe' | 'generate'
  const PIPELINE_ORDER: Stage[] = ['download', 'extract', 'review', 'transcribe', 'generate']

  if (event.type === 'stage_start' && event.stage) {
    const job = getJob(db, event.jobId)
    if (!job) return
    const newIdx = PIPELINE_ORDER.indexOf(event.stage)
    const priorStages = PIPELINE_ORDER.slice(0, newIdx)
    const completed = [...new Set([...job.completedStages, ...priorStages])]
    updateJobState(db, event.jobId, {
      state: 'running',
      currentStage: event.stage,
      completedStages: completed,
    })
  } else if (event.type === 'title' && event.title) {
    updateTitle(db, event.jobId, event.title)
  } else if (event.type === 'done') {
    const job = getJob(db, event.jobId)
    if (!job) return

    const completedWithCurrent = [
      ...job.completedStages,
      ...(job.currentStage && !job.completedStages.includes(job.currentStage as Stage)
        ? [job.currentStage as Stage]
        : []),
    ]

    if (job.currentStage === 'download') {
      // Transition this job to extract first, then promote next DL waiter
      const freshJob = getJob(db, event.jobId)
      if (!freshJob) return
      const acquired = scheduler.acquire('extract', freshJob)
      if (acquired) {
        updateJobState(db, freshJob.id, { state: 'running', currentStage: 'extract', completedStages: completedWithCurrent })
        sidecar.send(buildStartCommand(freshJob, 'extract', readSettings(settingsPath)))
      } else {
        updateJobState(db, freshJob.id, { state: 'waiting', currentStage: 'extract', completedStages: completedWithCurrent })
      }

      // Release DL slot and promote next DL waiter (after this job's state is updated)
      const promoted = scheduler.release('download')
      if (promoted) promoteWaiter(db, sidecar, 'download', promoted, settingsPath)

    } else if (job.currentStage === 'extract') {
      const keyframes = event.keyframes ?? []
      const settings = readSettings(settingsPath)

      if (settings.skipSlidesReview) {
        const completedWithReview = completedWithCurrent.includes('review')
          ? completedWithCurrent
          : [...completedWithCurrent, 'review' as Stage]

        const freshJob = getJob(db, event.jobId)
        if (!freshJob) return
        const jobForScheduler = { ...freshJob, keyframes }
        const acquired = scheduler.acquire('transcribe', jobForScheduler)
        if (acquired) {
          updateJobState(db, event.jobId, {
            state: 'running',
            currentStage: 'transcribe',
            completedStages: completedWithReview,
            keyframes,
          })
          sidecar.send(buildStartCommand({ ...freshJob, keyframes }, 'transcribe', settings))
        } else {
          updateJobState(db, event.jobId, {
            state: 'waiting',
            currentStage: 'transcribe',
            completedStages: completedWithReview,
            keyframes,
          })
        }
      } else {
        updateJobState(db, event.jobId, {
          state: 'needs_review',
          currentStage: 'review',
          completedStages: completedWithCurrent,
          keyframes,
        })
      }

      // Release EXT slot and promote next EXT waiter (after this job's state is updated)
      const promotedExt = scheduler.release('extract')
      if (promotedExt) promoteWaiter(db, sidecar, 'extract', promotedExt, settingsPath)

    } else if (job.currentStage === 'transcribe') {
      // Transcribe complete — transition to generate
      const freshJob = getJob(db, event.jobId)
      if (!freshJob) return
      const acquired = scheduler.acquire('generate', freshJob)
      if (acquired) {
        updateJobState(db, event.jobId, {
          state: 'running',
          currentStage: 'generate',
          completedStages: completedWithCurrent,
        })
        sidecar.send(buildStartCommand(freshJob, 'generate', readSettings(settingsPath)))
      } else {
        updateJobState(db, event.jobId, {
          state: 'waiting',
          currentStage: 'generate',
          completedStages: completedWithCurrent,
        })
      }

      const promotedTrs = scheduler.release('transcribe')
      if (promotedTrs) promoteWaiter(db, sidecar, 'transcribe', promotedTrs, settingsPath)

    } else if (job.currentStage === 'generate') {
      // Generate complete — release slot after updating this job's state
      if (event.notesPath) {
        applyNotesDone(db, event.jobId, event.notesPath)
      } else {
        updateJobState(db, event.jobId, { state: 'done', currentStage: null })
      }

      const promotedGen = scheduler.release('generate')
      if (promotedGen) promoteWaiter(db, sidecar, 'generate', promotedGen, settingsPath)
    }

  } else if (event.type === 'error') {
    const job = getJob(db, event.jobId)
    if (job?.currentStage && ['download', 'extract', 'transcribe', 'generate'].includes(job.currentStage)) {
      const promoted = scheduler.release(job.currentStage as SlotStage)
      if (promoted) promoteWaiter(db, sidecar, job.currentStage as SlotStage, promoted, settingsPath)
    }
    updateJobState(db, event.jobId, {
      state: 'error',
      errorMessage: event.message ?? null,
    })
  } else if (event.type === 'notes_chunk' && event.chunk !== undefined) {
    applyNotesChunk(event.jobId, event.chunk)
  } else if (event.type === 'progress' && event.pct !== undefined) {
    updateStagePct(db, event.jobId, event.pct)
  }

  win.webContents.send('job:event', event)
}
