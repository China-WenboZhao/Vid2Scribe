import { render, screen, fireEvent, act, waitFor } from '@testing-library/react'
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { NotesEditorView } from '../../src/renderer/components/DetailPanel/NotesEditorView'
import { useJobsStore } from '../../src/renderer/store/jobs'
import { message as dialogMessage } from '@tauri-apps/plugin-dialog'
import type { Job } from '../../src/renderer/types'

vi.mock('@uiw/react-md-editor', () => ({
  default: ({ value, onChange }: { value: string; onChange?: (val: string | undefined) => void }) => (
    <textarea
      data-testid="md-editor"
      value={value}
      onChange={e => onChange?.(e.target.value)}
    />
  ),
}))

vi.mock('@tauri-apps/plugin-dialog', () => ({
  message: vi.fn().mockResolvedValue(undefined),
}))

const makeJob = (overrides: Partial<Job> = {}): Job => ({
  id: 'job-1',
  url: 'https://youtube.com/watch?v=abc',
  title: 'CS229 Lec 1',
  state: 'done',
  currentStage: null,
  completedStages: ['download', 'preprocess', 'extract', 'review', 'generate'],
  keyframes: ['/work/slide_001_1.00s.png'],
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
    getWorkDir: vi.fn().mockResolvedValue('/work'),
    readNotes: vi.fn().mockResolvedValue('# CS229 Lecture 1\n\nSome notes here.'),
    saveNotes: vi.fn().mockResolvedValue(undefined),
    exportMd: vi.fn().mockResolvedValue('/tmp/CS229 Lec 1.md'),
    exportPdf: vi.fn().mockResolvedValue('/tmp/CS229 Lec 1.pdf'),
    getJobs: vi.fn().mockResolvedValue([]),
  })
})

afterEach(() => {
  vi.useRealTimers()
})

