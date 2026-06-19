import { describe, it, expect } from 'vitest'
import type { Job, JobState, Stage, SidecarCommand } from '../../src/renderer/types'

describe('Job types', () => {
  it('JobState includes all expected values including waiting', () => {
    const states: JobState[] = ['running', 'waiting', 'paused', 'needs_review', 'done']
    expect(states).toHaveLength(5)
  })

  it('Stage includes all pipeline stages', () => {
    const stages: Stage[] = ['download', 'extract', 'review', 'generate']
    expect(stages).toHaveLength(4)
  })

  it('SidecarCommand accepts fetch_title type', () => {
    const cmd: SidecarCommand = { type: 'fetch_title', jobId: 'test-id', url: 'https://example.com' }
    expect(cmd.type).toBe('fetch_title')
  })
})
