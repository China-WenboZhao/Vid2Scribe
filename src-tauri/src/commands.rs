use crate::db::{self, Database, Job};
use crate::scheduler::ResourceScheduler;
use crate::settings::{self, AppSettings};
use crate::sidecar::Sidecar;
use serde_json::{json, Value};
use std::fs;
use std::path::PathBuf;
use tauri::{AppHandle, Emitter, Manager, State};
use tauri_plugin_dialog::DialogExt;
use uuid::Uuid;

use std::sync::Arc;

pub struct AppState {
    pub db: Database,
    pub scheduler: tokio::sync::Mutex<ResourceScheduler>,
    pub sidecar: Arc<tokio::sync::Mutex<Option<Sidecar>>>,
    pub settings_path: PathBuf,
    pub jobs_dir: PathBuf,
    pub resource_dir: PathBuf,
}


// --- Job Commands ---

#[tauri::command]
pub fn get_jobs(state: State<AppState>) -> Vec<Job> {
    state.db.get_all_jobs()
}

#[tauri::command]
pub async fn add_job(url: String, state: State<'_, AppState>, app: AppHandle) -> Result<Job, String> {
    let id = Uuid::new_v4().to_string();
    let now = db::now_ms();

    let work_dir = state.jobs_dir.join(&id);
    fs::create_dir_all(&work_dir).map_err(|e| e.to_string())?;

    let job = Job {
        id: id.clone(),
        url: url.clone(),
        title: url.clone(),
        state: "running".to_string(),
        current_stage: Some("download".to_string()),
        completed_stages: vec![],
        keyframes: vec![],
        created_at: now,
        updated_at: now,
        error_message: None,
        notes_path: None,
        stage_pct: 0,
    };
    state.db.insert_job(&job);

    let acquired = {
        let mut sched = state.scheduler.lock().await;
        sched.acquire("download", &id, now)
    };

    if acquired {
        send_start_command(&state, &app, &job, "download").await;
    } else {
        let mut waiting_job = job.clone();
        waiting_job.state = "waiting".to_string();
        state.db.update_job(&waiting_job);
        send_fetch_title(&state, &waiting_job).await;
        return Ok(waiting_job);
    }

    Ok(job)
}

#[tauri::command]
pub async fn add_local_video(state: State<'_, AppState>, app: AppHandle) -> Result<Option<Job>, String> {
    let file_path = app.dialog()
        .file()
        .add_filter("Video", &["mp4", "mkv", "webm", "mov", "avi"])
        .blocking_pick_file();

    let file_path = match file_path {
        Some(p) => p.to_string(),
        None => return Ok(None),
    };

    let id = Uuid::new_v4().to_string();
    let now = db::now_ms();

    let work_dir = state.jobs_dir.join(&id);
    fs::create_dir_all(&work_dir).map_err(|e| e.to_string())?;

    let ext = std::path::Path::new(&file_path)
        .extension()
        .map(|e| e.to_string_lossy().to_string())
        .unwrap_or_else(|| "mp4".to_string());
    let link_name = format!("video.{}", ext);
    let link_path = work_dir.join(&link_name);

    #[cfg(unix)]
    std::os::unix::fs::symlink(&file_path, &link_path).map_err(|e| e.to_string())?;
    #[cfg(windows)]
    fs::copy(&file_path, &link_path).map_err(|e| e.to_string())?;

    let title = std::path::Path::new(&file_path)
        .file_stem()
        .map(|s| s.to_string_lossy().to_string())
        .unwrap_or_else(|| "Local Video".to_string());

    let url = format!("file://{}", file_path);
    let job = Job {
        id: id.clone(),
        url,
        title,
        state: "running".to_string(),
        current_stage: Some("extract".to_string()),
        completed_stages: vec!["download".to_string()],
        keyframes: vec![],
        created_at: now,
        updated_at: now,
        error_message: None,
        notes_path: None,
        stage_pct: 0,
    };
    state.db.insert_job(&job);

    let acquired = {
        let mut sched = state.scheduler.lock().await;
        sched.acquire("extract", &id, now)
    };

    if acquired {
        send_start_command(&state, &app, &job, "extract").await;
    } else {
        let mut waiting_job = job.clone();
        waiting_job.state = "waiting".to_string();
        state.db.update_job(&waiting_job);
        return Ok(Some(waiting_job));
    }

    Ok(Some(job))
}

#[tauri::command]
pub async fn delete_job(id: String, state: State<'_, AppState>, app: AppHandle) -> Result<(), String> {
    let job = state.db.get_job(&id);
    if let Some(job) = &job {
        if job.state == "running" {
            if let Some(stage) = &job.current_stage {
                let stage = stage.clone();
                let waiter = {
                    let mut sched = state.scheduler.lock().await;
                    sched.remove_active(&stage)
                };
                if let Some(waiter) = waiter {
                    promote_waiter(&waiter, &stage, &state).await;
                }
            }
        } else if job.state == "waiting" {
            let mut sched = state.scheduler.lock().await;
            sched.remove_waiting(&id);
        }
    }

    let work_dir = state.jobs_dir.join(&id);
    {
        let sidecar = state.sidecar.lock().await;
        if let Some(s) = sidecar.as_ref() {
            let cmd = json!({"type": "delete", "jobId": id, "workDir": work_dir.to_string_lossy()});
            s.send(&cmd).await;
        }
    }

    state.db.delete_job(&id);
    let _ = fs::remove_dir_all(&work_dir);
    let _ = app.emit("jobs-changed", ());
    Ok(())
}

