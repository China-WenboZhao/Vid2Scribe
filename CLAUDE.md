# Vid2Scribe

Video lecture to structured notes — Tauri 2 desktop app with Python ML sidecar.

## Architecture

- **Frontend:** React 19 + Zustand + Vite (src/renderer/)
- **Backend:** Rust/Tauri 2 (src-tauri/src/)
- **Engine:** Python sidecar process (engine/, sidecar.py)
- **Pipeline:** download → extract (CNN classify + OCR/pHash) → review → transcribe → generate

## Build & Run

```bash
npm run dev          # Launch Tauri dev mode (Vite + Rust + sidecar)
npm run build        # Production build
```

## Test Commands

```bash
# Frontend (Vitest)
npx vitest run --coverage

# Rust
cd src-tauri && cargo test

# Python
python3 -m pytest tests/engine/ --cov=engine --cov=sidecar --cov-report=term-missing

# TypeScript type check
npx tsc --noEmit -p tsconfig.web.json --composite false
```

## Quality Gates (MUST pass before committing)

1. **TypeScript:** `npx tsc --noEmit -p tsconfig.web.json --composite false` — zero errors
2. **Rust:** `cd src-tauri && cargo check` — zero errors, zero warnings
3. **Python:** `python3 -c "import ast; ast.parse(open('sidecar.py').read()); ast.parse(open('engine/notes_generator.py').read())"` — valid syntax
4. **Frontend tests:** `npx vitest run --coverage` — all pass, statements >90%
5. **Rust tests:** `cd src-tauri && cargo test` — all pass
6. **Python tests:** `python3 -m pytest tests/engine/` — all pass

## Pre-Push Protocol

When the user asks to `git push`, run `/code-review high` on the branch diff BEFORE pushing. This is mandatory — do not skip it.

- If the review returns **zero findings**: ask user to confirm, then push.
- If the review returns findings: present the findings to the user. Do NOT fix them automatically — just report them.
- After presenting findings, ask the user whether to push anyway or address the findings first.
- If the user says push anyway, push. The user has final authority.

## Test Coverage Requirements

All test suites MUST maintain >90% statement coverage:
- Frontend: >90% statements, >85% branches (check with `npx vitest run --coverage`)
- Python: >90% line coverage (check with `--cov-report=term-missing`)
- Rust: all public functions in scheduler.rs, db.rs, settings.rs, and pure functions in commands.rs/sidecar.rs must have test coverage

When adding new code, write tests in the same commit. When modifying existing code, ensure existing tests still pass and coverage doesn't drop below 90%.

## Key Conventions

- **State machine:** Job states are `running | waiting | paused | error | needs_review | done`. Stages are `download | extract | review | transcribe | generate`.
- **Sidecar IPC:** JSON lines over stdin/stdout. Events flow Python→Rust. Commands flow Rust→Python.
- **Checkpointing:** Every pipeline stage checkpoints progress atomically (tmp + rename). Resume skips completed work.
- **Scheduler:** Per-stage concurrency limits (download: 4, extract: cpu/2, transcribe: 4, generate: 2). Waiters are promoted FIFO.
- **Event processing:** Server-side in Rust event loop. Frontend receives `job-event` and `jobs-changed` signals.

## File Layout

```
src/renderer/          # React frontend
  components/          # UI components
  store/               # Zustand stores (jobs.ts, settings.ts)
  lib/                 # Utilities (tauri-bridge.ts, useDragResize.ts)
  types.ts             # Shared TypeScript types
src-tauri/src/         # Rust backend
  main.rs              # App setup, event loop
  commands.rs          # Tauri commands + event processing
  db.rs                # SQLite with migrations
  scheduler.rs         # Per-stage resource scheduler
  sidecar.rs           # Python process management
  settings.rs          # Settings persistence
engine/                # Python ML pipeline
  pipeline/            # download, preprocess, extract, transcribe stages
  notes_generator.py   # AI backend dispatch (claude-cli, anthropic, openai, openrouter)
  slide_classifier/    # ONNX ResNet-34 inference
sidecar.py             # IPC bridge (stdin/stdout JSON protocol)
tests/
  renderer/            # Frontend tests (Vitest)
  engine/              # Python tests (pytest)
```

## Common Pitfalls

- **UTF-8 slicing in Rust:** Never use `&str[..n]` on user content. Use `.chars().take(n).collect::<String>()`.
- **coverage/ directory:** Never let a `coverage/` dir exist in the project root — it shadows Python's `coverage` module and breaks numba/mlx_whisper.
- **Sidecar BrokenPipeError:** The `emit()` function catches BrokenPipeError silently — this is intentional for graceful shutdown.
- **yt-dlp stdout pollution:** yt-dlp writes progress to stdout which pollutes the JSON protocol. The sidecar reader skips non-JSON lines.
- **CARGO_MANIFEST_DIR:** Only valid at compile time. Never use for runtime paths in release builds. Use `resource_dir` from AppState instead.
- **Blocking dialogs in async:** Tauri's `blocking_pick_file()` blocks a tokio thread. Acceptable for now but don't add more blocking calls.
