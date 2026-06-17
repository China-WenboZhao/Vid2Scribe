import React from 'react'
import { useJobsStore } from '../../store/jobs'
import { PipelineBar } from './PipelineBar'
import type { Job } from '../../types'

interface Props {
  job: Job
  bulkMode: boolean
  checked: boolean
  onCheck: (id: string, checked: boolean) => void
}

function statusText(job: Job): React.ReactNode {
  if (job.state === 'queued')       return <span style={{ color: 'var(--color-text-disabled)', fontSize: 10 }}>#{job.queuePosition} in queue</span>
  if (job.state === 'paused')       return <span style={{ color: 'var(--color-text-disabled)', fontSize: 10 }}>⏸ Paused</span>
  if (job.state === 'needs_review') return <span style={{ color: 'var(--color-warning)', fontSize: 10 }}>✎ Review slides</span>
  if (job.state === 'done')         return <span style={{ color: 'var(--color-success)', fontSize: 10 }}>✓ Done</span>
  return null
}

function quickAction(job: Job): { label: string; color?: string; action: () => Promise<void> } | null {
  if (job.state === 'running')      return { label: '⏸', action: () => window.vid2scribe.pauseJob(job.id) }
  if (job.state === 'paused')       return { label: '▶', action: () => window.vid2scribe.resumeJob(job.id) }
  if (job.state === 'queued')       return { label: '↑ Top', action: () => window.vid2scribe.moveToTop(job.id) }
  if (job.state === 'needs_review') return { label: 'Review →', color: 'var(--color-warning)', action: async () => {} }
  if (job.state === 'done')         return { label: '⬇ Export', action: async () => {} }
  return null
}

export function JobRow({ job, bulkMode, checked, onCheck }: Props) {
  const { selectedJobId, setSelectedJobId, setJobs } = useJobsStore()
  const isSelected = selectedJobId === job.id
  const action = quickAction(job)
  const showPipeline = ['running', 'paused', 'generating', 'needs_review'].includes(job.state)
  const [hovered, setHovered] = React.useState(false)

  const handleAction = async (e: React.MouseEvent) => {
    e.stopPropagation()
    if (!action) return
    await action.action()
    window.vid2scribe.getJobs().then(setJobs)
  }

  return (
    <div
      onClick={() => setSelectedJobId(job.id)}
      onMouseEnter={() => setHovered(true)}
      onMouseLeave={() => setHovered(false)}
      style={{
        borderRadius: 'var(--radius-md)',
        padding: '8px 10px',
        display: 'flex',
        alignItems: 'center',
        gap: 8,
        cursor: 'pointer',
        background: isSelected
          ? 'var(--color-accent-bg)'
          : hovered
          ? 'rgba(0,0,0,0.04)'
          : 'transparent',
        opacity: job.state === 'queued' ? 0.65 : 1,
      }}
    >
      {/* Checkbox */}
      <div
        onClick={(e) => { e.stopPropagation(); onCheck(job.id, !checked) }}
        style={{
          width: 16, height: 16, borderRadius: 4, flexShrink: 0,
          border: `1.5px solid ${checked ? 'var(--color-accent)' : 'var(--color-border-2)'}`,
          background: checked ? 'var(--color-accent)' : 'transparent',
          display: 'flex', alignItems: 'center', justifyContent: 'center',
          opacity: bulkMode || hovered || checked ? 1 : 0,
          transition: 'opacity 0.1s',
          fontSize: 9, color: 'white',
        }}
      >
        {checked ? '✓' : ''}
      </div>

      {/* Info */}
      <div style={{ flex: 1, minWidth: 0 }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: 3, minWidth: 0 }}>
          <div style={{ fontSize: 'var(--text-sm)', fontWeight: 'var(--weight-medium)', color: 'var(--color-text-primary)', whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis', flex: 1, minWidth: 0 }}>
            {job.title}
          </div>
          <button
            aria-label="Open URL"
            onClick={(e) => { e.stopPropagation(); window.vid2scribe.openExternal(job.url) }}
            style={{
              flexShrink: 0, background: 'none', border: 'none', padding: '0 2px',
              cursor: 'pointer', color: 'var(--color-text-tertiary)',
              fontSize: 10, lineHeight: 1,
              opacity: hovered ? 1 : 0,
              transition: 'opacity 0.1s',
            }}
          >↗</button>
        </div>
        {showPipeline && <PipelineBar completedStages={job.completedStages} currentStage={job.currentStage} stagePct={job.stagePct} />}
        {statusText(job) && <div style={{ marginTop: 2 }}>{statusText(job)}</div>}
      </div>

      {/* Quick action */}
      {action && (hovered || bulkMode) && (
        <button
          onClick={handleAction}
          style={{
            fontSize: 'var(--text-xs)',
            fontWeight: 'var(--weight-medium)',
            padding: '3px 8px',
            borderRadius: 'var(--radius-sm)',
            background: 'var(--color-surface-2)',
            color: action.color ?? 'var(--color-text-secondary)',
            border: 'none',
            flexShrink: 0,
            whiteSpace: 'nowrap',
          }}
        >
          {action.label}
        </button>
      )}
    </div>
  )
}
