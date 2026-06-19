import { describe, it, expect, beforeEach } from 'vitest'
import { renderHook, act } from '@testing-library/react'
import { useJobsStore } from '../../src/renderer/store/jobs'
import type { Job } from '../../src/renderer/types'

const makeJob = (overrides: Partial<Job> = {}): Job => ({
  id: 'test-id',
  url: 'https://youtube.com/watch?v=test',
  title: 'Test Job',
  state: 'running',
  currentStage: null,
  completedStages: [],
  keyframes: [],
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
    act(() => result.current.upsertJob(makeJob({ id: 'a', state: 'paused' })))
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

  it('filteredJobs returns active jobs including waiting for active tab', () => {
    const { result } = renderHook(() => useJobsStore())
    act(() => {
      result.current.setJobs([
        makeJob({ id: 'a', state: 'running' }),
        makeJob({ id: 'b', state: 'waiting' }),
        makeJob({ id: 'c', state: 'done' }),
        makeJob({ id: 'd', state: 'needs_review' }),
        makeJob({ id: 'e', state: 'paused' }),
      ])
    })
    const active = result.current.filteredJobs('active')
    expect(active.map(j => j.id).sort()).toEqual(['a', 'b', 'd', 'e'])
  })

  it('filteredJobs does not include waiting in done tab', () => {
    const { result } = renderHook(() => useJobsStore())
    act(() => {
      result.current.setJobs([
        makeJob({ id: 'a', state: 'waiting' }),
        makeJob({ id: 'b', state: 'done' }),
      ])
    })
    expect(result.current.filteredJobs('done').map(j => j.id)).toEqual(['b'])
  })

  it('filteredJobs returns done jobs for done tab', () => {
    const { result } = renderHook(() => useJobsStore())
    act(() => {
      result.current.setJobs([
        makeJob({ id: 'a', state: 'running' }),
        makeJob({ id: 'b', state: 'done' }),
      ])
    })
    expect(result.current.filteredJobs('done').map(j => j.id)).toEqual(['b'])
  })
})
