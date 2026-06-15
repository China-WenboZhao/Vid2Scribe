import { describe, it, expect, beforeEach } from 'vitest'
import { renderHook, act } from '@testing-library/react'
import { useJobsStore } from '../../src/renderer/store/jobs'
import type { Job } from '../../src/renderer/types'

const makeJob = (overrides: Partial<Job> = {}): Job => ({
  id: 'test-id',
  url: 'https://youtube.com/watch?v=test',
  title: 'Test Job',
  state: 'queued',
  currentStage: null,
  completedStages: [],
  keyframes: [],
  queuePosition: 1,
  createdAt: Date.now(),
  updatedAt: Date.now(),
  errorMessage: null,
  notesPath: null,
  stagePct: 0,
  ...overrides,
})

describe('useJobsStore', () => {
  beforeEach(() => {
    useJobsStore.setState({ jobs: [] })
  })

  it('starts with empty jobs', () => {
    const { result } = renderHook(() => useJobsStore())
    expect(result.current.jobs).toEqual([])
  })

  it('setJobs replaces the list', () => {
    const { result } = renderHook(() => useJobsStore())
    act(() => result.current.setJobs([makeJob()]))
    expect(result.current.jobs).toHaveLength(1)
  })

  it('upsertJob adds a new job', () => {
    const { result } = renderHook(() => useJobsStore())
    act(() => result.current.upsertJob(makeJob({ id: 'a' })))
    expect(result.current.jobs).toHaveLength(1)
  })

  it('upsertJob updates an existing job', () => {
    const { result } = renderHook(() => useJobsStore())
    act(() => result.current.upsertJob(makeJob({ id: 'a', state: 'queued' })))
    act(() => result.current.upsertJob(makeJob({ id: 'a', state: 'running' })))
    expect(result.current.jobs).toHaveLength(1)
    expect(result.current.jobs[0].state).toBe('running')
  })

  it('removeJob deletes by id', () => {
    const { result } = renderHook(() => useJobsStore())
    act(() => result.current.upsertJob(makeJob({ id: 'a' })))
    act(() => result.current.removeJob('a'))
    expect(result.current.jobs).toHaveLength(0)
  })

  it('filteredJobs returns only active jobs for active tab', () => {
    const { result } = renderHook(() => useJobsStore())
    act(() => {
      result.current.setJobs([
        makeJob({ id: 'a', state: 'running' }),
        makeJob({ id: 'b', state: 'queued' }),
        makeJob({ id: 'c', state: 'done' }),
        makeJob({ id: 'd', state: 'needs_review' }),
        makeJob({ id: 'e', state: 'paused' }),
        makeJob({ id: 'f', state: 'generating' }),
      ])
    })
    const active = result.current.filteredJobs('active')
    expect(active.map(j => j.id).sort()).toEqual(['a', 'd', 'e', 'f'])
  })

  it('filteredJobs returns queued jobs for queued tab', () => {
    const { result } = renderHook(() => useJobsStore())
    act(() => {
      result.current.setJobs([
        makeJob({ id: 'a', state: 'running' }),
        makeJob({ id: 'b', state: 'queued' }),
      ])
    })
    expect(result.current.filteredJobs('queued').map(j => j.id)).toEqual(['b'])
  })
})
