import { describe, it, expect, vi, beforeEach } from 'vitest'
import { check } from '@tauri-apps/plugin-updater'
import { ask, message } from '@tauri-apps/plugin-dialog'
import { relaunch } from '@tauri-apps/plugin-process'
import { checkForUpdates } from '../../src/renderer/lib/updater'

vi.mock('@tauri-apps/plugin-updater', () => ({ check: vi.fn() }))
vi.mock('@tauri-apps/plugin-dialog', () => ({ ask: vi.fn(), message: vi.fn() }))
vi.mock('@tauri-apps/plugin-process', () => ({ relaunch: vi.fn() }))

const makeUpdate = (install: () => Promise<void> = async () => {}) =>
  ({ version: '1.0.1', downloadAndInstall: vi.fn(install) })

beforeEach(() => {
  vi.mocked(check).mockReset()
  vi.mocked(ask).mockReset()
  vi.mocked(message).mockReset()
  vi.mocked(relaunch).mockReset()
})

describe('checkForUpdates', () => {
  it('does nothing when no update is available', async () => {
    vi.mocked(check).mockResolvedValue(null)
    await checkForUpdates()
    expect(ask).not.toHaveBeenCalled()
  })

  it('does not install when the user declines', async () => {
    const update = makeUpdate()
    vi.mocked(check).mockResolvedValue(update as never)
    vi.mocked(ask).mockResolvedValue(false)
    await checkForUpdates()
    expect(update.downloadAndInstall).not.toHaveBeenCalled()
    expect(relaunch).not.toHaveBeenCalled()
  })

  it('installs then relaunches when the user accepts', async () => {
    const update = makeUpdate()
    vi.mocked(check).mockResolvedValue(update as never)
    vi.mocked(ask).mockResolvedValue(true)
    await checkForUpdates()
    expect(update.downloadAndInstall).toHaveBeenCalled()
    expect(relaunch).toHaveBeenCalled()
    expect(message).not.toHaveBeenCalled()
  })

  it('shows the error and does not relaunch when install fails', async () => {
    const update = makeUpdate(async () => { throw new Error('signature mismatch') })
    vi.mocked(check).mockResolvedValue(update as never)
    vi.mocked(ask).mockResolvedValue(true)
    await checkForUpdates()
    expect(relaunch).not.toHaveBeenCalled()
    expect(vi.mocked(message).mock.calls[0][0]).toBe('Update failed: signature mismatch')
  })

  it('stays silent when the check itself fails', async () => {
    vi.mocked(check).mockRejectedValue(new Error('offline'))
    await expect(checkForUpdates()).resolves.toBeUndefined()
    expect(message).not.toHaveBeenCalled()
  })

  it('rethrows check failures when not silent', async () => {
    vi.mocked(check).mockRejectedValue(new Error('offline'))
    await expect(checkForUpdates(false)).rejects.toThrow('offline')
  })
})
