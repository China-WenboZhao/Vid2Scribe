import { useState, useEffect } from 'react'

interface ToastMessage {
  id: number
  text: string
  type: 'error' | 'success'
}

let toastId = 0
let addToastFn: ((msg: Omit<ToastMessage, 'id'>) => void) | null = null

export function showToast(text: string, type: 'error' | 'success' = 'error') {
  addToastFn?.({ text, type })
}

export function ToastContainer() {
  const [toasts, setToasts] = useState<ToastMessage[]>([])

  useEffect(() => {
    addToastFn = (msg) => {
      const id = ++toastId
      setToasts(prev => [...prev, { ...msg, id }])
      setTimeout(() => setToasts(prev => prev.filter(t => t.id !== id)), 5000)
    }
    return () => { addToastFn = null }
  }, [])

  if (!toasts.length) return null

  return (
    <div style={{ position: 'fixed', bottom: 16, right: 16, zIndex: 9999, display: 'flex', flexDirection: 'column', gap: 8 }}>
      {toasts.map(t => (
        <div key={t.id} style={{
          background: t.type === 'error' ? '#fef2f2' : '#f0fdf4',
          border: `1px solid ${t.type === 'error' ? '#fecaca' : '#bbf7d0'}`,
          color: t.type === 'error' ? '#991b1b' : '#166534',
          padding: '10px 16px',
          borderRadius: 8,
          fontSize: 13,
          maxWidth: 360,
          wordBreak: 'break-word',
          boxShadow: '0 4px 12px rgba(0,0,0,0.1)',
        }}>
          {t.text}
        </div>
      ))}
    </div>
  )
}
