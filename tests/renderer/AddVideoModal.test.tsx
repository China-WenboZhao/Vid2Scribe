import { render, screen, fireEvent, waitFor, act } from '@testing-library/react'
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { AddVideoModal } from '../../src/renderer/components/AddVideoModal'
import { useJobsStore } from '../../src/renderer/store/jobs'
import type { Job } from '../../src/renderer/types'

const makeJob = (overrides: Partial<Job> = {}): Job => ({
  id: 'job-1', url: 'https://youtube.com/watch?v=abc', title: 'New Video',
  state: 'running', currentStage: 'download', completedStages: [],
  keyframes: [], createdAt: Date.now(), updatedAt: Date.now(),
  errorMessage: null, notesPath: null, stagePct: 0,
  ...overrides,
})

beforeEach(() => {
  useJobsStore.setState({ jobs: [], selectedJobId: null })
  vi.stubGlobal('vid2scribe', {
    addJob: vi.fn().mockResolvedValue(makeJob()),
    addLocalVideo: vi.fn().mockResolvedValue(makeJob({ url: 'file:///video.mp4' })),
    getJobs: vi.fn().mockResolvedValue([makeJob()]),
  })
})

describe('AddVideoModal', () => {
  it('renders input and buttons', () => {
    render(<AddVideoModal onClose={vi.fn()} />)
    expect(screen.getByPlaceholderText(/youtube/i)).toBeInTheDocument()
    expect(screen.getByText('Browse File…')).toBeInTheDocument()
    expect(screen.getByText('Cancel')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Add Video' })).toBeInTheDocument()
  })

  it('shows error for invalid URL', async () => {
    render(<AddVideoModal onClose={vi.fn()} />)
    const input = screen.getByPlaceholderText(/youtube/i)
    fireEvent.change(input, { target: { value: 'not-a-url' } })
    fireEvent.click(screen.getByRole('button', { name: 'Add Video' }))

    expect(screen.getByText('Please enter a valid URL')).toBeInTheDocument()
    expect(window.vid2scribe.addJob).not.toHaveBeenCalled()
  })

  it('calls addJob with valid URL and closes', async () => {
    const onClose = vi.fn()
    render(<AddVideoModal onClose={onClose} />)

    const input = screen.getByPlaceholderText(/youtube/i)
    fireEvent.change(input, { target: { value: 'https://youtube.com/watch?v=abc' } })

    await act(async () => {
      fireEvent.click(screen.getByRole('button', { name: 'Add Video' }))
    })

    await waitFor(() => {
      expect(window.vid2scribe.addJob).toHaveBeenCalledWith('https://youtube.com/watch?v=abc')
    })
    expect(onClose).toHaveBeenCalled()
  })

  it('calls addLocalVideo on Browse File click', async () => {
    const onClose = vi.fn()
    render(<AddVideoModal onClose={onClose} />)

    await act(async () => {
      fireEvent.click(screen.getByText('Browse File…'))
    })

    await waitFor(() => {
      expect(window.vid2scribe.addLocalVideo).toHaveBeenCalled()
    })
    expect(onClose).toHaveBeenCalled()
  })

  it('calls onClose when Cancel clicked', () => {
    const onClose = vi.fn()
    render(<AddVideoModal onClose={onClose} />)
    fireEvent.click(screen.getByText('Cancel'))
    expect(onClose).toHaveBeenCalled()
  })

  it('shows error when addJob rejects', async () => {
    window.vid2scribe.addJob = vi.fn().mockRejectedValue(new Error('Network error'))
    render(<AddVideoModal onClose={vi.fn()} />)

    const input = screen.getByPlaceholderText(/youtube/i)
    fireEvent.change(input, { target: { value: 'https://youtube.com/watch?v=test' } })

    await act(async () => {
      fireEvent.click(screen.getByRole('button', { name: 'Add Video' }))
    })

    await waitFor(() => {
      expect(screen.getByText('Failed to add video. Check the URL and try again.')).toBeInTheDocument()
    })
  })
})
