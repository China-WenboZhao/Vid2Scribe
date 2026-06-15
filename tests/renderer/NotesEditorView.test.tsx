import { render, screen, fireEvent, act, waitFor } from '@testing-library/react'
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { NotesEditorView } from '../../src/renderer/components/DetailPanel/NotesEditorView'
import { useJobsStore } from '../../src/renderer/store/jobs'
import type { Job } from '../../src/renderer/types'

const makeJob = (overrides: Partial<Job> = {}): Job => ({
  id: 'job-1',
  url: 'https://youtube.com/watch?v=abc',
  title: 'CS229 Lec 1',
  state: 'done',
  currentStage: null,
  completedStages: ['download', 'preprocess', 'extract', 'review', 'generate'],
  keyframes: ['/work/slide_001_1.00s.png'],
  queuePosition: null,
  notesPath: '/work/notes.md',
  createdAt: Date.now(),
  updatedAt: Date.now(),
  errorMessage: null,
  stagePct: 0,
  ...overrides,
})

beforeEach(() => {
  useJobsStore.setState({ jobs: [], selectedJobId: null })
  vi.stubGlobal('vid2scribe', {
    readNotes: vi.fn().mockResolvedValue('# CS229 Lecture 1\n\nSome notes here.'),
    saveNotes: vi.fn().mockResolvedValue(undefined),
    exportMd: vi.fn().mockResolvedValue('/tmp/CS229 Lec 1.md'),
    exportPdf: vi.fn().mockResolvedValue('/tmp/CS229 Lec 1.pdf'),
    getJobs: vi.fn().mockResolvedValue([]),
  })
})

describe('NotesEditorView', () => {
  it('renders job title in toolbar', async () => {
    render(<NotesEditorView job={makeJob()} />)
    expect(screen.getByText('CS229 Lec 1')).toBeInTheDocument()
  })

  it('renders Export MD button', async () => {
    render(<NotesEditorView job={makeJob()} />)
    expect(screen.getByText(/Export MD/)).toBeInTheDocument()
  })

  it('renders Export PDF button', async () => {
    render(<NotesEditorView job={makeJob()} />)
    expect(screen.getByText(/Export PDF/)).toBeInTheDocument()
  })

  it('loads notes content on mount', async () => {
    render(<NotesEditorView job={makeJob()} />)
    await waitFor(() => {
      expect(window.vid2scribe.readNotes).toHaveBeenCalledWith('job-1')
    })
  })

  it('calls exportMd when Export MD is clicked', async () => {
    render(<NotesEditorView job={makeJob()} />)
    await waitFor(() => expect(window.vid2scribe.readNotes).toHaveBeenCalled())
    await act(async () => {
      fireEvent.click(screen.getByText(/Export MD/))
    })
    expect(window.vid2scribe.exportMd).toHaveBeenCalledWith('/work/notes.md', 'CS229 Lec 1.md')
  })

  it('calls exportPdf when Export PDF is clicked', async () => {
    render(<NotesEditorView job={makeJob()} />)
    await waitFor(() => expect(window.vid2scribe.readNotes).toHaveBeenCalled())
    await act(async () => {
      fireEvent.click(screen.getByText(/Export PDF/))
    })
    expect(window.vid2scribe.exportPdf).toHaveBeenCalledWith('job-1', 'CS229 Lec 1')
  })
})
