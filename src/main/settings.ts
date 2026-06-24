import { readFileSync, writeFileSync, existsSync, renameSync } from 'fs'
import type { AppSettings } from '../renderer/types'

export const DEFAULT_SETTINGS: AppSettings = {
  skipSlidesReview: false,
  preferredAiBackend: 'auto',
  apiKeys: {},
  exportDirectory: '',
  maxParallelJobs: 'auto',
  quickExportFormat: 'md',
  browserForCookies: 'chrome',
}

export function readSettings(settingsPath: string): AppSettings {
  if (!existsSync(settingsPath)) return { ...DEFAULT_SETTINGS }
  try {
    const raw = JSON.parse(readFileSync(settingsPath, 'utf-8'))
    return {
      ...DEFAULT_SETTINGS,
      ...raw,
      apiKeys: { ...DEFAULT_SETTINGS.apiKeys, ...(raw.apiKeys ?? {}) },
    }
  } catch {
    return { ...DEFAULT_SETTINGS }
  }
}

export function writeSettings(settingsPath: string, settings: AppSettings): void {
  const tmp = settingsPath + '.tmp'
  writeFileSync(tmp, JSON.stringify(settings, null, 2), 'utf-8')
  renameSync(tmp, settingsPath)
}
