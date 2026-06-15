import React, { useEffect, useState } from 'react'
import { TitleBar } from './TitleBar'
import { ListPanel } from './ListPanel/ListPanel'
import { DetailPanel } from './DetailPanel/DetailPanel'
import { SettingsModal } from './SettingsModal/SettingsModal'
import { useJobsStore } from '../store/jobs'

export default function App() {
  const { setJobs } = useJobsStore()
  const [settingsOpen, setSettingsOpen] = useState(false)

  useEffect(() => {
    window.vid2scribe.getJobs().then(setJobs)
    const unsub = window.vid2scribe.onJobEvent(() => {
      window.vid2scribe.getJobs().then(setJobs)
    })
    return unsub
  }, [])

  return (
    <div style={{ display: 'flex', flexDirection: 'column', height: '100vh', overflow: 'hidden' }}>
      <TitleBar onSettings={() => setSettingsOpen(true)} />
      <div style={{ flex: 1, display: 'flex', overflow: 'hidden' }}>
        <ListPanel />
        <DetailPanel />
      </div>
      <SettingsModal isOpen={settingsOpen} onClose={() => setSettingsOpen(false)} />
    </div>
  )
}
