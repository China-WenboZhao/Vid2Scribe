import { spawn, ChildProcess } from 'child_process'
import { join } from 'path'
import { app } from 'electron'
import readline from 'readline'
import type Database from 'better-sqlite3'
import type { SidecarEvent, SidecarCommand } from '../renderer/types'
import { getAllJobs, updateJobState } from './db'

function getSidecarPath(): string {
  if (app.isPackaged) {
    return join(process.resourcesPath, 'sidecar', 'main.py')
  }
  return join(__dirname, '../../sidecar/main.py')
}

export function parseSidecarLine(line: string): SidecarEvent | null {
  const trimmed = line.trim()
  if (!trimmed) return null
  try {
    const parsed = JSON.parse(trimmed)
    if (!parsed.type || !parsed.jobId) return null
    return parsed as SidecarEvent
  } catch {
    return null
  }
}

export class SidecarManager {
  private proc: ChildProcess | null = null
  private onEvent: (event: SidecarEvent) => void
  private db: Database.Database | null = null

  constructor(onEvent: (event: SidecarEvent) => void) {
    this.onEvent = onEvent
  }

  setDb(db: Database.Database): void {
    this.db = db
  }

  start(): void {
    if (this.proc) return
    this.proc = spawn('python3', [getSidecarPath()], {
      stdio: ['pipe', 'pipe', 'inherit'],
    })

    const rl = readline.createInterface({ input: this.proc.stdout! })
    rl.on('line', (line) => {
      const event = parseSidecarLine(line)
      if (event) this.onEvent(event)
    })

    this.proc.on('exit', (code) => {
      console.error(`Sidecar exited with code ${code}`)
      this.proc = null
      // Emit synthetic error events for all running jobs
      if (this.db) {
        const runningJobs = getAllJobs(this.db).filter(j => j.state === 'running')
        for (const job of runningJobs) {
          updateJobState(this.db, job.id, { state: 'paused', errorMessage: 'Sidecar process exited unexpectedly' })
          this.onEvent({ type: 'error', jobId: job.id, message: 'Sidecar process exited unexpectedly' })
        }
      }
    })
  }

  send(cmd: SidecarCommand): void {
    if (!this.proc?.stdin) return
    this.proc.stdin.write(JSON.stringify(cmd) + '\n')
  }

  stop(): void {
    this.proc?.kill()
    this.proc = null
  }
}
