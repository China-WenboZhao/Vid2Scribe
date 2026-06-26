import { app, BrowserWindow, protocol, dialog } from 'electron'
import { join } from 'path'
import { cpus } from 'os'
import Database from 'better-sqlite3'
import { createDb } from './db'
import { SidecarManager } from './sidecar'
import { registerIpcHandlers, forwardSidecarEvents, resumeRunningJobs } from './ipc-handlers'
import { getAllJobs } from './db'
import { registerFileProtocol } from './protocol'
import { readSettings } from './settings'
import { ResourceScheduler } from './resource-scheduler'

// Must be called before app.whenReady() for the scheme to be treated as
// standard/privileged so img, video and fetch can load vid2scribe:// URLs
// from the renderer (which loads from http://localhost in dev).
protocol.registerSchemesAsPrivileged([
  {
    scheme: 'vid2scribe',
    privileges: {
      standard: true,
      secure: true,
      supportFetchAPI: true,
      corsEnabled: true,
      stream: true,          // required for <video> range requests
    },
  },
])

let win: BrowserWindow
let db: Database.Database
let sidecar: SidecarManager
let scheduler: ResourceScheduler

function createWindow() {
  win = new BrowserWindow({
    width: 1024,
    height: 680,
    minWidth: 800,
    minHeight: 560,
    titleBarStyle: 'hiddenInset',
    vibrancy: 'under-window',
    webPreferences: {
      preload: join(__dirname, '../preload/index.js'),
      contextIsolation: true,
      nodeIntegration: false,
    },
  })

  win.on('close', async (e) => {
    const activeJobs = getAllJobs(db).filter(j => ['running', 'waiting'].includes(j.state))
    if (activeJobs.length === 0) return

    e.preventDefault()
    const { response } = await dialog.showMessageBox(win, {
      type: 'warning',
      title: 'Active jobs running',
      message: `${activeJobs.length} job${activeJobs.length > 1 ? 's are' : ' is'} still in progress.`,
      detail: 'Closing the app will pause them. You can resume later.',
      buttons: ['Cancel', 'Pause & Close'],
      defaultId: 1,
      cancelId: 0,
    })
    if (response === 1) app.exit(0)
  })

  if (process.env.NODE_ENV === 'development') {
    win.loadURL('http://localhost:5173')
    win.webContents.openDevTools()
  } else {
    win.loadFile(join(__dirname, '../renderer/index.html'))
  }
}

app.whenReady().then(() => {
  registerFileProtocol()

  const dbPath = join(app.getPath('userData'), 'vid2scribe.db')
  const settingsPath = join(app.getPath('userData'), 'settings.json')
  db = createDb(dbPath)
  scheduler = new ResourceScheduler(cpus().length)

  const initialSettings = readSettings(settingsPath)
  const initialKeys: Record<string, string> = {}
  if (initialSettings.apiKeys.anthropic) initialKeys['ANTHROPIC_API_KEY'] = initialSettings.apiKeys.anthropic
  if (initialSettings.apiKeys.openai) initialKeys['OPENAI_API_KEY'] = initialSettings.apiKeys.openai
  if (initialSettings.apiKeys.openrouter) initialKeys['OPENROUTER_API_KEY'] = initialSettings.apiKeys.openrouter
  initialKeys['PREFERRED_AI_BACKEND'] = initialSettings.preferredAiBackend

  sidecar = new SidecarManager((event) => {
    if (win && !win.isDestroyed()) forwardSidecarEvents(win, db, event, sidecar, settingsPath, scheduler)
  })
  sidecar.setDb(db)
  sidecar.setApiKeys(initialKeys)
  sidecar.setBrowserForCookies(initialSettings.browserForCookies)
  sidecar.start()

  createWindow()
  registerIpcHandlers(db, sidecar, settingsPath, scheduler)
  resumeRunningJobs(db, sidecar)

})

app.on('window-all-closed', () => {
  app.quit()
})

app.on('will-quit', () => {
  sidecar?.stop()
  db?.close()
})
