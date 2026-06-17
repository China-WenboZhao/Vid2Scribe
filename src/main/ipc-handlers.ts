import { ipcMain, BrowserWindow, app, dialog, shell } from 'electron'
import { mkdirSync, writeFileSync } from 'fs'
import { execFileSync } from 'child_process'
import { join, basename } from 'path'
import Database from 'better-sqlite3'
import {
  addJob, getAllJobs, getJob, updateJobState, updateTitle,
  deleteJob, getRunningJobs, updateStagePct,
} from './db'
import { SidecarManager } from './sidecar'
import type { SidecarEvent, AppSettings } from '../renderer/types'
import { readSettings, writeSettings } from './settings'
import { confirmSlides, getVideoPath } from './slides'
import { applyNotesDone, applyNotesChunk } from './notes'
import { readNotes, saveNotes, exportMarkdown } from './export'

function getWorkDir(jobId: string): string {
  return join(app.getPath('userData'), 'jobs', jobId)
}

export function registerIpcHandlers(
  db: Database.Database,
  _win: BrowserWindow,
  sidecar: SidecarManager,
  settingsPath: string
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
    confirmSlides(db, jobId, keyframes, getWorkDir(jobId))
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
    sidecar.setApiKeys(keys)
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
  event: SidecarEvent,
  sidecar: SidecarManager,
  settingsPath: string
): void {
  if (event.type === 'stage_start' && event.stage) {
    const job = getJob(db, event.jobId)
    if (!job) return
    // All pipeline stages before the new one are complete by definition —
    // mark them done regardless of what currentStage was (handles null after errors/restarts).
    const PIPELINE_ORDER: Stage[] = ['download', 'preprocess', 'extract', 'review', 'generate']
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
    const settings = readSettings(settingsPath)
    const job = getJob(db, event.jobId)
    const completedWithCurrent = job
      ? [...job.completedStages, ...(job.currentStage && !job.completedStages.includes(job.currentStage) ? [job.currentStage] : [])]
      : []
    if (settings.skipSlidesReview && job) {
      // Review was skipped — mark it completed too so the bar is fully green.
      const completedStages = completedWithCurrent.includes('review')
        ? completedWithCurrent
        : [...completedWithCurrent, 'review' as const]
      updateJobState(db, event.jobId, {
        state: 'generating',
        currentStage: null,
        completedStages,
        keyframes: event.keyframes ?? [],
      })
      const workDir = getWorkDir(event.jobId)
      sidecar.send({
        type: 'generate_notes',
        jobId: event.jobId,
        workDir,
        title: job.title,
        keyframes: event.keyframes ?? [],
      })
    } else {
      // Either skipSlidesReview=false, or job was deleted — go to needs_review (safe fallback)
      updateJobState(db, event.jobId, {
        state: 'needs_review',
        currentStage: 'review',
        completedStages: completedWithCurrent,
        keyframes: event.keyframes ?? [],
      })
    }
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
  } else if (event.type === 'progress' && event.pct !== undefined) {
    updateStagePct(db, event.jobId, event.pct)
  }
  win.webContents.send('job:event', event)
}
