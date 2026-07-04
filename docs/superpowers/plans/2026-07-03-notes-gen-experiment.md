# Notes Generation Experiment Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Implement two standalone notes generation scripts (budget + premium) under `/Users/wenbozha/workplace/wenbozha-personal/notes_gen_experiment/` that read from existing Vid2Scribe app data and produce markdown notes.

**Architecture:** Both scripts share common infrastructure (transcript loading, slide alignment, OCR, backend dispatch). Budget approach uses transcript + OCR in a single LLM call. Premium approach uses a two-pass pipeline (vision extraction → transcript fusion). Both support CLI agents (claude-cli, codex-cli) and API backends (anthropic, openai, openrouter).

**Tech Stack:** Python 3.12, existing Vid2Scribe OCR backends, anthropic/openai SDKs, subprocess for CLI agents.

## Global Constraints

- Target directory: `/Users/wenbozha/workplace/wenbozha-personal/notes_gen_experiment/`
- Must work with existing app data at `~/Library/Application Support/com.vid2scribe.app/jobs/<id>/`
- Reuse OCR from `/Volumes/workplace/wenbozha-personal/Vid2Scribe/engine/pipeline/ocr/`
- Backend selection via env vars: `PREFERRED_AI_BACKEND`, `ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, `OPENROUTER_API_KEY`, `CLAUDE_CLI_PATH`, `CODEX_CLI_PATH`
- Output: markdown with `![Slide N](filename.png)` embedded at correct positions
- No external dependencies beyond what's already in Vid2Scribe's venv (anthropic, openai, ocrmac)

## File Structure

```
/Users/wenbozha/workplace/wenbozha-personal/notes_gen_experiment/
  common.py          # Shared: job loading, transcript alignment, OCR, backend dispatch
  budget_gen.py      # Approach 1: transcript + OCR → single LLM call → notes
  premium_gen.py     # Approach 2: vision extraction + transcript fusion → notes
  run_both.py        # CLI runner: executes both on a job dir, saves comparison outputs
```

---

### Task 1: Common Infrastructure (`common.py`)

**Files:**
- Create: `/Users/wenbozha/workplace/wenbozha-personal/notes_gen_experiment/common.py`

**Produces:**
- `load_job_data(job_dir: str) -> JobData` — loads transcript, slide paths, slide timestamps
- `align_transcript_to_slides(segments: list[dict], slide_timestamps: list[float]) -> list[SlideSection]` — groups segments by slide windows
- `run_ocr(slide_path: str) -> str` — runs OCR on a single slide, returns text
- `find_backend() -> dict` — detects available AI backend (same logic as current app)
- `run_cli(cmd: list[str], prompt: str, cwd: str) -> str` — runs CLI agent, returns output text
- `run_anthropic_api(system: str, messages: list, images: list[str] | None) -> str` — calls Anthropic API
- `run_openai_api(system: str, messages: list, images: list[str] | None, model: str, base_url: str | None, api_key_env: str) -> str` — calls OpenAI-compatible API

- [ ] **Step 1: Create the directory and common.py with data loading**

```python
"""Shared infrastructure for notes generation experiment."""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

# Add Vid2Scribe engine to path for OCR reuse
VID2SCRIBE_ROOT = Path("/Volumes/workplace/wenbozha-personal/Vid2Scribe")
sys.path.insert(0, str(VID2SCRIBE_ROOT))


@dataclass
class SlideSection:
    """A slide with its aligned transcript segments."""
    slide_path: str
    slide_filename: str
    timestamp: float
    end_timestamp: float
    transcript_text: str
    ocr_text: str = ""


@dataclass
class JobData:
    """All data for a job needed by generation."""
    job_dir: Path
    title: str
    language: str
    slides: list[dict]  # [{path, filename, timestamp}]
    transcript_segments: list[dict]  # [{start, end, text}]


