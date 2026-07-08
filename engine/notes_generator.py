"""Notes generation engine.

Finds an available AI backend and streams markdown notes from confirmed slide images.

Backend selection order (auto mode):
1. CLAUDE_CLI_PATH env var or 'claude' on PATH → claude-cli
2. CODEX_CLI_PATH env var or 'codex' on PATH → codex-cli
3. ANTHROPIC_API_KEY set → anthropic
4. OPENAI_API_KEY set → openai
5. OPENROUTER_API_KEY set → openrouter
6. Raises RuntimeError if nothing found

PREFERRED_AI_BACKEND env var overrides auto-detection.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import threading
from pathlib import Path
from typing import Callable, Optional


SYSTEM_PROMPT = """You are an expert academic note-taker specialising in technical lectures.

Given lecture slide images, produce comprehensive markdown notes with:
- A top-level heading for the lecture title
- Section headings (##) for each slide or logical topic group
- Bullet points for key concepts and definitions
- LaTeX math notation: inline $...$ and block $$...$$ for all equations
- Each slide image embedded inline at the start of its section using:
  ![Slide N](file:///absolute/path)

Write in clear, concise academic prose. Do not summarise — capture all important content."""


def find_claude() -> str:
    """Return the path to the claude CLI binary, or raise RuntimeError."""
    env_path = os.environ.get("CLAUDE_CLI_PATH")
    if env_path:
        return env_path

    on_path = shutil.which("claude")
    if on_path:
        return on_path

    # zsh sources ~/.zshrc only in interactive mode; bash uses login mode for ~/.bash_profile
    for cmd in [["zsh", "-ic", "which claude"], ["bash", "-lc", "which claude"]]:
        try:
            result = subprocess.run(cmd, capture_output=True, text=True, timeout=5)
            shell_path = result.stdout.strip()
            if shell_path and Path(shell_path).exists():
                return shell_path
        except Exception:
            pass

    raise RuntimeError("No claude CLI found. Install Claude Code or set CLAUDE_CLI_PATH.")


def find_codex() -> str:
    """Return the path to the codex CLI binary, or raise RuntimeError."""
    env_path = os.environ.get("CODEX_CLI_PATH")
    if env_path:
        return env_path

    on_path = shutil.which("codex")
    if on_path:
        return on_path

    for cmd in [["zsh", "-ic", "which codex"], ["bash", "-lc", "which codex"]]:
        try:
            result = subprocess.run(cmd, capture_output=True, text=True, timeout=5)
            shell_path = result.stdout.strip()
            if shell_path and Path(shell_path).exists():
                return shell_path
        except Exception:
            pass

    raise RuntimeError("No codex CLI found. Install Codex CLI or set CODEX_CLI_PATH.")


def find_backend() -> dict:
    """Detect the best available AI backend.

    Returns a dict with at minimum {"type": str}.
    Type is one of: "claude-cli", "codex-cli", "anthropic", "openai", "openrouter".
    """
    preferred = os.environ.get("PREFERRED_AI_BACKEND", "auto")

    if preferred == "claude-cli":
        return {"type": "claude-cli", "bin": find_claude()}

    if preferred == "codex-cli":
        return {"type": "codex-cli", "bin": find_codex()}

    if preferred in ("anthropic", "openai", "openrouter"):
        return {"type": preferred}

    # Auto-detect: claude-cli first, then codex-cli, then API keys
    try:
        return {"type": "claude-cli", "bin": find_claude()}
    except RuntimeError:
        pass

    try:
        return {"type": "codex-cli", "bin": find_codex()}
    except RuntimeError:
        pass

    if os.environ.get("ANTHROPIC_API_KEY"):
        return {"type": "anthropic"}

    if os.environ.get("OPENAI_API_KEY"):
        return {"type": "openai"}

    if os.environ.get("OPENROUTER_API_KEY"):
        return {"type": "openrouter"}

    raise RuntimeError(
        "No AI backend available. Configure an AI backend in Settings."
    )


def build_prompt(title: str, keyframes: list[str]) -> str:
    """Build the full text prompt for CLI backends (includes file paths).

    CLI backends can access files via the filesystem, so we include paths directly.
    """
    lines = [
        SYSTEM_PROMPT,
        "",
        f"Lecture title: {title}",
        "",
        "Slides (in order):",
        "",
    ]
    for i, path in enumerate(keyframes, start=1):
        lines.append(f"Slide {i}: {path}")
        lines.append("")
    lines.append("Generate detailed lecture notes based on these slides.")
    return "\n".join(lines)


def build_text_instructions(title: str) -> str:
    """Build just the text instructions (no file paths) for API backends."""
    return (
        f"{SYSTEM_PROMPT}\n\n"
        f"Lecture title: {title}\n\n"
        "Generate detailed lecture notes based on the provided slide images."
    )


def _strip_preamble(content: str) -> str:
    """Remove any LLM preamble before the first markdown heading."""
    idx = content.find("\n#")
    if idx > 0 and not content[:idx].strip().startswith("#"):
        return content[idx + 1:]
    if content.startswith("#"):
        return content
    idx = content.find("#")
    if idx > 0:
        return content[idx:]
    return content


def _rewrite_to_relative_paths(content: str, work_dir: Path) -> str:
    """Rewrite absolute file:// URLs to relative paths (relative to work_dir)."""
    work_dir_str = str(work_dir)

    def _to_relative(m):
        abs_path = m.group(1)
        if abs_path.startswith(work_dir_str + "/") or abs_path.startswith(work_dir_str + os.sep):
            return f'({os.path.basename(abs_path)})'
        return f'({os.path.basename(abs_path)})'

    return re.sub(r'\(file://(/[^)]+)\)', _to_relative, content)


def _run_with_cli(
    cmd: list[str],
    prompt: str,
    work_dir: Path,
    on_chunk: Callable[[str], None],
    stop: Optional[threading.Event] = None,
    timeout_secs: int = 300,
) -> str:
    """Run generation via a CLI that reads a prompt from stdin and streams text to stdout."""
    import time

    notes_file = work_dir / "notes.md"
    tmp_file = work_dir / "notes.md.tmp"

    proc = subprocess.Popen(
        cmd,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        cwd=str(work_dir),
    )
    proc.stdin.write(prompt)
    proc.stdin.close()

    stderr_lines: list[str] = []

    def _drain_stderr():
        for line in proc.stderr:
            stderr_lines.append(line)
    stderr_thread = threading.Thread(target=_drain_stderr, daemon=True)
    stderr_thread.start()

    full_content = []
    deadline = time.monotonic() + timeout_secs
    for chunk in proc.stdout:
        if time.monotonic() > deadline:
            proc.terminate()
            proc.wait(timeout=5)
            raise RuntimeError(f"Notes generation timed out after {timeout_secs}s")
        if stop is not None and stop.is_set():
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
            break
        on_chunk(chunk)
        full_content.append(chunk)
        deadline = time.monotonic() + timeout_secs
    proc.wait(timeout=30)
    stderr_thread.join(timeout=2)

    if proc.returncode != 0 and (stop is None or not stop.is_set()):
        stderr = "".join(stderr_lines).strip()
        detail = f"\n{stderr}" if stderr else ""
        raise RuntimeError(
            f"Notes generation failed (exit code {proc.returncode}){detail}"
        )

    content = "".join(full_content)
    content = _strip_preamble(content)
    content = _rewrite_to_relative_paths(content, work_dir)
    tmp_file.write_text(content, encoding="utf-8")
    os.replace(tmp_file, notes_file)
    return str(notes_file)


def _run_with_anthropic_api(
    prompt: str,
    keyframes: list[str],
    work_dir: Path,
    on_chunk: Callable[[str], None],
    stop: Optional[threading.Event] = None,
) -> str:
    """Run generation via Anthropic Messages API with vision."""
    import anthropic
    import base64

    notes_file = work_dir / "notes.md"
    tmp_file = work_dir / "notes.md.tmp"

    api_key = os.environ.get("ANTHROPIC_API_KEY", "")
    client = anthropic.Anthropic(api_key=api_key)

    # Build content: images (if any) + text prompt
    content = []
    for path in keyframes:
        img_path = Path(path)
        if img_path.exists():
            data = base64.standard_b64encode(img_path.read_bytes()).decode("ascii")
            media_type = "image/png" if img_path.suffix == ".png" else "image/jpeg"
            content.append({
                "type": "image",
                "source": {"type": "base64", "media_type": media_type, "data": data},
            })
    content.append({"type": "text", "text": prompt})

    full_content = []
    with client.messages.stream(
        model="claude-sonnet-4-20250514",
        max_tokens=8192,
        messages=[{"role": "user", "content": content}],
    ) as stream:
        for text in stream.text_stream:
            if stop is not None and stop.is_set():
                break
            on_chunk(text)
            full_content.append(text)

    content_str = "".join(full_content)
    content_str = _strip_preamble(content_str)
    content_str = _rewrite_to_relative_paths(content_str, work_dir)
    tmp_file.write_text(content_str, encoding="utf-8")
    os.replace(tmp_file, notes_file)
    return str(notes_file)


def _run_with_chat_api(
    prompt: str,
    keyframes: list[str],
    work_dir: Path,
    on_chunk: Callable[[str], None],
    model: str = "gpt-4o",
    base_url: Optional[str] = None,
    api_key_env: str = "OPENAI_API_KEY",
    stop: Optional[threading.Event] = None,
) -> str:
    """Run generation via an OpenAI-compatible chat completions API with vision."""
    import base64
    import openai

    notes_file = work_dir / "notes.md"
    tmp_file = work_dir / "notes.md.tmp"

    api_key = os.environ.get(api_key_env, "")
    client = openai.OpenAI(
        api_key=api_key,
        base_url=base_url or "https://api.openai.com/v1",
    )

    # Build content: images (if any) + text prompt
    content_parts = []
    for path in keyframes:
        img_path = Path(path)
        if img_path.exists():
            data = base64.standard_b64encode(img_path.read_bytes()).decode("ascii")
            media_type = "image/png" if img_path.suffix == ".png" else "image/jpeg"
            content_parts.append({
                "type": "image_url",
                "image_url": {"url": f"data:{media_type};base64,{data}"},
            })
    content_parts.append({"type": "text", "text": prompt})

    full_content = []
    with client.chat.completions.create(
        model=model,
        messages=[{"role": "user", "content": content_parts}],
        stream=True,
    ) as stream:
        for event in stream:
            if stop is not None and stop.is_set():
                break
            if not event.choices:
                continue
            chunk_text = event.choices[0].delta.content or ""
            if chunk_text:
                on_chunk(chunk_text)
                full_content.append(chunk_text)
    content_str = "".join(full_content)
    content_str = _strip_preamble(content_str)
    content_str = _rewrite_to_relative_paths(content_str, work_dir)
    tmp_file.write_text(content_str, encoding="utf-8")
    os.replace(tmp_file, notes_file)
    return str(notes_file)


BUDGET_SYSTEM_PROMPT = """You are an expert lecture note-taker. Generate comprehensive markdown notes from the lecture transcript below.

Rules:
1. The transcript is your PRIMARY content source — use the speaker's explanations, examples, and emphasis.
2. For each section, embed the corresponding slide image using: ![Slide N](filename)
3. Use OCR text from slides to capture formulas, diagrams, or text the speaker references but doesn't fully verbalize.
4. Structure with headings (##), bullet points, and tables where appropriate.
5. Use LaTeX for math: $...$ inline, $$...$$ display.
6. Write in the same language as the transcript.
7. Do NOT just describe what's on slides — write notes as if you're a student capturing the lecture content.
8. Start directly with the markdown heading. Do NOT include any preamble, explanation, or commentary about the task."""


def _load_transcript(work_dir: Path) -> list[dict]:
    """Load transcript segments from work_dir/transcript.json."""
    transcript_path = work_dir / "transcript.json"
    if not transcript_path.exists():
        return []
    import json
    with open(transcript_path) as f:
        data = json.load(f)
    return data.get("segments", [])


def _run_ocr(slide_path: str) -> str:
    """Run OCR on a slide image."""
    from engine.pipeline.ocr import get_backend
    backend = get_backend()
    lines = backend.recognize(Path(slide_path))
    return " ".join(line.text for line in lines if line.confidence > 0.5)


def _align_transcript_to_slides(
    segments: list[dict], keyframes: list[str]
) -> list[dict]:
    """Group transcript segments by slide time windows."""
    import re
    slide_pattern = re.compile(r"slide_\d+_(\d+\.\d+)s\.png")
    slides = []
    for kf in keyframes:
        filename = Path(kf).name
        m = slide_pattern.search(filename)
        if m:
            slides.append({"path": kf, "filename": filename, "timestamp": float(m.group(1))})

    if not slides:
        return []

    sections = []
    for i, slide in enumerate(slides):
        start_t = slide["timestamp"]
        end_t = slides[i + 1]["timestamp"] if i + 1 < len(slides) else float("inf")
        matched = [seg["text"] for seg in segments if seg["start"] >= start_t and seg["start"] < end_t]
        sections.append({
            "slide_path": slide["path"],
            "slide_filename": slide["filename"],
            "timestamp": start_t,
            "end_timestamp": end_t,
            "transcript_text": " ".join(matched),
        })
    return sections


def _format_timestamp(seconds: float) -> str:
    m = int(seconds) // 60
    s = int(seconds) % 60
    return f"{m}:{s:02d}"


def _build_budget_prompt(title: str, sections: list[dict]) -> str:
    """Build prompt for budget approach: transcript + OCR, no images."""
    parts = [f"Lecture title: {title}\n"]
    for i, sec in enumerate(sections, start=1):
        start = _format_timestamp(sec["timestamp"])
        end = _format_timestamp(sec["end_timestamp"]) if sec["end_timestamp"] != float("inf") else "end"
        parts.append(f"--- Slide {i} at {start} [{sec['slide_filename']}] ---")
        if sec.get("ocr_text"):
            parts.append(f'OCR text: "{sec["ocr_text"]}"')
        parts.append(f"\nTranscript [{start} - {end}]:")
        parts.append(sec["transcript_text"] if sec["transcript_text"] else "(no speech in this segment)")
        parts.append("")
    parts.append("Generate detailed lecture notes based on the above.")
    return "\n".join(parts)


def _generate_budget(
    title: str,
    keyframes: list[str],
    work_dir: Path,
    on_chunk: Callable[[str], None],
    stop: Optional[threading.Event] = None,
) -> str:
    """Budget approach: transcript + OCR → single LLM call (text-only, no vision)."""
    segments = _load_transcript(work_dir)
    sections = _align_transcript_to_slides(segments, keyframes)

    for sec in sections:
        sec["ocr_text"] = _run_ocr(sec["slide_path"])

    user_prompt = _build_budget_prompt(title, sections)
    backend = find_backend()
    btype = backend["type"]

    if btype in ("claude-cli", "codex-cli"):
        full_prompt = BUDGET_SYSTEM_PROMPT + "\n\n" + user_prompt
        if btype == "claude-cli":
            cmd = [backend["bin"], "-p", "--output-format", "text",
                   "--tools", "Read", "--dangerously-skip-permissions"]
        else:
            cmd = [backend["bin"], "exec", "--sandbox", "read-only",
                   "--dangerously-bypass-approvals-and-sandbox"]
        return _run_with_cli(cmd, full_prompt, work_dir, on_chunk, stop=stop)
    elif btype == "anthropic":
        return _run_with_anthropic_api(
            BUDGET_SYSTEM_PROMPT + "\n\n" + user_prompt, [], work_dir, on_chunk, stop=stop,
        )
    elif btype == "openai":
        return _run_with_chat_api(
            BUDGET_SYSTEM_PROMPT + "\n\n" + user_prompt, [], work_dir, on_chunk,
            model="gpt-4o", stop=stop,
        )
    elif btype == "openrouter":
        return _run_with_chat_api(
            BUDGET_SYSTEM_PROMPT + "\n\n" + user_prompt, [], work_dir, on_chunk,
            model="openai/gpt-4o", base_url="https://openrouter.ai/api",
            api_key_env="OPENROUTER_API_KEY", stop=stop,
        )
    else:
        raise RuntimeError(f"Unknown backend type: {btype}")


def _generate_advanced(
    title: str,
    keyframes: list[str],
    work_dir: Path,
    on_chunk: Callable[[str], None],
    stop: Optional[threading.Event] = None,
) -> str:
    """Advanced approach: Pass 1 vision extraction + Pass 2 transcript fusion."""
    backend = find_backend()
    btype = backend["type"]

    # --- Pass 1: Vision extraction from slides ---
    pass1_system = (
        "You are an expert at extracting structured content from lecture slides.\n\n"
        "For each slide image, extract:\n"
        "- title: the visible title or header\n"
        "- text: key bullet points and text content\n"
        "- formulas: ALL mathematical expressions as LaTeX ($$...$$ display, $...$ inline)\n"
        "- diagrams: description of charts, graphs, or visual elements\n"
    )
    pass1_user = "Extract structured content from the following lecture slides:\n\n"
    for i, kf in enumerate(keyframes, start=1):
        pass1_user += f"Slide {i}: {Path(kf).name}\n"
    pass1_user += "\nExtract content from each slide."

    if btype == "claude-cli":
        full = pass1_system + "\n\n" + pass1_user + "\n\nSlide image files (read them):\n"
        for kf in keyframes:
            full += f"  {kf}\n"
        cmd = [backend["bin"], "-p", "--output-format", "text",
               "--tools", "Read", "--dangerously-skip-permissions"]
        extraction = _run_with_cli(cmd, full, work_dir, lambda _: None, stop=stop)
    elif btype == "codex-cli":
        full = pass1_system + "\n\n" + pass1_user
        cmd = [backend["bin"], "exec", "--sandbox", "read-only",
               "--dangerously-bypass-approvals-and-sandbox"]
        for kf in keyframes:
            cmd += ["-i", kf]
        extraction = _run_with_cli(cmd, full, work_dir, lambda _: None, stop=stop)
    elif btype == "anthropic":
        extraction = _run_with_anthropic_api(
            pass1_system + "\n\n" + pass1_user, keyframes, work_dir, lambda _: None, stop=stop,
        )
    elif btype == "openai":
        extraction = _run_with_chat_api(
            pass1_system + "\n\n" + pass1_user, keyframes, work_dir, lambda _: None,
            model="gpt-4o", stop=stop,
        )
    elif btype == "openrouter":
        extraction = _run_with_chat_api(
            pass1_system + "\n\n" + pass1_user, keyframes, work_dir, lambda _: None,
            model="openai/gpt-4o", base_url="https://openrouter.ai/api",
            api_key_env="OPENROUTER_API_KEY", stop=stop,
        )
    else:
        raise RuntimeError(f"Unknown backend type: {btype}")

    # extraction is a file path — read the actual content
    extraction_path = Path(extraction)
    if extraction_path.exists():
        extraction = extraction_path.read_text(encoding="utf-8")

    if not extraction or not extraction.strip():
        extraction = "(Vision extraction failed — falling back to OCR)"
        for i, kf in enumerate(keyframes, start=1):
            extraction += f"\n\nSlide {i} ({Path(kf).name}): {_run_ocr(kf)}"

    if stop and stop.is_set():
        return str(work_dir / "notes.md")

    # --- Pass 2: Transcript fusion ---
    segments = _load_transcript(work_dir)
    sections = _align_transcript_to_slides(segments, keyframes)

    pass2_system = (
        "You are an expert lecture note-taker generating comprehensive notes by combining "
        "a lecture transcript with extracted slide content.\n\n"
        "Rules:\n"
        "1. The TRANSCRIPT is your primary narrative.\n"
        "2. Insert formulas from slide extractions EXACTLY as provided (do not modify LaTeX).\n"
        "3. Embed slide images at correct positions: ![Slide N](filename)\n"
        "4. Use LaTeX math: $...$ inline, $$...$$ display.\n"
        "5. Write in the same language as the transcript.\n"
        "6. Start directly with the markdown heading. Do NOT include any preamble or commentary.\n"
    )
    pass2_user = f"Lecture title: {title}\n\n## SLIDE EXTRACTIONS:\n\n{extraction}\n\n## TRANSCRIPT:\n\n"
    for i, sec in enumerate(sections, start=1):
        start = _format_timestamp(sec["timestamp"])
        end = _format_timestamp(sec["end_timestamp"]) if sec["end_timestamp"] != float("inf") else "end"
        pass2_user += f"--- Slide {i} [{start} - {end}] [{sec['slide_filename']}] ---\n"
        pass2_user += (sec["transcript_text"] or "(no speech)") + "\n\n"
    pass2_user += "Generate comprehensive lecture notes fusing the above."

    if btype in ("claude-cli", "codex-cli"):
        full = pass2_system + "\n\n" + pass2_user
        if btype == "claude-cli":
            cmd = [backend["bin"], "-p", "--output-format", "text",
                   "--tools", "Read", "--dangerously-skip-permissions"]
        else:
            cmd = [backend["bin"], "exec", "--sandbox", "read-only",
                   "--dangerously-bypass-approvals-and-sandbox"]
        return _run_with_cli(cmd, full, work_dir, on_chunk, stop=stop)
    elif btype == "anthropic":
        return _run_with_anthropic_api(
            pass2_system + "\n\n" + pass2_user, [], work_dir, on_chunk, stop=stop,
        )
    elif btype == "openai":
        return _run_with_chat_api(
            pass2_system + "\n\n" + pass2_user, [], work_dir, on_chunk,
            model="gpt-4o", stop=stop,
        )
    elif btype == "openrouter":
        return _run_with_chat_api(
            pass2_system + "\n\n" + pass2_user, [], work_dir, on_chunk,
            model="openai/gpt-4o", base_url="https://openrouter.ai/api",
            api_key_env="OPENROUTER_API_KEY", stop=stop,
        )
    else:
        raise RuntimeError(f"Unknown backend type: {btype}")


def generate_notes(
    title: str,
    keyframes: list[str],
    work_dir: Path,
    on_chunk: Callable[[str], None],
    stop: Optional[threading.Event] = None,
    advanced: bool = False,
) -> str:
    """Generate notes. Uses budget (transcript+OCR) by default, or advanced (vision+fusion) if enabled."""
    if advanced:
        return _generate_advanced(title, keyframes, work_dir, on_chunk, stop=stop)
    else:
        return _generate_budget(title, keyframes, work_dir, on_chunk, stop=stop)
