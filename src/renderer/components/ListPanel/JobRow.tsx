import { useState, type ReactNode, type MouseEvent } from 'react'
import { useJobsStore } from '../../store/jobs'
import { useSettingsStore } from '../../store/settings'
import { PipelineBar } from './PipelineBar'
import type { Job } from '../../types'

const STAGE_LABEL: Record<string, string> = { download: 'DL', extract: 'EXT', generate: 'GEN' }

function statusText(job: Job): ReactNode {
  if (job.state === 'running') {
    const stageLabel = job.currentStage ? (STAGE_LABEL[job.currentStage] ?? '') : ''
    const label = stageLabel ? `In Progress · ${stageLabel}` : 'In Progress'
    return <span style={{ color: 'var(--color-accent)', fontSize: 10 }}>⟳ {label}</span>
  }
  if (job.state === 'waiting') {
    const stageLabel = job.currentStage ? (STAGE_LABEL[job.currentStage] ?? '') : ''
    const label = stageLabel ? `Waiting Resource · ${stageLabel}` : 'Waiting Resource'
    return <span style={{ color: 'var(--color-purple)', fontSize: 10 }}>⏳ {label}</span>
  }
  if (job.state === 'paused')       return <span style={{ color: 'var(--color-text-disabled)', fontSize: 10 }}>▶ Paused</span>
  if (job.state === 'error')        return <span style={{ color: 'var(--color-danger)', fontSize: 10 }}>⚠ Error</span>
  if (job.state === 'needs_review') return <span style={{ color: 'var(--color-warning)', fontSize: 10 }}>✎ Review slides</span>
  if (job.state === 'done')         return <span style={{ color: 'var(--color-success)', fontSize: 10 }}>✓ Done</span>
  return null
}

export function JobRow({ job, bulkMode, checked, onCheck }: Props) {
  const { selectedJobId, setSelectedJobId, setJobs } = useJobsStore()
  const { settings } = useSettingsStore()
  const isSelected = selectedJobId === job.id
  const showPipeline = ['running', 'waiting', 'paused', 'error', 'needs_review'].includes(job.state)
  const [hovered, setHovered] = useState(false)
  const [actionLoading, setActionLoading] = useState(false)

  const quickAction: { label: string; color?: string; action: () => Promise<void> } | null = (() => {
    if (job.state === 'running')
      return { label: '⏸', action: () => window.vid2scribe.pauseJob(job.id) }
    if (job.state === 'waiting')
      return { label: '⏸', action: () => window.vid2scribe.pauseJob(job.id) }
    if (job.state === 'paused')
      return { label: '▶', action: () => window.vid2scribe.resumeJob(job.id) }
    if (job.state === 'error')
      return { label: '↺', action: () => window.vid2scribe.resumeJob(job.id) }
    if (job.state === 'needs_review')
      return { label: 'Review →', color: 'var(--color-warning)', action: async () => setSelectedJobId(job.id) }
    if (job.state === 'done') {
      const fmt = settings.quickExportFormat
      return {
        label: '⬇ Export',
        action: async () => {
          if (fmt === 'pdf') {
            await window.vid2scribe.exportPdf(job.id, job.title)
          } else {
            const targetDir = settings.exportDirectory || await window.vid2scribe.openDirectoryDialog()
            if (!targetDir) return
            await window.vid2scribe.exportBulk([job.id], targetDir)
          }
        },
      }
    }
    return null
  })()

  const handleAction = async (e: MouseEvent) => {
    e.stopPropagation()
    if (!quickAction || actionLoading) return
    setActionLoading(true)
    await quickAction.action()
    window.vid2scribe.getJobs().then(setJobs)
    setActionLoading(false)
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
        opacity: 1,
      }}
    >
      {/* Checkbox */}
      <div
        onClick={(e) => { e.stopPropagation(); onCheck(job.id, !checked) }}
        style={{
          width: bulkMode || hovered || checked ? 16 : 0,
          height: 16, borderRadius: 4, flexShrink: 0, overflow: 'hidden',
          border: bulkMode || hovered || checked ? `1.5px solid ${checked ? 'var(--color-accent)' : 'var(--color-border-2)'}` : 'none',
          background: checked ? 'var(--color-accent)' : 'transparent',
          display: 'flex', alignItems: 'center', justifyContent: 'center',
          transition: 'width 0.1s',
          fontSize: 9, color: 'white',
        }}
      >
        {checked ? '✓' : ''}
      </div>

      {/* Info */}
      <div style={{ flex: 1, minWidth: 0 }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
          {job.url.startsWith('file://') && (
            <span style={{ fontSize: 9, fontWeight: 'var(--weight-medium)', color: 'var(--color-text-disabled)', background: 'var(--color-surface-2)', borderRadius: 'var(--radius-sm)', padding: '1px 5px', flexShrink: 0 }}>Local</span>
          )}
          <div
            onClick={e => { if (!job.url.startsWith('file://')) { e.stopPropagation(); window.vid2scribe.openExternal(job.url) } }}
            style={{ fontSize: 'var(--text-sm)', fontWeight: 'var(--weight-medium)', color: 'var(--color-text-primary)', whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis', cursor: job.url.startsWith('file://') ? 'default' : 'pointer' }}
            onMouseEnter={e => { if (!job.url.startsWith('file://')) e.currentTarget.style.textDecoration = 'underline' }}
            onMouseLeave={e => (e.currentTarget.style.textDecoration = 'none')}
          >
            {job.title}
          </div>
        </div>
        {showPipeline && <PipelineBar completedStages={job.completedStages} currentStage={job.currentStage} jobState={job.state} />}
        {(() => { const st = statusText(job); return st ? <div style={{ marginTop: 2 }}>{st}</div> : null })()}
      </div>

      {/* Quick action */}
      {quickAction && (hovered || bulkMode) && (
        <button
          onClick={handleAction}
          disabled={actionLoading}
          style={{
            fontSize: 'var(--text-xs)',
            fontWeight: 'var(--weight-medium)',
            padding: '3px 8px',
            borderRadius: 'var(--radius-sm)',
            background: 'var(--color-surface-2)',
            color: quickAction.color ?? 'var(--color-text-secondary)',
            border: 'none',
            flexShrink: 0,
            whiteSpace: 'nowrap',
            cursor: actionLoading ? 'not-allowed' : 'pointer',
            opacity: actionLoading ? 0.6 : 1,
          }}
        >
          {quickAction.label}
        </button>
      )}
    </div>
  )
}

interface Props {
  job: Job
  bulkMode: boolean
  checked: boolean
  onCheck: (id: string, checked: boolean) => void
}
