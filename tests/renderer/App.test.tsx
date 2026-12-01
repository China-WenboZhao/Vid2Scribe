import { render, screen, waitFor, fireEvent, act } from '@testing-library/react'
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { useJobsStore } from '../../src/renderer/store/jobs'
import { useSettingsStore } from '../../src/renderer/store/settings'
import { DEFAULT_SETTINGS } from '../../src/renderer/types'
import type { Job } from '../../src/renderer/types'
import App from '../../src/renderer/components/App'

// Mock child components to isolate App logic
vi.mock('../../src/renderer/components/SetupPage', () => ({
  SetupPage: ({ onComplete }: { onComplete: () => void }) => (
    <div data-testid="setup-page">
      <button onClick={onComplete}>Complete Setup</button>
    </div>
  ),
}))

vi.mock('../../src/renderer/components/TitleBar', () => ({
  TitleBar: ({ onSettings }: { onSettings?: () => void }) => (
    <div data-testid="title-bar">
      <button onClick={onSettings} data-testid="settings-btn">Settings</button>
    </div>
  ),
}))

vi.mock('../../src/renderer/components/ListPanel/ListPanel', () => ({
  ListPanel: ({ width }: { width?: number }) => (
    <div data-testid="list-panel" style={{ width }} />
  ),
}))

vi.mock('../../src/renderer/components/DetailPanel/DetailPanel', () => ({
  DetailPanel: () => <div data-testid="detail-panel" />,
}))

vi.mock('../../src/renderer/components/SettingsModal/SettingsModal', () => ({
  SettingsModal: ({ isOpen, onClose }: { isOpen: boolean; onClose: () => void }) =>
    isOpen ? <div data-testid="settings-modal"><button onClick={onClose}>Close</button></div> : null,
}))

vi.mock('../../src/renderer/lib/updater', () => ({ checkForUpdates: vi.fn().mockResolvedValue(undefined) }))
vi.mock('../../src/renderer/lib/ytdlpUpdater', () => ({ promptYtdlpUpdate: vi.fn().mockResolvedValue(undefined) }))

const makeJob = (): Job => ({
  id: 'job-1', url: 'https://youtube.com/watch?v=abc', title: 'Test Job',
  state: 'running', currentStage: 'extract', completedStages: ['download'],
  keyframes: [], createdAt: Date.now(), updatedAt: Date.now(),
  errorMessage: null, notesPath: null, stagePct: 0,
})

beforeEach(() => {
  useJobsStore.setState({ jobs: [], selectedJobId: null, activeFilter: 'all' })
  useSettingsStore.setState({ settings: DEFAULT_SETTINGS })

  vi.stubGlobal('vid2scribe', {
    checkModelsReady: vi.fn().mockResolvedValue({ ready: true, onnx: true, whisper: true }),
    getJobs: vi.fn().mockResolvedValue([makeJob()]),
    readSettings: vi.fn().mockResolvedValue(DEFAULT_SETTINGS),
    onJobEvent: vi.fn().mockReturnValue(() => {}),
    onJobsChanged: vi.fn().mockReturnValue(() => {}),
  })
})

describe('App', () => {
  it('shows nothing (null) while checking models', () => {
    // Never resolve checkModelsReady
    window.vid2scribe.checkModelsReady = vi.fn().mockReturnValue(new Promise(() => {}))

    const { container } = render(<App />)
    expect(container.innerHTML).toBe('')
  })

  it('shows SetupPage when models not ready', async () => {
    window.vid2scribe.checkModelsReady = vi.fn().mockResolvedValue({ ready: false, onnx: false, whisper: true })

    await act(async () => { render(<App />) })

    expect(screen.getByTestId('setup-page')).toBeInTheDocument()
  })

  it('shows main layout (TitleBar, ListPanel, DetailPanel) when models ready', async () => {
    await act(async () => { render(<App />) })

    await waitFor(() => {
      expect(screen.getByTestId('title-bar')).toBeInTheDocument()
    })
    expect(screen.getByTestId('list-panel')).toBeInTheDocument()
    expect(screen.getByTestId('detail-panel')).toBeInTheDocument()
  })

  it('opens SettingsModal when settings button clicked', async () => {
    await act(async () => { render(<App />) })

    await waitFor(() => {
      expect(screen.getByTestId('settings-btn')).toBeInTheDocument()
    })

    expect(screen.queryByTestId('settings-modal')).not.toBeInTheDocument()
    fireEvent.click(screen.getByTestId('settings-btn'))
    expect(screen.getByTestId('settings-modal')).toBeInTheDocument()
  })

  it('onJobEvent handler calls getJobs only for non-progress events', async () => {
    await act(async () => { render(<App />) })

    await waitFor(() => {
      expect(window.vid2scribe.onJobEvent).toHaveBeenCalled()
    })

    // Extract the callback passed to onJobEvent
    const callback = (window.vid2scribe.onJobEvent as ReturnType<typeof vi.fn>).mock.calls[0][0]

    // Reset getJobs call count (it was called once during initial mount)
    ;(window.vid2scribe.getJobs as ReturnType<typeof vi.fn>).mockClear()

    // Fire progress event - should NOT trigger getJobs
    act(() => { callback({ type: 'progress', pct: 50 }) })
    expect(window.vid2scribe.getJobs).not.toHaveBeenCalled()

    // Fire non-progress event - should trigger getJobs
    act(() => { callback({ type: 'done' }) })
    expect(window.vid2scribe.getJobs).toHaveBeenCalled()
  })

  it('prompts for yt-dlp update after the app update check', async () => {
    const { checkForUpdates } = await import('../../src/renderer/lib/updater')
    const { promptYtdlpUpdate } = await import('../../src/renderer/lib/ytdlpUpdater')
    render(<App />)
    await waitFor(() => expect(promptYtdlpUpdate).toHaveBeenCalled())
    expect(vi.mocked(checkForUpdates).mock.invocationCallOrder[0])
      .toBeLessThan(vi.mocked(promptYtdlpUpdate).mock.invocationCallOrder[0])
  })

  it('drag handle changes background on hover', async () => {
    await act(async () => { render(<App />) })

    await waitFor(() => {
      expect(screen.getByTestId('panel-resizer')).toBeInTheDocument()
    })

    const handle = screen.getByTestId('panel-resizer')
    fireEvent.mouseEnter(handle)
    expect(handle.style.background).toBe('var(--color-border-2)')

    fireEvent.mouseLeave(handle)
    expect(handle.style.background).toBe('var(--color-surface)')
  })
})
