import React from 'react'
import { useJobsStore } from '../../store/jobs'
import { EmptyState } from './EmptyState'
import { SpinnerView } from './SpinnerView'

export function DetailPanel() {
  const { jobs, selectedJobId } = useJobsStore()
  const job = jobs.find(j => j.id === selectedJobId)

  if (!job) return (
    <div style={{ flex: 1, display: 'flex', flexDirection: 'column', background: 'var(--color-surface)', overflow: 'hidden' }}>
      <EmptyState />
    </div>
  )

  const showSpinner = ['running', 'paused'].includes(job.state)

  return (
    <div style={{ flex: 1, display: 'flex', flexDirection: 'column', background: 'var(--color-surface)', overflow: 'hidden' }}>
      {showSpinner && <SpinnerView job={job} />}
      {job.state === 'queued' && (
        <div style={{ flex: 1, display: 'flex', alignItems: 'center', justifyContent: 'center', flexDirection: 'column', gap: 8 }}>
          <div style={{ fontSize: 'var(--text-lg)', fontWeight: 'var(--weight-semibold)', color: 'var(--color-text-primary)' }}>{job.title}</div>
          <div style={{ fontSize: 'var(--text-base)', color: 'var(--color-text-tertiary)' }}>#{job.queuePosition} in queue</div>
        </div>
      )}
      {(job.state === 'needs_review' || job.state === 'done') && (
        <div style={{ flex: 1, display: 'flex', alignItems: 'center', justifyContent: 'center' }}>
          <div style={{ fontSize: 'var(--text-base)', color: 'var(--color-text-tertiary)' }}>
            {job.state === 'needs_review' ? 'Slides review coming in Plan 3' : 'Notes editor coming in Plan 5'}
          </div>
        </div>
      )}
    </div>
  )
}
