import '@testing-library/jest-dom'
import { render, screen, fireEvent } from '@testing-library/react'
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { JobRow } from '../../src/renderer/components/ListPanel/JobRow'
import { useJobsStore } from '../../src/renderer/store/jobs'
import type { Job } from '../../src/renderer/types'

const makeJob = (overrides: Partial<Job> = {}): Job => ({
  id: 'job-1', url: 'https://youtube.com/watch?v=abc', title: 'CS229 Lec 1',
  state: 'running', currentStage: 'extract', completedStages: ['download'],
  keyframes: [],
  createdAt: Date.now(), updatedAt: Date.now(), errorMessage: null, notesPath: null, stagePct: 0,
  ...overrides,
})

beforeEach(() => {
  useJobsStore.setState({ jobs: [], selectedJobId: null })
  vi.stubGlobal('vid2scribe', {
    pauseJob: vi.fn().mockResolvedValue(undefined),
    resumeJob: vi.fn().mockResolvedValue(undefined),
    deleteJob: vi.fn().mockResolvedValue(undefined),
    getJobs: vi.fn().mockResolvedValue([]),
    openExternal: vi.fn(),
    exportPdf: vi.fn().mockResolvedValue(null),
    exportBulk: vi.fn().mockResolvedValue([]),
    openDirectoryDialog: vi.fn().mockResolvedValue(null),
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

  it('shows pipeline bar for waiting job', () => {
    render(<JobRow job={makeJob({ state: 'waiting', currentStage: 'download' })} bulkMode={false} checked={false} onCheck={vi.fn()} />)
    expect(screen.getByTestId('pipeline-bar')).toBeInTheDocument()
  })

  it('shows done status for done job', () => {
    render(<JobRow job={makeJob({ state: 'done', currentStage: null })} bulkMode={false} checked={false} onCheck={vi.fn()} />)
    expect(screen.getByText(/Done/)).toBeInTheDocument()
  })

  it('clicking the pipeline bar selects the job', () => {
    render(<JobRow job={makeJob()} bulkMode={false} checked={false} onCheck={vi.fn()} />)
    fireEvent.click(screen.getByTestId('pipeline-bar'))
    expect(useJobsStore.getState().selectedJobId).toBe('job-1')
  })

  it('shows review status for needs_review job', () => {
    render(<JobRow job={makeJob({ state: 'needs_review', currentStage: null })} bulkMode={false} checked={false} onCheck={vi.fn()} />)
    expect(screen.getByText(/Review slides/)).toBeInTheDocument()
  })

  it('shows pause quick action for running job at generate stage', () => {
    render(<JobRow job={makeJob({ state: 'running', currentStage: 'generate' })} bulkMode={true} checked={false} onCheck={vi.fn()} />)
    expect(screen.getByText('⏸')).toBeInTheDocument()
  })

  it('shows "Waiting Resource · DL" for waiting job at download stage', () => {
    render(<JobRow job={makeJob({ state: 'waiting', currentStage: 'download' })} bulkMode={false} checked={false} onCheck={vi.fn()} />)
    expect(screen.getByText(/Waiting Resource · DL/)).toBeInTheDocument()
  })

  it('shows "Waiting Resource · EXT" for waiting job at extract stage', () => {
    render(<JobRow job={makeJob({ state: 'waiting', currentStage: 'extract' })} bulkMode={false} checked={false} onCheck={vi.fn()} />)
    expect(screen.getByText(/Waiting Resource · EXT/)).toBeInTheDocument()
  })

  it('shows "Waiting Resource · GEN" for waiting job at generate stage', () => {
    render(<JobRow job={makeJob({ state: 'waiting', currentStage: 'generate' })} bulkMode={false} checked={false} onCheck={vi.fn()} />)
    expect(screen.getByText(/Waiting Resource · GEN/)).toBeInTheDocument()
  })

  it('shows pause quick action for waiting job (bulkMode)', () => {
    render(<JobRow job={makeJob({ state: 'waiting', currentStage: 'download' })} bulkMode={true} checked={false} onCheck={vi.fn()} />)
    expect(screen.getByText('⏸')).toBeInTheDocument()
  })

  it('shows error status for error job', () => {
    render(<JobRow job={makeJob({ state: 'error', currentStage: 'extract', errorMessage: 'ffmpeg failed' })} bulkMode={false} checked={false} onCheck={vi.fn()} />)
    expect(screen.getByText(/⚠ Error/)).toBeInTheDocument()
  })

  it('shows pipeline bar for error job', () => {
    render(<JobRow job={makeJob({ state: 'error', currentStage: 'extract' })} bulkMode={false} checked={false} onCheck={vi.fn()} />)
    expect(screen.getByTestId('pipeline-bar')).toBeInTheDocument()
  })

  it('shows Retry quick action for error job (bulkMode)', () => {
    render(<JobRow job={makeJob({ state: 'error', currentStage: 'extract', errorMessage: 'oops' })} bulkMode={true} checked={false} onCheck={vi.fn()} />)
    expect(screen.getByText('↺')).toBeInTheDocument()
  })
})
