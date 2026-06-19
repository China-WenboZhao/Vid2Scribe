import { describe, it, expect, beforeEach } from 'vitest'
import { ResourceScheduler } from '../../src/main/resource-scheduler'
import type { Job } from '../../src/renderer/types'

const makeJob = (id: string, createdAt: number = Date.now()): Job => ({
  id,
  url: `https://youtube.com/watch?v=${id}`,
  title: `Job ${id}`,
  state: 'running',
  currentStage: 'download',
  completedStages: [],
  keyframes: [],
  createdAt,
  updatedAt: createdAt,
  errorMessage: null,
  notesPath: null,
  stagePct: 0,
})

describe('ResourceScheduler', () => {
  let sched: ResourceScheduler

  beforeEach(() => {
    sched = new ResourceScheduler(4) // 4 CPU cores → EXT limit = 2
  })

  describe('constructor limits', () => {
    it('sets download limit to 4', () => {
      // Verify by acquiring 4 slots — all should succeed
      for (let i = 0; i < 4; i++) {
        expect(sched.acquire('download', makeJob(`dl-${i}`, i))).toBe(true)
      }
      // 5th should fail
      expect(sched.acquire('download', makeJob('dl-5', 5))).toBe(false)
    })

    it('sets extract limit to max(1, floor(cpuCores/2))', () => {
      // 4 cores → floor(4/2) = 2
      expect(sched.acquire('extract', makeJob('ex-1', 1))).toBe(true)
      expect(sched.acquire('extract', makeJob('ex-2', 2))).toBe(true)
      expect(sched.acquire('extract', makeJob('ex-3', 3))).toBe(false)
    })

    it('sets extract limit to 1 for 1 CPU core', () => {
      const s = new ResourceScheduler(1)
      expect(s.acquire('extract', makeJob('e1', 1))).toBe(true)
      expect(s.acquire('extract', makeJob('e2', 2))).toBe(false)
    })

    it('sets generate limit to 2', () => {
      expect(sched.acquire('generate', makeJob('g1', 1))).toBe(true)
      expect(sched.acquire('generate', makeJob('g2', 2))).toBe(true)
      expect(sched.acquire('generate', makeJob('g3', 3))).toBe(false)
    })
  })

  describe('acquire', () => {
    it('returns true when slot is available', () => {
      expect(sched.acquire('generate', makeJob('a', 1))).toBe(true)
    })

    it('returns false when limit reached and adds job to queue', () => {
      sched.acquire('generate', makeJob('g1', 1))
      sched.acquire('generate', makeJob('g2', 2))
      const result = sched.acquire('generate', makeJob('g3', 3))
      expect(result).toBe(false)
      expect(sched.queueLength('generate')).toBe(1)
    })

    it('queue is sorted FIFO by createdAt (oldest first)', () => {
      // Fill slots
      sched.acquire('generate', makeJob('g1', 100))
      sched.acquire('generate', makeJob('g2', 200))
      // Add to queue out of chronological order
      sched.acquire('generate', makeJob('newer', 500))
      sched.acquire('generate', makeJob('oldest', 10))
      sched.acquire('generate', makeJob('middle', 300))
      // Queue should be sorted: oldest(10), middle(300), newer(500)
      const next = sched.release('generate')
      expect(next?.id).toBe('oldest')
    })
  })

  describe('release', () => {
    it('returns null when queue is empty and decrements active', () => {
      sched.acquire('generate', makeJob('g1', 1))
      expect(sched.activeCount('generate')).toBe(1)
      const next = sched.release('generate')
      expect(next).toBeNull()
      expect(sched.activeCount('generate')).toBe(0)
    })

    it('returns oldest queued job without decrementing active count', () => {
      // Fill generate slots (limit=2)
      sched.acquire('generate', makeJob('g1', 100))
      sched.acquire('generate', makeJob('g2', 200))
      // Queue two waiters
      sched.acquire('generate', makeJob('waiter-old', 50))
      sched.acquire('generate', makeJob('waiter-new', 300))
      expect(sched.activeCount('generate')).toBe(2)
      expect(sched.queueLength('generate')).toBe(2)

      const next = sched.release('generate')
      expect(next?.id).toBe('waiter-old')
      // Slot passed directly to waiter — active stays at 2
      expect(sched.activeCount('generate')).toBe(2)
      expect(sched.queueLength('generate')).toBe(1)
    })

    it('does not go below zero active count', () => {
      sched.release('generate')
      expect(sched.activeCount('generate')).toBe(0)
    })
  })

  describe('removeWaiting', () => {
    it('removes job from waiting queue', () => {
      sched.acquire('generate', makeJob('g1', 1))
      sched.acquire('generate', makeJob('g2', 2))
      sched.acquire('generate', makeJob('g3', 3))
      expect(sched.queueLength('generate')).toBe(1)
      expect(sched.removeWaiting('g3')).toBe(true)
      expect(sched.queueLength('generate')).toBe(0)
    })

    it('returns false when job is not in any queue', () => {
      expect(sched.removeWaiting('nonexistent')).toBe(false)
    })

    it('does not change active count when removing from queue', () => {
      sched.acquire('generate', makeJob('g1', 1))
      sched.acquire('generate', makeJob('g2', 2))
      sched.acquire('generate', makeJob('g3', 3))
      const activeBefore = sched.activeCount('generate')
      sched.removeWaiting('g3')
      expect(sched.activeCount('generate')).toBe(activeBefore)
    })
  })

  describe('removeActive', () => {
    it('decrements active count when queue is empty', () => {
      sched.acquire('generate', makeJob('g1', 1))
      expect(sched.activeCount('generate')).toBe(1)
      sched.removeActive('generate')
      expect(sched.activeCount('generate')).toBe(0)
    })

    it('promotes next waiter and active count stays same', () => {
      sched.acquire('generate', makeJob('g1', 1))
      sched.acquire('generate', makeJob('g2', 2))
      sched.acquire('generate', makeJob('waiter', 3))
      const promoted = sched.removeActive('generate')
      expect(promoted?.id).toBe('waiter')
      expect(sched.activeCount('generate')).toBe(2)
    })
  })

  describe('multi-stage independence', () => {
    it('download and generate queues are independent', () => {
      // Fill both stages to capacity
      for (let i = 0; i < 4; i++) sched.acquire('download', makeJob(`dl-${i}`, i))
      for (let i = 0; i < 2; i++) sched.acquire('generate', makeJob(`g-${i}`, i))
      // generate queue
      sched.acquire('generate', makeJob('gq1', 10))
      // download queue
      sched.acquire('download', makeJob('dlq1', 10))

      // Releasing generate doesn't affect download
      const next = sched.release('generate')
      expect(next?.id).toBe('gq1')
      expect(sched.queueLength('download')).toBe(1)
    })
  })
})
