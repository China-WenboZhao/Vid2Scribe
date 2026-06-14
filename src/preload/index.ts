import { contextBridge, ipcRenderer } from 'electron'
import type { Job, SidecarEvent } from '../renderer/types'

contextBridge.exposeInMainWorld('vid2scribe', {
  // Job management
  getJobs: (): Promise<Job[]> => ipcRenderer.invoke('jobs:getAll'),
  addJob: (url: string): Promise<Job> => ipcRenderer.invoke('jobs:add', url),
  deleteJob: (id: string): Promise<void> => ipcRenderer.invoke('jobs:delete', id),
  pauseJob: (id: string): Promise<void> => ipcRenderer.invoke('jobs:pause', id),
  resumeJob: (id: string): Promise<void> => ipcRenderer.invoke('jobs:resume', id),
  moveToTop: (id: string): Promise<void> => ipcRenderer.invoke('jobs:moveToTop', id),

  // Subscribe to sidecar events from main process
  onJobEvent: (cb: (event: SidecarEvent) => void) => {
    const listener = (_e: Electron.IpcRendererEvent, event: SidecarEvent) => cb(event)
    ipcRenderer.on('job:event', listener)
    return () => ipcRenderer.removeListener('job:event', listener)
  },

  // Slides review
  getVideoPath: (jobId: string): Promise<string | null> =>
    ipcRenderer.invoke('slides:getVideoPath', jobId),
  confirmSlides: (jobId: string, keyframes: string[]): Promise<Job> =>
    ipcRenderer.invoke('slides:confirm', jobId, keyframes),
  captureFrame: (jobId: string, timestampSec: number): Promise<string> =>
    ipcRenderer.invoke('slides:captureFrame', jobId, timestampSec),

  // Notes generation
  generateNotes: (jobId: string): Promise<void> =>
    ipcRenderer.invoke('notes:generate', jobId),
})
