import { useState } from 'react'
import { FilterTabs } from './FilterTabs'
import { JobRow } from './JobRow'
import { BulkBar } from './BulkBar'
import { useJobsStore } from '../../store/jobs'
import { useSettingsStore } from '../../store/settings'
import { AddVideoModal } from '../AddVideoModal'

export function ListPanel({ width }: { width?: number }) {
  const { jobs, activeFilter, filteredJobs, setJobs } = useJobsStore()
  const { settings } = useSettingsStore()
  const [checkedIds, setCheckedIds] = useState<Set<string>>(new Set())
  const [showAddModal, setShowAddModal] = useState(false)

  const visible = filteredJobs(activeFilter)
  const bulkMode = checkedIds.size > 0
  const selectedJobs = jobs.filter(j => checkedIds.has(j.id))

  const handleCheck = (id: string, checked: boolean) => {
    setCheckedIds(prev => {
      const next = new Set(prev)
      checked ? next.add(id) : next.delete(id)
      return next
    })
  }

  const handleDelete = async () => {
    await Promise.all([...checkedIds].map(id => window.vid2scribe.deleteJob(id)))
    setCheckedIds(new Set())
    window.vid2scribe.getJobs().then(setJobs)
  }

  const handleExport = async () => {
    const doneIds = [...checkedIds].filter(id => jobs.find(j => j.id === id)?.state === 'done')
    if (doneIds.length === 0) return
    if (settings.quickExportFormat === 'pdf') {
      for (const id of doneIds) {
        const job = jobs.find(j => j.id === id)
        if (job) await window.vid2scribe.exportPdf(job.id, job.title)
      }
    } else {
      const targetDir = settings.exportDirectory || await window.vid2scribe.openDirectoryDialog()
      if (!targetDir) return
      await window.vid2scribe.exportBulk(doneIds, targetDir)
    }
    setCheckedIds(new Set())
  }

  return (
    <>
      <div style={{
        width: width ?? 'var(--list-panel-width)', flexShrink: 0,
        background: 'var(--color-sidebar)', backdropFilter: 'blur(20px)',
        borderRight: '1px solid var(--color-border)',
        display: 'flex', flexDirection: 'column', overflow: 'hidden',
      }}>
        <div style={{ padding: '10px 10px 0', flexShrink: 0 }}>
          <FilterTabs />
        </div>

        {bulkMode && (
          <BulkBar
            selected={selectedJobs}
            totalVisible={visible.length}
            onDelete={handleDelete}
            onExport={handleExport}
            onSelectAll={() => setCheckedIds(new Set(visible.map(j => j.id)))}
            onClear={() => setCheckedIds(new Set())}
          />
        )}

        <div style={{ flex: 1, overflowY: 'auto', padding: '4px 8px 8px' }}>
          {visible.length === 0 && (
            <div style={{ padding: '20px 8px', textAlign: 'center', fontSize: 'var(--text-xs)', color: 'var(--color-text-disabled)' }}>
              No jobs in this view
            </div>
          )}
          {visible.map(job => (
            <JobRow
              key={job.id}
              job={job}
              bulkMode={bulkMode}
              checked={checkedIds.has(job.id)}
              onCheck={handleCheck}
            />
          ))}
        </div>

        <div style={{ padding: '8px 10px', borderTop: '1px solid var(--color-border)', flexShrink: 0 }}>
          <button
            onClick={() => setShowAddModal(true)}
            style={{
              width: '100%', background: 'var(--color-accent)', color: 'white',
              border: 'none', borderRadius: 'var(--radius-md)', padding: '8px',
              fontSize: 'var(--text-sm)', fontWeight: 'var(--weight-medium)', cursor: 'pointer',
            }}
          >
            + Add Video
          </button>
        </div>
      </div>
      {showAddModal && <AddVideoModal onClose={() => setShowAddModal(false)} />}
    </>
  )
}
