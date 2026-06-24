import { useJobsStore } from '../../store/jobs'
import type { FilterTab } from '../../types'

const TABS: { key: FilterTab; label: string }[] = [
  { key: 'all',    label: 'All' },
  { key: 'active', label: 'Active' },
  { key: 'review', label: 'Review' },
  { key: 'paused', label: 'Paused' },
  { key: 'error',  label: 'Errors' },
  { key: 'done',   label: 'Done' },
]

export function FilterTabs() {
  const { jobs, activeFilter, setActiveFilter, filteredJobs } = useJobsStore()

  const counts: Record<FilterTab, number> = {
    all:    jobs.length,
    active: filteredJobs('active').length,
    review: filteredJobs('review').length,
    paused: filteredJobs('paused').length,
    error:  filteredJobs('error').length,
    done:   filteredJobs('done').length,
  }

  return (
    <div style={{ display: 'flex', gap: 4, flexWrap: 'wrap', paddingBottom: 6 }}>
      {TABS.map(({ key, label }) => {
        const isActive = activeFilter === key
        return (
          <button
            key={key}
            onClick={() => setActiveFilter(key)}
            style={{
              fontSize: 'var(--text-xs)',
              fontWeight: 'var(--weight-medium)',
              padding: '4px 10px',
              borderRadius: 'var(--radius-pill)',
              border: 'none',
              cursor: 'pointer',
              background: isActive ? 'var(--color-text-primary)' : 'var(--color-surface)',
              color: isActive ? 'white' : 'var(--color-text-tertiary)',
              boxShadow: 'var(--shadow-sm)',
              transition: 'all 0.12s',
              display: 'flex',
              alignItems: 'center',
              gap: 4,
            }}
          >
            {label}
            <span style={{
              background: isActive ? 'rgba(255,255,255,0.2)' : 'var(--color-surface-3)',
              color: isActive ? 'white' : 'var(--color-text-disabled)',
              borderRadius: 8,
              padding: '0 5px',
              fontSize: 9,
            }}>
              {counts[key]}
            </span>
          </button>
        )
      })}
    </div>
  )
}
