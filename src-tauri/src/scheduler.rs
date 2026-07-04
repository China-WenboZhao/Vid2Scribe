use std::collections::VecDeque;

#[derive(Debug, Clone)]
pub struct Waiter {
    pub job_id: String,
    pub created_at: i64,
}

#[derive(Debug)]
struct StageSlots {
    limit: usize,
    active: usize,
    queue: VecDeque<Waiter>,
}

#[derive(Debug)]
pub struct ResourceScheduler {
    download: StageSlots,
    extract: StageSlots,
    transcribe: StageSlots,
    generate: StageSlots,
    noop: StageSlots,
}

impl ResourceScheduler {
    pub fn new(cpu_count: usize) -> Self {
        Self {
            download: StageSlots { limit: 4, active: 0, queue: VecDeque::new() },
            extract: StageSlots { limit: std::cmp::max(1, cpu_count / 2), active: 0, queue: VecDeque::new() },
            transcribe: StageSlots { limit: 4, active: 0, queue: VecDeque::new() },
            generate: StageSlots { limit: 2, active: 0, queue: VecDeque::new() },
            noop: StageSlots { limit: 0, active: 0, queue: VecDeque::new() },
        }
    }

    pub fn acquire(&mut self, stage: &str, job_id: &str, created_at: i64) -> bool {
        let slots = self.get_stage_mut(stage);
        if slots.active < slots.limit {
            slots.active += 1;
            true
        } else {
            let waiter = Waiter { job_id: job_id.to_string(), created_at };
            let pos = slots.queue.iter().position(|w| w.created_at > created_at).unwrap_or(slots.queue.len());
            slots.queue.insert(pos, waiter);
            false
        }
    }

    pub fn release(&mut self, stage: &str) -> Option<Waiter> {
        let slots = self.get_stage_mut(stage);
        if slots.active > 0 {
            slots.active -= 1;
        }
        if !slots.queue.is_empty() && slots.active < slots.limit {
            slots.active += 1;
            slots.queue.pop_front()
        } else {
            None
        }
    }

    pub fn remove_active(&mut self, stage: &str) -> Option<Waiter> {
        self.release(stage)
    }

    pub fn remove_waiting(&mut self, job_id: &str) {
        for stage in ["download", "extract", "transcribe", "generate"] {
            let slots = self.get_stage_mut(stage);
            slots.queue.retain(|w| w.job_id != job_id);
        }
    }

    pub fn reset_all(&mut self) {
        for stage in ["download", "extract", "transcribe", "generate"] {
            let slots = self.get_stage_mut(stage);
            slots.active = 0;
            slots.queue.clear();
        }
    }

    fn get_stage_mut(&mut self, stage: &str) -> &mut StageSlots {
        match stage {
            "download" => &mut self.download,
            "extract" => &mut self.extract,
            "transcribe" => &mut self.transcribe,
            "generate" => &mut self.generate,
            _ => &mut self.noop,
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_acquire_within_limit_succeeds() {
        let mut sched = ResourceScheduler::new(4);
        // generate has limit=2, so first two acquires should succeed
        assert!(sched.acquire("generate", "job1", 100));
        assert!(sched.acquire("generate", "job2", 200));
    }

    #[test]
    fn test_acquire_beyond_limit_queues() {
        let mut sched = ResourceScheduler::new(4);
        assert!(sched.acquire("generate", "job1", 100));
        assert!(sched.acquire("generate", "job2", 200));
        // generate limit is 2, so third acquire should queue
        assert!(!sched.acquire("generate", "job3", 300));
    }

    #[test]
    fn test_release_promotes_waiter() {
        let mut sched = ResourceScheduler::new(4);
        sched.acquire("generate", "job1", 100);
        sched.acquire("generate", "job2", 200);
        sched.acquire("generate", "job3", 300); // queued

        let promoted = sched.release("generate");
        assert!(promoted.is_some());
        assert_eq!(promoted.unwrap().job_id, "job3");
    }

    #[test]
    fn test_release_empty_queue_returns_none() {
        let mut sched = ResourceScheduler::new(4);
        sched.acquire("generate", "job1", 100);
        let result = sched.release("generate");
        assert!(result.is_none());
    }

    #[test]
    fn test_queue_ordered_by_created_at() {
        let mut sched = ResourceScheduler::new(4);
        // Fill generate slots (limit=2)
        sched.acquire("generate", "job1", 100);
        sched.acquire("generate", "job2", 200);

        // Queue in non-chronological order
        sched.acquire("generate", "job_late", 500);
        sched.acquire("generate", "job_early", 300);
        sched.acquire("generate", "job_mid", 400);

        // Release should promote in created_at order (FIFO by created_at)
        let first = sched.release("generate").unwrap();
        assert_eq!(first.job_id, "job_early");

        let second = sched.release("generate").unwrap();
        assert_eq!(second.job_id, "job_mid");

        let third = sched.release("generate").unwrap();
        assert_eq!(third.job_id, "job_late");
    }

    #[test]
    fn test_remove_waiting_removes_from_all_queues() {
        let mut sched = ResourceScheduler::new(4);
        // Fill download slots (limit=4)
        for i in 0..4 {
            sched.acquire("download", &format!("fill{}", i), i as i64);
        }
        // Fill generate slots (limit=2)
        sched.acquire("generate", "fill_g1", 10);
        sched.acquire("generate", "fill_g2", 20);

        // Queue the same job in multiple stages
        sched.acquire("download", "target_job", 100);
        sched.acquire("generate", "target_job", 100);

        // Remove from all queues
        sched.remove_waiting("target_job");

        // Release from download should not promote target_job
        let promoted = sched.release("download");
        assert!(promoted.is_none());

        // Release from generate should not promote target_job
        let promoted = sched.release("generate");
        assert!(promoted.is_none());
    }

    #[test]
    fn test_remove_active_promotes_next() {
        let mut sched = ResourceScheduler::new(4);
        sched.acquire("generate", "job1", 100);
        sched.acquire("generate", "job2", 200);
        sched.acquire("generate", "job3", 300); // queued

        let promoted = sched.remove_active("generate");
        assert!(promoted.is_some());
        assert_eq!(promoted.unwrap().job_id, "job3");
    }

    #[test]
    fn test_multiple_stages_independent() {
        let mut sched = ResourceScheduler::new(4);
        // Fill generate slots (limit=2)
        sched.acquire("generate", "g1", 100);
        sched.acquire("generate", "g2", 200);

        // Download should still have capacity (limit=4)
        assert!(sched.acquire("download", "d1", 300));
        assert!(sched.acquire("download", "d2", 400));
        assert!(sched.acquire("download", "d3", 500));
        assert!(sched.acquire("download", "d4", 600));

        // Now download is full, but transcribe is independent
        assert!(sched.acquire("transcribe", "t1", 700));
    }
}
