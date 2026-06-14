"""Notes generation engine.

Finds an available AI CLI backend and streams markdown notes
from the confirmed slide images.

Supported backends (tried in order):
1. CLAUDE_CLI_PATH env var (explicit override)
2. 'claude' on PATH
3. Known ASBX path: ~/.toolbox/bin/claude

The notes are streamed via on_chunk() callbacks and written
atomically to <work_dir>/notes.md on completion.
"""
from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path
from typing import Callable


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
    """Return the path to the claude CLI binary.

    Priority:
    1. CLAUDE_CLI_PATH env var
    2. 'claude' on PATH
    3. ~/.toolbox/bin/claude (ASBX distribution)
    """
    env_path = os.environ.get("CLAUDE_CLI_PATH")
    if env_path:
        return env_path

    on_path = shutil.which("claude")
    if on_path:
        return on_path

    # ASBX distribution fallback
    home = Path.home()
    asbx_path = home / ".toolbox" / "bin" / "claude"
    if asbx_path.exists():
        return str(asbx_path)

    raise RuntimeError(
        "No claude CLI found. Install Claude Code or set CLAUDE_CLI_PATH."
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
        # Use file:// URI so claude CLI can read the local image
        uri = "file://" + path
        lines.append(f"![Slide {i}]({uri})")
        lines.append("")

    lines.append("Generate detailed lecture notes based on these slides.")
    return "\n".join(lines)


def generate_notes(
    title: str,
    keyframes: list[str],
    work_dir: Path,
    on_chunk: Callable[[str], None],
) -> str:
    """Stream notes generation and write result to notes.md.

    Returns the absolute path to the written notes file.
    Raises RuntimeError if the backend exits with a non-zero code.
    """
    claude_bin = find_claude()
    prompt = build_prompt(title, keyframes)
    notes_file = work_dir / "notes.md"
    tmp_file = work_dir / "notes.md.tmp"

    proc = subprocess.Popen(
        [claude_bin, "-p", "--output-format", "text"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
        encoding="utf-8",
    )

    # Send the prompt via stdin
    proc.stdin.write(prompt)
    proc.stdin.close()

    # Stream stdout chunks and collect full content
    full_content = []
    for chunk in proc.stdout:
        on_chunk(chunk)
        full_content.append(chunk)

    proc.wait()

    if proc.returncode != 0:
        raise RuntimeError(
            f"Notes generation failed: claude exited with exit code {proc.returncode}"
        )

    # Atomic write
    content = "".join(full_content)
    tmp_file.write_text(content, encoding="utf-8")
    os.replace(tmp_file, notes_file)

    return str(notes_file)
