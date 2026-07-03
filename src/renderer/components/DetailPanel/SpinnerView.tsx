import type { Job } from '../../types'
import { useJobsStore } from '../../store/jobs'

interface Props { job: Job }

export function SpinnerView({ job }: Props) {
  const { setJobs } = useJobsStore()
  const handlePause = async () => {
    await window.vid2scribe.pauseJob(job.id)
    window.vid2scribe.getJobs().then(setJobs)
  }

  const handleResume = async () => {
    await window.vid2scribe.resumeJob(job.id)
    window.vid2scribe.getJobs().then(setJobs)
  }

  const handleDelete = async () => {
    await window.vid2scribe.deleteJob(job.id)
    window.vid2scribe.getJobs().then(setJobs)
  }

  return (
    <div style={{ flex: 1, display: 'flex', flexDirection: 'column', alignItems: 'center', justifyContent: 'center', gap: 14, background: 'var(--color-surface)' }}>
      <div style={{
        width: 36, height: 36,
        border: '3px solid var(--color-surface-3)',
        borderTopColor: 'var(--color-accent)',
        borderRadius: '50%',
        animation: job.state === 'waiting' ? 'none' : 'spin 0.8s linear infinite',
        opacity: job.state === 'waiting' ? 0.4 : 1,
      }} />
      <style>{`@keyframes spin { to { transform: rotate(360deg); } }`}</style>
      <div style={{ fontSize: 'var(--text-lg)', fontWeight: 'var(--weight-semibold)', color: 'var(--color-text-primary)' }}>
        {job.title}
      </div>
      <div style={{ fontSize: 'var(--text-base)', color: 'var(--color-text-tertiary)' }}>
        {job.state === 'paused'
          ? 'Paused'
          : job.state === 'waiting'
          ? `Waiting Resource · ${({ download: 'DL', extract: 'EXT', transcribe: 'TRANS', generate: 'GEN' } as Record<string, string>)[job.currentStage ?? ''] ?? '…'}`
          : job.currentStage === 'generate'
          ? 'In Progress · GEN'
          : `In Progress · ${({ download: 'DL', extract: 'EXT', transcribe: 'TRANS', generate: 'GEN' } as Record<string, string>)[job.currentStage ?? ''] ?? '…'}`}
      </div>
      <div style={{ display: 'flex', gap: 8, marginTop: 4 }}>
        {['running', 'waiting'].includes(job.state) && (
          <button
            onClick={handlePause}
            style={{ fontSize: 'var(--text-sm)', fontWeight: 'var(--weight-medium)', padding: '6px 14px', borderRadius: 'var(--radius-pill)', background: 'var(--color-surface-2)', color: 'var(--color-text-secondary)', border: 'none', cursor: 'pointer' }}
          >
            ⏸ Pause
          </button>
        )}
        {job.state === 'paused' && (
          <button
            onClick={handleResume}
            style={{ fontSize: 'var(--text-sm)', fontWeight: 'var(--weight-medium)', padding: '6px 14px', borderRadius: 'var(--radius-pill)', background: 'var(--color-accent)', color: 'white', border: 'none', cursor: 'pointer' }}
          >
            ▶ Resume
          </button>
        )}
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