def load_job_data(job_dir: str) -> JobData:
    """Load transcript, slide paths, and timestamps from a job directory."""
    job_path = Path(job_dir)

    # Load transcript
    transcript_path = job_path / "transcript.json"
    if not transcript_path.exists():
        raise FileNotFoundError(f"No transcript.json in {job_dir}")
    with open(transcript_path) as f:
        transcript_data = json.load(f)

    segments = transcript_data.get("segments", [])
    language = transcript_data.get("language", "en")

    # Find slides by filename pattern: slide_NNN_Ts.png
    slide_pattern = re.compile(r"slide_(\d+)_(\d+\.\d+)s\.png")
    slides = []
    for f in sorted(job_path.iterdir()):
        m = slide_pattern.match(f.name)
        if m:
            slides.append({
                "path": str(f),
                "filename": f.name,
                "timestamp": float(m.group(2)),
            })

    # Try to get title from checkpoint or use directory name
    checkpoint_path = job_path / "pipeline_checkpoint.json"
    title = job_path.name
    if checkpoint_path.exists():
        with open(checkpoint_path) as f:
            cp = json.load(f)
            title = cp.get("title", title)

    return JobData(
        job_dir=job_path,
        title=title,
        language=language,
        slides=slides,
        transcript_segments=segments,
    )


def align_transcript_to_slides(
    segments: list[dict], slides: list[dict]
) -> list[SlideSection]:
    """Group transcript segments into slide time windows.

    Each slide owns segments from its timestamp until the next slide's timestamp.
    The last slide owns segments until the end of the transcript.
    """
    if not slides:
        return []

    sections = []
    for i, slide in enumerate(slides):
        start_t = slide["timestamp"]
        end_t = slides[i + 1]["timestamp"] if i + 1 < len(slides) else float("inf")

        matched_text = []
        for seg in segments:
            if seg["start"] >= start_t and seg["start"] < end_t:
                matched_text.append(seg["text"])

        sections.append(SlideSection(
            slide_path=slide["path"],
            slide_filename=slide["filename"],
            timestamp=start_t,
            end_timestamp=end_t,
            transcript_text=" ".join(matched_text),
        ))

    return sections
```

- [ ] **Step 2: Add OCR wrapper**

Append to `common.py`:

```python
def run_ocr(slide_path: str) -> str:
    """Run OCR on a slide image, return recognized text."""
    from engine.pipeline.ocr import get_backend

    backend = get_backend()
    lines = backend.recognize(Path(slide_path))
    return " ".join(line.text for line in lines if line.confidence > 0.5)
```

- [ ] **Step 3: Add backend detection and CLI runner**

Append to `common.py`:

```python
import shutil


def find_backend() -> dict:
    """Detect the best available AI backend. Same logic as Vid2Scribe."""
    preferred = os.environ.get("PREFERRED_AI_BACKEND", "auto")

    if preferred == "claude-cli":
        return {"type": "claude-cli", "bin": _find_cli("claude", "CLAUDE_CLI_PATH")}
    if preferred == "codex-cli":
        return {"type": "codex-cli", "bin": _find_cli("codex", "CODEX_CLI_PATH")}
    if preferred in ("anthropic", "openai", "openrouter"):
        return {"type": preferred}

    # Auto-detect
    try:
        return {"type": "claude-cli", "bin": _find_cli("claude", "CLAUDE_CLI_PATH")}
    except RuntimeError:
        pass
    try:
        return {"type": "codex-cli", "bin": _find_cli("codex", "CODEX_CLI_PATH")}
    except RuntimeError:
        pass
    if os.environ.get("ANTHROPIC_API_KEY"):
        return {"type": "anthropic"}
    if os.environ.get("OPENAI_API_KEY"):
        return {"type": "openai"}
    if os.environ.get("OPENROUTER_API_KEY"):
        return {"type": "openrouter"}
    raise RuntimeError("No AI backend available. Set PREFERRED_AI_BACKEND or API keys.")


def _find_cli(name: str, env_var: str) -> str:
    """Find a CLI binary by env var or PATH."""
    env_path = os.environ.get(env_var)
    if env_path:
        return env_path
    on_path = shutil.which(name)
    if on_path:
        return on_path
    # Try shell lookup
    for shell_cmd in [["zsh", "-ic", f"which {name}"], ["bash", "-lc", f"which {name}"]]:
        try:
            result = subprocess.run(shell_cmd, capture_output=True, text=True, timeout=5)
            p = result.stdout.strip()
            if p and Path(p).exists():
                return p
        except Exception:
            pass
    raise RuntimeError(f"No {name} CLI found.")


