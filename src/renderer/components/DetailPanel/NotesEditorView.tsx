import { useState, useEffect, useCallback, useRef } from 'react'
import { createPortal } from 'react-dom'
import MDEditor from '@uiw/react-md-editor'
import rehypeKatex from 'rehype-katex'
import remarkMath from 'remark-math'
import { convertFileSrc } from '@tauri-apps/api/core'
import 'katex/dist/katex.min.css'
import type { Job } from '../../types'
import './NotesEditorView.css'

interface Props {
  job: Job
}

function ExportDropdown({ onExportMd, onExportPdf, disabled }: {
  onExportMd: () => void
  onExportPdf: () => void
  disabled: boolean
}) {
  const [open, setOpen] = useState(false)
  const ref = useRef<HTMLDivElement>(null)

  useEffect(() => {
    if (!open) return
    const close = (e: MouseEvent) => {
      if (ref.current && !ref.current.contains(e.target as Node)) setOpen(false)
    }
    document.addEventListener('mousedown', close)
    return () => document.removeEventListener('mousedown', close)
  }, [open])

  return (
    <div className="export-dropdown" ref={ref}>
      <button
        className={`notes-toolbar-btn${disabled ? ' saving' : ''}`}
        onClick={() => setOpen(!open)}
        disabled={disabled}
      >
        ⬇ Export As...
      </button>
      {open && (
        <div className="export-dropdown-menu">
          <button onClick={() => { onExportMd(); setOpen(false) }}>Markdown (.md)</button>
          <button onClick={() => { onExportPdf(); setOpen(false) }}>PDF (.pdf)</button>
        </div>
      )}
    </div>
  )
}

export function NotesEditorView({ job }: Props) {
  const [content, setContent] = useState('')
  const [saving, setSaving] = useState(false)
  const [saved, setSaved] = useState(false)
  const [splitPct, setSplitPct] = useState(50)
  const [handlePortal, setHandlePortal] = useState<HTMLElement | null>(null)
  const saveTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null)
  const workDirRef = useRef('')
  const editorBodyRef = useRef<HTMLDivElement>(null)

  useEffect(() => {
    window.vid2scribe.getWorkDir(job.id).then(dir => { workDirRef.current = dir })
    window.vid2scribe.readNotes(job.id).then(md => setContent(md))
  }, [job.id])

  useEffect(() => {
    if (handlePortal) return
    const timer = setTimeout(() => {
      const el = editorBodyRef.current?.querySelector('.w-md-editor-content') as HTMLElement | null
      if (el) setHandlePortal(el)
    }, 50)
    return () => clearTimeout(timer)
  }, [handlePortal])

  // Cancel pending auto-save on unmount
  useEffect(() => {
    return () => {
      if (saveTimerRef.current) clearTimeout(saveTimerRef.current)
    }
  }, [])

  const handleChange = useCallback((val: string | undefined) => {
    const newContent = val ?? ''
    setContent(newContent)
    setSaved(false)
    if (saveTimerRef.current) clearTimeout(saveTimerRef.current)
    saveTimerRef.current = setTimeout(async () => {
      setSaving(true)
      try {
        await window.vid2scribe.saveNotes(job.id, newContent)
        setSaved(true)
        setTimeout(() => setSaved(false), 2000)
      } finally {
        setSaving(false)
      }
    }, 1000)
  }, [job.id])

  const handleExportMd = async () => {
    if (!job.notesPath) return
    await window.vid2scribe.exportMd(job.notesPath, `${job.title}.md`)
  }

  const handleExportPdf = async () => {
    try {
      await window.vid2scribe.exportPdf(job.id, job.title)
    } catch (err) {
      const errStr = String(err)
      const short = errStr.includes('\n') ? errStr.split('\n').pop() || errStr : errStr
      const { message } = await import('@tauri-apps/plugin-dialog')
      message(short.slice(0, 200), { title: 'PDF Export Failed', kind: 'error' })
    }
  }

  const splitPctRef = useRef(splitPct)
  splitPctRef.current = splitPct

  const handleSplitDrag = useCallback((e: React.PointerEvent<HTMLDivElement>) => {
    e.preventDefault()
    const container = editorBodyRef.current
    if (!container) return
    const target = e.currentTarget
    target.setPointerCapture(e.pointerId)
    const startX = e.clientX
    const startPct = splitPctRef.current
    const rect = container.getBoundingClientRect()
    document.body.style.cursor = 'col-resize'
    document.body.style.userSelect = 'none'

    const onMove = (ev: PointerEvent) => {
      const dx = ev.clientX - startX
      const newPct = Math.min(80, Math.max(20, startPct + (dx / rect.width) * 100))
      setSplitPct(newPct)
    }
    const onUp = () => {
      document.body.style.cursor = ''
      document.body.style.userSelect = ''
      target.releasePointerCapture(e.pointerId)
      document.removeEventListener('pointermove', onMove)
      document.removeEventListener('pointerup', onUp)
    }
    document.addEventListener('pointermove', onMove)
    document.addEventListener('pointerup', onUp)
  }, [])

  const imgComponent = useCallback(({ src, alt, ...props }: React.ImgHTMLAttributes<HTMLImageElement>) => {
    let resolvedSrc = src || ''
    if (resolvedSrc && !resolvedSrc.startsWith('http') && !resolvedSrc.startsWith('asset') && !resolvedSrc.startsWith('data:')) {
      const absPath = `${workDirRef.current}/${resolvedSrc}`
      resolvedSrc = convertFileSrc(absPath)
    }
    return <img src={resolvedSrc} alt={alt} {...props} />
  }, [])

  return (
    <div className="notes-editor">
      <div className="notes-editor-toolbar">
        <span className="notes-editor-title">{job.title}</span>
        <span className={`notes-save-indicator${saved ? ' visible' : ''}`}>
          Saved
        </span>
        <ExportDropdown
          onExportMd={handleExportMd}
          onExportPdf={handleExportPdf}
          disabled={saving}
        />
      </div>
      <div
        className="notes-editor-body"
        data-color-mode="light"
        ref={editorBodyRef}
        style={{ '--split-pct': `${splitPct}%` } as React.CSSProperties}
      >
        <MDEditor
          value={content}
          onChange={handleChange}
          height="100%"
          previewOptions={{
            remarkPlugins: [[remarkMath]],
            rehypePlugins: [[rehypeKatex]],
            components: { img: imgComponent },
          }}
        />
        {handlePortal && createPortal(
          <div className="notes-split-handle" onPointerDown={handleSplitDrag} />,
          handlePortal
        )}
      </div>
    </div>
  )
}
