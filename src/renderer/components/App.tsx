import { useEffect, useState } from 'react'
import { checkForUpdates } from '../lib/updater'
import { promptYtdlpUpdate } from '../lib/ytdlpUpdater'
import { TitleBar } from './TitleBar'
import { ListPanel } from './ListPanel/ListPanel'
import { DetailPanel } from './DetailPanel/DetailPanel'
import { SettingsModal } from './SettingsModal/SettingsModal'
import { SetupPage } from './SetupPage'
import { useJobsStore } from '../store/jobs'
import { useSettingsStore } from '../store/settings'
import { useDragResize } from '../lib/useDragResize'

const LIST_PANEL_MIN = 180
const LIST_PANEL_MAX = 480
const LIST_PANEL_DEFAULT = 260
const STORAGE_KEY = 'listPanelWidth'

export default function App() {
  const { setJobs } = useJobsStore()
  const { setSettings } = useSettingsStore()
  const [modelsReady, setModelsReady] = useState<boolean | null>(null)
  const [settingsOpen, setSettingsOpen] = useState(false)
  const { width: listWidth, onMouseDown } = useDragResize({
    min: LIST_PANEL_MIN, max: LIST_PANEL_MAX, initial: LIST_PANEL_DEFAULT,
    storageKey: STORAGE_KEY, direction: 'right',
  })

  useEffect(() => {
    window.vid2scribe.checkModelsReady().then(r => setModelsReady(r.ready))
    checkForUpdates().finally(() => promptYtdlpUpdate())
  }, [])

  useEffect(() => {
    if (!modelsReady) return
    window.vid2scribe.getJobs().then(setJobs)
    window.vid2scribe.readSettings().then(setSettings)
    const unsubEvent = window.vid2scribe.onJobEvent((event: unknown) => {
      const e = event as { type?: string }
      if (e.type !== 'progress') {
        window.vid2scribe.getJobs().then(setJobs)
      }
    })
    const unsubChanged = window.vid2scribe.onJobsChanged(() => {
      window.vid2scribe.getJobs().then(setJobs)
    })
    return () => { unsubEvent(); unsubChanged() }
  }, [modelsReady])

  if (modelsReady === null) return null // loading
  if (!modelsReady) return <SetupPage onComplete={() => setModelsReady(true)} />

  return (
    <div style={{ display: 'flex', flexDirection: 'column', height: '100vh', overflow: 'hidden' }}>
      <TitleBar onSettings={() => setSettingsOpen(true)} />
      <div style={{ flex: 1, display: 'flex', overflow: 'hidden' }}>
        <ListPanel width={listWidth} />
        {/* Drag handle */}
        <div
          data-testid="panel-resizer"
          onMouseDown={onMouseDown}
          style={{
            width: 4, flexShrink: 0, cursor: 'col-resize',
            background: 'var(--color-surface)',
            transition: 'background 0.15s',
          }}
          onMouseEnter={e => (e.currentTarget.style.background = 'var(--color-border-2)')}
          onMouseLeave={e => (e.currentTarget.style.background = 'var(--color-surface)')}
        />
        <DetailPanel />
      </div>
      <SettingsModal isOpen={settingsOpen} onClose={() => setSettingsOpen(false)} />
    </div>
  )
}
