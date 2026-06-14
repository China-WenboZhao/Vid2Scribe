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
}

export type FilterTab = 'all' | 'active' | 'queued' | 'done'

// IPC event emitted by Python sidecar
export interface SidecarEvent {
  type: 'stage_start' | 'error' | 'done' | 'title' | 'notes_chunk' | 'notes_done'
  jobId: string
  stage?: Stage
  message?: string
  title?: string
  keyframes?: string[]
  chunk?: string
  notesPath?: string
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
