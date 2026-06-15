"""Tests for notes_generator.py.

We mock subprocess.Popen so no real CLI is invoked.
"""
from __future__ import annotations

import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))

from engine.notes_generator import (
    find_claude,
    find_backend,
    build_prompt,
    generate_notes,
)


def test_find_claude_env_var(tmp_path, monkeypatch):
    fake = tmp_path / "claude"
    fake.write_text("#!/bin/sh")
    fake.chmod(0o755)
    monkeypatch.setenv("CLAUDE_CLI_PATH", str(fake))
    assert find_claude() == str(fake)


def test_find_claude_returns_string(monkeypatch):
    monkeypatch.delenv("CLAUDE_CLI_PATH", raising=False)
    result = find_claude()
    assert isinstance(result, str)


def test_build_prompt_contains_title():
    prompt = build_prompt("CS229 Lecture 1", ["/tmp/s1.png", "/tmp/s2.png"])
    assert "CS229 Lecture 1" in prompt


def test_build_prompt_embeds_slide_images():
    prompt = build_prompt("My Lecture", ["/tmp/slide_001.png", "/tmp/slide_002.png"])
    assert "file:///tmp/slide_001.png" in prompt
    assert "file:///tmp/slide_002.png" in prompt


def test_build_prompt_contains_latex_instruction():
    prompt = build_prompt("Test", [])
    assert "LaTeX" in prompt or "latex" in prompt.lower()


def test_generate_notes_streams_chunks(tmp_path):
    chunks = []
    mock_proc = MagicMock()
    mock_proc.stdout.__iter__ = MagicMock(return_value=iter([
        "# Lecture Notes\n",
        "## Section 1\n",
        "Some content.\n",
    ]))
    mock_proc.wait.return_value = None
    mock_proc.returncode = 0

    with patch("engine.notes_generator.subprocess.Popen", return_value=mock_proc):
        notes_path = generate_notes(
            title="Test",
            keyframes=["/tmp/s1.png"],
            work_dir=tmp_path,
            on_chunk=lambda c: chunks.append(c),
        )

    assert len(chunks) == 3
    assert "# Lecture Notes\n" in chunks
    notes_file = tmp_path / "notes.md"
    assert notes_file.exists()
    assert notes_path == str(notes_file)


def test_generate_notes_writes_full_content(tmp_path):
    mock_proc = MagicMock()
    mock_proc.stdout.__iter__ = MagicMock(return_value=iter([
        "Line 1\n", "Line 2\n"
    ]))
    mock_proc.wait.return_value = None
    mock_proc.returncode = 0

    with patch("engine.notes_generator.subprocess.Popen", return_value=mock_proc):
        notes_path = generate_notes(
            title="Test",
            keyframes=[],
            work_dir=tmp_path,
            on_chunk=lambda c: None,
        )

    content = Path(notes_path).read_text()
    assert "Line 1\n" in content
    assert "Line 2\n" in content


def test_generate_notes_raises_on_nonzero_exit(tmp_path):
    mock_proc = MagicMock()
    mock_proc.stdout.__iter__ = MagicMock(return_value=iter([]))
    mock_proc.wait.return_value = None
    mock_proc.returncode = 1

    with patch("engine.notes_generator.subprocess.Popen", return_value=mock_proc):
        with pytest.raises(RuntimeError, match="exit code 1"):
            generate_notes(
                title="Test",
                keyframes=[],
                work_dir=tmp_path,
                on_chunk=lambda c: None,
            )


def test_find_backend_respects_preferred_env_var(tmp_path, monkeypatch):
    """PREFERRED_AI_BACKEND env var overrides auto-detection."""
    fake = tmp_path / "claude"
    fake.write_text("#!/bin/sh")
    fake.chmod(0o755)
    monkeypatch.setenv("CLAUDE_CLI_PATH", str(fake))
    monkeypatch.setenv("PREFERRED_AI_BACKEND", "claude-cli")
    backend = find_backend()
    assert backend["type"] == "claude-cli"


def test_find_backend_returns_anthropic_when_key_set(monkeypatch):
    monkeypatch.delenv("PREFERRED_AI_BACKEND", raising=False)
    monkeypatch.delenv("CLAUDE_CLI_PATH", raising=False)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")
    with patch("engine.notes_generator.shutil.which", return_value=None):
        with patch.object(Path, "exists", return_value=False):
            backend = find_backend()
    assert backend["type"] == "anthropic"


def test_find_backend_returns_openai_when_key_set(monkeypatch):
    monkeypatch.delenv("PREFERRED_AI_BACKEND", raising=False)
    monkeypatch.delenv("CLAUDE_CLI_PATH", raising=False)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    with patch("engine.notes_generator.shutil.which", return_value=None):
        with patch.object(Path, "exists", return_value=False):
            backend = find_backend()
    assert backend["type"] == "openai"
