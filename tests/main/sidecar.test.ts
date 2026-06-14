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
})