#[tauri::command]
pub async fn pause_job(id: String, state: State<'_, AppState>, app: AppHandle) -> Result<(), String> {
    let mut job = state.db.get_job(&id).ok_or("Job not found")?;

    if job.state == "waiting" {
        let mut sched = state.scheduler.lock().await;
        sched.remove_waiting(&id);
    } else if job.state == "running" {
        if let Some(stage) = &job.current_stage {
            let stage = stage.clone();
            let mut sched = state.scheduler.lock().await;
            if let Some(waiter) = sched.remove_active(&stage) {
                drop(sched);
                promote_waiter(&waiter, &stage, &state).await;
            }
        }

        let sidecar = state.sidecar.lock().await;
        if let Some(s) = sidecar.as_ref() {
            s.send(&json!({"type": "pause", "jobId": id})).await;
        }
    }

    job.state = "paused".to_string();
    job.updated_at = db::now_ms();
    state.db.update_job(&job);
    let _ = app.emit("jobs-changed", ());
    Ok(())
}

#[tauri::command]
pub async fn resume_job(id: String, state: State<'_, AppState>, app: AppHandle) -> Result<(), String> {
    let mut job = state.db.get_job(&id).ok_or("Job not found")?;

    if job.state != "paused" && job.state != "error" {
        return Err(format!("Cannot resume job in '{}' state", job.state));
    }

    let stage = job.current_stage.clone().unwrap_or_else(|| "download".to_string());

    let acquired = {
        let mut sched = state.scheduler.lock().await;
        sched.acquire(&stage, &id, job.created_at)
    };

    if acquired {
        job.state = "running".to_string();
        job.updated_at = db::now_ms();
        state.db.update_job(&job);
        send_start_command(&state, &app, &job, &stage).await;
    } else {
        job.state = "waiting".to_string();
        job.updated_at = db::now_ms();
        state.db.update_job(&job);
    }
    Ok(())
}

// --- Slides Commands ---

#[tauri::command]
pub fn get_video_path(job_id: String, state: State<AppState>) -> Result<String, String> {
    let work_dir = state.jobs_dir.join(&job_id);
    for ext in ["mp4", "mkv", "webm", "mov", "avi"] {
        let p = work_dir.join(format!("video.{}", ext));
        if p.exists() {
            return Ok(p.to_string_lossy().to_string());
        }
    }
    Err("No video file found".to_string())
}

#[tauri::command]
pub async fn confirm_slides(
    job_id: String,
    keyframes: Vec<String>,
    state: State<'_, AppState>,
    app: AppHandle,
) -> Result<(), String> {
    let mut job = state.db.get_job(&job_id).ok_or("Job not found")?;

    let kept: std::collections::HashSet<&str> = keyframes.iter().map(|s| s.as_str()).collect();
    for existing in &job.keyframes {
        if !kept.contains(existing.as_str()) {
            let _ = fs::remove_file(existing);
        }
    }

    job.keyframes = keyframes;
    job.current_stage = Some("transcribe".to_string());
    job.completed_stages.push("review".to_string());
    job.updated_at = db::now_ms();

    let acquired = {
        let mut sched = state.scheduler.lock().await;
        sched.acquire("transcribe", &job_id, job.created_at)
    };

    if acquired {
        job.state = "running".to_string();
        state.db.update_job(&job);
        send_start_command(&state, &app, &job, "transcribe").await;
    } else {
        job.state = "waiting".to_string();
        state.db.update_job(&job);
    }
    Ok(())
}

#[tauri::command]
pub fn capture_frame(job_id: String, timestamp_sec: f64, state: State<AppState>) -> Result<String, String> {
    let work_dir = state.jobs_dir.join(&job_id);
    let video_path = find_video_in_dir(&work_dir)?;
    let out_name = format!("capture_{:.2}s.png", timestamp_sec);
    let out_path = work_dir.join(&out_name);

    let status = std::process::Command::new("ffmpeg")
        .args([
            "-loglevel", "error",
            "-ss", &format!("{:.3}", timestamp_sec),
            "-i", &video_path,
            "-vframes", "1",
            "-q:v", "2",
            "-y", &out_path.to_string_lossy(),
        ])
        .status()
        .map_err(|e| e.to_string())?;

    if !status.success() {
        return Err("ffmpeg failed to capture frame".to_string());
    }
    Ok(out_path.to_string_lossy().to_string())
}

// --- Notes Commands ---

#[tauri::command]
pub fn get_work_dir(job_id: String, state: State<AppState>) -> String {
    state.jobs_dir.join(&job_id).to_string_lossy().to_string()
}

#[tauri::command]
pub fn read_notes(job_id: String, state: State<AppState>) -> Result<String, String> {
    let job = state.db.get_job(&job_id).ok_or("Job not found")?;
    match &job.notes_path {
        Some(p) => fs::read_to_string(p).map_err(|e| e.to_string()),
        None => Ok(String::new()),
    }
}

#[tauri::command]
pub fn save_notes(job_id: String, content: String, state: State<AppState>) -> Result<(), String> {
    let work_dir = state.jobs_dir.join(&job_id);
    let notes_path = work_dir.join("notes.md");
    let tmp = notes_path.with_extension("tmp");
    fs::write(&tmp, &content).map_err(|e| e.to_string())?;
    fs::rename(&tmp, &notes_path).map_err(|e| e.to_string())?;

    let mut job = state.db.get_job(&job_id).ok_or("Job not found")?;
    job.notes_path = Some(notes_path.to_string_lossy().to_string());
    job.updated_at = db::now_ms();
    state.db.update_job(&job);
    Ok(())
}

#[tauri::command]
pub async fn export_md(app: AppHandle, notes_path: String, default_name: String) -> Result<(), String> {
    let zip_name = default_name.replace(".md", ".zip");
    let dest = app.dialog()
        .file()
        .set_file_name(&zip_name)
        .add_filter("Zip Archive", &["zip"])
        .blocking_save_file();

    let dest = match dest {
        Some(p) => p.to_string(),
        None => return Ok(()),
    };

    export_notes_as_zip(&notes_path, &dest, &default_name)?;
    Ok(())
}

