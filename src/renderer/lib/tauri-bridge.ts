import { invoke } from '@tauri-apps/api/core'
import { listen } from '@tauri-apps/api/event'
import { convertFileSrc } from '@tauri-apps/api/core'
import type { Job, AppSettings } from '../types'

declare global {
  interface Window {
    vid2scribe: typeof bridge
  }
}

const bridge = {
  getJobs: () => invoke<Job[]>('get_jobs'),
  addJob: (url: string) => invoke<Job>('add_job', { url }),
  addLocalVideo: () => invoke<Job | null>('add_local_video'),
  deleteJob: (id: string) => invoke<void>('delete_job', { id }),
  pauseJob: (id: string) => invoke<void>('pause_job', { id }),
  resumeJob: (id: string) => invoke<void>('resume_job', { id }),

  getVideoPath: async (jobId: string) => {
    const path = await invoke<string>('get_video_path', { jobId })
    return convertFileSrc(path)
  },
  confirmSlides: (jobId: string, keyframes: string[]) =>
    invoke<void>('confirm_slides', { jobId, keyframes }),
  captureFrame: (jobId: string, timestampSec: number) =>
    invoke<string>('capture_frame', { jobId, timestampSec }),

  getWorkDir: (jobId: string) => invoke<string>('get_work_dir', { jobId }),
  readNotes: (jobId: string) => invoke<string>('read_notes', { jobId }),
  saveNotes: (jobId: string, content: string) => invoke<void>('save_notes', { jobId, content }),
  exportMd: (notesPath: string, defaultName: string) =>
    invoke<void>('export_md', { notesPath, defaultName }),
  exportPdf: (jobId: string, title: string) =>
    invoke<void>('export_pdf', { jobId, title }),
  exportBulk: (jobIds: string[], targetDir: string) =>
    invoke<void>('export_bulk', { jobIds, targetDir }),

  readSettings: () => invoke<AppSettings>('read_settings'),
  writeSettings: (settings: unknown) => invoke('write_settings', { settingsVal: settings }),

  openDirectoryDialog: () => invoke<string | null>('open_directory_dialog'),
  openExternal: (url: string) => invoke('open_external', { url }),

  checkModelsReady: () => invoke<{ ready: boolean; onnx: boolean; whisper: boolean }>('check_models_ready'),
  downloadModels: () => invoke('download_models'),
  getModelsDir: () => invoke<string>('get_models_dir'),

  checkYtdlpUpdate: () => invoke<void>('check_ytdlp_update'),
  installYtdlpUpdate: (version: string) => invoke<void>('install_ytdlp_update', { version }),

  onJobEvent: (cb: (event: unknown) => void) => {
    const unlisten = listen('job-event', (e) => {
      cb(e.payload)
    })
    return () => { unlisten.then(f => f()) }
  },

  onJobsChanged: (cb: () => void) => {
    const unlisten = listen('jobs-changed', () => {
      cb()
    })
    return () => { unlisten.then(f => f()) }
  },
}

window.vid2scribe = bridge
