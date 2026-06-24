import { useState } from 'react'
import type { Job } from '../../types'
import { useJobsStore } from '../../store/jobs'

interface Props { job: Job }

export function ErrorView({ job }: Props) {
  const { setJobs } = useJobsStore()
  const [loading, setLoading] = useState(false)

  const handleRetry = async () => {
    if (loading) return
    setLoading(true)
    try {
      await window.vid2scribe.resumeJob(job.id)
      window.vid2scribe.getJobs().then(setJobs)
    } finally {
      setLoading(false)
    }
  }

  const handleDelete = async () => {
    await window.vid2scribe.deleteJob(job.id)
    window.vid2scribe.getJobs().then(setJobs)
  }

  return (
    <div style={{ flex: 1, display: 'flex', flexDirection: 'column', alignItems: 'center', justifyContent: 'center', gap: 14, background: 'var(--color-surface)', padding: '0 24px' }}>
      <div style={{ fontSize: 28, color: 'var(--color-danger)' }}>⚠</div>
      <div style={{ fontSize: 'var(--text-lg)', fontWeight: 'var(--weight-semibold)', color: 'var(--color-text-primary)' }}>
        {job.title}
      </div>
      <div style={{ fontSize: 'var(--text-base)', fontWeight: 'var(--weight-medium)', color: 'var(--color-danger)' }}>
        Processing Failed
      </div>
      {job.errorMessage && (
        <div style={{
          fontSize: 'var(--text-sm)',
          color: 'var(--color-text-secondary)',
          background: 'var(--color-surface-2)',
          borderRadius: 'var(--radius-md)',
          padding: '10px 14px',
          fontFamily: 'monospace',
          maxWidth: 480,
          width: '100%',
          wordBreak: 'break-word',
          whiteSpace: 'pre-wrap',
        }}>
          {job.errorMessage}
        </div>
      )}
      <div style={{ display: 'flex', gap: 8, marginTop: 4 }}>
        <button
          onClick={handleRetry}
          disabled={loading}
          style={{ fontSize: 'var(--text-sm)', fontWeight: 'var(--weight-medium)', padding: '6px 14px', borderRadius: 'var(--radius-pill)', background: 'var(--color-accent)', color: 'white', border: 'none', cursor: loading ? 'not-allowed' : 'pointer', opacity: loading ? 0.6 : 1 }}
        >
          ↺ Retry
        </button>
        <button
          onClick={handleDelete}
          style={{ fontSize: 'var(--text-sm)', fontWeight: 'var(--weight-medium)', padding: '6px 14px', borderRadius: 'var(--radius-pill)', background: 'var(--color-surface-2)', color: 'var(--color-danger)', border: 'none', cursor: 'pointer' }}
        >
          🗑 Delete
        </button>
      </div>
    </div>
  )
}
