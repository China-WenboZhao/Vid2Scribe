<p align="center">
  <img src="assets/icon.png" width="80" />
</p>

<h1 align="center">Vid2Scribe</h1>

<p align="center">
  Turn video lectures into structured, readable notes — automatically.
</p>

<p align="center">
  <a href="https://github.com/China-WenboZhao/Vid2Scribe/releases/latest">
    <img src="https://img.shields.io/github/v/release/China-WenboZhao/Vid2Scribe?style=flat-square&color=blue" alt="Latest Release" />
  </a>
  <a href="https://github.com/China-WenboZhao/Vid2Scribe/releases">
    <img src="https://img.shields.io/github/downloads/China-WenboZhao/Vid2Scribe/total?style=flat-square" alt="Downloads" />
  </a>
  <a href="LICENSE">
    <img src="https://img.shields.io/badge/license-AGPL--3.0-green?style=flat-square" alt="License" />
  </a>
  <img src="https://img.shields.io/badge/platform-macOS%2011%2B%20(Apple%20Silicon)-lightgrey?style=flat-square" alt="Platform" />
</p>

---

Paste a URL or drop a local file — Vid2Scribe extracts slides, transcribes speech, and generates formatted notes with AI. Everything runs locally on your Mac; only the AI generation step calls an external API.

## Preview

<p align="center">
  <img src="assets/screenshot-review.png" width="800" alt="Slide review with video player and extracted frames" />
</p>

<p align="center">
  <em>Slide review — video player with extracted frames timeline</em>
</p>

<p align="center">
  <img src="assets/screenshot-notes.png" width="800" alt="Notes editor with rendered markdown and LaTeX" />
</p>

<p align="center">
  <em>Notes editor — markdown + LaTeX rendered side by side</em>
</p>

## Features

**What makes it different:**

- **Zero-install, single DMG** — everything bundled: Python runtime, ffmpeg, Whisper, ML models. Download, drag to Applications, done
- **Platform-optimized** — Apple Vision for OCR, Metal-accelerated Whisper for transcription, native macOS APIs throughout
- **Pipeline orchestration** — five-stage pipeline with per-stage concurrency control. Process multiple videos in parallel; each stage runs independently without blocking others
- **Checkpoint & resume** — every stage saves progress atomically. Interrupted? Resume exactly where you left off

**The pipeline (in order):**

- **Multi-source download** — YouTube, Bilibili, and 1000+ sites via yt-dlp
- **Intelligent slide extraction** — ResNet-34 CNN classifies frames into slide vs. non-slide (speaker, audience, transition), then Apple Vision OCR reads text from each frame and combines with perceptual hashing to deduplicate. Handles progressive-reveal slides (bullet-by-bullet animations) by keeping only the final complete version, and automatically removes human-only frames
- **Interactive slide review** — video player synced with extracted frames; remove duplicates or add slides at any timestamp before continuing
- **Transcription** — subtitle tracks or local Whisper.cpp on Apple Silicon (Metal-accelerated, no cloud needed)
- **Two notes generation modes:**
  - *Basic* — single-pass generation from slides + transcript
  - *Advanced* — two-pass approach: first extracts formulas and content from slide images via configured AI/model backend, then generates notes with higher accuracy on LaTeX, tables, and diagrams
- **Export** — Markdown or PDF, one click

## Download

| Platform | Architecture | Download |
|----------|-------------|----------|
| macOS 11+ | Apple Silicon (M series) | [Latest DMG](https://github.com/China-WenboZhao/Vid2Scribe/releases/latest) |
| macOS | Intel (x86_64) | Not supported |
| Windows 10+ | CPU / GPU | TBD |

Everything is bundled inside the app — Python, ffmpeg, Whisper, ML models. No additional installation needed.

> **Note for macOS users:** Builds are not notarized (no Apple Developer ID). macOS will block the app on first open. After dragging Vid2Scribe to Applications, run:
> ```
> sudo xattr -dr com.apple.quarantine /Applications/Vid2Scribe.app
> ```
> This is only needed once.

## Usage

1. Click **+ Add Video** — provide a URL or select a local video file
2. Wait for download → slide extraction
3. Review extracted slides (remove duplicates, add missing ones)
4. Continue → transcription runs automatically
5. Generate notes with your preferred AI backend
6. Edit and export

## Configuration

Open **Settings** to configure:

| Setting | Description |
|---------|-------------|
| AI Backend | **CLI-based:** Claude Code, Codex (no API key needed) — **API-based:** Anthropic API, OpenAI API (requires your API key) |
| Notes Mode | Basic (single-pass) or Advanced (two-pass with LLM-powered slide content extraction) |
| Export Format | Markdown or PDF |
| Browser for Cookies | Chrome or Firefox (for authenticated video downloads) |

## Tech Stack

Built with [Tauri 2](https://v2.tauri.app/) + React 19 + Python.

| Layer | Technology |
|-------|-----------|
| Frontend | React 19, Zustand, Vite |
| Backend | Rust (Tauri 2) |
| Engine | Python (PyInstaller sidecar) |
| ML | ONNX ResNet-34, Whisper.cpp (Metal), Apple Vision OCR |

## Development

```bash
npm run dev      # Launch Tauri dev mode
npm run build    # Production build
```

See [DEVELOPMENT.md](DEVELOPMENT.md) for full build instructions, testing, and contribution workflow.

## Contributors

<a href="https://github.com/China-WenboZhao/Vid2Scribe/graphs/contributors">
  <img src="https://contrib.rocks/image?repo=China-WenboZhao/Vid2Scribe" />
</a>

## Acknowledgements

- [lecture2notes](https://github.com/HHousen/lecture2notes) — research on lecture video summarization via slide classification and text analysis; inspired our CNN-based extraction approach
- [summarize](https://github.com/steipete/summarize) — reference for multi-modal content summarization pipelines

## License

[AGPL-3.0](LICENSE)
