import { create } from 'zustand'
import type { Job, FilterTab } from '../types'

interface JobsStore {
  jobs: Job[]
  selectedJobId: string | null
  activeFilter: FilterTab

  setJobs: (jobs: Job[]) => void
  upsertJob: (job: Job) => void
  removeJob: (id: string) => void
  setSelectedJobId: (id: string | null) => void
  setActiveFilter: (tab: FilterTab) => void
  filteredJobs: (tab: FilterTab) => Job[]
}

export const useJobsStore = create<JobsStore>((set, get) => ({
  jobs: [],
  selectedJobId: null,
  activeFilter: 'all',

  setJobs: (jobs) => set({ jobs }),

  upsertJob: (job) => set((s) => {
    const idx = s.jobs.findIndex(j => j.id === job.id)
    if (idx === -1) return { jobs: [job, ...s.jobs] }
    const next = [...s.jobs]
    next[idx] = job
    return { jobs: next }
  }),

  removeJob: (id) => set((s) => ({ jobs: s.jobs.filter(j => j.id !== id) })),

  setSelectedJobId: (id) => set({ selectedJobId: id }),
  setActiveFilter: (tab) => set({ activeFilter: tab }),

  filteredJobs: (tab) => {
    const { jobs } = get()
    switch (tab) {
      case 'active':  return jobs.filter(j => ['running', 'waiting'].includes(j.state))
      case 'review':  return jobs.filter(j => j.state === 'needs_review')
      case 'paused':  return jobs.filter(j => j.state === 'paused')
      case 'error':   return jobs.filter(j => j.state === 'error')
      case 'done':    return jobs.filter(j => j.state === 'done')
      default:        return jobs
    }
  },
}))
