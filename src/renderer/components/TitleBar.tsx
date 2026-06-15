import React from 'react'
import type { CSSProperties } from 'react'

type ElectronStyle = CSSProperties & { WebkitAppRegion?: string }

interface Props {
  onSettings?: () => void
}

export function TitleBar({ onSettings }: Props) {
  const wrapStyle: ElectronStyle = {
    height: 'var(--titlebar-height)',
    background: 'rgba(246,246,248,0.95)',
    backdropFilter: 'blur(20px)',
    borderBottom: '1px solid var(--color-border)',
    display: 'flex',
    alignItems: 'center',
    padding: '0 16px',
    WebkitAppRegion: 'drag',
    flexShrink: 0,
  }

  const titleStyle: ElectronStyle = {
    marginLeft: 72,
    fontFamily: 'var(--font-sans)',
    fontSize: 'var(--text-base)',
    fontWeight: 'var(--weight-semibold)',
    color: 'var(--color-text-primary)',
    WebkitAppRegion: 'no-drag',
    flex: 1,
  }

  return (
    <div style={wrapStyle as CSSProperties}>
      <div style={titleStyle as CSSProperties}>
        Vid2Scribe
      </div>
      {onSettings && (
        <button
          onClick={onSettings}
          style={{
            WebkitAppRegion: 'no-drag',
            background: 'none',
            border: 'none',
            cursor: 'pointer',
            fontSize: 16,
            color: 'var(--color-text-tertiary)',
            padding: '4px 6px',
            borderRadius: 'var(--radius-sm)',
            lineHeight: 1,
          } as ElectronStyle as CSSProperties}
          aria-label="Settings"
        >
          ⚙
        </button>
      )}
    </div>
  )
}