def run_cli(cmd: list[str], prompt: str, cwd: str | None = None) -> str:
    """Run a CLI agent with prompt on stdin, return stdout text."""
    proc = subprocess.Popen(
        cmd,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        cwd=cwd,
    )
    proc.stdin.write(prompt)
    proc.stdin.close()

    output = []
    for line in proc.stdout:
        output.append(line)
        print(line, end="", flush=True)
    proc.wait()

    if proc.returncode != 0:
        stderr = proc.stderr.read().strip()
        raise RuntimeError(f"CLI failed (exit {proc.returncode}): {stderr[:200]}")
    return "".join(output)
```

- [ ] **Step 4: Add API runners (Anthropic + OpenAI-compatible)**

Append to `common.py`:

```python
import base64


def run_anthropic_api(system: str, user_content: list, max_tokens: int = 8192) -> str:
    """Call Anthropic Messages API. user_content is a list of content blocks."""
    import anthropic

    client = anthropic.Anthropic(api_key=os.environ.get("ANTHROPIC_API_KEY", ""))
    full_output = []
    with client.messages.stream(
        model="claude-sonnet-4-20250514",
        max_tokens=max_tokens,
        system=system,
        messages=[{"role": "user", "content": user_content}],
    ) as stream:
        for text in stream.text_stream:
            print(text, end="", flush=True)
            full_output.append(text)
    print()
    return "".join(full_output)


def run_openai_api(
    system: str,
    user_content: list,
    model: str = "gpt-4o",
    base_url: str | None = None,
    api_key_env: str = "OPENAI_API_KEY",
    max_tokens: int = 8192,
) -> str:
    """Call OpenAI-compatible chat API. user_content is a list of content parts."""
    import openai

    client = openai.OpenAI(
        api_key=os.environ.get(api_key_env, ""),
        base_url=base_url or "https://api.openai.com/v1",
    )
    full_output = []
    with client.chat.completions.create(
        model=model,
        messages=[
            {"role": "system", "content": system},
            {"role": "user", "content": user_content},
        ],
        max_tokens=max_tokens,
        stream=True,
    ) as stream:
        for event in stream:
            if not event.choices:
                continue
            text = event.choices[0].delta.content or ""
            if text:
                print(text, end="", flush=True)
                full_output.append(text)
    print()
    return "".join(full_output)


def make_image_content_block(image_path: str, for_api: str = "anthropic") -> dict:
    """Create an image content block for API calls."""
    data = base64.standard_b64encode(Path(image_path).read_bytes()).decode("ascii")
    suffix = Path(image_path).suffix.lower()
    media_type = "image/png" if suffix == ".png" else "image/jpeg"

    if for_api == "anthropic":
        return {
            "type": "image",
            "source": {"type": "base64", "media_type": media_type, "data": data},
        }
    else:  # openai format
        return {
            "type": "image_url",
            "image_url": {"url": f"data:{media_type};base64,{data}"},
        }


def dispatch_generation(
    system_prompt: str,
    user_prompt: str,
    images: list[str] | None = None,
    cwd: str | None = None,
) -> str:
    """Dispatch to the detected backend. Returns generated text."""
    backend = find_backend()
    btype = backend["type"]

    if btype == "claude-cli":
        # Build prompt with image file paths for CLI to read
        full_prompt = system_prompt + "\n\n" + user_prompt
        if images:
            full_prompt += "\n\nSlide image files (read them):\n"
            for img in images:
                full_prompt += f"  {img}\n"
        cmd = [backend["bin"], "-p", "--output-format", "text",
               "--tools", "Read", "--dangerously-skip-permissions"]
        return run_cli(cmd, full_prompt, cwd=cwd)

    elif btype == "codex-cli":
        full_prompt = system_prompt + "\n\n" + user_prompt
        if images:
            full_prompt += "\n\nSlide image files (read them):\n"
            for img in images:
                full_prompt += f"  {img}\n"
        cmd = [backend["bin"], "exec", "--sandbox", "read-only",
               "--dangerously-bypass-approvals-and-sandbox"]
        return run_cli(cmd, full_prompt, cwd=cwd)

    elif btype == "anthropic":
        content = []
        if images:
            for img in images:
                content.append(make_image_content_block(img, "anthropic"))
        content.append({"type": "text", "text": user_prompt})
        return run_anthropic_api(system_prompt, content)

    elif btype == "openai":
        content = []
        if images:
            for img in images:
                content.append(make_image_content_block(img, "openai"))
        content.append({"type": "text", "text": user_prompt})
        return run_openai_api(system_prompt, content, model="gpt-4o")

    elif btype == "openrouter":
        content = []
        if images:
            for img in images:
                content.append(make_image_content_block(img, "openai"))
        content.append({"type": "text", "text": user_prompt})
        return run_openai_api(
            system_prompt, content,
            model="openai/gpt-4o",
            base_url="https://openrouter.ai/api",
            api_key_env="OPENROUTER_API_KEY",
        )

    else:
        raise RuntimeError(f"Unknown backend: {btype}")
