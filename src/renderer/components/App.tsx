import { useEffect } from 'react'
import { TitleBar } from './TitleBar'
import { ListPanel } from './ListPanel/ListPanel'
import { DetailPanel } from './DetailPanel/DetailPanel'
import { useJobsStore } from '../store/jobs'

export default function App() {
  const { setJobs } = useJobsStore()

  useEffect(() => {
    // Load persisted jobs on startup
    window.vid2scribe.getJobs().then(setJobs)

    // Subscribe to live sidecar events
    const unsub = window.vid2scribe.onJobEvent(() => {
      window.vid2scribe.getJobs().then(setJobs)
    })
    return unsub
  }, [])

  return (
    <div style={{ display: 'flex', flexDirection: 'column', height: '100vh', overflow: 'hidden' }}>
      <TitleBar />
      <div style={{ flex: 1, display: 'flex', overflow: 'hidden' }}>
        <ListPanel />
        <DetailPanel />
      </div>
    </div>
  )
}