describe('NotesEditorView', () => {
  it('renders job title in toolbar', async () => {
    render(<NotesEditorView job={makeJob()} />)
    expect(screen.getByText('CS229 Lec 1')).toBeInTheDocument()
  })

  it('renders Export As dropdown', async () => {
    render(<NotesEditorView job={makeJob()} />)
    expect(screen.getByText(/Export As/)).toBeInTheDocument()
  })

  it('shows Markdown and PDF options when dropdown is opened', async () => {
    render(<NotesEditorView job={makeJob()} />)
    fireEvent.click(screen.getByText(/Export As/))
    expect(screen.getByText('Markdown (.md)')).toBeInTheDocument()
    expect(screen.getByText('PDF (.pdf)')).toBeInTheDocument()
  })

  it('loads notes content on mount', async () => {
    render(<NotesEditorView job={makeJob()} />)
    await waitFor(() => {
      expect(window.vid2scribe.readNotes).toHaveBeenCalledWith('job-1')
    })
  })

  it('calls exportMd when Markdown option is clicked', async () => {
    render(<NotesEditorView job={makeJob()} />)
    await waitFor(() => expect(window.vid2scribe.readNotes).toHaveBeenCalled())
    fireEvent.click(screen.getByText(/Export As/))
    await act(async () => {
      fireEvent.click(screen.getByText('Markdown (.md)'))
    })
    expect(window.vid2scribe.exportMd).toHaveBeenCalledWith('/work/notes.md', 'CS229 Lec 1.md')
  })

  it('calls exportPdf when PDF option is clicked', async () => {
    render(<NotesEditorView job={makeJob()} />)
    await waitFor(() => expect(window.vid2scribe.readNotes).toHaveBeenCalled())
    fireEvent.click(screen.getByText(/Export As/))
    await act(async () => {
      fireEvent.click(screen.getByText('PDF (.pdf)'))
    })
    expect(window.vid2scribe.exportPdf).toHaveBeenCalledWith('job-1', 'CS229 Lec 1')
  })

  it('auto-save triggers after content change', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    render(<NotesEditorView job={makeJob()} />)
    await waitFor(() => expect(window.vid2scribe.readNotes).toHaveBeenCalled())

    await act(async () => {
      fireEvent.change(screen.getByTestId('md-editor'), {
        target: { value: 'Updated content' },
      })
    })

    await act(async () => {
      vi.advanceTimersByTime(1000)
    })

    await waitFor(() => {
      expect(window.vid2scribe.saveNotes).toHaveBeenCalledWith('job-1', 'Updated content')
    })
  })

  it('shows "Saved" indicator after save completes', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    render(<NotesEditorView job={makeJob()} />)
    await waitFor(() => expect(window.vid2scribe.readNotes).toHaveBeenCalled())

    await act(async () => {
      fireEvent.change(screen.getByTestId('md-editor'), {
        target: { value: 'Updated content' },
      })
    })

    await act(async () => {
      vi.advanceTimersByTime(1000)
    })

    await waitFor(() => {
      const indicator = screen.getByText('Saved')
      expect(indicator).toHaveClass('visible')
    })
  })

  it('stores notes content as-is without URL transformation', async () => {
    ;(window.vid2scribe.readNotes as ReturnType<typeof vi.fn>).mockResolvedValue(
      '![slide](slide_001.png)'
    )
    render(<NotesEditorView job={makeJob()} />)
    await waitFor(() => {
      const editor = screen.getByTestId('md-editor') as HTMLTextAreaElement
      expect(editor.value).toBe('![slide](slide_001.png)')
    })
  })

  it('does not call exportMd when notesPath is null', async () => {
    render(<NotesEditorView job={makeJob({ notesPath: null })} />)
    await waitFor(() => expect(window.vid2scribe.readNotes).toHaveBeenCalled())
    fireEvent.click(screen.getByText(/Export As/))
    await act(async () => {
      fireEvent.click(screen.getByText('Markdown (.md)'))
    })
    expect(window.vid2scribe.exportMd).not.toHaveBeenCalled()
  })

  it('handles undefined onChange value gracefully', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    render(<NotesEditorView job={makeJob()} />)
    await waitFor(() => expect(window.vid2scribe.readNotes).toHaveBeenCalled())

    // Simulate MDEditor onChange with undefined (e.g., clearing the editor)
    const editor = screen.getByTestId('md-editor') as HTMLTextAreaElement
    await act(async () => {
      fireEvent.change(editor, { target: { value: '' } })
    })

    await act(async () => {
      vi.advanceTimersByTime(1000)
    })

    await waitFor(() => {
      expect(window.vid2scribe.saveNotes).toHaveBeenCalledWith('job-1', '')
    })
  })

  it('debounces auto-save (resets timer on rapid changes)', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    render(<NotesEditorView job={makeJob()} />)
    await waitFor(() => expect(window.vid2scribe.readNotes).toHaveBeenCalled())

    const editor = screen.getByTestId('md-editor')

    // First change
    await act(async () => {
      fireEvent.change(editor, { target: { value: 'first' } })
    })

    // Advance 500ms (not enough to trigger save)
    await act(async () => {
      vi.advanceTimersByTime(500)
    })

    // Second change (should reset the timer)
    await act(async () => {
      fireEvent.change(editor, { target: { value: 'second' } })
    })

    // Advance 1000ms - now save should trigger with 'second'
    await act(async () => {
      vi.advanceTimersByTime(1000)
    })

    await waitFor(() => {
      expect(window.vid2scribe.saveNotes).toHaveBeenCalledWith('job-1', 'second')
    })
    // Should only be called once (debounced)
    expect(window.vid2scribe.saveNotes).toHaveBeenCalledTimes(1)
  })

  it('disables export dropdown while saving', async () => {
    // Make saveNotes hang (never resolve) so we catch the "saving" state
    ;(window.vid2scribe.saveNotes as ReturnType<typeof vi.fn>).mockReturnValue(new Promise(() => {}))
    vi.useFakeTimers({ shouldAdvanceTime: true })
    render(<NotesEditorView job={makeJob()} />)
    await waitFor(() => expect(window.vid2scribe.readNotes).toHaveBeenCalled())

    await act(async () => {
      fireEvent.change(screen.getByTestId('md-editor'), { target: { value: 'new' } })
    })

    await act(async () => {
      vi.advanceTimersByTime(1000)
    })

    // While saving, export dropdown button should be disabled
    const exportBtn = screen.getByText(/Export As/)
    expect(exportBtn).toBeDisabled()
  })

  it('shows dialog message when Export PDF fails with single-line error', async () => {
    ;(window.vid2scribe.exportPdf as ReturnType<typeof vi.fn>).mockRejectedValue(
      new Error('Simple error message')
    )
    render(<NotesEditorView job={makeJob()} />)
    await waitFor(() => expect(window.vid2scribe.readNotes).toHaveBeenCalled())

    fireEvent.click(screen.getByText(/Export As/))
    await act(async () => {
      fireEvent.click(screen.getByText('PDF (.pdf)'))
    })

    await waitFor(() => {
      expect(dialogMessage).toHaveBeenCalledWith(
        expect.stringContaining('Simple error message'),
        { title: 'PDF Export Failed', kind: 'error' }
      )
    })
  })

  it('shows dialog message when Export PDF fails with multi-line error', async () => {
    ;(window.vid2scribe.exportPdf as ReturnType<typeof vi.fn>).mockRejectedValue(
      new Error('PDF generation failed\nBackend timeout')
    )
    render(<NotesEditorView job={makeJob()} />)
    await waitFor(() => expect(window.vid2scribe.readNotes).toHaveBeenCalled())

    fireEvent.click(screen.getByText(/Export As/))
    await act(async () => {
      fireEvent.click(screen.getByText('PDF (.pdf)'))
    })

    await waitFor(() => {
      expect(dialogMessage).toHaveBeenCalledWith(
        expect.stringContaining('Backend timeout'),
        { title: 'PDF Export Failed', kind: 'error' }
      )
    })
  })
})
