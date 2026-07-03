import { render, screen, fireEvent, act, waitFor } from '@testing-library/react'
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { ListPanel } from '../../src/renderer/components/ListPanel/ListPanel'
import { useJobsStore } from '../../src/renderer/store/jobs'
import { useSettingsStore } from '../../src/renderer/store/settings'
import { DEFAULT_SETTINGS } from '../../src/renderer/types'
import type { Job } from '../../src/renderer/types'

const makeJob = (overrides: Partial<Job> = {}): Job => ({
  id: `job-${Math.random()}`, url: 'https://youtube.com/watch?v=abc', title: 'Test Video',
  state: 'running', currentStage: 'extract', completedStages: ['download'],
  keyframes: [], createdAt: Date.now(), updatedAt: Date.now(),
  errorMessage: null, notesPath: null, stagePct: 0,
  ...overrides,
})

beforeEach(() => {
  useJobsStore.setState({ jobs: [], selectedJobId: null, activeFilter: 'all' })
  useSettingsStore.setState({ settings: DEFAULT_SETTINGS })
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

describe('ListPanel', () => {
  it('renders "No jobs" message when empty', () => {
    render(<ListPanel width={260} />)
    expect(screen.getByText('No jobs in this view')).toBeInTheDocument()
  })

  it('renders job rows for visible jobs', () => {
    const jobs = [
      makeJob({ id: 'j1', title: 'First Video' }),
      makeJob({ id: 'j2', title: 'Second Video' }),
    ]
    useJobsStore.setState({ jobs, activeFilter: 'all' })

    render(<ListPanel width={260} />)
    expect(screen.getByText('First Video')).toBeInTheDocument()
    expect(screen.getByText('Second Video')).toBeInTheDocument()
  })

  it('shows Add Video button', () => {
    render(<ListPanel width={260} />)
    expect(screen.getByText('+ Add Video')).toBeInTheDocument()
  })

  it('opens AddVideoModal when + Add Video clicked', () => {
    render(<ListPanel width={260} />)
    fireEvent.click(screen.getByText('+ Add Video'))
    // AddVideoModal renders an "Add Video" heading/title and input
    expect(screen.getByPlaceholderText(/youtube/i)).toBeInTheDocument()
  })

  it('filters jobs by active filter', () => {
    const jobs = [
      makeJob({ id: 'j1', title: 'Running Job', state: 'running' }),
      makeJob({ id: 'j2', title: 'Done Job', state: 'done', currentStage: null }),
    ]
    useJobsStore.setState({ jobs, activeFilter: 'done' })

    render(<ListPanel width={260} />)
    expect(screen.queryByText('Running Job')).not.toBeInTheDocument()
    expect(screen.getByText('Done Job')).toBeInTheDocument()
  })

  it('bulk delete calls deleteJob for each checked', async () => {
    const jobs = [
      makeJob({ id: 'j1', title: 'Video A', state: 'done', currentStage: null }),
      makeJob({ id: 'j2', title: 'Video B', state: 'done', currentStage: null }),
    ]
    useJobsStore.setState({ jobs, activeFilter: 'all' })

    render(<ListPanel width={260} />)

    // Navigate from title text up to JobRow outer div (3 levels up)
    const row1 = screen.getByText('Video A').parentElement!.parentElement!.parentElement!
    fireEvent.mouseEnter(row1)
    fireEvent.click(row1.firstElementChild!)

    const row2 = screen.getByText('Video B').parentElement!.parentElement!.parentElement!
    fireEvent.mouseEnter(row2)
    fireEvent.click(row2.firstElementChild!)

    // BulkBar should appear with Delete button
    await act(async () => {
      fireEvent.click(screen.getByText('🗑 Delete'))
    })

    expect(window.vid2scribe.deleteJob).toHaveBeenCalledWith('j1')
    expect(window.vid2scribe.deleteJob).toHaveBeenCalledWith('j2')
  })

  it('bulk export calls exportBulk for done jobs (md format)', async () => {
    const jobs = [
      makeJob({ id: 'j1', title: 'Video A', state: 'done', currentStage: null }),
      makeJob({ id: 'j2', title: 'Video B', state: 'done', currentStage: null }),
    ]
    useJobsStore.setState({ jobs, activeFilter: 'all' })
    useSettingsStore.setState({
      settings: { ...DEFAULT_SETTINGS, quickExportFormat: 'md', exportDirectory: '/tmp/out' },
    })

    render(<ListPanel width={260} />)

    const row1 = screen.getByText('Video A').parentElement!.parentElement!.parentElement!
    fireEvent.mouseEnter(row1)
    fireEvent.click(row1.firstElementChild!)

    const row2 = screen.getByText('Video B').parentElement!.parentElement!.parentElement!
    fireEvent.mouseEnter(row2)
    fireEvent.click(row2.firstElementChild!)

    // Use getAllByText since quick-action buttons also show "⬇ Export"; the BulkBar one is first in DOM
    const exportButtons = screen.getAllByText('⬇ Export')
    await act(async () => {
      fireEvent.click(exportButtons[0])
    })

    expect(window.vid2scribe.exportBulk).toHaveBeenCalledWith(['j1', 'j2'], '/tmp/out')
  })

  it('BulkBar select all checks all visible jobs', async () => {
    const jobs = [
      makeJob({ id: 'j1', title: 'Video A', state: 'done', currentStage: null }),
      makeJob({ id: 'j2', title: 'Video B', state: 'done', currentStage: null }),
      makeJob({ id: 'j3', title: 'Video C', state: 'done', currentStage: null }),
    ]
    useJobsStore.setState({ jobs, activeFilter: 'all' })

    const { container } = render(<ListPanel width={260} />)

    // Check only the first job to enter bulk mode
    const row1 = screen.getByText('Video A').parentElement!.parentElement!.parentElement!
    fireEvent.mouseEnter(row1)
    fireEvent.click(row1.firstElementChild!)

    // BulkBar should appear showing "1 selected"
    expect(screen.getByText('1 selected')).toBeInTheDocument()

    // Click the BulkBar checkbox (select all) — it's a 14px div
    const bulkBarCheckbox = container.querySelector('div[style*="width: 14px"]') as HTMLElement
    expect(bulkBarCheckbox).not.toBeNull()
    fireEvent.click(bulkBarCheckbox)

    // Now all 3 should be selected
    expect(screen.getByText('3 selected')).toBeInTheDocument()
  })

  it('BulkBar clear deselects all jobs', async () => {
    const jobs = [
      makeJob({ id: 'j1', title: 'Video A', state: 'done', currentStage: null }),
      makeJob({ id: 'j2', title: 'Video B', state: 'done', currentStage: null }),
    ]
    useJobsStore.setState({ jobs, activeFilter: 'all' })

    render(<ListPanel width={260} />)

    // Check both jobs
    const row1 = screen.getByText('Video A').parentElement!.parentElement!.parentElement!
    fireEvent.mouseEnter(row1)
    fireEvent.click(row1.firstElementChild!)

    const row2 = screen.getByText('Video B').parentElement!.parentElement!.parentElement!
    fireEvent.mouseEnter(row2)
    fireEvent.click(row2.firstElementChild!)

    expect(screen.getByText('2 selected')).toBeInTheDocument()

    // Click the close button (✕) on BulkBar to clear selection
    fireEvent.click(screen.getByText('✕'))

    // BulkBar should disappear (no longer in bulk mode)
    expect(screen.queryByText('selected')).not.toBeInTheDocument()
  })

  it('bulk export (md) prompts for directory when exportDirectory is empty', async () => {
    const jobs = [
      makeJob({ id: 'j1', title: 'Video A', state: 'done', currentStage: null }),
    ]
    useJobsStore.setState({ jobs, activeFilter: 'all' })
    useSettingsStore.setState({
      settings: { ...DEFAULT_SETTINGS, quickExportFormat: 'md', exportDirectory: '' },
    })
    ;(window.vid2scribe.openDirectoryDialog as ReturnType<typeof vi.fn>).mockResolvedValue('/picked/dir')

    render(<ListPanel width={260} />)

    const row1 = screen.getByText('Video A').parentElement!.parentElement!.parentElement!
    fireEvent.mouseEnter(row1)
    fireEvent.click(row1.firstElementChild!)

    const exportButtons = screen.getAllByText('⬇ Export')
    await act(async () => {
      fireEvent.click(exportButtons[0])
    })

    expect(window.vid2scribe.openDirectoryDialog).toHaveBeenCalled()
    expect(window.vid2scribe.exportBulk).toHaveBeenCalledWith(['j1'], '/picked/dir')
  })

  it('bulk export with PDF format calls exportPdf per job', async () => {
    const jobs = [
      makeJob({ id: 'j1', title: 'Video A', state: 'done', currentStage: null }),
      makeJob({ id: 'j2', title: 'Video B', state: 'done', currentStage: null }),
    ]
    useJobsStore.setState({ jobs, activeFilter: 'all' })
    useSettingsStore.setState({
      settings: { ...DEFAULT_SETTINGS, quickExportFormat: 'pdf' },
    })

    render(<ListPanel width={260} />)

    const row1 = screen.getByText('Video A').parentElement!.parentElement!.parentElement!
    fireEvent.mouseEnter(row1)
    fireEvent.click(row1.firstElementChild!)

    const row2 = screen.getByText('Video B').parentElement!.parentElement!.parentElement!
    fireEvent.mouseEnter(row2)
    fireEvent.click(row2.firstElementChild!)

    // Use getAllByText since quick-action buttons also show "⬇ Export"; the BulkBar one is first in DOM
    const exportButtons = screen.getAllByText('⬇ Export')
    await act(async () => {
      fireEvent.click(exportButtons[0])
    })

    expect(window.vid2scribe.exportPdf).toHaveBeenCalledWith('j1', 'Video A')
    expect(window.vid2scribe.exportPdf).toHaveBeenCalledWith('j2', 'Video B')
  })
})
