import { useState, useEffect, useRef, useCallback } from 'react'
import { convertFileSrc } from '@tauri-apps/api/core'
import type { Job } from '../../types'
import { useJobsStore } from '../../store/jobs'
import {
  SlideItem,
  initSlidesFromKeyframes,
  insertSlideInOrder,
  keyframesFromSlides,
  formatTimestamp,
  parseUserTimestamp,
} from '../../utils/slides'
import './SlidesReviewView.css'

interface Props {
  job: Job
}

export function SlidesReviewView({ job }: Props) {
  const { setJobs } = useJobsStore()
  const [slides, setSlides] = useState<SlideItem[]>(() =>
    initSlidesFromKeyframes(job.keyframes)
  )
  const [videoUrl, setVideoUrl] = useState<string | null>(null)
  const [tsInput, setTsInput] = useState('')
  const [tsError, setTsError] = useState(false)
  const [adding, setAdding] = useState(false)
  const [confirming, setConfirming] = useState(false)
  const videoRef = useRef<HTMLVideoElement>(null)

  // Draggable divider between video and slides list
  const [slidesWidth, setSlidesWidth] = useState(() => {
    const saved = localStorage.getItem('slidesListWidth')
    return saved ? Number(saved) : 280
  })
  const dragging = useRef(false)
  const startX = useRef(0)
  const startWidth = useRef(280)
  const latestWidth = useRef(slidesWidth)
  latestWidth.current = slidesWidth

  const onDividerMouseDown = useCallback((e: React.MouseEvent) => {
    dragging.current = true
    startX.current = e.clientX
    startWidth.current = latestWidth.current
    document.body.style.cursor = 'col-resize'
    document.body.style.userSelect = 'none'
  }, [])

  useEffect(() => {
    const onMouseMove = (e: MouseEvent) => {
      if (!dragging.current) return
      const delta = startX.current - e.clientX
      const newWidth = Math.min(600, Math.max(180, startWidth.current + delta))
      setSlidesWidth(newWidth)
    }
    const onMouseUp = () => {
      if (!dragging.current) return
      dragging.current = false
      document.body.style.cursor = ''
      document.body.style.userSelect = ''
      localStorage.setItem('slidesListWidth', String(latestWidth.current))
    }
    window.addEventListener('mousemove', onMouseMove)
    window.addEventListener('mouseup', onMouseUp)
    return () => {
      window.removeEventListener('mousemove', onMouseMove)
      window.removeEventListener('mouseup', onMouseUp)
    }
  }, [])

  // Re-initialize slides if job changes
  useEffect(() => {
    setSlides(initSlidesFromKeyframes(job.keyframes))
  }, [job.id])

  // Load video URL once
  useEffect(() => {
    window.vid2scribe.getVideoPath(job.id).then(setVideoUrl)
  }, [job.id])

  const removedCount = slides.filter(s => s.removed).length
  const activeCount = slides.filter(s => !s.removed).length

  const handleToggleRemove = (path: string) => {
    setSlides(prev =>
      prev.map(s => s.path === path ? { ...s, removed: !s.removed } : s)
    )
  }

  const handleAddSlide = async () => {
    setTsError(false)
    const secs = parseUserTimestamp(tsInput)
    if (secs === null) {
      setTsError(true)
      return
    }
    setAdding(true)
    try {
      const newPath = await window.vid2scribe.captureFrame(job.id, secs)
      setSlides(prev => insertSlideInOrder(prev, { path: newPath, timestamp: secs, removed: false }))
      setTsInput('')
    } catch {
      setTsError(true)
    } finally {
      setAdding(false)
    }
  }

  const handleKeyDown = (e: React.KeyboardEvent) => {
    if (e.key === 'Enter') handleAddSlide()
  }

  const handleSlideClick = (timestamp: number) => {
    if (videoRef.current) {
      videoRef.current.currentTime = timestamp
    }
  }

  const handleConfirmSlides = async () => {
    setConfirming(true)
    try {
      const confirmedKeyframes = keyframesFromSlides(slides)
      await window.vid2scribe.confirmSlides(job.id, confirmedKeyframes)
      const jobs = await window.vid2scribe.getJobs()
      setJobs(jobs)
    } catch (err) {
      console.error('Notes generation failed to start:', err)
      // Refresh jobs — main process may have reset state to needs_review
      const jobs = await window.vid2scribe.getJobs().catch(() => [])
      if (jobs.length > 0) setJobs(jobs)
    } finally {
      setConfirming(false)
    }
  }

  return (
    <div className="slides-review">
      {/* Toolbar */}
      <div className="slides-review-toolbar">
        <span className="slides-review-title">{job.title}</span>
        <span className="slides-review-count">{activeCount} slides</span>
        {removedCount > 0 && (
          <span className="slides-review-removed">{removedCount} removed</span>
        )}
        <div className="slides-review-spacer" />
        <button
          className="btn-primary"
          onClick={handleConfirmSlides}
          disabled={confirming || activeCount === 0}
        >
          {confirming ? 'Starting…' : 'Continue →'}
        </button>
      </div>

      {/* Body */}
      <div className="slides-review-body">
        {/* Video + add slide */}
        <div className="slides-video-panel">
          <div className="slides-video-player">
            {videoUrl ? (
              <video
                ref={videoRef}
                src={videoUrl + '#t=0.1'}
                controls
                preload="auto"
              />
            ) : (
              <div className="slides-video-placeholder">
                <span>Loading video…</span>
              </div>
            )}
          </div>

          {/* Add slide row */}
          <div className="slides-add-row">
            <span className="slides-add-label">Add slide at</span>
            <input
              className={`slides-add-input${tsError ? ' error' : ''}`}
              type="text"
              placeholder="1:23"
              value={tsInput}
              onChange={e => { setTsInput(e.target.value); setTsError(false) }}
              onKeyDown={handleKeyDown}
            />
            <span className="slides-add-hint">mm:ss</span>
            <button
              className="btn-add"
              onClick={handleAddSlide}
              disabled={adding}
            >
              {adding ? '…' : '+ Add Slide'}
            </button>
          </div>
        </div>

        {/* Draggable divider */}
        <div
          className="slides-divider"
          onMouseDown={onDividerMouseDown}
        />

        {/* Slide list */}
        <div className="slides-list-col" style={{ width: slidesWidth }}>
          <div className="slides-list-header">
            <span className="slides-list-header-label">
              {slides.length} Slides
            </span>
          </div>
          <div className="slides-list-scroll">
            {slides.map((slide) => (
              <div
                key={slide.path}
                className={`slide-item${slide.removed ? ' removed' : ''}`}
                onClick={() => handleSlideClick(slide.timestamp)}
              >
                <img
                  className="slide-item-thumb"
                  src={convertFileSrc(slide.path)}
                  alt={`Slide at ${formatTimestamp(slide.timestamp)}`}
                  loading="eager"
                />
                <div className="slide-item-meta">
                  <span className="slide-item-ts">{formatTimestamp(slide.timestamp)}</span>
                  <button
                    className={`slide-item-action${slide.removed ? ' restore' : ''}`}
                    onClick={e => { e.stopPropagation(); handleToggleRemove(slide.path) }}
                  >
                    {slide.removed ? '↩' : '✕'}
                  </button>
                </div>
              </div>
            ))}
          </div>
        </div>
      </div>
    </div>
  )
}
