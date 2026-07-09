<p align="center">
  <img src="src-tauri/icons/128x128@2x.png" width="80" />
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
  <img src="assets/screenshot-notes.png" width="800" alt="Notes editor with rendered markdown and LaTeX" />
</p>

<p align="center">
  <em>Notes editor — markdown + LaTeX rendered side by side</em>
</p>

<p align="center">
  <img src="assets/screenshot-review.png" width="800" alt="Slide review with video player and extracted frames" />
</p>

<p align="center">
  <em>Slide review — video player with extracted frames timeline</em>
</p>

## Features

- **Multi-source download** — YouTube, Bilibili, and 1000+ sites via yt-dlp
- **Smart slide extraction** — CNN classification + perceptual hashing to detect unique frames
- **OCR** — Apple Vision (macOS native) with tesseract fallback
- **Transcription** — subtitle tracks or local Whisper on Apple Silicon (no cloud needed)
- **AI notes generation** — Claude, GPT, or bring your own API key
- **Slide review** — remove duplicates, reorder, or discard before generating
- **Export** — Markdown or PDF, one click

## Download

| Platform | Architecture | Download |
|----------|-------------|----------|
| macOS 11+ | Apple Silicon (M1/M2/M3/M4) | [Latest DMG](https://github.com/China-WenboZhao/Vid2Scribe/releases/latest) |

Everything is bundled inside the app — Python, ffmpeg, Whisper, ML models. No additional installation needed.

> **Note:** Builds are currently unsigned (no Apple Developer ID). After dragging Vid2Scribe into Applications, clear the quarantine flag once:
> ```
> xattr -cr /Applications/Vid2Scribe.app
> ```

## Usage

1. Click **+** or paste a video URL
2. Wait for download → slide extraction → transcription
3. Review extracted slides (remove duplicates, reorder)
4. Generate notes with your preferred AI backend
5. Edit and export

## Configuration

Open **Settings** to configure:

| Setting | Options |
|---------|---------|
| AI Backend | Claude CLI, Anthropic API, OpenAI |
| API Keys | For your chosen backend |
| Export Format | Markdown, PDF |
| Browser for Cookies | Chrome, Firefox (for authenticated downloads) |

## Tech Stack

Built with [Tauri 2](https://v2.tauri.app/) + React 19 + Python.

| Layer | Technology |
|-------|-----------|
| Frontend | React 19, Zustand, Vite |
| Backend | Rust (Tauri 2) |
| Engine | Python (PyInstaller sidecar) |
| ML | ONNX ResNet-34, Whisper.cpp (Metal) |

## Development

```bash
npm run dev      # Launch Tauri dev mode
npm run build    # Production build
```

See [DEVELOPMENT.md](DEVELOPMENT.md) for full build instructions, testing, and contribution workflow.

## License

[AGPL-3.0](LICENSE)
