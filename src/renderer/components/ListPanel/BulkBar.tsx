import type { Job } from '../../types'

interface Props {
  selected: Job[]
  totalVisible: number
  onDelete: () => void
  onExport: () => void
  onSelectAll: () => void
  onClear: () => void
}

export function BulkBar({ selected, totalVisible, onDelete, onExport, onSelectAll, onClear }: Props) {
  const hasFinished = selected.every(j => j.state === 'done')

  return (
    <div style={{
      height: 'var(--bulk-bar-height)',
      background: 'var(--color-accent)',
      display: 'flex',
      alignItems: 'center',
      padding: '0 12px',
      gap: 8,
      flexShrink: 0,
    }}>
      <div
        onClick={selected.length < totalVisible ? onSelectAll : onClear}
        style={{ width: 14, height: 14, borderRadius: 3, border: '1.5px solid white', background: selected.length >= totalVisible ? 'white' : 'transparent', display: 'flex', alignItems: 'center', justifyContent: 'center', cursor: 'pointer', flexShrink: 0 }}
      >
        {selected.length >= totalVisible && <span style={{ fontSize: 9, color: 'var(--color-accent)', fontWeight: 'bold' }}>✓</span>}
      </div>
      <span style={{ fontSize: 'var(--text-sm)', fontWeight: 'var(--weight-semibold)', color: 'white' }}>
        {selected.length} selected
      </span>
      {hasFinished && (
        <button
          onClick={onExport}
          style={{ fontSize: 'var(--text-xs)', fontWeight: 'var(--weight-medium)', padding: '4px 10px', borderRadius: 7, background: 'white', color: 'var(--color-accent)', border: 'none', cursor: 'pointer' }}
        >
          ⬇ Export
        </button>
      )}
      <button
        onClick={onDelete}
        style={{ fontSize: 'var(--text-xs)', fontWeight: 'var(--weight-medium)', padding: '4px 10px', borderRadius: 7, background: 'rgba(255,255,255,0.18)', color: 'white', border: 'none', cursor: 'pointer' }}
      >
        🗑 Delete
      </button>
      <button
        onClick={onClear}
        style={{ marginLeft: 'auto', fontSize: 13, color: 'rgba(255,255,255,0.7)', background: 'none', border: 'none', cursor: 'pointer' }}
      >
        ✕
      </button>
    </div>
  )
}
