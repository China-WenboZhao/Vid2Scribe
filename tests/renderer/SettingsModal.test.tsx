import { render, screen, fireEvent, act, waitFor } from '@testing-library/react'
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { SettingsModal } from '../../src/renderer/components/SettingsModal/SettingsModal'
import { useSettingsStore } from '../../src/renderer/store/settings'
import type { AppSettings } from '../../src/renderer/types'

const defaultSettings: AppSettings = {
  skipSlidesReview: false,
  preferredAiBackend: 'auto',
  apiKeys: {},
  exportDirectory: '',
  quickExportFormat: 'md',
  browserForCookies: 'chrome',
}

beforeEach(() => {
  vi.stubGlobal('vid2scribe', {
    readSettings: vi.fn().mockResolvedValue({ ...defaultSettings }),
    writeSettings: vi.fn().mockResolvedValue(undefined),
    openDirectoryDialog: vi.fn().mockResolvedValue('/tmp/exports'),
  })
  // Reset zustand store to defaults
  useSettingsStore.setState({ settings: { ...defaultSettings } })
})

describe('SettingsModal', () => {
  it('returns null when not open', () => {
    const { container } = render(<SettingsModal isOpen={false} onClose={vi.fn()} />)
    expect(container.innerHTML).toBe('')
    expect(screen.queryByText('Settings')).not.toBeInTheDocument()
  })

  it('loads settings on open (calls readSettings)', async () => {
    render(<SettingsModal isOpen={true} onClose={vi.fn()} />)
    await waitFor(() => {
      expect(window.vid2scribe.readSettings).toHaveBeenCalledTimes(1)
    })
  })

  it('renders all form sections (Pipeline, AI Backend, Download, Export)', async () => {
    render(<SettingsModal isOpen={true} onClose={vi.fn()} />)
    await waitFor(() => expect(screen.getByText('Settings')).toBeInTheDocument())

    expect(screen.getByText('Pipeline')).toBeInTheDocument()
    expect(screen.getByText('AI Backend')).toBeInTheDocument()
    expect(screen.getByText('Download')).toBeInTheDocument()
    expect(screen.getByText('Export')).toBeInTheDocument()
  })

  it('toggles skipSlidesReview checkbox', async () => {
    render(<SettingsModal isOpen={true} onClose={vi.fn()} />)
    await waitFor(() => expect(screen.getByText('Skip Slides Review')).toBeInTheDocument())

    const checkbox = screen.getByRole('checkbox')
    expect(checkbox).not.toBeChecked()

    fireEvent.click(checkbox)
    expect(checkbox).toBeChecked()

    fireEvent.click(checkbox)
    expect(checkbox).not.toBeChecked()
  })

  it('changes preferred backend dropdown', async () => {
    render(<SettingsModal isOpen={true} onClose={vi.fn()} />)
    await waitFor(() => expect(screen.getByText('Preferred Backend')).toBeInTheDocument())

    const select = screen.getByDisplayValue('Auto-detect')
    fireEvent.change(select, { target: { value: 'anthropic' } })
    expect(select).toHaveValue('anthropic')

    fireEvent.change(select, { target: { value: 'openai' } })
    expect(select).toHaveValue('openai')

    fireEvent.change(select, { target: { value: 'claude-cli' } })
    expect(select).toHaveValue('claude-cli')
  })

  it('enters API keys (anthropic, openai, openrouter)', async () => {
    render(<SettingsModal isOpen={true} onClose={vi.fn()} />)
    await waitFor(() => expect(screen.getByText('Anthropic API Key')).toBeInTheDocument())

    const anthropicInput = screen.getByPlaceholderText('sk-ant-...')
    fireEvent.change(anthropicInput, { target: { value: 'sk-ant-test123' } })
    expect(anthropicInput).toHaveValue('sk-ant-test123')

    const openaiInput = screen.getByPlaceholderText('sk-...')
    fireEvent.change(openaiInput, { target: { value: 'sk-test456' } })
    expect(openaiInput).toHaveValue('sk-test456')

    const openrouterInput = screen.getByPlaceholderText('sk-or-...')
    fireEvent.change(openrouterInput, { target: { value: 'sk-or-test789' } })
    expect(openrouterInput).toHaveValue('sk-or-test789')
  })

  it('changes browser for cookies dropdown', async () => {
    render(<SettingsModal isOpen={true} onClose={vi.fn()} />)
    await waitFor(() => expect(screen.getByText('Browser for Cookies')).toBeInTheDocument())

    const select = screen.getByDisplayValue('Chrome')
    fireEvent.change(select, { target: { value: 'firefox' } })
    expect(select).toHaveValue('firefox')

    fireEvent.change(select, { target: { value: 'chrome' } })
    expect(select).toHaveValue('chrome')
  })

  it('changes quick export format dropdown', async () => {
    render(<SettingsModal isOpen={true} onClose={vi.fn()} />)
    await waitFor(() => expect(screen.getByText('Quick Export Format')).toBeInTheDocument())

    const select = screen.getByDisplayValue('Markdown (.md)')
    fireEvent.change(select, { target: { value: 'pdf' } })
    expect(select).toHaveValue('pdf')

    fireEvent.change(select, { target: { value: 'md' } })
    expect(select).toHaveValue('md')
  })

  it('picks export directory via Browse button (mocks openDirectoryDialog)', async () => {
    render(<SettingsModal isOpen={true} onClose={vi.fn()} />)
    await waitFor(() => expect(screen.getByText('Browse…')).toBeInTheDocument())

    await act(async () => {
      fireEvent.click(screen.getByText('Browse…'))
    })

    expect(window.vid2scribe.openDirectoryDialog).toHaveBeenCalledTimes(1)
    const dirInput = screen.getByPlaceholderText('~/Downloads (default)')
    expect(dirInput).toHaveValue('/tmp/exports')
  })

  it('Save button calls writeSettings, updates zustand store, and closes', async () => {
    const onClose = vi.fn()
    render(<SettingsModal isOpen={true} onClose={onClose} />)
    await waitFor(() => expect(screen.getByText('Save')).toBeInTheDocument())

    // Make a change so we can verify it persists
    const checkbox = screen.getByRole('checkbox')
    fireEvent.click(checkbox)

    const anthropicInput = screen.getByPlaceholderText('sk-ant-...')
    fireEvent.change(anthropicInput, { target: { value: 'sk-ant-key123' } })

    await act(async () => {
      fireEvent.click(screen.getByText('Save'))
    })

    expect(window.vid2scribe.writeSettings).toHaveBeenCalledTimes(1)
    const savedSettings = (window.vid2scribe.writeSettings as ReturnType<typeof vi.fn>).mock.calls[0][0]
    expect(savedSettings.skipSlidesReview).toBe(true)
    expect(savedSettings.apiKeys.anthropic).toBe('sk-ant-key123')

    // Verify zustand store was updated
    const storeSettings = useSettingsStore.getState().settings
    expect(storeSettings.skipSlidesReview).toBe(true)
    expect(storeSettings.apiKeys.anthropic).toBe('sk-ant-key123')

    expect(onClose).toHaveBeenCalledTimes(1)
  })

  it('Cancel button calls onClose without saving', async () => {
    const onClose = vi.fn()
    render(<SettingsModal isOpen={true} onClose={onClose} />)
    await waitFor(() => expect(screen.getByText('Cancel')).toBeInTheDocument())

    fireEvent.click(screen.getByText('Cancel'))

    expect(window.vid2scribe.writeSettings).not.toHaveBeenCalled()
    expect(onClose).toHaveBeenCalledTimes(1)
  })

  it('renders pre-existing API keys on load', async () => {
    ;(window.vid2scribe.readSettings as ReturnType<typeof vi.fn>).mockResolvedValue({
      ...defaultSettings,
      apiKeys: { anthropic: 'sk-ant-existing', openai: 'sk-existing', openrouter: 'sk-or-existing' },
    })
    render(<SettingsModal isOpen={true} onClose={vi.fn()} />)
    await waitFor(() => expect(screen.getByPlaceholderText('sk-ant-...')).toHaveValue('sk-ant-existing'))
    expect(screen.getByPlaceholderText('sk-...')).toHaveValue('sk-existing')
    expect(screen.getByPlaceholderText('sk-or-...')).toHaveValue('sk-or-existing')
  })

  it('clearing an API key sets it to undefined', async () => {
    ;(window.vid2scribe.readSettings as ReturnType<typeof vi.fn>).mockResolvedValue({
      ...defaultSettings,
      apiKeys: { anthropic: 'sk-ant-test' },
    })
    const onClose = vi.fn()
    render(<SettingsModal isOpen={true} onClose={onClose} />)
    await waitFor(() => expect(screen.getByPlaceholderText('sk-ant-...')).toHaveValue('sk-ant-test'))

    // Clear the key
    fireEvent.change(screen.getByPlaceholderText('sk-ant-...'), { target: { value: '' } })

    await act(async () => {
      fireEvent.click(screen.getByText('Save'))
    })

    const savedSettings = (window.vid2scribe.writeSettings as ReturnType<typeof vi.fn>).mock.calls[0][0]
    expect(savedSettings.apiKeys.anthropic).toBeUndefined()
  })

  it('renders export directory when it has a value', async () => {
    ;(window.vid2scribe.readSettings as ReturnType<typeof vi.fn>).mockResolvedValue({
      ...defaultSettings,
      exportDirectory: '/Users/me/exports',
    })
    render(<SettingsModal isOpen={true} onClose={vi.fn()} />)
    await waitFor(() => expect(screen.getByPlaceholderText('~/Downloads (default)')).toBeInTheDocument())
    expect(screen.getByPlaceholderText('~/Downloads (default)')).toHaveValue('/Users/me/exports')
  })

  it('does not update export directory when dialog is cancelled', async () => {
    ;(window.vid2scribe.openDirectoryDialog as ReturnType<typeof vi.fn>).mockResolvedValue(null)
    render(<SettingsModal isOpen={true} onClose={vi.fn()} />)
    await waitFor(() => expect(screen.getByText('Browse…')).toBeInTheDocument())

    await act(async () => {
      fireEvent.click(screen.getByText('Browse…'))
    })

    expect(window.vid2scribe.openDirectoryDialog).toHaveBeenCalledTimes(1)
    const dirInput = screen.getByPlaceholderText('~/Downloads (default)')
    expect(dirInput).toHaveValue('')
  })

  it('clicking overlay closes modal', async () => {
    const onClose = vi.fn()
    render(<SettingsModal isOpen={true} onClose={onClose} />)
    await waitFor(() => expect(screen.getByText('Settings')).toBeInTheDocument())

    // Click the overlay (the outer div with className="settings-overlay")
    const overlay = screen.getByText('Settings').closest('.settings-panel')!.parentElement!
    fireEvent.click(overlay)

    expect(onClose).toHaveBeenCalledTimes(1)
    expect(window.vid2scribe.writeSettings).not.toHaveBeenCalled()
  })
})
