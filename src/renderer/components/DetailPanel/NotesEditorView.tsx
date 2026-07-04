import { useState, useEffect, useCallback, useRef } from 'react'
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

export function NotesEditorView({ job }: Props) {
  const [content, setContent] = useState('')
  const [saving, setSaving] = useState(false)
  const [saved, setSaved] = useState(false)
  const saveTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null)
  const workDirRef = useRef('')

  useEffect(() => {
    window.vid2scribe.getWorkDir(job.id).then(dir => { workDirRef.current = dir })
    window.vid2scribe.readNotes(job.id).then(md => setContent(md))
  }, [job.id])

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
        <button
          className={`notes-toolbar-btn${saving ? ' saving' : ''}`}
          onClick={handleExportMd}
          disabled={saving}
        >
          ⬇ Export MD
        </button>
        <button
          className={`notes-toolbar-btn${saving ? ' saving' : ''}`}
          onClick={handleExportPdf}
          disabled={saving}
        >
          ⬇ Export PDF
        </button>
      </div>
      <div className="notes-editor-body" data-color-mode="light">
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
      </div>
    </div>
  )
}
