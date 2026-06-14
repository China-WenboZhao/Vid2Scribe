import { app, BrowserWindow } from 'electron'
import { join } from 'path'
import Database from 'better-sqlite3'
import { createDb } from './db'
import { SidecarManager } from './sidecar'
import { registerIpcHandlers, forwardSidecarEvents, resumeRunningJobs } from './ipc-handlers'
import { registerFileProtocol } from './protocol'

let win: BrowserWindow
let db: Database.Database
let sidecar: SidecarManager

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
  db = createDb(dbPath)

  sidecar = new SidecarManager((event) => {
    if (win) forwardSidecarEvents(win, db, event)
  })
  sidecar.setDb(db)
  sidecar.start()

  createWindow()
  registerIpcHandlers(db, win, sidecar)

  // Resume any jobs that were running when the app last closed
  resumeRunningJobs(db, sidecar)
})

app.on('window-all-closed', () => {
  sidecar?.stop()
  db?.close()
  if (process.platform !== 'darwin') app.quit()
})
