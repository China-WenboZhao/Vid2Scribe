"""Notes generation engine.

Finds an available AI backend and streams markdown notes from confirmed slide images.

Backend selection order (auto mode):
1. CLAUDE_CLI_PATH env var or 'claude' on PATH → claude-cli
2. ~/.toolbox/bin/claude → claude-cli
3. ANTHROPIC_API_KEY set → anthropic (uses claude-cli with key in env for Plan 6)
4. OPENAI_API_KEY set → openai
5. OPENROUTER_API_KEY set → openrouter
6. Raises RuntimeError if nothing found

PREFERRED_AI_BACKEND env var overrides auto-detection.
"""
from __future__ import annotations

import os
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


def find_backend() -> dict:
    """Detect the best available AI backend.

    Returns a dict with at minimum {"type": str}.
    Type is one of: "claude-cli", "anthropic", "openai", "openrouter".
    """
    preferred = os.environ.get("PREFERRED_AI_BACKEND", "auto")

    if preferred == "claude-cli":
        return {"type": "claude-cli", "bin": find_claude()}

    if preferred in ("anthropic", "openai", "openrouter"):
        return {"type": preferred}

    # Auto-detect: claude-cli first, then API keys
    try:
        return {"type": "claude-cli", "bin": find_claude()}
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
    """Build the text prompt for the AI backend."""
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


def _run_with_claude_cli(
    claude_bin: str,
    prompt: str,
    work_dir: Path,
    on_chunk: Callable[[str], None],
    stop: Optional[threading.Event] = None,
) -> str:
    """Run generation via claude CLI and write notes.md. Returns notes path."""
    notes_file = work_dir / "notes.md"
    tmp_file = work_dir / "notes.md.tmp"

    proc = subprocess.Popen(
        [claude_bin, "-p", "--output-format", "text",
         "--tools", "Read", "--dangerously-skip-permissions"],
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
    for chunk in proc.stdout:
        if stop is not None and stop.is_set():
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
            break
        on_chunk(chunk)
        full_content.append(chunk)
    proc.wait()
    stderr_thread.join(timeout=2)

    if proc.returncode != 0 and (stop is None or not stop.is_set()):
        stderr = "".join(stderr_lines).strip()
        detail = f"\n{stderr}" if stderr else ""
        raise RuntimeError(
            f"Notes generation failed (exit code {proc.returncode}){detail}"
        )

    content = "".join(full_content)
    # Rewrite file:// image URIs to vid2scribe:// so the Electron renderer
    # can load them via the custom protocol handler (file:// is blocked in renderer)
    import re
    def _to_vid2scribe(m):
        path = m.group(1)
        encoded = path.replace(' ', '%20')
        return f'(vid2scribe://file/{encoded})'
    content = re.sub(r'\(file://(/[^)]+)\)', _to_vid2scribe, content)
    tmp_file.write_text(content, encoding="utf-8")
    os.replace(tmp_file, notes_file)
    return str(notes_file)


def _run_with_openai_api(
    prompt: str,
    work_dir: Path,
    on_chunk: Callable[[str], None],
    model: str = "gpt-4o",
    base_url: Optional[str] = None,
    api_key_env: str = "OPENAI_API_KEY",
    stop: Optional[threading.Event] = None,
) -> str:
    """Run generation via OpenAI-compatible API. Requires the openai SDK."""
    import openai

    notes_file = work_dir / "notes.md"
    tmp_file = work_dir / "notes.md.tmp"

    api_key = os.environ.get(api_key_env, "")
    client = openai.OpenAI(
        api_key=api_key,
        base_url=base_url or "https://api.openai.com/v1",
    )
    full_content = []
    with client.chat.completions.create(
        model=model,
        messages=[{"role": "user", "content": prompt}],
        stream=True,
    ) as stream:
        for event in stream:
            if stop is not None and stop.is_set():
                break
            chunk_text = event.choices[0].delta.content or ""
            if chunk_text:
                on_chunk(chunk_text)
                full_content.append(chunk_text)
    content = "".join(full_content)

    tmp_file.write_text(content, encoding="utf-8")
    os.replace(tmp_file, notes_file)
    return str(notes_file)


def generate_notes(
    title: str,
    keyframes: list[str],
    work_dir: Path,
    on_chunk: Callable[[str], None],
    stop: Optional[threading.Event] = None,
) -> str:
    """Stream notes generation and write result to notes.md.

    Returns the absolute path to the written notes file.
    """
    backend = find_backend()
    prompt = build_prompt(title, keyframes)
    btype = backend["type"]

    if btype == "claude-cli":
        return _run_with_claude_cli(backend["bin"], prompt, work_dir, on_chunk, stop=stop)
    elif btype == "anthropic":
        return _run_with_openai_api(
            prompt, work_dir, on_chunk,
            model="claude-opus-4-5-20251001",
            base_url="https://api.anthropic.com",
            api_key_env="ANTHROPIC_API_KEY",
            stop=stop,
        )
    elif btype == "openai":
        return _run_with_openai_api(prompt, work_dir, on_chunk, model="gpt-4o", stop=stop)
    elif btype == "openrouter":
        return _run_with_openai_api(
            prompt, work_dir, on_chunk,
            model="openai/gpt-4o",
            base_url="https://openrouter.ai/api",
            api_key_env="OPENROUTER_API_KEY",
            stop=stop,
        )
    else:
        raise RuntimeError(f"Unknown backend type: {btype}")
