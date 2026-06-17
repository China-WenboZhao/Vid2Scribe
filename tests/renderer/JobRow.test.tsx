import { render, screen, fireEvent } from '@testing-library/react'
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { JobRow } from '../../src/renderer/components/ListPanel/JobRow'
import { useJobsStore } from '../../src/renderer/store/jobs'
import type { Job } from '../../src/renderer/types'

const makeJob = (overrides: Partial<Job> = {}): Job => ({
  id: 'job-1', url: 'https://youtube.com/watch?v=abc', title: 'CS229 Lec 1',
  state: 'running', currentStage: 'extract', completedStages: ['download', 'preprocess'],
  keyframes: [],
  queuePosition: null, createdAt: Date.now(), updatedAt: Date.now(), errorMessage: null, notesPath: null, stagePct: 0,
  ...overrides,
})

beforeEach(() => {
  useJobsStore.setState({ jobs: [], selectedJobId: null })
  vi.stubGlobal('vid2scribe', {
    pauseJob: vi.fn(), resumeJob: vi.fn(), deleteJob: vi.fn(), moveToTop: vi.fn(),
    getJobs: vi.fn().mockResolvedValue([]),
    openExternal: vi.fn(),
  })
})

describe('JobRow', () => {
  it('renders job title', () => {
    render(<JobRow job={makeJob()} bulkMode={false} checked={false} onCheck={vi.fn()} />)
    expect(screen.getByText('CS229 Lec 1')).toBeInTheDocument()
  })

  it('shows pipeline bar for running job', () => {
    render(<JobRow job={makeJob()} bulkMode={false} checked={false} onCheck={vi.fn()} />)
    expect(screen.getByTestId('pipeline-bar')).toBeInTheDocument()
  })

  it('shows queue position for queued job', () => {
    render(<JobRow job={makeJob({ state: 'queued', queuePosition: 2, currentStage: null })} bulkMode={false} checked={false} onCheck={vi.fn()} />)
    expect(screen.getByText(/#2/)).toBeInTheDocument()
  })

  it('shows done status for done job', () => {
    render(<JobRow job={makeJob({ state: 'done', currentStage: null })} bulkMode={false} checked={false} onCheck={vi.fn()} />)
    expect(screen.getByText(/Done/)).toBeInTheDocument()
  })

  it('clicking selects the job', () => {
    render(<JobRow job={makeJob()} bulkMode={false} checked={false} onCheck={vi.fn()} />)
    fireEvent.click(screen.getByText('CS229 Lec 1'))
    expect(useJobsStore.getState().selectedJobId).toBe('job-1')
  })

  it('shows review status for needs_review job', () => {
    render(<JobRow job={makeJob({ state: 'needs_review', currentStage: null })} bulkMode={false} checked={false} onCheck={vi.fn()} />)
    expect(screen.getByText(/Review slides/)).toBeInTheDocument()
  })

  it('shows link icon on hover and opens url when clicked', async () => {
    const { container } = render(
      <JobRow job={makeJob()} bulkMode={false} checked={false} onCheck={vi.fn()} />
    )
    fireEvent.mouseEnter(container.firstChild as Element)
    const link = screen.getByRole('button', { name: /open.*url|link|↗/i })
    fireEvent.click(link)
    expect(window.vid2scribe.openExternal).toHaveBeenCalledWith('https://youtube.com/watch?v=abc')
  })

  it('link icon is not visible when not hovering', () => {
    render(<JobRow job={makeJob()} bulkMode={false} checked={false} onCheck={vi.fn()} />)
    const links = screen.queryAllByRole('button', { name: /open.*url|link|↗/i })
    // Either absent or hidden via opacity/visibility
    links.forEach(l => {
      const style = window.getComputedStyle(l)
      expect(style.opacity === '0' || !document.body.contains(l) || l.getAttribute('aria-hidden') === 'true').toBe(true)
    })
  })
})
