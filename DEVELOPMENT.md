# Development Guide

## Prerequisites

| Tool | Version | Install |
|------|---------|---------|
| Node.js | 22+ | `nvm install 22` |
| Python | 3.12 | `pyenv install 3.12` |
| Rust | stable | [rustup.rs](https://rustup.rs) |
| tesseract | any (optional on macOS) | `brew install tesseract` |

> **Note:** ffmpeg/ffprobe are bundled as static binaries in `src-tauri/binaries/`.
> Run `./scripts/bundle-sidecar.sh` to download them (one-time). No Homebrew ffmpeg needed.

## Setup

```bash
# 1. Node dependencies
nvm use
npm install

# 2. Python environment (must be named .venv in repo root)
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

# 3. Rust toolchain (Tauri CLI is an npm devDependency)
rustup update stable
```

The ResNet-34 slide classifier model (~88 MB) downloads from HuggingFace automatically on first job run.

## Running Locally

```bash
npm run dev
```

This starts Vite dev server (port 5173), compiles the Rust backend, and spawns the app. Hot-reload works for the React frontend; Rust changes require restart.

In dev mode, the app uses the Python interpreter from `.venv/bin/python3` and runs `sidecar.py` directly. The stub binaries in `src-tauri/binaries/` satisfy Tauri's build system but are not used at runtime during development.

## Testing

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

All suites must maintain >90% statement coverage.

## Building a Distributable DMG

The DMG is fully self-contained — users don't need Python, ffmpeg, or any other dependency installed. The build process bundles everything into the `.app`.

### Full Build (one command)

```bash
npm run build:dmg
```

This runs `scripts/bundle-sidecar.sh` (PyInstaller + ffmpeg copy) then `tauri build --bundles dmg`.

### Step by Step

```bash
# 1. Bundle the Python sidecar into a standalone binary
#    Also copies ffmpeg/ffprobe into src-tauri/binaries/
npm run bundle:sidecar

# 2. Build the Tauri app + DMG
npx tauri build --bundles dmg
```

Output:
- `src-tauri/target/release/bundle/macos/Vid2Scribe.app`
- `src-tauri/target/release/bundle/dmg/Vid2Scribe_<version>_<arch>.dmg`

### What Gets Bundled

| Component | How | Where in .app |
|-----------|-----|---------------|
| Sidecar (Python engine) | PyInstaller `--onefile` | `Contents/MacOS/sidecar` |
| ffmpeg | Static (arm64: osxexperts.net, x86_64: evermeet.cx) | `Contents/MacOS/ffmpeg` |
| ffprobe | Static (arm64: osxexperts.net, x86_64: evermeet.cx) | `Contents/MacOS/ffprobe` |
| whisper-cli | Built from source (static) | `Contents/MacOS/whisper-cli` |
| qjs (QuickJS) | Copied from system | `Contents/MacOS/qjs` |
| Python source (fallback) | Tauri resources | `Contents/Resources/sidecar.py`, `engine/` |

The Rust backend (`find_sidecar_command`) prefers the bundled binary. If it doesn't exist (dev mode), it falls back to spawning Python with `sidecar.py`.

### Architecture-specific Builds

```bash
# Apple Silicon only
npx tauri build --target aarch64-apple-darwin

# Intel only
npx tauri build --target x86_64-apple-darwin

# Universal binary (requires both arch toolchains + both arch PyInstaller builds)
./scripts/bundle-sidecar.sh --universal
npx tauri build --target universal-apple-darwin
```

## Code Signing & Notarization (optional)

The app currently ships unsigned. Users bypass Gatekeeper on first launch (right-click → Open). This is fine for GitHub distribution.

If you later want to sign ($99/year Apple Developer Program):

```bash
export APPLE_SIGNING_IDENTITY="Developer ID Application: Your Name (TEAMID)"
export APPLE_ID="your@apple.id"
export APPLE_PASSWORD="app-specific-password"
export APPLE_TEAM_ID="XXXXXXXXXX"
```

With these set, `npx tauri build` automatically signs, notarizes, and staples. You'll also need to add `"entitlements": "./Entitlements.plist"` back under `bundle.macOS` in `tauri.conf.json`.

## DMG Appearance

Configure in `src-tauri/tauri.conf.json` under `bundle.macOS`:

```json
"macOS": {
  "minimumSystemVersion": "11.0",
  "dmg": {
    "background": "./dmg-background.png",
    "windowSize": { "width": 660, "height": 400 },
    "appPosition": { "x": 180, "y": 170 },
    "applicationFolderPosition": { "x": 480, "y": 170 }
  }
}
```

Place background image at `src-tauri/dmg-background.png` (recommended 660x400 @2x PNG).

## How the Sidecar Works

### Dev mode
```
Rust → spawns python3 .venv/bin/python3
     → with arg: sidecar.py (from repo root)
     → PATH includes src-tauri/binaries/ (static ffmpeg)
```

### Production (bundled .app)
```
Rust → spawns sidecar-aarch64-apple-darwin (PyInstaller binary)
     → no args needed (binary IS the sidecar)
     → PATH prepended with Contents/MacOS/ (same static ffmpeg)
```

The detection logic in `src-tauri/src/sidecar.rs::find_sidecar_command()`:
1. Look for `Contents/MacOS/sidecar` (bundled binary)
2. Look for arch-suffixed variant (`sidecar-aarch64-apple-darwin`)
3. Fall back to Python + `sidecar.py` script

Transcription uses `whisper-cli` (statically linked C binary with Metal GPU) in production. In dev mode, falls back to `mlx-whisper` if installed. The `qjs` binary provides the JavaScript runtime yt-dlp needs for YouTube's n-parameter challenge.

## Project Structure

```
src/renderer/          # React 19 frontend (Vite)
  components/          # UI components
  store/               # Zustand stores
  lib/                 # Utilities (tauri-bridge.ts)
  types.ts             # Shared types
src-tauri/             # Rust/Tauri 2 backend
  src/main.rs          # App setup, event loop
  src/commands.rs      # Tauri commands
  src/db.rs            # SQLite + migrations
  src/scheduler.rs     # Per-stage concurrency scheduler
  src/sidecar.rs       # Sidecar binary/Python resolution + IPC
  src/settings.rs      # Settings persistence
  tauri.conf.json      # Tauri config (bundle, window, security)
  binaries/            # Bundled executables (gitignored, created by bundle script)
  icons/               # App icons (icns, ico, png)
  Entitlements.plist   # macOS entitlements for hardened runtime
engine/                # Python ML pipeline
  pipeline/            # download, preprocess, extract, transcribe
  notes_generator.py   # AI backend dispatch
  slide_classifier/    # ONNX ResNet-34 inference
sidecar.py             # IPC bridge (stdin/stdout JSON protocol)
scripts/
  bundle-sidecar.sh   # PyInstaller build + static ffmpeg download
tests/
  renderer/            # Frontend tests (Vitest)
  engine/              # Python tests (pytest)
```

## Troubleshooting

**`coverage/` directory breaks Python imports:** Never leave a `coverage/` dir in the project root — it shadows Python's `coverage` module and breaks numba/mlx_whisper.

**Rust build fails with "resource path doesn't exist":** The binaries in `src-tauri/binaries/` are missing. Run `./scripts/bundle-sidecar.sh` to download static ffmpeg/ffprobe and build the sidecar.

**Rust build fails with missing frameworks:** Ensure Xcode command line tools are installed: `xcode-select --install`

**DMG not opening on other Macs ("App is damaged"):** The app isn't signed. Set `APPLE_SIGNING_IDENTITY` and rebuild.

**Sidecar crashes immediately in production:** Check that PyInstaller included all hidden imports. Run the sidecar binary standalone to see the traceback: `./src-tauri/target/release/bundle/macos/Vid2Scribe.app/Contents/MacOS/sidecar-aarch64-apple-darwin`

**ffmpeg not found in production:** The static ffmpeg binary (x86_64, runs on all Macs via Rosetta) should be in `src-tauri/binaries/`. Re-run `./scripts/bundle-sidecar.sh` to download it.

**yt-dlp pollutes stdout:** Expected — the sidecar reader skips non-JSON lines.
