export function EmptyState() {
  return (
    <div style={{
      flex: 1,
      display: 'flex',
      flexDirection: 'column',
      alignItems: 'center',
      justifyContent: 'center',
      gap: 10,
      color: 'var(--color-text-tertiary)',
    }}>
      <div style={{ fontSize: 36, opacity: 0.25 }}>📋</div>
      <div style={{ fontSize: 'var(--text-md)', fontWeight: 'var(--weight-medium)', color: 'var(--color-text-secondary)' }}>
        Select a job to view details
      </div>
      <div style={{ fontSize: 'var(--text-sm)', color: 'var(--color-text-tertiary)' }}>
        Or paste a YouTube URL to get started
      </div>
    </div>
  )
}
