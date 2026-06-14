import React from 'react'
import type { Job } from '../../types'

interface Props {
  job: Job
}

export function NotesReadyView({ job }: Props) {
  return (
    <div style={{
      flex: 1,
      display: 'flex',
      flexDirection: 'column',
      alignItems: 'center',
      justifyContent: 'center',
      gap: 16,
      background: 'var(--color-surface)',
      padding: 40,
    }}>
      <div style={{ fontSize: 36, opacity: 0.6 }}>✓</div>
      <div style={{
        fontSize: 'var(--text-xl)',
        fontWeight: 'var(--weight-semibold)',
        color: 'var(--color-text-primary)',
        textAlign: 'center',
      }}>
        {job.title}
      </div>
      <div style={{
        fontSize: 'var(--text-base)',
        color: 'var(--color-text-tertiary)',
      }}>
        Notes ready
      </div>
      {job.notesPath && (
        <div style={{
          fontSize: 'var(--text-xs)',
          color: 'var(--color-text-disabled)',
          fontFamily: 'var(--font-mono)',
          background: 'var(--color-surface-2)',
          padding: '6px 12px',
          borderRadius: 'var(--radius-sm)',
          maxWidth: 480,
          overflow: 'hidden',
          textOverflow: 'ellipsis',
          whiteSpace: 'nowrap',
        }}>
          {job.notesPath}
        </div>
      )}
      <div style={{
        fontSize: 'var(--text-sm)',
        color: 'var(--color-text-disabled)',
        marginTop: 8,
      }}>
        Notes editor coming in Plan 5
      </div>
    </div>
  )
}
