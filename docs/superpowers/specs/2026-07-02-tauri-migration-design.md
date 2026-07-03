# Tauri Migration Design

## Goal

Replace Electron with Tauri v2 to reduce app shell from 491 MB to ~9 MB. Keep the React frontend and Python sidecar unchanged. Rewrite the main process (currently ~700 lines TypeScript) in Rust (~940 lines).

## Architecture

```
┌─────────────────────────────────────┐
│   React Frontend (src/ — unchanged)  │
│   window.vid2scribe.* calls          │
│   tauri-bridge.ts adapts to invoke() │
├─────────────────────────────────────┤
│   Tauri Backend (src-tauri/src/)     │
│   ┌─────────┐  ┌─────────────────┐  │
│   │ db.rs   │  │ scheduler.rs    │  │
│   │(rusqlite)│  │(slot mgmt)     │  │
│   └─────────┘  └─────────────────┘  │
│   ┌─────────────────────────────────┐│
│   │ sidecar.rs                      ││
│   │ spawn Python, JSON stdin/stdout ││
│   └─────────────────────────────────┘│
├─────────────────────────────────────┤
│   Python Sidecar (sidecar.py)        │
│   ONNX classifier, mlx-whisper,     │
│   yt-dlp, OCR, notes, PDF export    │
└─────────────────────────────────────┘
```

## Rust Backend Components

### main.rs (~50 lines)
- Tauri app builder setup
- Window: 1024x680, min 800x560, decorations hidden (macOS titlebar style)
- Register all commands, setup asset protocol scope
- Initialize DB and sidecar on startup

### db.rs (~150 lines)
- SQLite via `rusqlite` crate with WAL mode
- Same schema as current Electron app:
  ```sql
  CREATE TABLE jobs (
    id TEXT PRIMARY KEY,
    url TEXT NOT NULL,
    title TEXT NOT NULL,
    state TEXT NOT NULL DEFAULT 'running',
    current_stage TEXT,
    completed_stages TEXT NOT NULL DEFAULT '[]',
    keyframes TEXT NOT NULL DEFAULT '[]',
    created_at INTEGER NOT NULL,
    updated_at INTEGER NOT NULL,
    error_message TEXT,
    notes_path TEXT,
    stage_pct INTEGER NOT NULL DEFAULT 0
  );
  ```
- Functions: insert_job, get_job, get_all_jobs, update_job, delete_job, update_title, update_notes_path, update_stage_pct, reset_running_to_paused

### sidecar.rs (~120 lines)
- Spawn Python process using discovered venv path (same logic as current python_env.py)
- stdin: write JSON commands (one per line)
- stdout: readline JSON events, parse and dispatch
- Environment: pass VENV_PYTHON, API keys, browser cookie config
- Lifecycle: kill on app quit, mark jobs as error on unexpected exit

### scheduler.rs (~80 lines)
- Same slot-based resource scheduler:
  - download: 4 slots
  - extract: cpu_count / 2 slots
  - transcribe: 4 slots
  - generate: 2 slots
- acquire(stage) -> immediate or queued
- release(stage) -> promote next waiter
- FIFO queue sorted by created_at

### commands.rs (~400 lines)
All Tauri commands (replaces IPC handlers):

**Jobs:**
- `get_jobs` -> Vec<Job>
- `add_job(url)` -> Job
- `add_local_video()` -> Option<Job> (opens native file dialog)
- `delete_job(id)`
- `pause_job(id)`
- `resume_job(id)`