```

- [ ] **Step 5: Test common.py loads job data correctly**

```bash
cd /Users/wenbozha/workplace/wenbozha-personal/notes_gen_experiment
python -c "
from common import load_job_data, align_transcript_to_slides, run_ocr
import os

job_dir = os.path.expanduser('~/Library/Application Support/com.vid2scribe.app/jobs/35bcb105-e9b9-4122-9b5b-53f8389c57e7')
data = load_job_data(job_dir)
print(f'Title: {data.title}')
print(f'Slides: {len(data.slides)}')
print(f'Transcript segments: {len(data.transcript_segments)}')

sections = align_transcript_to_slides(data.transcript_segments, data.slides)
for s in sections:
    print(f'  {s.slide_filename} [{s.timestamp:.0f}s-{s.end_timestamp:.0f}s]: {len(s.transcript_text)} chars')

# Test OCR on first slide
ocr = run_ocr(data.slides[0]['path'])
print(f'OCR slide 0: {ocr[:100]}')
"
```

Expected: Prints job info, 6 slide sections with transcript lengths, OCR text from first slide.

- [ ] **Step 6: Commit**

```bash
cd /Users/wenbozha/workplace/wenbozha-personal/notes_gen_experiment
git init
git add common.py
git commit -m "feat: add common infrastructure for notes generation experiment"
```

---

### Task 2: Budget Generation (`budget_gen.py`)

**Files:**
- Create: `/Users/wenbozha/workplace/wenbozha-personal/notes_gen_experiment/budget_gen.py`

**Interfaces:**
- Consumes: `common.load_job_data`, `common.align_transcript_to_slides`, `common.run_ocr`, `common.dispatch_generation`
- Produces: `notes_budget.md` in the job directory

- [ ] **Step 1: Create budget_gen.py**

```python
#!/usr/bin/env python3
"""Budget notes generation: transcript + OCR → single LLM call → notes.

Usage:
    python budget_gen.py <job_directory>
    python budget_gen.py ~/Library/Application\ Support/com.vid2scribe.app/jobs/<id>/
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

from common import (
    load_job_data,
    align_transcript_to_slides,
    run_ocr,
    dispatch_generation,
)

SYSTEM_PROMPT = """You are an expert lecture note-taker. Generate comprehensive markdown notes from the lecture transcript below.

