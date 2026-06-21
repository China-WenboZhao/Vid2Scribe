# Vid2Scribe

Turn lecture videos into structured notes. Electron + React frontend, Python pipeline backend.

## Requirements

- **Node.js 22+** — use [nvm](https://github.com/nvm-sh/nvm): `nvm install 22 && nvm use 22`
- **Python 3.12** — use [pyenv](https://github.com/pyenv/pyenv): `pyenv install 3.12 && pyenv local 3.12`
- **ffmpeg** — required for frame extraction and video processing

## Setup

### 1. Install system dependencies

**macOS**
```bash
brew install ffmpeg tesseract
```

**Linux**
```bash
sudo apt install ffmpeg tesseract-ocr
```

**Windows**
- ffmpeg: `winget install ffmpeg`
- tesseract: https://github.com/UB-Mannheim/tesseract/wiki

> tesseract is the OCR fallback. On macOS, Apple Vision is used by default so tesseract is optional.

### 2. Install Node dependencies

```bash
nvm use          # picks up .nvmrc → Node 22
npm install      # also compiles better-sqlite3 for Electron automatically
```

### 3. Set up Python environment

```bash
python3 -m venv .venv

# macOS / Linux
source .venv/bin/activate

# Windows
.venv\Scripts\activate

pip install -r requirements.txt
```

On macOS, `requirements.txt` includes `ocrmac` (Apple Vision wrapper). On Windows, uncomment `winocr` in `requirements.txt` before installing.

> **Important:** name the venv exactly `.venv` in the repo root. The app looks for `.venv/bin/python3` at startup to locate the Python interpreter — a differently named venv will be silently ignored and the system Python will be used instead.

> The ResNet-34 slide classifier model (~88 MB) is downloaded automatically from HuggingFace on the first job run.

### 4. Run

```bash
npm run dev
```

## Build

```bash
# macOS
npm run build:mac

# Windows
npm run build:win

# Linux
npm run build:linux
```

> **Note:** The built app does not bundle Python. It expects Python 3.12 with
> all dependencies installed on the host machine (steps 1–3 above). The app
> locates the interpreter via the `.venv` in the repo root, the `VENV_PYTHON`
> env var, or `python3` on PATH — in that order. A user who receives only the
> `.dmg` / installer without completing the Python setup will get an error on
> the first job run.

## Development

```bash
npm test          # run all tests
npm run typecheck # TypeScript type checking
```

## Recommended IDE

[VSCode](https://code.visualstudio.com/) + [ESLint](https://marketplace.visualstudio.com/items?itemName=dbaeumer.vscode-eslint) + [Prettier](https://marketplace.visualstudio.com/items?itemName=esbenp.prettier-vscode)