#[tauri::command]
pub async fn export_pdf(
    job_id: String,
    title: String,
    state: State<'_, AppState>,
    app: AppHandle,
) -> Result<(), String> {
    let default_name = format!("{}.pdf", title);
    let dest = app.dialog()
        .file()
        .set_file_name(&default_name)
        .add_filter("PDF", &["pdf"])
        .blocking_save_file();

    let dest = match dest {
        Some(p) => p.to_string(),
        None => return Ok(()),
    };

    let job = state.db.get_job(&job_id).ok_or("Job not found")?;
    let notes_path = job.notes_path.ok_or("No notes to export")?;
    let notes_dir = PathBuf::from(&notes_path).parent()
        .map(|p| p.to_path_buf())
        .unwrap_or_else(|| state.jobs_dir.join(&job_id));
    let md_content = fs::read_to_string(&notes_path).map_err(|e| e.to_string())?;

    // Build HTML with KaTeX + marked.js for rendering markdown with math
    let html = build_pdf_html(&md_content, &notes_dir);

    // Use native webview PDF export
    export_pdf_via_webview(&app, &html, &dest).await
}

fn build_pdf_html(md_content: &str, notes_dir: &PathBuf) -> String {
    use pulldown_cmark::{Parser, Options, html};

    // Convert markdown to HTML (skipping math delimiters which we'll handle client-side)
    // First, protect math blocks from markdown parsing
    let mut protected = md_content.to_string();
    let mut math_blocks: Vec<String> = vec![];

    // Protect block math $$...$$
    let block_re = regex::Regex::new(r"\$\$([\s\S]+?)\$\$").unwrap();
    protected = block_re.replace_all(&protected, |caps: &regex::Captures| {
        let idx = math_blocks.len();
        math_blocks.push(caps[1].to_string());
        format!("<div class=\"math-block\" data-idx=\"{}\"></div>", idx)
    }).to_string();

    // Protect inline math $...$ (single $ not preceded/followed by $)
    // Since Rust regex doesn't support lookaround, manually iterate
    {
        let mut result = String::new();
        let chars: Vec<char> = protected.chars().collect();
        let mut i = 0;
        while i < chars.len() {
            if chars[i] == '$' && (i + 1 < chars.len() && chars[i + 1] != '$')
                && (i == 0 || chars[i - 1] != '$')
            {
                // Find closing single $
                if let Some(end) = (i + 1..chars.len()).find(|&j| {
                    chars[j] == '$' && (j + 1 >= chars.len() || chars[j + 1] != '$')
                        && chars[j - 1] != '$'
                }) {
                    let tex: String = chars[i + 1..end].iter().collect();
                    let idx = math_blocks.len();
                    math_blocks.push(tex);
                    result.push_str(&format!("<span class=\"math-inline\" data-idx=\"{}\"></span>", idx));
                    i = end + 1;
                    continue;
                }
            }
            result.push(chars[i]);
            i += 1;
        }
        protected = result;
    }

    // Parse markdown to HTML
    let mut opts = Options::empty();
    opts.insert(Options::ENABLE_TABLES);
    opts.insert(Options::ENABLE_STRIKETHROUGH);
    let parser = Parser::new_ext(&protected, opts);
    let mut html_body = String::new();
    html::push_html(&mut html_body, parser);

    // Embed images as base64 data URIs (avoids file:// cross-origin issues in webview)
    let img_re = regex::Regex::new(r#"src="([^"]+)""#).unwrap();
    html_body = img_re.replace_all(&html_body, |caps: &regex::Captures| {
        let src = &caps[1];
        if src.starts_with("http") || src.starts_with("data:") {
            return caps[0].to_string();
        }
        let img_path = if src.starts_with("file://") {
            PathBuf::from(&src[7..])
        } else {
            notes_dir.join(src)
        };
        if img_path.exists() {
            if let Ok(bytes) = fs::read(&img_path) {
                let ext = img_path.extension().and_then(|e| e.to_str()).unwrap_or("png");
                let mime = match ext {
                    "jpg" | "jpeg" => "image/jpeg",
                    "gif" => "image/gif",
                    "webp" => "image/webp",
                    _ => "image/png",
                };
                let b64 = base64_encode_bytes(&bytes);
                return format!("src=\"data:{};base64,{}\"", mime, b64);
            }
        }
        caps[0].to_string()
    }).to_string();

    // Build JSON array of math expressions for KaTeX
    let math_json = serde_json::to_string(&math_blocks).unwrap();

    // KaTeX JS+CSS embedded at compile time from node_modules
    let katex_css = include_str!("../../node_modules/katex/dist/katex.min.css");
    let katex_js = include_str!("../../node_modules/katex/dist/katex.min.js");

    format!(r#"<!DOCTYPE html>
<html><head>
<meta charset="utf-8"/>
<style>{katex_css}</style>
<style>
@page {{ size: A4; margin: 0; }}
body {{ font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Helvetica, Arial, sans-serif;
        font-size: 11pt; line-height: 1.7; color: #1a1a1a; margin: 0; padding: 2cm; box-sizing: border-box; width: 100%; }}
h1 {{ font-size: 20pt; margin: 0.8em 0 0.4em; border-bottom: 1px solid #eee; padding-bottom: 0.3em; }}
h2 {{ font-size: 16pt; margin: 0.7em 0 0.3em; border-bottom: 1px solid #eee; padding-bottom: 0.2em; }}
h3 {{ font-size: 13pt; margin: 0.6em 0 0.2em; }}
p {{ margin: 0.5em 0; }}
ul, ol {{ margin: 0.3em 0; padding-left: 1.5em; }}
li {{ margin: 0.15em 0; }}
img {{ max-width: 100%; height: auto; margin: 0.5em 0; border-radius: 4px; }}
code {{ background: #f6f8fa; padding: 0.15em 0.3em; border-radius: 3px; font-size: 9.5pt;
        font-family: "SF Mono", Menlo, monospace; }}
pre {{ background: #f6f8fa; padding: 12px; border-radius: 6px; overflow-x: auto;
       font-size: 9pt; line-height: 1.4; }}
pre code {{ background: none; padding: 0; }}
table {{ border-collapse: collapse; width: 100%; margin: 0.5em 0; }}
th, td {{ border: 1px solid #ddd; padding: 6px 10px; text-align: left; font-size: 9.5pt; }}
th {{ background: #f6f8fa; font-weight: 600; }}
.katex-display {{ margin: 1em 0; text-align: center; }}
</style>
</head><body>
{html_body}
<script>{katex_js}</script>
<script>
const mathExprs = {math_json};
document.querySelectorAll('.math-block').forEach(el => {{
  const idx = parseInt(el.dataset.idx);
  try {{ katex.render(mathExprs[idx].trim(), el, {{displayMode: true, throwOnError: false}}); }}
  catch(e) {{}}
}});
document.querySelectorAll('.math-inline').forEach(el => {{
  const idx = parseInt(el.dataset.idx);
  try {{ katex.render(mathExprs[idx].trim(), el, {{displayMode: false, throwOnError: false}}); }}
  catch(e) {{}}
}});
document.title = 'READY';
</script>
</body></html>"#)
}

async fn export_pdf_via_webview(app: &AppHandle, html: &str, dest: &str) -> Result<(), String> {
    use tauri::WebviewUrl;

    // Write HTML to KaTeX dist dir so font relative paths (fonts/...) resolve correctly
    let katex_dist = PathBuf::from(env!("CARGO_MANIFEST_DIR")).parent().unwrap()
        .join("node_modules/katex/dist");
    let tmp_html = katex_dist.join(format!("_vid2scribe_pdf_{}.html", uuid::Uuid::new_v4()));
    fs::write(&tmp_html, html).map_err(|e| format!("Failed to write temp HTML: {}", e))?;

    let file_url = format!("file://{}", tmp_html.to_string_lossy());
    let url: tauri::Url = file_url.parse().map_err(|e| format!("Bad URL: {}", e))?;

    let label = format!("pdf-export-{}", uuid::Uuid::new_v4().to_string().split('-').next().unwrap());
    // A4 at 96 DPI: 794×1123 pixels. Use width for layout; height doesn't matter for scrolling content.
    let pdf_window = tauri::WebviewWindowBuilder::new(
        app,
        &label,
        WebviewUrl::External(url),
    )
    .visible(false)
    .inner_size(794.0, 1123.0)
    .build()
    .map_err(|e| format!("Failed to create PDF webview: {}", e))?;

    // Wait for page to signal READY
    for _ in 0..30 {
        tokio::time::sleep(std::time::Duration::from_millis(30)).await;
        if let Ok(t) = pdf_window.title() {
            if t == "READY" {
                break;
            }
        }
    }

    // Now call native createPDF
    #[cfg(target_os = "macos")]
    {
        let (pdf_tx, pdf_rx) = tokio::sync::oneshot::channel::<Result<Vec<u8>, String>>();
        let pdf_tx = std::sync::Arc::new(std::sync::Mutex::new(Some(pdf_tx)));

        pdf_window.with_webview(move |webview| {
            use objc2::rc::Retained;
            use objc2::MainThreadMarker;
            use objc2_foundation::NSData;
            use objc2_web_kit::{WKPDFConfiguration, WKWebView};

            unsafe {
                let wk_webview: Retained<WKWebView> = Retained::retain(webview.inner().cast()).unwrap();
                let mtm = MainThreadMarker::new_unchecked();
                let config = WKPDFConfiguration::new(mtm);

                let tx = pdf_tx.clone();
                let block = block2::RcBlock::new(move |data: *mut NSData, _error: *mut objc2_foundation::NSError| {
                    let result = if !data.is_null() {
                        let ns_data = &*data;
                        Ok(ns_data.to_vec())
                    } else {
                        Err("PDF generation failed".to_string())
                    };
                    if let Some(sender) = tx.lock().unwrap().take() {
                        let _ = sender.send(result);
                    }
                });

                wk_webview.createPDFWithConfiguration_completionHandler(
                    Some(&config),
                    &block,
                );
            }
        }).map_err(|e| format!("with_webview failed: {}", e))?;

        let pdf_data = pdf_rx.await
            .map_err(|_| "PDF channel closed".to_string())?
            .map_err(|e| e)?;

        fs::write(dest, &pdf_data).map_err(|e| format!("Failed to write PDF: {}", e))?;
    }

    #[cfg(not(target_os = "macos"))]
    {
        return Err("PDF export via webview is only supported on macOS".to_string());
    }

    let _ = pdf_window.close();
    let _ = fs::remove_file(&tmp_html);
    Ok(())
}

fn base64_encode_bytes(data: &[u8]) -> String {
    const CHARS: &[u8; 64] = b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
    let mut out = String::with_capacity((data.len() + 2) / 3 * 4);
    for chunk in data.chunks(3) {
        let b0 = chunk[0] as u32;
        let b1 = if chunk.len() > 1 { chunk[1] as u32 } else { 0 };
        let b2 = if chunk.len() > 2 { chunk[2] as u32 } else { 0 };
        let triple = (b0 << 16) | (b1 << 8) | b2;
        out.push(CHARS[((triple >> 18) & 0x3F) as usize] as char);
        out.push(CHARS[((triple >> 12) & 0x3F) as usize] as char);
        if chunk.len() > 1 {
            out.push(CHARS[((triple >> 6) & 0x3F) as usize] as char);
        } else {
            out.push('=');
        }
        if chunk.len() > 2 {
            out.push(CHARS[(triple & 0x3F) as usize] as char);
        } else {
            out.push('=');
        }
    }
    out
}

#[tauri::command]
pub fn export_bulk(job_ids: Vec<String>, target_dir: String, state: State<AppState>) -> Result<(), String> {
    fs::create_dir_all(&target_dir).map_err(|e| e.to_string())?;
    for id in job_ids {
        if let Some(job) = state.db.get_job(&id) {
            if let Some(notes_path) = &job.notes_path {
                let safe_title: String = job.title.chars()
                    .map(|c| if c.is_alphanumeric() || c == ' ' || c == '-' || c == '_' { c } else { '_' })
                    .collect();
                let id_prefix: String = id.chars().take(6).collect();
                let zip_name = format!("{}-{}.zip", safe_title.trim(), id_prefix);
                let zip_path = PathBuf::from(&target_dir).join(zip_name);
                let md_name = format!("{}.md", safe_title.trim());
                let _ = export_notes_as_zip(notes_path, &zip_path.to_string_lossy(), &md_name);
            }
        }
    }
    Ok(())
}

// --- Model Management Commands ---

#[tauri::command]
pub fn check_models_ready(state: State<AppState>) -> Result<serde_json::Value, String> {
    let models_dir = state.jobs_dir.parent().unwrap().join("models");
    let onnx_ready = models_dir.join("slide_classifier.onnx").exists();
    let whisper_ready = models_dir.join("ggml-base.bin").exists();
    Ok(json!({
        "ready": onnx_ready && whisper_ready,
        "onnx": onnx_ready,
        "whisper": whisper_ready,
    }))
}

#[tauri::command]
pub async fn download_models(state: State<'_, AppState>, app: AppHandle) -> Result<(), String> {

    let models_dir = state.jobs_dir.parent().unwrap().join("models");
    fs::create_dir_all(&models_dir).map_err(|e| e.to_string())?;

    let onnx_path = models_dir.join("slide_classifier.onnx");
    let whisper_path = models_dir.join("ggml-base.bin");

    // Download ONNX model if missing
    if !onnx_path.exists() {
        let _ = app.emit("model-download-progress", json!({"model": "onnx", "status": "downloading", "pct": 0}));
        let onnx_url = "https://huggingface.co/China-WenboZhao/vid2scribe-models/resolve/main/slide_classifier.onnx";
        let output = std::process::Command::new("curl")
            .args(["-sSLf", "--connect-timeout", "30", "--max-time", "300", onnx_url, "-o", &onnx_path.to_string_lossy()])
            .output()
            .map_err(|e| format!("Failed to download ONNX model: {}", e))?;
        if !output.status.success() {
            return Err("Failed to download slide classifier model".to_string());
        }
        let _ = app.emit("model-download-progress", json!({"model": "onnx", "status": "done", "pct": 100}));
    }

    // Download whisper GGML model if missing (~141MB)
    if !whisper_path.exists() {
        let _ = app.emit("model-download-progress", json!({"model": "whisper", "status": "downloading", "pct": 0}));
        let whisper_url = "https://huggingface.co/ggerganov/whisper.cpp/resolve/main/ggml-base.bin";
        let output = std::process::Command::new("curl")
            .args(["-sSLf", "--connect-timeout", "30", "--max-time", "600", whisper_url, "-o", &whisper_path.to_string_lossy()])
            .output()
            .map_err(|e| format!("Failed to download whisper model: {}", e))?;
        if !output.status.success() {
            return Err("Failed to download whisper model".to_string());
        }
        let _ = app.emit("model-download-progress", json!({"model": "whisper", "status": "done", "pct": 100}));
    }

    Ok(())
}

#[tauri::command]
pub fn get_models_dir(state: State<AppState>) -> String {
    let models_dir = state.jobs_dir.parent().unwrap().join("models");
    models_dir.to_string_lossy().to_string()
}

// --- Settings Commands ---

#[tauri::command]
pub fn read_settings(state: State<AppState>) -> AppSettings {
    settings::load_settings(&state.settings_path)
}

#[tauri::command]
pub async fn write_settings(
    settings_val: AppSettings,
    state: State<'_, AppState>,
    app: AppHandle,
) -> Result<(), String> {
    settings::save_settings(&state.settings_path, &settings_val);

    // Respawn sidecar with updated environment so API key / backend changes take effect
    let resource_dir = &state.resource_dir;
    let app_data = state.jobs_dir.parent().unwrap().to_path_buf();
    let (sidecar_bin, sidecar_args) = crate::sidecar::find_sidecar_command(resource_dir, &app_data);
    let models_dir = app_data.join("models");

    let macos_dir = resource_dir.parent().unwrap_or(resource_dir).join("MacOS");
    let sys_path = std::env::var("PATH").unwrap_or_default();
    let path_env = if macos_dir.exists() {
        format!("{}:{}", macos_dir.to_string_lossy(), sys_path)
    } else {
        sys_path
    };

    let mut env_vars = vec![
        ("PATH".to_string(), path_env),
        ("MODELS_DIR".to_string(), models_dir.to_string_lossy().to_string()),
        ("PREFERRED_AI_BACKEND".to_string(), settings_val.preferred_ai_backend.clone()),
        ("YT_DLP_COOKIES_BROWSER".to_string(), settings_val.browser_for_cookies.clone()),
    ];
    if let Some(key) = &settings_val.api_keys.anthropic {
        env_vars.push(("ANTHROPIC_API_KEY".to_string(), key.clone()));
    }
    if let Some(key) = &settings_val.api_keys.openai {
        env_vars.push(("OPENAI_API_KEY".to_string(), key.clone()));
    }
    if let Some(key) = &settings_val.api_keys.openrouter {
        env_vars.push(("OPENROUTER_API_KEY".to_string(), key.clone()));
    }

    // Get the event_tx from the app — create a new channel that feeds the same event loop
    // We replace the sidecar in the existing Arc<Mutex<Option<Sidecar>>>
    let (event_tx, mut event_rx) = tokio::sync::mpsc::unbounded_channel::<Value>();

    let new_sidecar = Sidecar::spawn(&sidecar_bin, &sidecar_args, env_vars, event_tx).await;
    {
        let mut guard = state.sidecar.lock().await;
        *guard = Some(new_sidecar);
    }

    // Spawn a reader for events from the new sidecar
    let app_handle = app.clone();
    tokio::spawn(async move {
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

            if matches!(event_type, "stage_start" | "done" | "error" | "title" | "progress") {
                let state = app_handle.state::<AppState>();
                let _ = crate::commands::do_process_event(&event, &state, &app_handle).await;
            }

            if event_type == "progress" {
                let _ = app_handle.emit("job-event", &event);
            } else {
                let _ = app_handle.emit("jobs-changed", ());
                let _ = app_handle.emit("job-event", &event);
            }
        }
    });

    Ok(())
}

// --- Dialog/Shell Commands ---

#[tauri::command]
pub async fn open_directory_dialog(app: AppHandle) -> Result<Option<String>, String> {
    let path = app.dialog().file().blocking_pick_folder();
    Ok(path.map(|p| p.to_string()))
}

#[tauri::command]
pub fn open_external(url: String) -> Result<(), String> {
    open::that(&url).map_err(|e| e.to_string())
}

// --- Event Processing ---

/// Core event processing logic shared between the Tauri command and the event loop.
pub async fn do_process_event(event: &Value, state: &AppState, _app: &AppHandle) -> Result<(), String> {
    let event_type = event.get("type").and_then(|v| v.as_str()).unwrap_or("");
    let job_id = event.get("jobId").and_then(|v| v.as_str()).unwrap_or("").to_string();

    if job_id.is_empty() { return Ok(()); }

    match event_type {
        "stage_start" => {
            let stage = event.get("stage").and_then(|v| v.as_str()).unwrap_or("");
            if let Some(mut job) = state.db.get_job(&job_id) {
                job.current_stage = Some(stage.to_string());
                job.stage_pct = 0;
                job.updated_at = db::now_ms();
                state.db.update_job(&job);
            }
        }
        "title" => {
            let title = event.get("title").and_then(|v| v.as_str()).unwrap_or("");
            if !title.is_empty() {
                state.db.update_title(&job_id, title, db::now_ms());
            }
        }
        "progress" => {
            let pct = event.get("pct").and_then(|v| v.as_i64()).unwrap_or(0) as i32;
            state.db.update_stage_pct(&job_id, pct, db::now_ms());
        }
        "done" => {
            if let Some(mut job) = state.db.get_job(&job_id) {
                let current_stage = job.current_stage.clone().unwrap_or_default();

                // Release slot and promote waiter
                {
                    let mut sched = state.scheduler.lock().await;
                    if let Some(waiter) = sched.release(&current_stage) {
                        drop(sched);
                        promote_waiter(&waiter, &current_stage, state).await;
                    }
                }

                // Mark stage completed
                if !job.completed_stages.contains(&current_stage) {
                    job.completed_stages.push(current_stage.clone());
                }

                // Handle stage-specific data
                if current_stage == "extract" {
                    if let Some(kf) = event.get("keyframes").and_then(|v| v.as_array()) {
                        job.keyframes = kf.iter().filter_map(|v| v.as_str().map(|s| s.to_string())).collect();
                    }
                }
                if current_stage == "generate" {
                    if let Some(np) = event.get("notesPath").and_then(|v| v.as_str()) {
                        job.notes_path = Some(np.to_string());
                    }
                    job.state = "done".to_string();
                    job.current_stage = None;
                    job.updated_at = db::now_ms();
                    state.db.update_job(&job);
                    return Ok(());
                }

                // Advance to next stage
                let next = next_stage(&current_stage);
                match next.as_deref() {
                    Some("review") => {
                        let s = settings::load_settings(&state.settings_path);
                        if s.skip_slides_review {
                            job.completed_stages.push("review".to_string());
                            acquire_and_start_inner(&mut job, "transcribe", state).await;
                        } else {
                            job.current_stage = Some("review".to_string());
                            job.state = "needs_review".to_string();
                            job.updated_at = db::now_ms();
                            state.db.update_job(&job);
                        }
                    }
                    Some(stage) => {
                        acquire_and_start_inner(&mut job, stage, state).await;
                    }
                    None => {
                        job.state = "done".to_string();
                        job.current_stage = None;
                        job.updated_at = db::now_ms();
                        state.db.update_job(&job);
                    }
                }
            }
        }
        "error" => {
            let message = event.get("message").and_then(|v| v.as_str()).unwrap_or("Unknown error");
            if let Some(mut job) = state.db.get_job(&job_id) {
                if let Some(stage) = &job.current_stage {
                    let stage = stage.clone();
                    let mut sched = state.scheduler.lock().await;
                    if let Some(waiter) = sched.remove_active(&stage) {
                        drop(sched);
                        promote_waiter(&waiter, &stage, state).await;
                    }
                }
                job.state = "error".to_string();
                job.error_message = Some(message.to_string());
                job.updated_at = db::now_ms();
                state.db.update_job(&job);
            }
        }
        _ => {}
    }
    Ok(())
}

#[tauri::command]
pub async fn process_event(event: Value, state: State<'_, AppState>, app: AppHandle) -> Result<(), String> {
    do_process_event(&event, &state, &app).await
}

/// Promote a waiter returned by `remove_active` or `release`: update DB to "running" and send start command.
async fn promote_waiter(waiter: &crate::scheduler::Waiter, stage: &str, state: &AppState) {
    if let Some(mut wjob) = state.db.get_job(&waiter.job_id) {
        wjob.state = "running".to_string();
        wjob.updated_at = db::now_ms();
        state.db.update_job(&wjob);
        send_start_command_inner(state, &wjob, stage).await;
    }
}

async fn acquire_and_start_inner(job: &mut Job, stage: &str, state: &AppState) {
    let acquired = {
        let mut sched = state.scheduler.lock().await;
        sched.acquire(stage, &job.id, job.created_at)
    };
    if acquired {
        job.current_stage = Some(stage.to_string());
        job.state = "running".to_string();
        job.updated_at = db::now_ms();
        state.db.update_job(job);
        send_start_command_inner(state, job, stage).await;
    } else {
        job.current_stage = Some(stage.to_string());
        job.state = "waiting".to_string();
        job.updated_at = db::now_ms();
        state.db.update_job(job);
    }
}

fn next_stage(current: &str) -> Option<String> {
    let order = ["download", "extract", "review", "transcribe", "generate"];
    let pos = order.iter().position(|&s| s == current)?;
    order.get(pos + 1).map(|s| s.to_string())
}

// --- Helpers ---

fn find_video_in_dir(work_dir: &PathBuf) -> Result<String, String> {
    for ext in ["mp4", "mkv", "webm", "mov", "avi"] {
        let p = work_dir.join(format!("video.{}", ext));
        if p.exists() {
            return Ok(p.to_string_lossy().to_string());
        }
    }
    Err("No video file found".to_string())
}

async fn send_start_command_inner(state: &AppState, job: &Job, stage: &str) {
    let work_dir = state.jobs_dir.join(&job.id);
    let loaded_settings = settings::load_settings(&state.settings_path);

    // Find video file in work dir for stages that need it
    let video_path = find_video_in_dir(&work_dir).unwrap_or_default();

    let cmd = json!({
        "type": "start",
        "jobId": job.id,
        "stage": stage,
        "workDir": work_dir.to_string_lossy(),
        "url": job.url,
        "videoPath": video_path,
        "title": job.title,
        "keyframes": job.keyframes,
        "browserForCookies": loaded_settings.browser_for_cookies,
        "advancedNotesGeneration": loaded_settings.advanced_notes_generation,
    });

    let sidecar = state.sidecar.lock().await;
    if let Some(s) = sidecar.as_ref() {
        s.send(&cmd).await;
    }
}

async fn send_start_command(state: &State<'_, AppState>, _app: &AppHandle, job: &Job, stage: &str) {
    send_start_command_inner(state, job, stage).await;
}

async fn send_fetch_title(state: &AppState, job: &Job) {
    let loaded_settings = settings::load_settings(&state.settings_path);
    let cmd = json!({
        "type": "fetch_title",
        "jobId": job.id,
        "url": job.url,
        "browserForCookies": loaded_settings.browser_for_cookies,
    });
    let sidecar = state.sidecar.lock().await;
    if let Some(s) = sidecar.as_ref() {
        s.send(&cmd).await;
    }
}

fn export_notes_as_zip(notes_path: &str, zip_path: &str, md_filename: &str) -> Result<(), String> {
    use std::io::{Read as _, Write as _};
    use zip::write::SimpleFileOptions;
    use zip::ZipWriter;

    let notes_dir = PathBuf::from(notes_path).parent()
        .map(|p| p.to_path_buf())
        .unwrap_or_else(|| PathBuf::from("."));
    let md_content = fs::read_to_string(notes_path).map_err(|e| e.to_string())?;

    // Find all image references: relative paths like ![...](filename.png)
    // Match markdown image syntax with relative filenames (not http/https URLs)
    let re = regex::Regex::new(r"!\[[^\]]*\]\(([^)]+)\)").unwrap();
    let mut images: Vec<(PathBuf, String)> = vec![]; // (absolute_path, zip_relative_path)
    let mut rewritten_md = md_content.clone();

    for cap in re.captures_iter(&md_content) {
        let full_match = cap.get(0).unwrap().as_str();
        let img_ref = cap.get(1).unwrap().as_str();

        // Skip external URLs and data URIs
        if img_ref.starts_with("http://") || img_ref.starts_with("https://") || img_ref.starts_with("data:") {
            continue;
        }

        let abs_path = notes_dir.join(img_ref);
        if !abs_path.exists() {
            continue;
        }

        let filename = PathBuf::from(img_ref)
            .file_name()
            .map(|f| f.to_string_lossy().to_string())
            .unwrap_or_else(|| "image.png".to_string());
        let zip_rel = format!("slides/{}", filename);

        // Rewrite to slides/ subfolder in the zip
        let new_ref = full_match.replace(img_ref, &zip_rel);
        rewritten_md = rewritten_md.replace(full_match, &new_ref);
        images.push((abs_path, zip_rel));
    }

    // Create zip
    let file = fs::File::create(zip_path).map_err(|e| e.to_string())?;
    let mut zip = ZipWriter::new(file);
    let options = SimpleFileOptions::default().compression_method(zip::CompressionMethod::Deflated);

    // Write markdown
    zip.start_file(md_filename, options).map_err(|e| e.to_string())?;
    zip.write_all(rewritten_md.as_bytes()).map_err(|e| e.to_string())?;

    // Write images
    for (abs_path, rel_path) in &images {
        if abs_path.exists() {
            let mut buf = Vec::new();
            fs::File::open(abs_path).and_then(|mut f| f.read_to_end(&mut buf)).ok();
            if !buf.is_empty() {
                zip.start_file(rel_path, options).map_err(|e| e.to_string())?;
                zip.write_all(&buf).map_err(|e| e.to_string())?;
            }
        }
    }

    zip.finish().map_err(|e| e.to_string())?;
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::io::Read as _;

    #[test]
    fn test_next_stage_download() {
        assert_eq!(next_stage("download"), Some("extract".to_string()));
    }

    #[test]
    fn test_next_stage_extract() {
        assert_eq!(next_stage("extract"), Some("review".to_string()));
    }

    #[test]
    fn test_next_stage_review() {
        assert_eq!(next_stage("review"), Some("transcribe".to_string()));
    }

    #[test]
    fn test_next_stage_transcribe() {
        assert_eq!(next_stage("transcribe"), Some("generate".to_string()));
    }

    #[test]
    fn test_next_stage_generate() {
        assert_eq!(next_stage("generate"), None);
    }

    #[test]
    fn test_next_stage_unknown() {
        assert_eq!(next_stage("bogus"), None);
    }

    #[test]
    fn test_find_video_in_dir_mp4() {
        let dir = std::env::temp_dir().join(format!("vid2scribe_test_{}", Uuid::new_v4()));
        fs::create_dir_all(&dir).unwrap();
        fs::write(dir.join("video.mp4"), b"fake mp4").unwrap();

        let result = find_video_in_dir(&dir);
        assert!(result.is_ok());
        assert!(result.unwrap().ends_with("video.mp4"));

        fs::remove_dir_all(&dir).ok();
    }

    #[test]
    fn test_find_video_in_dir_mkv() {
        let dir = std::env::temp_dir().join(format!("vid2scribe_test_{}", Uuid::new_v4()));
        fs::create_dir_all(&dir).unwrap();
        fs::write(dir.join("video.mkv"), b"fake mkv").unwrap();

        let result = find_video_in_dir(&dir);
        assert!(result.is_ok());
        assert!(result.unwrap().ends_with("video.mkv"));

        fs::remove_dir_all(&dir).ok();
    }

    #[test]
    fn test_find_video_in_dir_none() {
        let dir = std::env::temp_dir().join(format!("vid2scribe_test_{}", Uuid::new_v4()));
        fs::create_dir_all(&dir).unwrap();

        let result = find_video_in_dir(&dir);
        assert!(result.is_err());
        assert_eq!(result.unwrap_err(), "No video file found");

        fs::remove_dir_all(&dir).ok();
    }

    #[test]
    fn test_export_notes_as_zip_basic() {
        let dir = std::env::temp_dir().join(format!("vid2scribe_test_{}", Uuid::new_v4()));
        fs::create_dir_all(&dir).unwrap();

        let notes_path = dir.join("notes.md");
        let zip_path = dir.join("output.zip");
        let content = "# My Notes\n\nHello world\n";
        fs::write(&notes_path, content).unwrap();

        let result = export_notes_as_zip(
            &notes_path.to_string_lossy(),
            &zip_path.to_string_lossy(),
            "notes.md",
        );
        assert!(result.is_ok());
        assert!(zip_path.exists());

        // Verify zip contents
        let file = fs::File::open(&zip_path).unwrap();
        let mut archive = zip::ZipArchive::new(file).unwrap();
        assert_eq!(archive.len(), 1);

        let mut md_file = archive.by_name("notes.md").unwrap();
        let mut buf = String::new();
        md_file.read_to_string(&mut buf).unwrap();
        assert_eq!(buf, content);

        fs::remove_dir_all(&dir).ok();
    }

    #[test]
    fn test_export_notes_as_zip_with_images() {
        let dir = std::env::temp_dir().join(format!("vid2scribe_test_{}", Uuid::new_v4()));
        fs::create_dir_all(&dir).unwrap();

        // Create a fake image file in the same directory as notes.md
        let img_path = dir.join("slide_001.png");
        let img_bytes = b"fake png data for testing";
        fs::write(&img_path, img_bytes).unwrap();

        // Use relative path in markdown (the new format)
        let md_content = "# Lecture Notes\n\n![slide](slide_001.png)\n\nSome text here.\n";

        let notes_path = dir.join("notes.md");
        let zip_path = dir.join("output.zip");
        fs::write(&notes_path, md_content).unwrap();

        let result = export_notes_as_zip(
            &notes_path.to_string_lossy(),
            &zip_path.to_string_lossy(),
            "lecture.md",
        );
        assert!(result.is_ok());

        // Verify zip contents
        let file = fs::File::open(&zip_path).unwrap();
        let mut archive = zip::ZipArchive::new(file).unwrap();
        assert_eq!(archive.len(), 2); // markdown + 1 image

        // Check that markdown has rewritten paths to slides/ subfolder
        {
            let mut md_file = archive.by_name("lecture.md").unwrap();
            let mut buf = String::new();
            md_file.read_to_string(&mut buf).unwrap();
            assert!(buf.contains("slides/slide_001.png"));
            assert!(!buf.contains("](slide_001.png)"));
        }

        // Check that image is in slides/ folder
        {
            let mut img_file = archive.by_name("slides/slide_001.png").unwrap();
            let mut img_buf = Vec::new();
            img_file.read_to_end(&mut img_buf).unwrap();
            assert_eq!(img_buf, img_bytes);
        }

        fs::remove_dir_all(&dir).ok();
    }
}
