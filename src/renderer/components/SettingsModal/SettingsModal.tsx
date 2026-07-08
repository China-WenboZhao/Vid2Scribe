import { useState, useEffect } from 'react'
import type { AppSettings } from '../../types'
import { useSettingsStore } from '../../store/settings'
import './SettingsModal.css'

interface Props {
  isOpen: boolean
  onClose: () => void
}

const BACKEND_OPTIONS: { value: AppSettings['preferredAiBackend']; label: string }[] = [
  { value: 'auto', label: 'Auto-detect' },
  { value: 'claude-cli', label: 'Claude Code CLI' },
  { value: 'codex-cli', label: 'Codex CLI' },
  { value: 'anthropic', label: 'Anthropic API' },
  { value: 'openai', label: 'OpenAI API' },
  { value: 'openrouter', label: 'OpenRouter API' },
]

export function SettingsModal({ isOpen, onClose }: Props) {
  const { setSettings: setStoreSettings } = useSettingsStore()
  const [settings, setSettings] = useState<AppSettings | null>(null)

  useEffect(() => {
    if (!isOpen) return
    window.vid2scribe.readSettings().then(setSettings)
  }, [isOpen])

  if (!isOpen) return null

  const update = (patch: Partial<AppSettings>) =>
    setSettings(prev => prev ? { ...prev, ...patch } : prev)

  const updateApiKey = (provider: keyof AppSettings['apiKeys'], value: string) =>
    setSettings(prev => prev ? {
      ...prev,
      apiKeys: { ...prev.apiKeys, [provider]: value || undefined }
    } : prev)

  const handleSave = async () => {
    if (!settings) return
    await window.vid2scribe.writeSettings(settings)
    setStoreSettings(settings)
    onClose()
  }

  return (
    <div className="settings-overlay" onClick={onClose}>
      <div className="settings-panel" onClick={e => e.stopPropagation()}>
        <div className="settings-header">
          <span className="settings-title">Settings</span>
        </div>

        {settings && <div className="settings-body">
          <div className="settings-section">
            <div className="settings-section-title">Pipeline</div>
            <div className="settings-row">
              <div style={{ flex: 1 }}>
                <div className="settings-label">Skip Slides Review</div>
                <div className="settings-description">Automatically confirm extracted slides without manual review</div>
              </div>
              <label className="settings-toggle">
                <input
                  type="checkbox"
                  checked={settings.skipSlidesReview}
                  onChange={e => update({ skipSlidesReview: e.target.checked })}
                />
                <div className="settings-toggle-track" />
                <div className="settings-toggle-thumb" />
              </label>
            </div>
            {/* TODO: Re-enable once advanced generation is validated against basic approach
            <div className="settings-row">
              <div style={{ flex: 1 }}>
                <div className="settings-label">Advanced Notes Generation</div>
                <div className="settings-description">Pass slides to the LLM for better visual understanding (formulas, diagrams). Uses more tokens but produces higher fidelity notes.</div>
              </div>
              <label className="settings-toggle">
                <input
                  type="checkbox"
                  checked={settings.advancedNotesGeneration}
                  onChange={e => update({ advancedNotesGeneration: e.target.checked })}
                />
                <div className="settings-toggle-track" />
                <div className="settings-toggle-thumb" />
              </label>
            </div>
            */}
          </div>

          <div className="settings-section">
            <div className="settings-section-title">AI Backend</div>
            <div className="settings-row">
              <div className="settings-label">Preferred Backend</div>
              <select
                className="settings-select"
                value={settings.preferredAiBackend}
                onChange={e => update({ preferredAiBackend: e.target.value as AppSettings['preferredAiBackend'] })}
              >
                {BACKEND_OPTIONS.map(opt => (
                  <option key={opt.value} value={opt.value}>{opt.label}</option>
                ))}
              </select>
            </div>

            <div className="settings-row">
              <div className="settings-label" style={{ minWidth: 120 }}>Anthropic API Key</div>
              <input
                className="settings-input masked"
                type="text"
                placeholder="sk-ant-..."
                value={settings.apiKeys.anthropic || ''}
                onChange={e => updateApiKey('anthropic', e.target.value)}
              />
            </div>

            <div className="settings-row">
              <div className="settings-label" style={{ minWidth: 120 }}>OpenAI API Key</div>
              <input
                className="settings-input masked"
                type="text"
                placeholder="sk-..."
                value={settings.apiKeys.openai || ''}
                onChange={e => updateApiKey('openai', e.target.value)}
              />
            </div>

            <div className="settings-row">
              <div className="settings-label" style={{ minWidth: 120 }}>OpenRouter API Key</div>
              <input
                className="settings-input masked"
                type="text"
                placeholder="sk-or-..."
                value={settings.apiKeys.openrouter || ''}
                onChange={e => updateApiKey('openrouter', e.target.value)}
              />
            </div>
          </div>

          <div className="settings-section">
            <div className="settings-section-title">Download</div>
            <div className="settings-row">
              <div style={{ flex: 1 }}>
                <div className="settings-label">Browser for Cookies</div>
                <div className="settings-description">Read login sessions and impersonate this browser for video downloads</div>
              </div>
              <select
                className="settings-select"
                value={settings.browserForCookies}
                onChange={e => update({ browserForCookies: e.target.value as AppSettings['browserForCookies'] })}
              >
                <option value="chrome">Chrome</option>
                <option value="firefox">Firefox</option>
              </select>
            </div>
          </div>

          <div className="settings-section">
            <div className="settings-section-title">Export</div>
            <div className="settings-row">
              <div className="settings-label">Quick Export Format</div>
              <select
                className="settings-select"
                value={settings.quickExportFormat}
                onChange={e => update({ quickExportFormat: e.target.value as AppSettings['quickExportFormat'] })}
              >
                <option value="md">Markdown (.md)</option>
                <option value="pdf">PDF</option>
              </select>
            </div>
          </div>
        </div>}

        {settings && <div className="settings-footer">
          <button className="settings-btn-cancel" onClick={onClose}>Cancel</button>
          <button className="settings-btn-save" onClick={handleSave}>Save</button>
        </div>}
      </div>
    </div>
  )
}
