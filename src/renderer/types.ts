export type JobState =
  | 'queued'
  | 'running'
  | 'paused'
  | 'needs_review'
  | 'generating'
  | 'done'

export type Stage =
  | 'download'
  | 'preprocess'
  | 'extract'
  | 'review'
  | 'generate'

export interface Job {
  id: string
  url: string
  title: string
  state: JobState
  currentStage: Stage | null
  completedStages: Stage[]
  keyframes: string[]          // paths to extracted slide PNGs
  queuePosition: number | null   // null unless state === 'queued'
  createdAt: number              // unix ms
  updatedAt: number
  errorMessage: string | null
  notesPath: string | null     // absolute path to notes.md, null until generated
  stagePct: number             // 0-100, progress within current stage
}

export type FilterTab = 'all' | 'active' | 'queued' | 'done'

// IPC event emitted by Python sidecar
export interface SidecarEvent {
  type: 'stage_start' | 'error' | 'done' | 'title' | 'notes_chunk' | 'notes_done' | 'progress'
  jobId: string
  stage?: Stage
  message?: string
  title?: string
  keyframes?: string[]
  chunk?: string
  notesPath?: string
  pct?: number
  detail?: string
}

// Commands sent TO the sidecar via stdin
export interface SidecarCommand {
  type: 'start' | 'pause' | 'resume' | 'cancel' | 'generate_notes'
  jobId: string
  url?: string
  workDir?: string
  title?: string
  keyframes?: string[]
}

export interface AppSettings {
  skipSlidesReview: boolean
  preferredAiBackend: 'auto' | 'claude-cli' | 'anthropic' | 'openai' | 'openrouter'
  apiKeys: {
    anthropic?: string
    openai?: string
    openrouter?: string
  }
  exportDirectory: string
  maxParallelJobs: number | 'auto'
  quickExportFormat: 'md' | 'pdf'
}

export const DEFAULT_SETTINGS: AppSettings = {
  skipSlidesReview: false,
  preferredAiBackend: 'auto',
  apiKeys: {},
  exportDirectory: '',
  maxParallelJobs: 'auto',
  quickExportFormat: 'md',
}
