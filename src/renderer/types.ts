export type JobState =
  | 'running'
  | 'waiting'       // waiting for a resource slot
  | 'paused'
  | 'error'
  | 'needs_review'
  | 'done'

export type Stage =
  | 'download'
  | 'extract'
  | 'review'
  | 'transcribe'
  | 'generate'

export interface Job {
  id: string
  url: string
  title: string
  state: JobState
  currentStage: Stage | null
  completedStages: Stage[]
  keyframes: string[]          // paths to extracted slide PNGs
  createdAt: number              // unix ms
  updatedAt: number
  errorMessage: string | null
  notesPath: string | null     // absolute path to notes.md, null until generated
  stagePct: number             // 0-100, progress within current stage
}

export type FilterTab = 'all' | 'active' | 'review' | 'paused' | 'error' | 'done'

// IPC event emitted by Python sidecar
export interface SidecarEvent {
  type: 'stage_start' | 'error' | 'done' | 'title' | 'notes_chunk' | 'progress'
  jobId: string
  stage?: Stage
  message?: string
  title?: string
  keyframes?: string[]       // populated on EXT done
  transcriptPath?: string | null  // populated on TRANSCRIBE done
  notesPath?: string         // populated on GEN done
  chunk?: string
  pct?: number
  detail?: string
}

// Commands sent TO the sidecar via stdin
export interface SidecarCommand {
  type: 'start' | 'pause' | 'delete' | 'fetch_title'
  jobId: string
  stage?: 'download' | 'extract' | 'transcribe' | 'generate'
  workDir?: string
  url?: string         // download only
  videoPath?: string   // extract only — passed explicitly, not read from checkpoint
  title?: string       // generate only
  keyframes?: string[] // generate only
  browserForCookies?: string  // download only — browser to read cookies from
}

export interface AppSettings {
  skipSlidesReview: boolean
  preferredAiBackend: 'auto' | 'claude-cli' | 'codex-cli' | 'anthropic' | 'openai' | 'openrouter'
  apiKeys: {
    anthropic?: string
    openai?: string
    openrouter?: string
  }
  exportDirectory: string
  maxParallelJobs: number | 'auto'
  quickExportFormat: 'md' | 'pdf'
  browserForCookies: 'chrome' | 'firefox'
}

export const DEFAULT_SETTINGS: AppSettings = {
  skipSlidesReview: false,
  preferredAiBackend: 'auto',
  apiKeys: {},
  exportDirectory: '',
  maxParallelJobs: 'auto',
  quickExportFormat: 'md',
  browserForCookies: 'chrome',
}
