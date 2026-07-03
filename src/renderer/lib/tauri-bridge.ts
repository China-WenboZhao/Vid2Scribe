import { invoke } from '@tauri-apps/api/core'
import { listen } from '@tauri-apps/api/event'
import { convertFileSrc } from '@tauri-apps/api/core'

declare global {
  interface Window {
    vid2scribe: typeof bridge
  }
}

const bridge = {
  getJobs: () => invoke('get_jobs'),
  addJob: (url: string) => invoke('add_job', { url }),
  addLocalVideo: () => invoke('add_local_video'),
  deleteJob: (id: string) => invoke('delete_job', { id }),
  pauseJob: (id: string) => invoke('pause_job', { id }),
  resumeJob: (id: string) => invoke('resume_job', { id }),

  getVideoPath: async (jobId: string) => {
    const path = await invoke<string>('get_video_path', { jobId })
    return convertFileSrc(path)
  },
  confirmSlides: (jobId: string, keyframes: string[]) =>
    invoke('confirm_slides', { jobId, keyframes }),
  captureFrame: (jobId: string, timestampSec: number) =>
    invoke<string>('capture_frame', { jobId, timestampSec }),

  readNotes: (jobId: string) => invoke<string>('read_notes', { jobId }),
  saveNotes: (jobId: string, content: string) => invoke('save_notes', { jobId, content }),
  generateNotes: (jobId: string) => invoke('generate_notes', { jobId }),
  exportMd: (notesPath: string, defaultName: string) =>
    invoke('export_md', { notesPath, defaultName }),
  exportPdf: (jobId: string, title: string) =>
    invoke('export_pdf', { jobId, title }),
  exportBulk: (jobIds: string[], targetDir: string) =>
    invoke('export_bulk', { jobIds, targetDir }),

  readSettings: () => invoke('read_settings'),
  writeSettings: (settings: unknown) => invoke('write_settings', { settingsVal: settings }),

  openDirectoryDialog: () => invoke<string | null>('open_directory_dialog'),
  openExternal: (url: string) => invoke('open_external', { url }),

  checkModelsReady: () => invoke<{ ready: boolean; onnx: boolean; whisper: boolean }>('check_models_ready'),
  downloadModels: () => invoke('download_models'),
  getModelsDir: () => invoke<string>('get_models_dir'),

  onJobEvent: (cb: (event: unknown) => void) => {
    const unlisten = listen('job-event', async (e) => {
      const event = e.payload as { type?: string }
      // Process state-changing events server-side, then notify frontend
      if (event.type && ['stage_start', 'done', 'error', 'title'].includes(event.type)) {
        await invoke('process_event', { event: e.payload }).catch(err => {
          console.error('[process_event]', err)
        })
      }
      cb(e.payload)
    })
    return () => { unlisten.then(f => f()) }
  },
}

window.vid2scribe = bridge
