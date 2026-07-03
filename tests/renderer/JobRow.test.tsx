import '@testing-library/jest-dom'
import { render, screen, fireEvent, act, waitFor } from '@testing-library/react'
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
    openDirectoryDialog: vi.fn().mockResolvedValue('/tmp/exports'),
  })
})

import { useSettingsStore } from '../../src/renderer/store/settings'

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

  it('shows resume quick action for paused job (bulkMode)', () => {
    render(<JobRow job={makeJob({ state: 'paused', currentStage: 'extract' })} bulkMode={true} checked={false} onCheck={vi.fn()} />)
    expect(screen.getByText('▶')).toBeInTheDocument()
  })

  it('calls pauseJob when pause action clicked for running job', async () => {
    render(<JobRow job={makeJob({ state: 'running', currentStage: 'extract' })} bulkMode={true} checked={false} onCheck={vi.fn()} />)
    await act(async () => {
      fireEvent.click(screen.getByText('⏸'))
    })
    expect(window.vid2scribe.pauseJob).toHaveBeenCalledWith('job-1')
  })

  it('calls resumeJob when resume action clicked for paused job', async () => {
    render(<JobRow job={makeJob({ state: 'paused', currentStage: 'extract' })} bulkMode={true} checked={false} onCheck={vi.fn()} />)
    await act(async () => {
      fireEvent.click(screen.getByText('▶'))
    })
    expect(window.vid2scribe.resumeJob).toHaveBeenCalledWith('job-1')
  })

  it('shows export quick action for done job (bulkMode)', () => {
    render(<JobRow job={makeJob({ state: 'done', currentStage: null })} bulkMode={true} checked={false} onCheck={vi.fn()} />)
    expect(screen.getByText('⬇ Export')).toBeInTheDocument()
  })

  it('calls exportPdf when export clicked for done job with pdf format', async () => {
    useSettingsStore.setState({ settings: { ...useSettingsStore.getState().settings, quickExportFormat: 'pdf' } })
    render(<JobRow job={makeJob({ state: 'done', currentStage: null, title: 'My Video' })} bulkMode={true} checked={false} onCheck={vi.fn()} />)
    await act(async () => {
      fireEvent.click(screen.getByText('⬇ Export'))
    })
    expect(window.vid2scribe.exportPdf).toHaveBeenCalledWith('job-1', 'My Video')
  })

  it('calls exportBulk when export clicked for done job with md format', async () => {
    useSettingsStore.setState({ settings: { ...useSettingsStore.getState().settings, quickExportFormat: 'md', exportDirectory: '/tmp/out' } })
    render(<JobRow job={makeJob({ state: 'done', currentStage: null })} bulkMode={true} checked={false} onCheck={vi.fn()} />)
    await act(async () => {
      fireEvent.click(screen.getByText('⬇ Export'))
    })
    expect(window.vid2scribe.exportBulk).toHaveBeenCalledWith(['job-1'], '/tmp/out')
  })

  it('clicking the row selects the job', () => {
    const { container } = render(<JobRow job={makeJob({ id: 'job-42' })} bulkMode={false} checked={false} onCheck={vi.fn()} />)
    // Click the outer row div
    fireEvent.click(container.firstChild as HTMLElement)
    expect(useJobsStore.getState().selectedJobId).toBe('job-42')
  })

  it('checkbox toggling calls onCheck', () => {
    const onCheck = vi.fn()
    const { container } = render(<JobRow job={makeJob({ id: 'job-5' })} bulkMode={true} checked={false} onCheck={onCheck} />)
    // The checkbox is a div with checkmark styling - find it by its visual appearance in bulkMode
    // In bulkMode, the checkbox div has width=16
    const checkboxes = container.querySelectorAll('div[style*="width"]')
    // Find the checkbox (16px wide, 16px height, with border)
    let checkbox: Element | null = null
    checkboxes.forEach(el => {
      const style = (el as HTMLElement).style
      if (style.width === '16px' && style.height === '16px') {
        checkbox = el
      }
    })
    expect(checkbox).not.toBeNull()
    fireEvent.click(checkbox!)
    expect(onCheck).toHaveBeenCalledWith('job-5', true)
  })

  it('checkbox toggling unchecks when already checked', () => {
    const onCheck = vi.fn()
    const { container } = render(<JobRow job={makeJob({ id: 'job-5' })} bulkMode={true} checked={true} onCheck={onCheck} />)
    const checkboxes = container.querySelectorAll('div[style*="width"]')
    let checkbox: Element | null = null
    checkboxes.forEach(el => {
      const style = (el as HTMLElement).style
      if (style.width === '16px' && style.height === '16px') {
        checkbox = el
      }
    })
    expect(checkbox).not.toBeNull()
    fireEvent.click(checkbox!)
    expect(onCheck).toHaveBeenCalledWith('job-5', false)
  })

  it('mouseLeave on row resets hovered state (hides quick action)', () => {
    const { container } = render(<JobRow job={makeJob({ state: 'running' })} bulkMode={false} checked={false} onCheck={vi.fn()} />)
    const row = container.firstChild as HTMLElement
    fireEvent.mouseEnter(row)
    // Quick action should be visible on hover
    expect(screen.getByText('⏸')).toBeInTheDocument()
    fireEvent.mouseLeave(row)
    // Quick action should be hidden after mouse leave
    expect(screen.queryByText('⏸')).not.toBeInTheDocument()
  })

  it('title link click calls openExternal for non-file:// URLs', () => {
    render(<JobRow job={makeJob({ url: 'https://youtube.com/watch?v=abc' })} bulkMode={false} checked={false} onCheck={vi.fn()} />)
    const titleElement = screen.getByText('CS229 Lec 1')
    fireEvent.click(titleElement)
    expect(window.vid2scribe.openExternal).toHaveBeenCalledWith('https://youtube.com/watch?v=abc')
  })

  it('title link hover underlines for non-file:// URLs', () => {
    render(<JobRow job={makeJob({ url: 'https://youtube.com/watch?v=abc' })} bulkMode={false} checked={false} onCheck={vi.fn()} />)
    const titleElement = screen.getByText('CS229 Lec 1')
    fireEvent.mouseEnter(titleElement)
    expect(titleElement.style.textDecoration).toBe('underline')
    fireEvent.mouseLeave(titleElement)
    expect(titleElement.style.textDecoration).toBe('none')
  })

  it('title link does not call openExternal for file:// URLs', () => {
    render(<JobRow job={makeJob({ url: 'file:///path/to/video.mp4' })} bulkMode={false} checked={false} onCheck={vi.fn()} />)
    const titleElement = screen.getByText('CS229 Lec 1')
    fireEvent.click(titleElement)
    expect(window.vid2scribe.openExternal).not.toHaveBeenCalled()
  })

  it('shows Local badge for file:// URLs', () => {
    render(<JobRow job={makeJob({ url: 'file:///path/to/video.mp4' })} bulkMode={false} checked={false} onCheck={vi.fn()} />)
    expect(screen.getByText('Local')).toBeInTheDocument()
  })

  it('calls resumeJob when retry action clicked for error job', async () => {
    render(<JobRow job={makeJob({ state: 'error', currentStage: 'extract', errorMessage: 'oops' })} bulkMode={true} checked={false} onCheck={vi.fn()} />)
    await act(async () => {
      fireEvent.click(screen.getByText('↺'))
    })
    expect(window.vid2scribe.resumeJob).toHaveBeenCalledWith('job-1')
  })

  it('needs_review quick action selects the job', async () => {
    render(<JobRow job={makeJob({ id: 'job-review', state: 'needs_review', currentStage: null })} bulkMode={true} checked={false} onCheck={vi.fn()} />)
    await act(async () => {
      fireEvent.click(screen.getByText('Review →'))
    })
    expect(useJobsStore.getState().selectedJobId).toBe('job-review')
  })

  it('export md fallback prompts for directory when no exportDirectory', async () => {
    useSettingsStore.setState({ settings: { ...useSettingsStore.getState().settings, quickExportFormat: 'md', exportDirectory: '' } })
    render(<JobRow job={makeJob({ state: 'done', currentStage: null })} bulkMode={true} checked={false} onCheck={vi.fn()} />)
    await act(async () => {
      fireEvent.click(screen.getByText('⬇ Export'))
    })
    expect(window.vid2scribe.openDirectoryDialog).toHaveBeenCalled()
    expect(window.vid2scribe.exportBulk).toHaveBeenCalledWith(['job-1'], '/tmp/exports')
  })
})
