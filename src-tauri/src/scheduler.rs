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
}

impl ResourceScheduler {
    pub fn new(cpu_count: usize) -> Self {
        Self {
            download: StageSlots { limit: 4, active: 0, queue: VecDeque::new() },
            extract: StageSlots { limit: std::cmp::max(1, cpu_count / 2), active: 0, queue: VecDeque::new() },
            transcribe: StageSlots { limit: 4, active: 0, queue: VecDeque::new() },
            generate: StageSlots { limit: 2, active: 0, queue: VecDeque::new() },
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

    fn get_stage_mut(&mut self, stage: &str) -> &mut StageSlots {
        match stage {
            "download" => &mut self.download,
            "extract" => &mut self.extract,
            "transcribe" => &mut self.transcribe,
            "generate" => &mut self.generate,
            _ => &mut self.download,
        }
    }
}
