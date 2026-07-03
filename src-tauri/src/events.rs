use crate::commands::AppState;
use crate::db;
use crate::settings;
use serde_json::json;
use serde_json::Value;
use std::sync::Arc;

const PIPELINE_ORDER: &[&str] = &["download", "extract", "review", "transcribe", "generate"];

pub async fn handle_sidecar_event(event: &Value, state: &Arc<AppState>) {
    let event_type = event.get("type").and_then(|v| v.as_str()).unwrap_or("");
    let job_id = event.get("jobId").and_then(|v| v.as_str()).unwrap_or("");

    if job_id.is_empty() {
        return;
    }

    match event_type {
        "stage_start" => {
            let stage = event.get("stage").and_then(|v| v.as_str()).unwrap_or("");
            if let Some(mut job) = state.db.get_job(job_id) {
                job.current_stage = Some(stage.to_string());
                job.stage_pct = 0;
                job.updated_at = db::now_ms();
                state.db.update_job(&job);
            }
        }
        "title" => {
            let title = event.get("title").and_then(|v| v.as_str()).unwrap_or("");
            if !title.is_empty() {
                state.db.update_title(job_id, title, db::now_ms());
            }
        }
        "progress" => {
            let pct = event.get("pct").and_then(|v| v.as_i64()).unwrap_or(0) as i32;
            state.db.update_stage_pct(job_id, pct, db::now_ms());
        }
        "done" => {
            handle_done(event, job_id, &state).await;
        }
        "error" => {
            let message = event.get("message").and_then(|v| v.as_str()).unwrap_or("Unknown error");
            if let Some(mut job) = state.db.get_job(job_id) {
                if let Some(stage) = &job.current_stage {
                    let mut sched = state.scheduler.lock().await;
                    sched.remove_active(stage);
                }
                job.state = "error".to_string();
                job.error_message = Some(message.to_string());
                job.updated_at = db::now_ms();
                state.db.update_job(&job);
            }
        }
        _ => {}
    }
}

async fn handle_done(event: &Value, job_id: &str, state: &Arc<AppState>) {
    let mut job = match state.db.get_job(job_id) {
        Some(j) => j,
        None => return,
    };

    let current_stage = job.current_stage.clone().unwrap_or_default();

    // Release current slot
    {
        let mut sched = state.scheduler.lock().await;
        let promoted = sched.release(&current_stage);
        if let Some(waiter) = promoted {
            promote_waiter(&waiter.job_id, &current_stage, state).await;
        }
    }

    // Mark current stage as completed
    if !job.completed_stages.contains(&current_stage) {
        job.completed_stages.push(current_stage.clone());
    }

    // Handle stage-specific done data
    match current_stage.as_str() {
        "download" => {
            // Nothing special — video is downloaded
        }
        "extract" => {
            // Store keyframes from event
            if let Some(kf) = event.get("keyframes").and_then(|v| v.as_array()) {
                job.keyframes = kf.iter()
                    .filter_map(|v| v.as_str().map(|s| s.to_string()))
                    .collect();
            }
        }
        "transcribe" => {
            // Transcript path stored in event but we don't need to persist it separately
        }
        "generate" => {
            // Notes path
            if let Some(np) = event.get("notesPath").and_then(|v| v.as_str()) {
                job.notes_path = Some(np.to_string());
            }
            // Final stage — mark done
            job.state = "done".to_string();
            job.current_stage = None;
            job.updated_at = db::now_ms();
            state.db.update_job(&job);
            return;
        }
        _ => {}
    }

    // Advance to next stage
    let next_stage = next_pipeline_stage(&current_stage, state);

    match next_stage {
        Some("review") => {
            let loaded_settings = settings::load_settings(&state.settings_path);
            if loaded_settings.skip_slides_review {
                // Skip review, go to transcribe
                job.completed_stages.push("review".to_string());
                start_next_stage(&mut job, "transcribe", state).await;
            } else {
                // Wait for user review
                job.current_stage = Some("review".to_string());
                job.state = "needs_review".to_string();
                job.updated_at = db::now_ms();
                state.db.update_job(&job);
            }
        }
        Some(stage) => {
            start_next_stage(&mut job, stage, state).await;
        }
        None => {
            // No next stage — done
            job.state = "done".to_string();
            job.current_stage = None;
            job.updated_at = db::now_ms();
            state.db.update_job(&job);
        }
    }
}

async fn start_next_stage(job: &mut db::Job, stage: &str, state: &Arc<AppState>) {
    let acquired = {
        let mut sched = state.scheduler.lock().await;
        sched.acquire(stage, &job.id, job.created_at)
    };

    if acquired {
        job.current_stage = Some(stage.to_string());
        job.state = "running".to_string();
        job.updated_at = db::now_ms();
        state.db.update_job(job);
        send_start(job, stage, state).await;
    } else {
        job.current_stage = Some(stage.to_string());
        job.state = "waiting".to_string();
        job.updated_at = db::now_ms();
        state.db.update_job(job);
    }
}

async fn promote_waiter(job_id: &str, stage: &str, state: &Arc<AppState>) {
    if let Some(mut job) = state.db.get_job(job_id) {
        job.state = "running".to_string();
        job.updated_at = db::now_ms();
        state.db.update_job(&job);
        send_start(&job, stage, state).await;
    }
}

async fn send_start(job: &db::Job, stage: &str, state: &AppState) {
    let work_dir = state.jobs_dir.join(&job.id);
    let loaded_settings = settings::load_settings(&state.settings_path);

    let cmd = json!({
        "type": "start",
        "jobId": job.id,
        "stage": stage,
        "workDir": work_dir.to_string_lossy(),
        "url": job.url,
        "keyframes": job.keyframes,
        "browserForCookies": loaded_settings.browser_for_cookies,
    });

    let sidecar = state.sidecar.lock().await;
    if let Some(s) = sidecar.as_ref() {
        s.send(&cmd).await;
    }
}

fn next_pipeline_stage<'a>(current: &str, _state: &AppState) -> Option<&'a str> {
    let pos = PIPELINE_ORDER.iter().position(|&s| s == current)?;
    PIPELINE_ORDER.get(pos + 1).copied()
}
