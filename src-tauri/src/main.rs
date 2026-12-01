#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

mod commands;
mod db;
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
        .plugin(tauri_plugin_updater::Builder::new().build())
        .plugin(tauri_plugin_process::init())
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

            let resource_dir = app.path().resource_dir().expect("No resource dir");

            app.manage(AppState {
                db: database,
                scheduler: tokio::sync::Mutex::new(scheduler),
                sidecar: sidecar_arc.clone(),
                settings_path,
                jobs_dir,
                resource_dir: resource_dir.clone(),
            });

            let app_handle = app.handle().clone();

            // Process sidecar events server-side, then forward to frontend
            tauri::async_runtime::spawn(async move {
                while let Some(event) = event_rx.recv().await {
                    let event_type = event.get("type").and_then(|v| v.as_str()).unwrap_or("");

                    if event_type == "sidecar_crashed" {
                        let state = app_handle.state::<AppState>();
                        state.db.mark_running_as_error("Sidecar process crashed. Retry to resume.");
                        let mut sched = state.scheduler.lock().await;
                        sched.reset_all();
                        let _ = app_handle.emit("jobs-changed", ());
                        continue;
                    }

                    // Process state-changing events server-side
                    if matches!(event_type, "stage_start" | "done" | "error" | "title" | "progress") {
                        let state = app_handle.state::<AppState>();
                        let _ = commands::do_process_event(&event, &state, &app_handle).await;
                    }

                    // For progress events, emit raw event for live percentage display
                    if event_type == "progress" {
                        let _ = app_handle.emit("job-event", &event);
                    } else {
                        // For state-changing events, emit a lightweight signal to trigger refetch
                        let _ = app_handle.emit("jobs-changed", ());
                        // Also emit the raw event for backward compat / transition
                        let _ = app_handle.emit("job-event", &event);
                    }
                }
            });

            // Spawn sidecar in background after app is ready
            let (sidecar_bin, sidecar_args) = sidecar::find_sidecar_command(&resource_dir, &app_data);

            let models_dir = app_data.join("models");
            let loaded_settings = settings::load_settings(&settings_path_clone);

            // Build PATH for the sidecar process. Priority order:
            // 1. Contents/MacOS (bundled static binaries in production)
            // 2. src-tauri/binaries (same static binaries in dev mode)
            // 3. System PATH
            // 4. Homebrew/usr-local (fallback for tools not yet bundled)
            let macos_dir = resource_dir.parent().unwrap_or(&resource_dir).join("MacOS");
            let sys_path = std::env::var("PATH").unwrap_or_default();
            let path_env = {
                let mut parts = Vec::new();
                if macos_dir.exists() {
                    parts.push(macos_dir.to_string_lossy().to_string());
                }
                #[cfg(debug_assertions)]
                {
                    let binaries_dir = std::path::PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("binaries");
                    if binaries_dir.is_dir() {
                        parts.push(binaries_dir.to_string_lossy().to_string());
                    }
                }
                parts.push(sys_path);
                for extra in ["/opt/homebrew/bin", "/usr/local/bin"] {
                    if std::path::Path::new(extra).is_dir() {
                        parts.push(extra.to_string());
                    }
                }
                parts.join(":")
            };

            let mut env_vars = vec![
                ("PATH".to_string(), path_env),
                ("MODELS_DIR".to_string(), models_dir.to_string_lossy().to_string()),
                ("YTDLP_DIR".to_string(), app_data.join("yt-dlp").to_string_lossy().to_string()),
                ("PREFERRED_AI_BACKEND".to_string(), loaded_settings.preferred_ai_backend.clone()),
                ("YT_DLP_COOKIES_BROWSER".to_string(), loaded_settings.browser_for_cookies.clone()),
            ];
            if let Some(key) = &loaded_settings.api_keys.anthropic {
                env_vars.push(("ANTHROPIC_API_KEY".to_string(), key.clone()));
            }
            if let Some(key) = &loaded_settings.api_keys.openai {
                env_vars.push(("OPENAI_API_KEY".to_string(), key.clone()));
            }

            let sidecar_ref = sidecar_arc.clone();
            tauri::async_runtime::spawn(async move {
                let handle = sidecar::Sidecar::spawn(&sidecar_bin, &sidecar_args, env_vars, event_tx).await;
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
            commands::get_work_dir,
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
            commands::check_ytdlp_update,
            commands::install_ytdlp_update,
        ])
        .run(tauri::generate_context!())
        .expect("error while running tauri application");
}
