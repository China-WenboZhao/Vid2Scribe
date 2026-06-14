import { useJobsStore } from '../../store/jobs'
import { EmptyState } from './EmptyState'

export function DetailPanel() {
  const { jobs, selectedJobId } = useJobsStore()
  const job = jobs.find(j => j.id === selectedJobId)

  return (
    <div style={{ flex: 1, display: 'flex', flexDirection: 'column', background: 'var(--color-surface)', overflow: 'hidden' }}>
      {!job ? <EmptyState /> : (
        <div style={{ flex: 1, display: 'flex', alignItems: 'center', justifyContent: 'center' }}>
          <div style={{ fontSize: 'var(--text-base)', color: 'var(--color-text-tertiary)' }}>
            {job.title} — {job.state}
          </div>
        </div>
      )}
    </div>
  )
}
