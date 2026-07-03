#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

mod commands;
mod db;
mod events;
mod scheduler;
mod settings;
mod sidecar;

use commands::AppState;
use db::Database;
use scheduler::ResourceScheduler;
use serde_json::Value;
use std::sync::Arc;
use tauri::{Emitter, Manager};
use tokio::sync::mpsc;

fn main() {
    tauri::Builder::default()
        .plugin(tauri_plugin_dialog::init())
        .plugin(tauri_plugin_shell::init())
        .plugin(tauri_plugin_fs::init())
        .setup(|app| {
            let app_data = app.path().app_data_dir().expect("No app data dir");
            std::fs::create_dir_all(&app_data).ok();

            let db_path = app_data.join("vid2scribe.db");
            let database = Database::open(&db_path);
            database.reset_running_to_paused();

            let jobs_dir = app_data.join("jobs");
            std::fs::create_dir_all(&jobs_dir).ok();

            let settings_path = app_data.join("settings.json");
            let cpu_count = std::thread::available_parallelism()
                .map(|n| n.get())
                .unwrap_or(4);

            let scheduler = ResourceScheduler::new(cpu_count);

            // Sidecar event channel
            let (event_tx, mut event_rx) = mpsc::unbounded_channel::<Value>();

            // Create state as Arc for sharing between Tauri and event loop
            let settings_path_clone = settings_path.clone();
            let sidecar_arc = Arc::new(tokio::sync::Mutex::new(None));

            app.manage(AppState {
                db: database,
                scheduler: tokio::sync::Mutex::new(scheduler),
                sidecar: sidecar_arc.clone(),
                settings_path,
                jobs_dir,
            });

            let app_handle = app.handle().clone();

            // Forward sidecar events to frontend; event processing done via commands
            tauri::async_runtime::spawn(async move {
                while let Some(event) = event_rx.recv().await {
                    let _ = app_handle.emit("job-event", &event);
                }
            });

            // Spawn sidecar in background after app is ready
            let resource_dir = app.path().resource_dir().expect("No resource dir");
            let python_bin = sidecar::find_python(&app_data);
            let sidecar_path = sidecar::find_sidecar(&resource_dir);

            let models_dir = app_data.join("models");
            let loaded_settings = settings::load_settings(&settings_path_clone);
            let mut env_vars = vec![
                ("VENV_PYTHON".to_string(), python_bin.clone()),
                ("MODELS_DIR".to_string(), models_dir.to_string_lossy().to_string()),
                ("PREFERRED_AI_BACKEND".to_string(), loaded_settings.preferred_ai_backend.clone()),
                ("YT_DLP_COOKIES_BROWSER".to_string(), loaded_settings.browser_for_cookies.clone()),
            ];
            if let Some(key) = &loaded_settings.api_keys.anthropic {
                env_vars.push(("ANTHROPIC_API_KEY".to_string(), key.clone()));
            }
            if let Some(key) = &loaded_settings.api_keys.openai {
                env_vars.push(("OPENAI_API_KEY".to_string(), key.clone()));
            }
            if let Some(key) = &loaded_settings.api_keys.openrouter {
                env_vars.push(("OPENROUTER_API_KEY".to_string(), key.clone()));
            }

            let sidecar_ref = sidecar_arc.clone();
            tauri::async_runtime::spawn(async move {
                let handle = sidecar::Sidecar::spawn(&python_bin, &sidecar_path, env_vars, event_tx).await;
                let mut guard = sidecar_ref.lock().await;
                *guard = Some(handle);
            });

            Ok(())
        })
        .invoke_handler(tauri::generate_handler![
            commands::get_jobs,
            commands::add_job,
            commands::add_local_video,
            commands::delete_job,
            commands::pause_job,
            commands::resume_job,
            commands::get_video_path,
            commands::confirm_slides,
            commands::capture_frame,
            commands::read_notes,
            commands::save_notes,
            commands::export_md,
            commands::export_pdf,
            commands::export_bulk,
            commands::read_settings,
            commands::write_settings,
            commands::open_directory_dialog,
            commands::open_external,
            commands::process_event,
            commands::check_models_ready,
            commands::download_models,
            commands::get_models_dir,
        ])
        .run(tauri::generate_context!())
        .expect("error while running tauri application");
}
