import { describe, it, expect } from 'vitest'
import type { Job, JobState, Stage } from '../../src/renderer/types'

describe('Job types', () => {
  it('JobState includes all expected values', () => {
    const states: JobState[] = ['queued', 'running', 'paused', 'needs_review', 'done']
    expect(states).toHaveLength(5)
  })

  it('Stage includes all pipeline stages', () => {
    const stages: Stage[] = ['download', 'preprocess', 'extract', 'review', 'generate']
    expect(stages).toHaveLength(5)
  })
})