Rules:
1. The transcript is your PRIMARY content source — use the speaker's explanations, examples, and emphasis.
2. For each section, embed the corresponding slide image using: ![Slide N](filename)
3. Use OCR text from slides to capture formulas, diagrams, or text the speaker references but doesn't fully verbalize.
4. Structure with headings (##), bullet points, and tables where appropriate.
5. Use LaTeX for math: $...$ inline, $$...$$ display.
6. Write in the same language as the transcript.
7. Do NOT just describe what's on slides — write notes as if you're a student capturing the lecture content."""


def format_timestamp(seconds: float) -> str:
    """Format seconds as M:SS."""
    m = int(seconds) // 60
    s = int(seconds) % 60
    return f"{m}:{s:02d}"


def build_budget_prompt(sections: list, title: str) -> str:
    """Build the user prompt with aligned transcript + OCR per slide."""
    parts = [f"Lecture title: {title}\n"]

    for i, section in enumerate(sections, start=1):
        start = format_timestamp(section.timestamp)
        end = format_timestamp(section.end_timestamp) if section.end_timestamp != float("inf") else "end"
        parts.append(f"--- Slide {i} at {start} [{section.slide_filename}] ---")
        if section.ocr_text:
            parts.append(f"OCR text: \"{section.ocr_text}\"")
        parts.append(f"\nTranscript [{start} - {end}]:")
        parts.append(section.transcript_text if section.transcript_text else "(no speech in this segment)")
        parts.append("")

    parts.append("Generate detailed lecture notes based on the above.")
    return "\n".join(parts)


def main():
    if len(sys.argv) < 2:
        print(f"Usage: {sys.argv[0]} <job_directory>")
        sys.exit(1)

    job_dir = sys.argv[1]
    print(f"Loading job data from: {job_dir}")
    data = load_job_data(job_dir)
    print(f"  Title: {data.title}")
    print(f"  Slides: {len(data.slides)}")
    print(f"  Transcript: {len(data.transcript_segments)} segments, language={data.language}")

    # Align transcript to slides
    sections = align_transcript_to_slides(data.transcript_segments, data.slides)

    # Run OCR on each slide
    print("Running OCR on slides...")
    t0 = time.time()
    for section in sections:
        section.ocr_text = run_ocr(section.slide_path)
    print(f"  OCR complete in {time.time() - t0:.1f}s")

    # Build prompt
    user_prompt = build_budget_prompt(sections, data.title)
    print(f"  Prompt size: {len(user_prompt)} chars")

    # Generate notes (no images sent — budget approach is text-only)
    print("\nGenerating notes (budget approach)...")
    print("=" * 60)
    t0 = time.time()
    output = dispatch_generation(SYSTEM_PROMPT, user_prompt, images=None, cwd=job_dir)
    elapsed = time.time() - t0
    print("=" * 60)
    print(f"\nGeneration complete in {elapsed:.1f}s")

    # Save output
    output_path = Path(job_dir) / "notes_budget.md"
    output_path.write_text(output, encoding="utf-8")
    print(f"Saved to: {output_path}")


if __name__ == "__main__":
    main()
```

- [ ] **Step 2: Test budget_gen.py on English video**

```bash
cd /Users/wenbozha/workplace/wenbozha-personal/notes_gen_experiment
python budget_gen.py ~/Library/Application\ Support/com.vid2scribe.app/jobs/35bcb105-e9b9-4122-9b5b-53f8389c57e7/
```

Expected: Generates `notes_budget.md` in the job directory. Notes should be transcript-driven with slides embedded.

- [ ] **Step 3: Test budget_gen.py on Chinese video**

```bash
python budget_gen.py ~/Library/Application\ Support/com.vid2scribe.app/jobs/b612517b-19bf-4c6a-8b57-a54632473dc0/
```

Expected: Generates Chinese notes from Chinese transcript.

- [ ] **Step 4: Commit**

```bash
git add budget_gen.py
git commit -m "feat: add budget notes generation (transcript + OCR approach)"
```

---

### Task 3: Premium Generation (`premium_gen.py`)

**Files:**
- Create: `/Users/wenbozha/workplace/wenbozha-personal/notes_gen_experiment/premium_gen.py`

**Interfaces:**
- Consumes: `common.load_job_data`, `common.align_transcript_to_slides`, `common.dispatch_generation`
- Produces: `notes_premium.md` in the job directory

- [ ] **Step 1: Create premium_gen.py**

```python
#!/usr/bin/env python3
"""Premium notes generation: vision extraction + transcript fusion → notes.

Two-pass pipeline:
  Pass 1: Send all slides to vision model → structured extraction (formulas, text, diagrams)
  Pass 2: Fuse structured extraction with transcript → final notes

Usage:
    python premium_gen.py <job_directory>
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

from common import (
    load_job_data,
    align_transcript_to_slides,
    dispatch_generation,
)


PASS1_SYSTEM = """You are an expert at extracting structured content from lecture slides.

For each slide image, extract:
- title: the visible title or header
- text: key bullet points and text content
- formulas: ALL mathematical expressions as LaTeX. Use $$...$$ for display math and $...$ for inline math. Be precise — reproduce formulas exactly as shown.
- diagrams: description of any charts, graphs, tables, or visual elements

Output format — use this exact structure for each slide:

### Slide N (timestamp) [filename]
title: ...
text: ...
formulas: ...
diagrams: ...
"""

PASS2_SYSTEM = """You are an expert lecture note-taker generating comprehensive notes by combining a lecture transcript with extracted slide content.

Rules:
1. The TRANSCRIPT is your primary narrative — it tells you what the speaker said, their explanations, examples, emphasis, and ordering.
2. The SLIDE EXTRACTIONS give you precise formulas, diagram details, and visual content. Insert formulas EXACTLY as extracted (do not modify the LaTeX).
3. For each section, embed the slide image: ![Slide N](filename)
4. Structure: headings (##), bullet points, tables, LaTeX math ($...$ inline, $$...$$ display).
5. Write in the same language as the transcript.
6. The notes should read like a student captured both what was SAID and what was SHOWN — not just slide descriptions."""


def format_timestamp(seconds: float) -> str:
    m = int(seconds) // 60
    s = int(seconds) % 60
    return f"{m}:{s:02d}"


def build_pass1_prompt(slides: list[dict]) -> str:
    """Build Pass 1 prompt listing slides to extract from."""
    parts = ["Extract structured content from the following lecture slides:\n"]
    for i, slide in enumerate(slides, start=1):
        ts = format_timestamp(slide["timestamp"])
        parts.append(f"Slide {i} at {ts}: {slide['filename']}")
    parts.append("\nExtract content from each slide following the format specified.")
    return "\n".join(parts)


def build_pass2_prompt(extraction: str, sections: list, title: str) -> str:
    """Build Pass 2 prompt combining extraction + transcript."""
    parts = [f"Lecture title: {title}\n"]
    parts.append("## SLIDE EXTRACTIONS (from vision model):\n")
    parts.append(extraction)
    parts.append("\n\n## TRANSCRIPT (aligned to slides):\n")

    for i, section in enumerate(sections, start=1):
        start = format_timestamp(section.timestamp)
        end = format_timestamp(section.end_timestamp) if section.end_timestamp != float("inf") else "end"
        parts.append(f"--- Slide {i} [{start} - {end}] [{section.slide_filename}] ---")
        parts.append(section.transcript_text if section.transcript_text else "(no speech)")
        parts.append("")

    parts.append("\nGenerate comprehensive lecture notes fusing the above.")
    return "\n".join(parts)


def main():
    if len(sys.argv) < 2:
        print(f"Usage: {sys.argv[0]} <job_directory>")
        sys.exit(1)

    job_dir = sys.argv[1]
    print(f"Loading job data from: {job_dir}")
    data = load_job_data(job_dir)
    print(f"  Title: {data.title}")
    print(f"  Slides: {len(data.slides)}")
    print(f"  Transcript: {len(data.transcript_segments)} segments, language={data.language}")

    # Align transcript to slides
    sections = align_transcript_to_slides(data.transcript_segments, data.slides)

    # === PASS 1: Vision Extraction ===
    print("\n--- PASS 1: Vision extraction from slides ---")
    slide_paths = [s["path"] for s in data.slides]
    pass1_prompt = build_pass1_prompt(data.slides)
    print(f"  Sending {len(slide_paths)} slides to vision model...")

    t0 = time.time()
    print("=" * 60)
    extraction = dispatch_generation(
        PASS1_SYSTEM, pass1_prompt, images=slide_paths, cwd=job_dir
    )
    pass1_time = time.time() - t0
    print("=" * 60)
    print(f"  Pass 1 complete in {pass1_time:.1f}s ({len(extraction)} chars)")

    # === PASS 2: Transcript Fusion ===
    print("\n--- PASS 2: Transcript fusion ---")
    pass2_prompt = build_pass2_prompt(extraction, sections, data.title)
    print(f"  Prompt size: {len(pass2_prompt)} chars (text-only)")

    t0 = time.time()
    print("=" * 60)
    output = dispatch_generation(PASS2_SYSTEM, pass2_prompt, images=None, cwd=job_dir)
    pass2_time = time.time() - t0
    print("=" * 60)
    print(f"  Pass 2 complete in {pass2_time:.1f}s")

    print(f"\nTotal time: {pass1_time + pass2_time:.1f}s")

    # Save output
    output_path = Path(job_dir) / "notes_premium.md"
    output_path.write_text(output, encoding="utf-8")
    print(f"Saved to: {output_path}")


if __name__ == "__main__":
    main()
```

- [ ] **Step 2: Test premium_gen.py on English video**

```bash
cd /Users/wenbozha/workplace/wenbozha-personal/notes_gen_experiment
python premium_gen.py ~/Library/Application\ Support/com.vid2scribe.app/jobs/35bcb105-e9b9-4122-9b5b-53f8389c57e7/
```

Expected: Two-pass generation. Pass 1 extracts structured slide content. Pass 2 fuses with transcript. Output has both narrative flow AND precise formulas.

- [ ] **Step 3: Test premium_gen.py on Chinese (math-heavy) video**

```bash
python premium_gen.py ~/Library/Application\ Support/com.vid2scribe.app/jobs/b612517b-19bf-4c6a-8b57-a54632473dc0/
```

Expected: LaTeX formulas like `$$v_\pi(s) = \mathbb{E}[G_t | S_t = s]$$` preserved exactly from Pass 1 into the final output.

- [ ] **Step 4: Commit**

```bash
git add premium_gen.py
git commit -m "feat: add premium notes generation (vision + transcript fusion)"
```

---

### Task 4: Comparison Runner (`run_both.py`)

**Files:**
- Create: `/Users/wenbozha/workplace/wenbozha-personal/notes_gen_experiment/run_both.py`

**Interfaces:**
- Consumes: `budget_gen.main`, `premium_gen.main` (invoked as subprocesses)
- Produces: `notes_budget.md` and `notes_premium.md` in the job directory

- [ ] **Step 1: Create run_both.py**

```python
#!/usr/bin/env python3
"""Run both notes generation approaches on a job for comparison.

Usage:
    python run_both.py <job_directory>
    python run_both.py  # runs on all jobs with transcript.json
"""
from __future__ import annotations

import subprocess
import sys
import time
from pathlib import Path

APP_DATA = Path.home() / "Library/Application Support/com.vid2scribe.app/jobs"
SCRIPT_DIR = Path(__file__).parent


def run_approach(script: str, job_dir: str) -> tuple[bool, float]:
    """Run a generation script. Returns (success, elapsed_seconds)."""
    t0 = time.time()
    result = subprocess.run(
        [sys.executable, str(SCRIPT_DIR / script), job_dir],
        cwd=str(SCRIPT_DIR),
    )
    elapsed = time.time() - t0
    return result.returncode == 0, elapsed


def main():
    if len(sys.argv) >= 2:
        job_dirs = [sys.argv[1]]
    else:
        # Find all jobs with transcript.json
        job_dirs = []
        if APP_DATA.exists():
            for d in sorted(APP_DATA.iterdir()):
                if (d / "transcript.json").exists() and list(d.glob("slide_*.png")):
                    job_dirs.append(str(d))
        if not job_dirs:
            print("No jobs with transcripts found.")
            sys.exit(1)
        print(f"Found {len(job_dirs)} jobs with transcripts.\n")

    for job_dir in job_dirs:
        job_name = Path(job_dir).name[:8]
        print(f"\n{'='*70}")
        print(f"JOB: {job_name}... ({job_dir})")
        print(f"{'='*70}")

        print(f"\n>>> BUDGET APPROACH <<<")
        ok, t = run_approach("budget_gen.py", job_dir)
        budget_status = f"{'OK' if ok else 'FAILED'} in {t:.1f}s"
        print(f"\n>>> Budget: {budget_status}")

        print(f"\n>>> PREMIUM APPROACH <<<")
        ok, t = run_approach("premium_gen.py", job_dir)
        premium_status = f"{'OK' if ok else 'FAILED'} in {t:.1f}s"
        print(f"\n>>> Premium: {premium_status}")

        # Summary
        print(f"\n--- Results for {job_name} ---")
        print(f"  Budget:  {budget_status}")
        print(f"  Premium: {premium_status}")

        budget_path = Path(job_dir) / "notes_budget.md"
        premium_path = Path(job_dir) / "notes_premium.md"
        if budget_path.exists():
            print(f"  Budget output:  {budget_path} ({budget_path.stat().st_size} bytes)")
        if premium_path.exists():
            print(f"  Premium output: {premium_path} ({premium_path.stat().st_size} bytes)")


if __name__ == "__main__":
    main()
```

- [ ] **Step 2: Test run_both.py on a single job**

```bash
cd /Users/wenbozha/workplace/wenbozha-personal/notes_gen_experiment
python run_both.py ~/Library/Application\ Support/com.vid2scribe.app/jobs/35bcb105-e9b9-4122-9b5b-53f8389c57e7/
```

Expected: Runs both approaches sequentially, prints timing comparison and output paths.

- [ ] **Step 3: Commit**

```bash
git add run_both.py
git commit -m "feat: add comparison runner for both approaches"
```
