import { render, screen, fireEvent, act, waitFor } from '@testing-library/react'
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
  completedStages: ['download', 'extract'],
  keyframes: [
    '/work/slide_001_1.00s.png',
    '/work/slide_002_5.00s.png',
    '/work/slide_003_10.00s.png',
  ],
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
    confirmSlides: vi.fn().mockResolvedValue(makeJob({ state: 'running' })),
    captureFrame: vi.fn().mockResolvedValue('/work/slide_added_8000.png'),
    getJobs: vi.fn().mockResolvedValue([]),
  })
})

describe('SlidesReviewView', () => {
  it('renders slide count in toolbar', () => {
    render(<SlidesReviewView job={makeJob()} />)
    expect(screen.getByText(/3 slides/)).toBeInTheDocument()
  })

  it('renders Continue button', () => {
    render(<SlidesReviewView job={makeJob()} />)
    expect(screen.getByText(/Continue/)).toBeInTheDocument()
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

  it('calls confirmSlides with non-removed keyframes on Continue click', async () => {
    render(<SlidesReviewView job={makeJob()} />)
    // Remove the second slide
    const removeButtons = screen.getAllByText('✕')
    fireEvent.click(removeButtons[1])

    await act(async () => {
      fireEvent.click(screen.getByText(/Continue/))
    })

    expect(window.vid2scribe.confirmSlides).toHaveBeenCalledWith(
      'job-1',
      ['/work/slide_001_1.00s.png', '/work/slide_003_10.00s.png']
    )
  })

  it('shows video placeholder while loading', () => {
    window.vid2scribe.getVideoPath = vi.fn().mockReturnValue(new Promise(() => {}))
    render(<SlidesReviewView job={makeJob()} />)
    expect(screen.getByText(/Loading video/)).toBeInTheDocument()
  })

  it('handleAddSlide shows error for invalid timestamp', async () => {
    render(<SlidesReviewView job={makeJob()} />)
    const input = screen.getByPlaceholderText('1:23')
    fireEvent.change(input, { target: { value: 'abc' } })

    await act(async () => {
      fireEvent.click(screen.getByText('+ Add Slide'))
    })

    expect(input.className).toContain('error')
  })

  it('clicking a slide seeks video to its timestamp', async () => {
    render(<SlidesReviewView job={makeJob()} />)

    await waitFor(() => {
      expect(document.querySelector('video')).not.toBeNull()
    })

    const video = document.querySelector('video') as HTMLVideoElement
    const slideItem = screen.getByText('0:01').closest('.slide-item') as HTMLElement
    fireEvent.click(slideItem)

    expect(video.currentTime).toBe(1)
  })

  it('confirm error catch refetches jobs', async () => {
    window.vid2scribe.confirmSlides = vi.fn().mockRejectedValue(new Error('fail'))
    render(<SlidesReviewView job={makeJob()} />)

    await act(async () => {
      fireEvent.click(screen.getByText(/Continue/))
    })

    expect(window.vid2scribe.getJobs).toHaveBeenCalled()
  })

  it('successfully adds a slide at a valid timestamp', async () => {
    render(<SlidesReviewView job={makeJob()} />)
    const input = screen.getByPlaceholderText('1:23')
    fireEvent.change(input, { target: { value: '2:00' } })

    await act(async () => {
      fireEvent.click(screen.getByText('+ Add Slide'))
    })

    expect(window.vid2scribe.captureFrame).toHaveBeenCalledWith('job-1', 120)
    // New slide should appear in the list (timestamp 2:00)
    expect(screen.getByText('2:00')).toBeInTheDocument()
    // Input should be cleared
    expect(input).toHaveValue('')
  })

  it('Enter key in timestamp input triggers add slide', async () => {
    render(<SlidesReviewView job={makeJob()} />)
    const input = screen.getByPlaceholderText('1:23')
    fireEvent.change(input, { target: { value: '0:30' } })

    await act(async () => {
      fireEvent.keyDown(input, { key: 'Enter' })
    })

    expect(window.vid2scribe.captureFrame).toHaveBeenCalledWith('job-1', 30)
  })
})
