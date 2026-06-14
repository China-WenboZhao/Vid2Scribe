import type { CSSProperties } from 'react'

// WebkitAppRegion is an Electron-specific CSS property not in the standard React typings.
type ElectronStyle = CSSProperties & { WebkitAppRegion?: string }

export function TitleBar() {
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
  }

  return (
    <div style={wrapStyle as CSSProperties}>
      <div style={titleStyle as CSSProperties}>
        Vid2Scribe
      </div>
    </div>
  )
}
