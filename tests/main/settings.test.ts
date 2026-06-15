import { describe, it, expect, beforeEach, afterEach } from 'vitest'
import { mkdtempSync, rmSync, writeFileSync } from 'fs'
import { join } from 'path'
import { tmpdir } from 'os'
import { readSettings, writeSettings } from '../../src/main/settings'

let tmpDir: string

beforeEach(() => {
  tmpDir = mkdtempSync(join(tmpdir(), 'vid2scribe-settings-test-'))
})

afterEach(() => {
  rmSync(tmpDir, { recursive: true })
})

const settingsPath = () => join(tmpDir, 'settings.json')

describe('readSettings', () => {
  it('returns defaults when file does not exist', () => {
    const settings = readSettings(settingsPath())
    expect(settings.skipSlidesReview).toBe(false)
    expect(settings.preferredAiBackend).toBe('auto')
    expect(settings.apiKeys).toEqual({})
    expect(settings.maxParallelJobs).toBe('auto')
  })

  it('returns saved values merged with defaults', () => {
    writeSettings(settingsPath(), { skipSlidesReview: true, preferredAiBackend: 'anthropic', apiKeys: { anthropic: 'sk-ant-test' }, exportDirectory: '/tmp', maxParallelJobs: 2 })
    const settings = readSettings(settingsPath())
    expect(settings.skipSlidesReview).toBe(true)
    expect(settings.preferredAiBackend).toBe('anthropic')
    expect(settings.apiKeys.anthropic).toBe('sk-ant-test')
  })

  it('fills in missing keys with defaults when file is partial', () => {
    const path = settingsPath()
    writeFileSync(path, JSON.stringify({ skipSlidesReview: true }))
    const settings = readSettings(path)
    expect(settings.skipSlidesReview).toBe(true)
    expect(settings.preferredAiBackend).toBe('auto')
  })
})

describe('writeSettings', () => {
  it('persists all fields', () => {
    const path = settingsPath()
    writeSettings(path, { skipSlidesReview: true, preferredAiBackend: 'openai', apiKeys: { openai: 'sk-test' }, exportDirectory: '/tmp/exports', maxParallelJobs: 3 })
    const loaded = readSettings(path)
    expect(loaded.exportDirectory).toBe('/tmp/exports')
    expect(loaded.apiKeys.openai).toBe('sk-test')
  })

  it('overwrites existing file', () => {
    const path = settingsPath()
    writeSettings(path, { skipSlidesReview: false, preferredAiBackend: 'auto', apiKeys: {}, exportDirectory: '', maxParallelJobs: 'auto' })
    writeSettings(path, { skipSlidesReview: true, preferredAiBackend: 'auto', apiKeys: {}, exportDirectory: '', maxParallelJobs: 'auto' })
    expect(readSettings(path).skipSlidesReview).toBe(true)
  })
})
