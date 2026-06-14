export interface SlideItem {
  path: string       // absolute path on disk
  timestamp: number  // seconds
  removed: boolean
}

// Matches lazy_ocr output: slide_NNN_T.NNs.png
const SLIDE_FILENAME_RE = /slide_\d+_([\d.]+)s\.png$/

export function parseTimestampFromFilename(filename: string): number | null {
  // Extract just the basename
  const base = filename.split('/').pop() ?? filename
  const match = base.match(SLIDE_FILENAME_RE)
  if (!match) return null
  return parseFloat(match[1])
}

export function formatTimestamp(seconds: number): string {
  const totalSecs = Math.floor(seconds)
  const mins = Math.floor(totalSecs / 60)
  const secs = totalSecs % 60
  return `${mins}:${secs.toString().padStart(2, '0')}`
}

export function parseUserTimestamp(input: string): number | null {
  const trimmed = input.trim()
  if (!trimmed) return null

  const parts = trimmed.split(':').map(Number)

  // Validate all parts are numbers
  if (parts.some(isNaN)) return null

  let totalSeconds: number
  if (parts.length === 1) {
    totalSeconds = parts[0]
  } else if (parts.length === 2) {
    totalSeconds = parts[0] * 60 + parts[1]
  } else if (parts.length === 3) {
    totalSeconds = parts[0] * 3600 + parts[1] * 60 + parts[2]
  } else {
    return null
  }

  if (totalSeconds < 0) return null
  return totalSeconds
}

export function insertSlideInOrder(slides: SlideItem[], newSlide: SlideItem): SlideItem[] {
  const idx = slides.findIndex(s => s.timestamp > newSlide.timestamp)
  if (idx === -1) return [...slides, newSlide]
  return [...slides.slice(0, idx), newSlide, ...slides.slice(idx)]
}

export function keyframesFromSlides(slides: SlideItem[]): string[] {
  return slides.filter(s => !s.removed).map(s => s.path)
}

export function initSlidesFromKeyframes(keyframes: string[]): SlideItem[] {
  return keyframes.map(path => ({
    path,
    timestamp: parseTimestampFromFilename(path) ?? 0,
    removed: false,
  })).sort((a, b) => a.timestamp - b.timestamp)
}
