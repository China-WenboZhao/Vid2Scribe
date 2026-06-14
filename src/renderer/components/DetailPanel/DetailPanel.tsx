import React from 'react'
import { useJobsStore } from '../../store/jobs'
import { EmptyState } from './EmptyState'
import { SpinnerView } from './SpinnerView'
import { SlidesReviewView } from './SlidesReviewView'

export function DetailPanel() {
  const { jobs, selectedJobId } = useJobsStore()
  const job = jobs.find(j => j.id === selectedJobId)

  if (!job) return (
    <div style={{ flex: 1, display: 'flex', flexDirection: 'column', background: 'var(--color-surface)', overflow: 'hidden' }}>
      <EmptyState />
    </div>
  )

  return (
    <div style={{ flex: 1, display: 'flex', flexDirection: 'column', background: 'var(--color-surface)', overflow: 'hidden' }}>
      {['running', 'paused', 'generating'].includes(job.state) && (
        <SpinnerView job={job} />
      )}
      {job.state === 'queued' && (
        <div style={{ flex: 1, display: 'flex', alignItems: 'center', justifyContent: 'center', flexDirection: 'column', gap: 8 }}>
          <div style={{ fontSize: 'var(--text-lg)', fontWeight: 'var(--weight-semibold)', color: 'var(--color-text-primary)' }}>{job.title}</div>
          <div style={{ fontSize: 'var(--text-base)', color: 'var(--color-text-tertiary)' }}>#{job.queuePosition} in queue</div>
        </div>
      )}
      {job.state === 'needs_review' && (
        <SlidesReviewView job={job} />
      )}
      {job.state === 'done' && (
        <div style={{ flex: 1, display: 'flex', alignItems: 'center', justifyContent: 'center' }}>
          <div style={{ fontSize: 'var(--text-base)', color: 'var(--color-text-tertiary)' }}>
            Notes editor coming in Plan 5
          </div>
        </div>
      )}
    </div>
  )
}
