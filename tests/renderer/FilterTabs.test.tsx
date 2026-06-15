import { render, screen, fireEvent } from '@testing-library/react'
import { describe, it, expect, beforeEach } from 'vitest'
import { FilterTabs } from '../../src/renderer/components/ListPanel/FilterTabs'
import { useJobsStore } from '../../src/renderer/store/jobs'
import type { Job } from '../../src/renderer/types'

const makeJob = (state: Job['state']): Job => ({
  id: Math.random().toString(),
  url: 'https://a.com', title: 'Test',
  state, currentStage: null, completedStages: [], keyframes: [],
  queuePosition: null, createdAt: Date.now(), updatedAt: Date.now(), errorMessage: null, notesPath: null, stagePct: 0,
})

beforeEach(() => {
  useJobsStore.setState({
    jobs: [
      makeJob('running'), makeJob('paused'), makeJob('queued'),
      makeJob('done'), makeJob('needs_review'),
    ],
    activeFilter: 'all',
  })
})

describe('FilterTabs', () => {
  it('renders all 4 tabs', () => {
    render(<FilterTabs />)
    expect(screen.getByText(/All/)).toBeInTheDocument()
    expect(screen.getByText(/Active/)).toBeInTheDocument()
    expect(screen.getByText(/Queued/)).toBeInTheDocument()
    expect(screen.getByText(/Done/)).toBeInTheDocument()
  })

  it('shows correct count badges', () => {
    render(<FilterTabs />)
    // All = 5, Active = running+paused+needs_review = 3, Queued = 1, Done = 1
    expect(screen.getByText('5')).toBeInTheDocument()
    expect(screen.getByText('3')).toBeInTheDocument()
    // Both Queued and Done have count 1, so two badges show '1'
    expect(screen.getAllByText('1').length).toBeGreaterThanOrEqual(1)
  })

  it('clicking a tab updates the active filter', () => {
    render(<FilterTabs />)
    fireEvent.click(screen.getByText(/Queued/))
    expect(useJobsStore.getState().activeFilter).toBe('queued')
  })
})
