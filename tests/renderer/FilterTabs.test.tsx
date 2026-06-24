import { render, screen, fireEvent } from '@testing-library/react'
import { describe, it, expect, beforeEach } from 'vitest'
import { FilterTabs } from '../../src/renderer/components/ListPanel/FilterTabs'
import { useJobsStore } from '../../src/renderer/store/jobs'
import type { Job } from '../../src/renderer/types'

const makeJob = (state: Job['state']): Job => ({
  id: Math.random().toString(),
  url: 'https://a.com', title: 'Test',
  state, currentStage: null, completedStages: [], keyframes: [],
  createdAt: Date.now(), updatedAt: Date.now(), errorMessage: null, notesPath: null, stagePct: 0,
})

beforeEach(() => {
  useJobsStore.setState({
    jobs: [
      makeJob('running'), makeJob('paused'),
      makeJob('done'), makeJob('needs_review'),
      makeJob('error'),
    ],
    activeFilter: 'all',
  })
})

describe('FilterTabs', () => {
  it('renders all 6 tabs', () => {
    render(<FilterTabs />)
    expect(screen.getByText(/All/)).toBeInTheDocument()
    expect(screen.getByText(/Active/)).toBeInTheDocument()
    expect(screen.getByText(/Review/)).toBeInTheDocument()
    expect(screen.getByText(/Paused/)).toBeInTheDocument()
    expect(screen.getByText(/Errors/)).toBeInTheDocument()
    expect(screen.getByText(/Done/)).toBeInTheDocument()
  })

  it('shows correct count badges', () => {
    render(<FilterTabs />)
    // All=5, Active=running=1, Review=needs_review=1, Paused=1, Errors=1, Done=1
    expect(screen.getByText('5')).toBeInTheDocument()
    const ones = screen.getAllByText('1')
    expect(ones).toHaveLength(5)
  })

  it('clicking a tab updates the active filter', () => {
    render(<FilterTabs />)
    fireEvent.click(screen.getByText(/Active/))
    expect(useJobsStore.getState().activeFilter).toBe('active')
  })

  it('clicking Errors tab updates the active filter', () => {
    render(<FilterTabs />)
    fireEvent.click(screen.getByText(/Errors/))
    expect(useJobsStore.getState().activeFilter).toBe('error')
  })
})
