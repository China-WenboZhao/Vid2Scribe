import { describe, it, expect, vi, beforeEach } from 'vitest'

// We test the event-parsing logic in isolation (not the actual subprocess)
import { parseSidecarLine } from '../../src/main/sidecar'

describe('parseSidecarLine', () => {
  it('returns null for empty lines', () => {
    expect(parseSidecarLine('')).toBeNull()
    expect(parseSidecarLine('   ')).toBeNull()
  })

  it('returns null for invalid JSON', () => {
    expect(parseSidecarLine('not json')).toBeNull()
  })

  it('parses a valid stage_start event', () => {
    const line = JSON.stringify({ type: 'stage_start', jobId: 'abc', stage: 'download' })
    const result = parseSidecarLine(line)
    expect(result).toEqual({ type: 'stage_start', jobId: 'abc', stage: 'download' })
  })

  it('parses a done event', () => {
    const line = JSON.stringify({ type: 'done', jobId: 'abc' })
    expect(parseSidecarLine(line)).toEqual({ type: 'done', jobId: 'abc' })
  })

  it('parses an error event', () => {
    const line = JSON.stringify({ type: 'error', jobId: 'abc', message: 'oops' })
    expect(parseSidecarLine(line)).toEqual({ type: 'error', jobId: 'abc', message: 'oops' })
  })

  it('returns null for two concatenated JSON objects on one line (pipe coalescing scenario)', () => {
    // Two rapid emits may arrive as one readline chunk if the OS pipe buffers them.
    // parseSidecarLine must return null rather than crashing — the leading \n in emit() prevents this.
    const line = JSON.stringify({ type: 'done', jobId: 'aaa' }) + JSON.stringify({ type: 'done', jobId: 'bbb' })
    expect(parseSidecarLine(line)).toBeNull()
  })

  it('parses a line that has a leading newline trimmed (emit defensive prefix)', () => {
    // emit() writes "\n{...}\n" — readline delivers the JSON part after trimming
    const line = '  ' + JSON.stringify({ type: 'done', jobId: 'abc' }) + '  '
    expect(parseSidecarLine(line)).toEqual({ type: 'done', jobId: 'abc' })
  })
})
