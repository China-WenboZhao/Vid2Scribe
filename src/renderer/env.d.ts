import type { Job, SidecarEvent } from './types'

declare global {
  interface Window {
    vid2scribe: {
      getJobs: () => Promise<Job[]>
      addJob: (url: string) => Promise<Job>
      deleteJob: (id: string) => Promise<void>
      pauseJob: (id: string) => Promise<void>
      resumeJob: (id: string) => Promise<void>
      moveToTop: (id: string) => Promise<void>
      onJobEvent: (cb: (event: SidecarEvent) => void) => () => void
      // Slides review
      getVideoPath: (jobId: string) => Promise<string | null>
      confirmSlides: (jobId: string, keyframes: string[]) => Promise<Job>
      captureFrame: (jobId: string, timestampSec: number) => Promise<string>
      generateNotes: (jobId: string) => Promise<void>
      // Notes editor
      readNotes: (notesPath: string) => Promise<string>
      saveNotes: (notesPath: string, content: string) => Promise<void>
      exportMd: (notesPath: string, defaultName: string) => Promise<string | null>
      exportPdf: (jobId: string, title: string) => Promise<string | null>
      exportBulk: (jobIds: string[], targetDir: string) => Promise<{ jobId: string; path: string }[]>
      openDirectoryDialog: () => Promise<string | null>
    }
  }
}
