import { describe, it, expect, vi, beforeEach } from 'vitest'
import { ask, message } from '@tauri-apps/plugin-dialog'
import { promptYtdlpUpdate } from '../../src/renderer/lib/ytdlpUpdater'

vi.mock('@tauri-apps/plugin-dialog', () => ({ ask: vi.fn(), message: vi.fn() }))

let listeners: Array<(e: unknown) => void>
const emit = (e: unknown) => listeners.forEach(l => l(e))

beforeEach(() => {
  listeners = []
  vi.mocked(ask).mockReset()
  vi.mocked(message).mockReset()
  vi.stubGlobal('vid2scribe', {
    onJobEvent: vi.fn((cb: (e: unknown) => void) => {
      listeners.push(cb)
      return () => { listeners = listeners.filter(l => l !== cb) }
    }),
    checkYtdlpUpdate: vi.fn().mockResolvedValue(undefined),
    installYtdlpUpdate: vi.fn().mockResolvedValue(undefined),
  })
})

const fast = { checkTimeoutMs: 50, installTimeoutMs: 50 }

describe('promptYtdlpUpdate', () => {
  it('does nothing when no update event arrives', async () => {
    await promptYtdlpUpdate(fast)
    expect(window.vid2scribe.checkYtdlpUpdate).toHaveBeenCalled()
    expect(ask).not.toHaveBeenCalled()
    expect(listeners).toHaveLength(0)
  })

  it('subscribes before sending the check', async () => {
    vi.mocked(window.vid2scribe.checkYtdlpUpdate).mockImplementation(async () => {
      expect(listeners).toHaveLength(1)
    })
    await promptYtdlpUpdate(fast)
  })

  it('ignores unrelated events', async () => {
    vi.mocked(window.vid2scribe.checkYtdlpUpdate).mockImplementation(async () => {
      emit({ type: 'progress' })
    })
    await promptYtdlpUpdate(fast)
    expect(ask).not.toHaveBeenCalled()
  })

  it('asks and stops when user cancels', async () => {
    vi.mocked(window.vid2scribe.checkYtdlpUpdate).mockImplementation(async () => {
      emit({ type: 'ytdlp_update_available', current: '2026.11.23', latest: '2026.12.5' })
    })
    vi.mocked(ask).mockResolvedValue(false)
    await promptYtdlpUpdate(fast)
    expect(vi.mocked(ask).mock.calls[0][0]).toContain('2026.12.5')
    expect(window.vid2scribe.installYtdlpUpdate).not.toHaveBeenCalled()
    expect(message).not.toHaveBeenCalled()
  })

  it('installs and reports success', async () => {
    vi.mocked(window.vid2scribe.checkYtdlpUpdate).mockImplementation(async () => {
      emit({ type: 'ytdlp_update_available', current: '2026.11.23', latest: '2026.12.5' })
    })
    vi.mocked(ask).mockResolvedValue(true)
    vi.mocked(window.vid2scribe.installYtdlpUpdate).mockImplementation(async () => {
      emit({ type: 'ytdlp_update_result', ok: true, version: '2026.12.5', error: '' })
    })
    await promptYtdlpUpdate(fast)
    expect(window.vid2scribe.installYtdlpUpdate).toHaveBeenCalledWith('2026.12.5')
    expect(vi.mocked(message).mock.calls[0][0]).toBe('yt-dlp updated to 2026.12.5.')
  })

  it('reports install failure', async () => {
    vi.mocked(window.vid2scribe.checkYtdlpUpdate).mockImplementation(async () => {
      emit({ type: 'ytdlp_update_available', current: '1', latest: '2' })
    })
    vi.mocked(ask).mockResolvedValue(true)
    vi.mocked(window.vid2scribe.installYtdlpUpdate).mockImplementation(async () => {
      emit({ type: 'ytdlp_update_result', ok: false, version: '2', error: 'SHA-256 mismatch' })
    })
    await promptYtdlpUpdate(fast)
    expect(vi.mocked(message).mock.calls[0][0]).toBe('yt-dlp update failed: SHA-256 mismatch')
  })

  it('shows background-running message when install times out', async () => {
    vi.mocked(window.vid2scribe.checkYtdlpUpdate).mockImplementation(async () => {
      emit({ type: 'ytdlp_update_available', current: '1', latest: '2' })
    })
    vi.mocked(ask).mockResolvedValue(true)
    await promptYtdlpUpdate(fast)
    expect(vi.mocked(message).mock.calls[0][0]).toBe(
      'yt-dlp update is still running in the background. Restart Vid2Scribe in a few minutes.',
    )
    expect(vi.mocked(message).mock.calls[0][1]).toMatchObject({ title: 'yt-dlp Update', kind: 'info' })
  })

  it('swallows errors from the bridge', async () => {
    vi.mocked(window.vid2scribe.checkYtdlpUpdate).mockRejectedValue(new Error('Sidecar not running'))
    await expect(promptYtdlpUpdate(fast)).resolves.toBeUndefined()
    expect(listeners).toHaveLength(0)
  })
})
