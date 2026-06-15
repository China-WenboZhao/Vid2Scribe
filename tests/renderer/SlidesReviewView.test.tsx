import { render, screen, fireEvent, act } from '@testing-library/react'
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { SlidesReviewView } from '../../src/renderer/components/DetailPanel/SlidesReviewView'
import { useJobsStore } from '../../src/renderer/store/jobs'
import type { Job } from '../../src/renderer/types'

const makeJob = (overrides: Partial<Job> = {}): Job => ({
  id: 'job-1',
  url: 'https://youtube.com/watch?v=abc',
  title: 'CS229 Lec 1',
  state: 'needs_review',
  currentStage: null,
  completedStages: ['download', 'preprocess', 'extract'],
  keyframes: [
    '/work/slide_001_1.00s.png',
    '/work/slide_002_5.00s.png',
    '/work/slide_003_10.00s.png',
  ],
  queuePosition: null,
  createdAt: Date.now(),
  updatedAt: Date.now(),
  errorMessage: null,
  notesPath: null,
  stagePct: 0,
  ...overrides,
})

beforeEach(() => {
  useJobsStore.setState({ jobs: [], selectedJobId: null })
  vi.stubGlobal('vid2scribe', {
    getVideoPath: vi.fn().mockResolvedValue('vid2scribe://file//work/video.mp4'),
    confirmSlides: vi.fn().mockResolvedValue(makeJob({ state: 'generating' })),
    captureFrame: vi.fn().mockResolvedValue('/work/slide_added_8000.png'),
    getJobs: vi.fn().mockResolvedValue([]),
    generateNotes: vi.fn().mockResolvedValue(undefined),  // ← add this
  })
})

describe('SlidesReviewView', () => {
  it('renders slide count in toolbar', () => {
    render(<SlidesReviewView job={makeJob()} />)
    expect(screen.getByText(/3 slides/)).toBeInTheDocument()
  })

  it('renders Generate Notes button', () => {
    render(<SlidesReviewView job={makeJob()} />)
    expect(screen.getByText(/Generate Notes/)).toBeInTheDocument()
  })

  it('renders a slide item for each keyframe', () => {
    render(<SlidesReviewView job={makeJob()} />)
    // Each slide shows its timestamp
    expect(screen.getByText('0:01')).toBeInTheDocument()
    expect(screen.getByText('0:05')).toBeInTheDocument()
    expect(screen.getByText('0:10')).toBeInTheDocument()
  })

  it('marks a slide as removed when ✕ is clicked', () => {
    render(<SlidesReviewView job={makeJob()} />)
    const removeButtons = screen.getAllByText('✕')
    fireEvent.click(removeButtons[0])
    // After removal, removed count should appear
    expect(screen.getByText(/1 removed/)).toBeInTheDocument()
  })

  it('restores a removed slide when ↩ is clicked', () => {
    render(<SlidesReviewView job={makeJob()} />)
    const removeButtons = screen.getAllByText('✕')
    fireEvent.click(removeButtons[0])
    expect(screen.getByText(/1 removed/)).toBeInTheDocument()

    const restoreButton = screen.getByText('↩')
    fireEvent.click(restoreButton)
    expect(screen.queryByText(/removed/)).not.toBeInTheDocument()
  })

  it('calls confirmSlides with non-removed keyframes on Generate Notes click', async () => {
    render(<SlidesReviewView job={makeJob()} />)
    // Remove the second slide
    const removeButtons = screen.getAllByText('✕')
    fireEvent.click(removeButtons[1])

    await act(async () => {
      fireEvent.click(screen.getByText(/Generate Notes/))
    })

    expect(window.vid2scribe.confirmSlides).toHaveBeenCalledWith(
      'job-1',
      ['/work/slide_001_1.00s.png', '/work/slide_003_10.00s.png']
    )
  })
})
