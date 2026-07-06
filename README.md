# Vid2Scribe

Turn video lectures into structured, readable notes. Paste a URL or drop a local file — Vid2Scribe extracts slides, transcribes speech, and generates formatted notes with AI.

## Features

- Download from YouTube, Bilibili, and other platforms (via yt-dlp)
- Intelligent slide extraction using CNN classification + perceptual hashing
- OCR via Apple Vision (macOS) with tesseract fallback
- Speech-to-text via subtitle tracks or local Whisper (Apple Silicon)
- AI-powered notes generation (Claude, OpenAI, OpenRouter)
- Review and edit extracted slides before generating notes
- Export as Markdown

## Install

Download the latest `.dmg` from [Releases](../../releases), open it, and drag Vid2Scribe to Applications.

### System Requirements

- macOS 11+ (Apple Silicon or Intel)

Everything else (Python runtime, ffmpeg, ML libraries) is bundled inside the app — no additional installation needed.

### First Launch (macOS Gatekeeper)

Since the app is not notarized with Apple, macOS will block it on first open. To allow it:

1. Right-click (or Control-click) the app → **Open** → click **Open** in the dialog
2. Or run in Terminal: `xattr -cr /Applications/Vid2Scribe.app`

This is only needed once.

## Usage

1. Click **+** or paste a video URL
2. Wait for download → slide extraction → transcription
3. Review extracted slides (remove duplicates, reorder)
4. Generate notes with your preferred AI backend
5. Edit and export

## Configuration

Open Settings to configure:
- **AI Backend:** Claude (via CLI), Anthropic API, OpenAI, or OpenRouter
- **API Keys:** For your chosen backend
- **Concurrency:** Parallel downloads, extraction workers
- **Model:** Which LLM to use for notes generation

## Development

See [DEVELOPMENT.md](DEVELOPMENT.md) for build instructions, testing, and contribution workflow.

## License

MIT
