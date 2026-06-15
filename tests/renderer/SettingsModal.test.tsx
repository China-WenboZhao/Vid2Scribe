import { render, screen, fireEvent, act, waitFor } from '@testing-library/react'
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { SettingsModal } from '../../src/renderer/components/SettingsModal/SettingsModal'
import type { AppSettings } from '../../src/renderer/types'

const defaultSettings: AppSettings = {
  skipSlidesReview: false,
  preferredAiBackend: 'auto',
  apiKeys: {},
  exportDirectory: '',
  maxParallelJobs: 'auto',
}

beforeEach(() => {
  vi.stubGlobal('vid2scribe', {
    readSettings: vi.fn().mockResolvedValue(defaultSettings),
    writeSettings: vi.fn().mockResolvedValue(undefined),
    openDirectoryDialog: vi.fn().mockResolvedValue('/tmp/exports'),
  })
})

describe('SettingsModal', () => {
  it('renders when open', () => {
    render(<SettingsModal isOpen={true} onClose={vi.fn()} />)
    expect(screen.getByText('Settings')).toBeInTheDocument()
  })

  it('does not render when closed', () => {
    render(<SettingsModal isOpen={false} onClose={vi.fn()} />)
    expect(screen.queryByText('Settings')).not.toBeInTheDocument()
  })

  it('loads settings on open', async () => {
    render(<SettingsModal isOpen={true} onClose={vi.fn()} />)
    await waitFor(() => {
      expect(window.vid2scribe.readSettings).toHaveBeenCalled()
    })
  })

  it('shows Skip Slides Review toggle', async () => {
    render(<SettingsModal isOpen={true} onClose={vi.fn()} />)
    await waitFor(() => expect(window.vid2scribe.readSettings).toHaveBeenCalled())
    expect(screen.getByText(/Skip Slides Review/)).toBeInTheDocument()
  })

  it('calls writeSettings and onClose when Save is clicked', async () => {
    const onClose = vi.fn()
    render(<SettingsModal isOpen={true} onClose={onClose} />)
    await waitFor(() => expect(window.vid2scribe.readSettings).toHaveBeenCalled())

    await act(async () => {
      fireEvent.click(screen.getByText('Save'))
    })

    expect(window.vid2scribe.writeSettings).toHaveBeenCalled()
    expect(onClose).toHaveBeenCalled()
  })

  it('closes without saving when Cancel is clicked', async () => {
    const onClose = vi.fn()
    render(<SettingsModal isOpen={true} onClose={onClose} />)
    await waitFor(() => expect(window.vid2scribe.readSettings).toHaveBeenCalled())

    fireEvent.click(screen.getByText('Cancel'))

    expect(window.vid2scribe.writeSettings).not.toHaveBeenCalled()
    expect(onClose).toHaveBeenCalled()
  })
})
