import { FilterTabs } from './FilterTabs'

export function ListPanel() {
  return (
    <div style={{
      width: 'var(--list-panel-width)',
      flexShrink: 0,
      background: 'var(--color-sidebar)',
      backdropFilter: 'blur(20px)',
      borderRight: '1px solid var(--color-border)',
      display: 'flex',
      flexDirection: 'column',
      overflow: 'hidden',
    }}>
      <div style={{ padding: '10px 10px 0', flexShrink: 0 }}>
        <FilterTabs />
      </div>
      <div style={{ flex: 1, overflowY: 'auto', padding: '4px 8px 8px' }}>
        {/* JobList — Task 11 */}
      </div>
      <div style={{ padding: '8px 10px', borderTop: '1px solid var(--color-border)', flexShrink: 0 }}>
        <button
          style={{
            width: '100%',
            background: 'var(--color-accent)',
            color: 'white',
            border: 'none',
            borderRadius: 'var(--radius-md)',
            padding: '8px',
            fontSize: 'var(--text-sm)',
            fontWeight: 'var(--weight-medium)',
            cursor: 'pointer',
          }}
        >
          + Add Video
        </button>
      </div>
    </div>
  )
}
