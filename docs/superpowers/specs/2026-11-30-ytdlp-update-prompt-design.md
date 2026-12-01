# yt-dlp Update Prompt — Design

**Date:** 2026-11-30
**Status:** Approved (pending spec review)

## Problem

YouTube changes its player JS frequently. When it does, older yt-dlp builds fail
the JS "n challenge" and downloads exit with code 1. yt-dlp is frozen inside the
PyInstaller sidecar, so the only fix today is shipping a new app release.

## Goal

On app launch, if a newer yt-dlp is available, ask the user whether to update.
If they accept, install it without reinstalling the app. If they decline, do
nothing — they will ask again on the next launch.

## Non-goals

- No automatic/silent updates.
- No UI on the error page, no Settings UI.
- No rate limiting — check every launch.
- No dev-mode support (dev uses `.venv`; update with pip).

## User flow

1. App launches. Frontend mounts and calls `check_ytdlp_update`.
2. If a newer version exists, a modal appears:
   > **yt-dlp update available**
   > A newer version of yt-dlp (2026.12.05) is available. Video sites change
   > often — updating keeps downloads working. Update now?
   > [Not now] [Update]
3. **Not now** → modal closes. Nothing changes.
4. **Update** → modal shows "Updating…", then either "Updated to 2026.12.05"
   (with an OK button) or "Update failed: <reason>" (with an OK button).
5. If the check fails (offline, PyPI error, dev mode), nothing is shown.

## Architecture

### 1. `engine/ytdlp_updater.py` (new)

Pure-Python, stdlib only (`urllib.request`, `json`, `hashlib`, `zipfile`,
`subprocess`). Root directory is `$YTDLP_DIR`
(`~/Library/Application Support/<app>/yt-dlp/`), passed by Rust.

Layout:

```
yt-dlp/
  current            # text file: name of the active version dir, e.g. "2026.12.05"
  2026.12.05/        # unpacked wheels (yt_dlp/, yt_dlp_ejs/, *.dist-info)
```

Functions:

- `active_version() -> str` — version of the yt-dlp that `--yt-dlp` would load
  (override if valid, else bundled `yt_dlp.version.__version__`).
- `latest_version() -> str` — `GET https://pypi.org/pypi/yt-dlp/json`,
  return `info.version`. Timeout 10 s.
- `is_newer(latest, current) -> bool` — compare dotted numeric versions
  (`2026.11.23` vs `2026.12.5`); non-numeric parts → `False`.
- `check() -> dict | None` — returns `{"current", "latest"}` if newer, else
  `None`. Any exception → `None`.
- `install(version) -> str` — performs the install, returns the installed version:
  1. Fetch `https://pypi.org/pypi/yt-dlp/<version>/json`; pick the
     `py3-none-any` wheel URL + `digests.sha256`.
  2. From that release's `info.requires_dist`, find the `yt-dlp-ejs` pin
     (e.g. `yt-dlp-ejs==0.8.0; extra == "default"`) and fetch its wheel the
     same way. If no pin is found, use the latest `yt-dlp-ejs`.
  3. Download both wheels to a temp file, verify SHA-256, extract into
     `yt-dlp/<version>.tmp/`, then rename to `yt-dlp/<version>/`.
  4. Smoke test: run `[sys.executable, "--yt-dlp", "--version"]` with env
     `YTDLP_OVERRIDE_DIR=yt-dlp/<version>`; stdout must equal `<version>`.
  5. Atomically write `current` (tmp + rename).
  6. Delete other version dirs except the previously active one.
  On any failure: remove the partial dir, leave `current` untouched, raise.

Only runs when `sys.frozen` is true; otherwise `check()` returns `None`.

### 2. Loading the override — `sidecar.py --yt-dlp`

Before `import yt_dlp`:

```python
override = os.environ.get("YTDLP_OVERRIDE_DIR") or ytdlp_updater.current_dir()
if override and os.path.isdir(os.path.join(override, "yt_dlp")):
    sys.path.insert(0, override)
```

`current_dir()` reads `$YTDLP_DIR/current` and returns the path, or `None` if
the file or directory is missing. If nothing is installed, the bundled copy
loads as today.

A yt-dlp process already running keeps its version. New processes use the new
version.

### 3. Sidecar IPC

Commands (Rust → Python):

| type                  | fields      | behavior |
|-----------------------|-------------|----------|
| `check_ytdlp_update`  | —           | background thread; emits `ytdlp_update_available` if newer, otherwise nothing |
| `install_ytdlp_update`| `version`   | background thread; emits `ytdlp_update_result` |

Events (Python → Rust → frontend, forwarded as-is on `job-event`):

| type                      | fields |
|---------------------------|--------|
| `ytdlp_update_available`  | `current`, `latest` |
| `ytdlp_update_result`     | `ok: bool`, `version`, `error` |

### 4. Rust (`src-tauri/`)

- `main.rs`: add env var `YTDLP_DIR = app_data/yt-dlp`. These events need no
  server-side processing. The existing loop already forwards them on
  `job-event` (and also emits `jobs-changed`, which does no harm).
- `commands.rs`: two new Tauri commands, `check_ytdlp_update()` and
  `install_ytdlp_update(version)`, which send the IPC commands above. Register
  them in `main.rs`. Add a JSON builder helper with a unit test.

### 5. Frontend (`src/renderer/`)

- `lib/tauri-bridge.ts`: `checkYtdlpUpdate()`, `installYtdlpUpdate(version)`.
- `components/YtdlpUpdateModal.tsx` (new): subscribes to `job-event`, filters
  for the two event types, and handles states `hidden | prompt | updating |
  success | failed`.
- `App.tsx`: render `<YtdlpUpdateModal />` and call `checkYtdlpUpdate()` once
  on mount. The modal subscribes before the call so the event can't be missed.

## Error handling

| Failure | Result |
|---|---|
| Offline / PyPI 5xx / timeout during check | No modal |
| Dev mode (not frozen) | No modal |
| Download fails / SHA-256 mismatch / bad zip | "Update failed: …", previous version still active |
| Smoke test fails | "Update failed: …", partial dir removed |
| `current` points to a missing dir | `--yt-dlp` falls back to bundled |

## Security

- HTTPS only, to `pypi.org` / `files.pythonhosted.org`.
- SHA-256 from PyPI metadata is verified. This gives the same trust as `pip install`.
- Wheels are extracted with path validation: reject entries containing `..` or
  absolute paths.
- Files go only into the user's Application Support dir. The signed app bundle
  is not modified.

## Testing

- **Python** (`tests/engine/test_ytdlp_updater.py`): `is_newer` cases; `check()`
  with mocked PyPI (newer / same / error / not frozen); `install()` with fake
  wheels (happy path, SHA mismatch, smoke test fail, zip path traversal, ejs pin
  parsing, cleanup of old versions); `current_dir()` missing/invalid;
  sidecar `--yt-dlp` override path insertion; IPC command dispatch.
- **Frontend** (`tests/renderer/YtdlpUpdateModal.test.tsx`): hidden by default;
  shows on `ytdlp_update_available`; Not now hides; Update calls bridge and
  shows updating → success / failed.
- **Rust**: unit test for the IPC JSON builders.
- Coverage stays >90% per CLAUDE.md.
