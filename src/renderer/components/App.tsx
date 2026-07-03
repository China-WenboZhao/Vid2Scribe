import { useCallback, useEffect, useRef, useState } from 'react'
import { TitleBar } from './TitleBar'
import { ListPanel } from './ListPanel/ListPanel'
import { DetailPanel } from './DetailPanel/DetailPanel'
import { SettingsModal } from './SettingsModal/SettingsModal'
import { SetupPage } from './SetupPage'
import { useJobsStore } from '../store/jobs'
import { useSettingsStore } from '../store/settings'

const LIST_PANEL_MIN = 180
const LIST_PANEL_MAX = 480
const LIST_PANEL_DEFAULT = 260
const STORAGE_KEY = 'listPanelWidth'

function clamp(v: number, min: number, max: number) {
  return Math.max(min, Math.min(max, v))
}

export default function App() {
  const { setJobs } = useJobsStore()
  const { setSettings } = useSettingsStore()
  const [modelsReady, setModelsReady] = useState<boolean | null>(null)
  const [settingsOpen, setSettingsOpen] = useState(false)
  const [listWidth, setListWidth] = useState(() => {
    const stored = localStorage.getItem(STORAGE_KEY)
    return stored ? clamp(parseInt(stored, 10), LIST_PANEL_MIN, LIST_PANEL_MAX) : LIST_PANEL_DEFAULT
  })
  const dragging = useRef(false)
  const startX = useRef(0)
  const startWidth = useRef(listWidth)

  useEffect(() => {
    window.vid2scribe.checkModelsReady().then(r => setModelsReady(r.ready))
  }, [])

  useEffect(() => {
    if (!modelsReady) return
    window.vid2scribe.getJobs().then(setJobs)
    window.vid2scribe.readSettings().then(setSettings)
    const unsub = window.vid2scribe.onJobEvent(() => {
      window.vid2scribe.getJobs().then(setJobs)
    })
    return unsub
  }, [modelsReady])

  const onMouseDown = useCallback((e: React.MouseEvent) => {
    dragging.current = true
    startX.current = e.clientX
    startWidth.current = listWidth
    document.body.style.cursor = 'col-resize'
    document.body.style.userSelect = 'none'
  }, [listWidth])

  useEffect(() => {
    const onMove = (e: MouseEvent) => {
      if (!dragging.current) return
      const next = clamp(startWidth.current + e.clientX - startX.current, LIST_PANEL_MIN, LIST_PANEL_MAX)
      setListWidth(next)
    }
    const onUp = () => {
      if (!dragging.current) return
      dragging.current = false
      document.body.style.cursor = ''
      document.body.style.userSelect = ''
      setListWidth(w => {
        localStorage.setItem(STORAGE_KEY, String(w))
        return w
      })
    }
    window.addEventListener('mousemove', onMove)
    window.addEventListener('mouseup', onUp)
    return () => {
      window.removeEventListener('mousemove', onMove)
      window.removeEventListener('mouseup', onUp)
    }
  }, [])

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
