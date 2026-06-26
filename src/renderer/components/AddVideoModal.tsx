import { useState } from 'react'
import { useJobsStore } from '../store/jobs'

interface Props {
  onClose: () => void
}

function isValidUrl(url: string): boolean {
  try { new URL(url); return true } catch { return false }
}

export function AddVideoModal({ onClose }: Props) {
  const [url, setUrl] = useState('')
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(false)
  const { setJobs } = useJobsStore()

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!isValidUrl(url)) { setError('Please enter a valid URL'); return }
    setLoading(true)
    try {
      await window.vid2scribe.addJob(url)
      const jobs = await window.vid2scribe.getJobs()
      setJobs(jobs)
      onClose()
    } catch (err) {
      setError('Failed to add video. Check the URL and try again.')
    } finally {
      setLoading(false)
    }
  }

  const handleBrowseFile = async () => {
    setLoading(true)
    try {
      const job = await window.vid2scribe.addLocalVideo()
      if (job) {
        const jobs = await window.vid2scribe.getJobs()
        setJobs(jobs)
        onClose()
      }
    } catch (err) {
      setError('Failed to add local video file.')
    } finally {
      setLoading(false)
    }
  }

  return (
    <div style={{
      position: 'fixed', inset: 0, background: 'rgba(0,0,0,0.3)', backdropFilter: 'blur(4px)',
      display: 'flex', alignItems: 'center', justifyContent: 'center', zIndex: 100,
    }}
      onClick={onClose}
    >
      <div
        style={{
          background: 'white', borderRadius: 'var(--radius-xl)', padding: 24, width: 480,
          boxShadow: 'var(--shadow-lg)',
        }}
        onClick={e => e.stopPropagation()}
      >
        <div style={{ fontSize: 'var(--text-lg)', fontWeight: 'var(--weight-semibold)', marginBottom: 16 }}>Add Video</div>
        <form onSubmit={handleSubmit}>
          <input
            autoFocus
            type="text"
            placeholder="https://www.youtube.com/watch?v=..."
            value={url}
            onChange={e => { setUrl(e.target.value); setError('') }}
            style={{
              width: '100%', border: `1.5px solid ${error ? 'var(--color-danger)' : 'var(--color-border-2)'}`,
              borderRadius: 'var(--radius-md)', padding: '10px 12px',
              fontSize: 'var(--text-base)', marginBottom: 8,
            }}
          />
          {error && <div style={{ fontSize: 'var(--text-xs)', color: 'var(--color-danger)', marginBottom: 8 }}>{error}</div>}
          <div style={{ display: 'flex', alignItems: 'center', gap: 8, marginTop: 12 }}>
            <button type="button" onClick={handleBrowseFile} disabled={loading}
              style={{ padding: '8px 16px', borderRadius: 'var(--radius-pill)', background: 'var(--color-surface-2)', color: 'var(--color-text-secondary)', border: 'none', cursor: 'pointer', fontSize: 'var(--text-sm)', fontWeight: 'var(--weight-medium)' }}>
              Browse File…
            </button>
            <div style={{ flex: 1 }} />
            <button type="button" onClick={onClose}
              style={{ padding: '8px 16px', borderRadius: 'var(--radius-pill)', background: 'var(--color-surface-2)', color: 'var(--color-text-secondary)', border: 'none', cursor: 'pointer', fontSize: 'var(--text-sm)', fontWeight: 'var(--weight-medium)' }}>
              Cancel
            </button>
            <button type="submit" disabled={loading}
              style={{ padding: '8px 16px', borderRadius: 'var(--radius-pill)', background: 'var(--color-accent)', color: 'white', border: 'none', cursor: 'pointer', fontSize: 'var(--text-sm)', fontWeight: 'var(--weight-medium)', opacity: loading ? 0.7 : 1 }}>
              {loading ? 'Adding…' : 'Add Video'}
            </button>
          </div>
        </form>
      </div>
    </div>
  )
}
