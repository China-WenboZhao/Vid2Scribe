import React from 'react'
import type { Job } from '../../types'

interface Props {
  selected: Job[]
  onDelete: () => void
  onExport: () => void
  onClear: () => void
}

export function BulkBar({ selected, onDelete, onExport, onClear }: Props) {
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
