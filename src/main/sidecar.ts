import { spawn, ChildProcess } from 'child_process'
import { join } from 'path'
import readline from 'readline'
import type { SidecarEvent, SidecarCommand } from '../renderer/types'

const SIDECAR_PATH = join(__dirname, '../../sidecar/main.py')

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

  constructor(onEvent: (event: SidecarEvent) => void) {
    this.onEvent = onEvent
  }

  start(): void {
    if (this.proc) return
    this.proc = spawn('python3', [SIDECAR_PATH], {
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
