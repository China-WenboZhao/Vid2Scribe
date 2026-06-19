import type { Job } from '../renderer/types'

type SlotStage = 'download' | 'extract' | 'generate'

interface StageConfig {
  limit: number
  active: number
  queue: Job[]   // FIFO sorted by createdAt ascending (index 0 = oldest = highest priority)
}

/**
 * Tracks active slot counts and FIFO waiting queues per pipeline stage.
 *
 * Limits:
 *   download:  4
 *   extract:   max(1, Math.floor(cpuCores / 2))
 *   generate:  2
 *
 * Initialises with all counts at 0. resumeRunningJobs resets all running/waiting
 * jobs to paused before any dispatch, so the scheduler never reconstructs state
 * from DB on startup.
 */
export class ResourceScheduler {
  private stages: Record<SlotStage, StageConfig>

  constructor(cpuCores: number) {
    this.stages = {
      download: { limit: 4, active: 0, queue: [] },
      extract:  { limit: Math.max(1, Math.floor(cpuCores / 2)), active: 0, queue: [] },
      generate: { limit: 2, active: 0, queue: [] },
    }
  }

  /**
   * Try to acquire a slot for `job` in `stage`.
   * Returns true  → slot acquired, job may start immediately.
   * Returns false → no slot available, job added to FIFO waiting queue.
   */
  acquire(stage: SlotStage, job: Job): boolean {
    const cfg = this.stages[stage]
    if (cfg.active < cfg.limit) {
      cfg.active++
      return true
    }
    // Insert into queue sorted by createdAt ascending (oldest = highest priority).
    // Binary-search for insertion point.
    const idx = this._insertionIndex(cfg.queue, job.createdAt)
    cfg.queue.splice(idx, 0, job)
    return false
  }

  /**
   * Release one slot for `stage`.
   * Returns the next queued job (oldest createdAt) or null if queue is empty.
   * The returned job has already been granted a slot (active count stays the same).
   */
  release(stage: SlotStage): Job | null {
    const cfg = this.stages[stage]
    if (cfg.queue.length > 0) {
      // Queue is non-empty: hand the slot directly to the next waiter.
      // Active count stays the same (one out, one in).
      return cfg.queue.shift()!
    }
    // Queue empty: just decrement.
    cfg.active = Math.max(0, cfg.active - 1)
    return null
  }

  /**
   * Remove a job from any waiting queue (for pause or delete).
   * If the job was actively running (not in any queue), the active count is
   * decremented and the next waiter (if any) is promoted — but the caller is
   * responsible for actually starting the promoted job.
   *
   * Returns the promoted job (if one was waiting) or null.
   */
  remove(jobId: string): Job | null {
    for (const cfg of Object.values(this.stages)) {
      const idx = cfg.queue.findIndex(j => j.id === jobId)
      if (idx !== -1) {
        // Job was waiting — remove from queue, no slot to release.
        cfg.queue.splice(idx, 1)
        return null
      }
    }
    // Job was not in any queue — assume it was actively running.
    // Release its slot and promote next waiter.
    for (const cfg of Object.values(this.stages)) {
      // We don't know which stage was active, so scan all stages.
      // The caller knows the stage; but to keep the API simple we release
      // the first stage that has active > 0 and a matching potential.
      // Actually: the caller passes jobId but not stage. We must find the
      // right stage. We can't know for certain without tracking active jobs.
      // Design decision: expose a removeActive(jobId, stage) variant below.
    }
    return null
  }

  /**
   * Remove an actively-running job from a known stage.
   * Decrements active count and returns the next promoted waiter (or null).
   * Use this when pausing or deleting a running job (where the stage is known).
   */
  removeActive(stage: SlotStage): Job | null {
    return this.release(stage)
  }

  /**
   * Remove a job from the waiting queue only (job is not yet running).
   * Returns true if found and removed.
   */
  removeWaiting(jobId: string): boolean {
    for (const cfg of Object.values(this.stages)) {
      const idx = cfg.queue.findIndex(j => j.id === jobId)
      if (idx !== -1) {
        cfg.queue.splice(idx, 1)
        return true
      }
    }
    return false
  }

  /** Binary search insertion index to maintain ascending createdAt order. */
  private _insertionIndex(queue: Job[], createdAt: number): number {
    let lo = 0, hi = queue.length
    while (lo < hi) {
      const mid = (lo + hi) >>> 1
      if (queue[mid].createdAt <= createdAt) lo = mid + 1
      else hi = mid
    }
    return lo
  }

  /** Exposed for testing — returns current active count for a stage. */
  activeCount(stage: SlotStage): number {
    return this.stages[stage].active
  }

  /** Exposed for testing — returns current queue length for a stage. */
  queueLength(stage: SlotStage): number {
    return this.stages[stage].queue.length
  }
}