**Slides:**
- `get_video_path(job_id)` -> String (asset:// URL or convertFileSrc path)
- `confirm_slides(job_id, keyframes)` -> starts transcribe
- `capture_frame(job_id, timestamp_sec)` -> String (path to captured PNG)

**Notes:**
- `read_notes(job_id)` -> String
- `save_notes(job_id, content)`
- `generate_notes(job_id)` -> triggers sidecar
- `export_md(notes_path, default_name)` -> save dialog + copy
- `export_pdf(job_id, title)` -> save dialog + sidecar PDF command
- `export_bulk(job_ids, target_dir)`

**Settings:**
- `read_settings()` -> AppSettings
- `write_settings(settings)` -> updates sidecar env

**Dialog/Shell:**
- `open_directory_dialog()` -> Option<String>
- `open_external(url)`

### settings.rs (~60 lines)
- JSON file at app data dir / settings.json
- Same schema: skipSlidesReview, preferredAiBackend, apiKeys, exportDirectory, maxParallelJobs, quickExportFormat, browserForCookies
- Load with defaults, atomic write

### protocol handling
- Use Tauri's `asset://` scope or `tauri::api::path` to serve video files
- Alternatively: `convertFileSrc()` from `@tauri-apps/api` in frontend
- Range request support comes from Tauri's built-in asset protocol

## Frontend Changes

### Deleted
- `src/preload/index.ts` — Tauri doesn't use preload scripts

### New: src/renderer/lib/tauri-bridge.ts (~60 lines)
Thin adapter that exposes `window.vid2scribe` interface using Tauri's invoke:
```typescript
import { invoke } from '@tauri-apps/api/core'
import { listen } from '@tauri-apps/api/event'

window.vid2scribe = {
  getJobs: () => invoke('get_jobs'),
  addJob: (url) => invoke('add_job', { url }),
  addLocalVideo: () => invoke('add_local_video'),
  deleteJob: (id) => invoke('delete_job', { id }),
  pauseJob: (id) => invoke('pause_job', { id }),
  resumeJob: (id) => invoke('resume_job', { id }),
  getVideoPath: (jobId) => invoke('get_video_path', { jobId }),
  confirmSlides: (jobId, keyframes) => invoke('confirm_slides', { jobId, keyframes }),
  captureFrame: (jobId, timestampSec) => invoke('capture_frame', { jobId, timestampSec }),
  readNotes: (jobId) => invoke('read_notes', { jobId }),
  saveNotes: (jobId, content) => invoke('save_notes', { jobId, content }),
  exportMd: (notesPath, defaultName) => invoke('export_md', { notesPath, defaultName }),
  exportPdf: (jobId, title) => invoke('export_pdf', { jobId, title }),
  exportBulk: (jobIds, targetDir) => invoke('export_bulk', { jobIds, targetDir }),
  readSettings: () => invoke('read_settings'),
  writeSettings: (settings) => invoke('write_settings', { settings }),
  openDirectoryDialog: () => invoke('open_directory_dialog'),
  openExternal: (url) => invoke('open_external', { url }),
  onJobEvent: (cb) => {
    const unlisten = listen('job-event', (e) => cb(e.payload))
    return () => { unlisten.then(f => f()) }
  },
}
```

### Modified: src/renderer/env.d.ts
Update type declarations to match (same interface, just declaring it differently).

### Video playback
Replace `vid2scribe://file/{path}` with Tauri's `convertFileSrc(path)` which returns an `asset://` URL with streaming/range support built-in.

## Python Sidecar Changes

### New command: export_pdf
Add to sidecar.py's command handler:
```python
elif cmd["type"] == "export_pdf":
    notes_path = cmd["notesPath"]
    output_path = cmd["outputPath"]
    # Read markdown, convert to HTML, render PDF
    export_pdf(notes_path, output_path)
    emit({"type": "done", "jobId": cmd.get("jobId", "")})
```

### New dependency: weasyprint or markdown + pdfkit
For markdown-to-PDF conversion. weasyprint produces high-quality output with CSS styling (same quality as the current hidden-browser approach).

## Migration Strategy

Phase 1: Scaffold Tauri project alongside Electron (both can coexist temporarily)
Phase 2: Implement Rust backend (db, sidecar, scheduler, commands)
Phase 3: Create tauri-bridge.ts, wire frontend
Phase 4: Add PDF export to Python sidecar
Phase 5: Remove Electron code, update build scripts
Phase 6: Test full pipeline, package DMG

## File Structure After Migration

```
Vid2Scribe/
  src/
    renderer/          ← unchanged React code
      lib/
        tauri-bridge.ts  ← new (60 lines)
  src-tauri/
    Cargo.toml
    tauri.conf.json
    src/
      main.rs
      db.rs
      sidecar.rs
      scheduler.rs
      commands.rs
      settings.rs
  engine/              ← unchanged Python
  sidecar.py           ← minor addition (export_pdf)
  requirements.txt     ← add weasyprint
```

## Removed After Migration
- `src/main/` (Electron main process)
- `src/preload/` (Electron preload)
- `electron-builder.yml`
- `electron.vite.config.ts`
- Electron-related npm deps (electron, electron-vite, electron-builder, better-sqlite3)

## Dependencies

### Rust (Cargo.toml)
- `tauri` v2
- `rusqlite` with bundled SQLite
- `serde` + `serde_json` for serialization
- `uuid` for job ID generation
- `tokio` (async runtime, included with Tauri)

### Frontend (package.json)
- Add: `@tauri-apps/api` v2, `@tauri-apps/cli` v2
- Remove: `electron`, `electron-vite`, `electron-builder`, `@electron-toolkit/*`, `better-sqlite3`

### Python (requirements.txt)
- Add: `weasyprint>=60` (PDF export)

## Risk & Mitigation

| Risk | Mitigation |
|---|---|
| Tauri asset protocol doesn't support range requests for video | Use `convertFileSrc()` which handles this natively in Tauri v2 |
| weasyprint has complex system deps (cairo, pango) | Alternative: use `markdown2` + `xhtml2pdf` (pure Python, no system deps) |
| DB migration (existing users) | Same schema — just copy the .db file from old location to new |
| macOS vibrancy/titlebar styling | Tauri v2 supports `decorations: false` + custom titlebar via CSS |
