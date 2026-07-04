"""Tests for engine/notes_generator.py — backend selection and prompt building."""
from __future__ import annotations

import os
import sys
import threading
from contextlib import contextmanager
from unittest.mock import MagicMock, patch

import pytest

from engine.notes_generator import (
    _run_with_anthropic_api,
    _run_with_chat_api,
    _run_with_cli,
    build_prompt,
    build_text_instructions,
    find_backend,
    generate_notes,
)
from tests.engine.conftest import mock_env


@contextmanager
def _ensure_mock_module(name: str):
    """Inject a MagicMock module into sys.modules if the real one isn't installed."""
    already = name in sys.modules
    if not already:
        sys.modules[name] = MagicMock()
    try:
        yield
    finally:
        if not already:
            del sys.modules[name]


class TestBuildPrompt:
    def test_build_prompt_includes_title_and_keyframes(self):
        """build_prompt includes the title and all keyframe paths."""
        result = build_prompt("Intro to ML", ["/slides/s1.png", "/slides/s2.png"])
        assert "Intro to ML" in result
        assert "/slides/s1.png" in result
        assert "/slides/s2.png" in result
        assert "Slide 1:" in result
        assert "Slide 2:" in result

    def test_build_text_instructions_no_file_paths(self):
        """build_text_instructions should NOT contain user-supplied file paths."""
        result = build_text_instructions("Deep Learning 101")
        assert "Deep Learning 101" in result
        # Should not contain any user-provided filesystem paths (like keyframe paths)
        assert "/slides/" not in result
        assert "Slide 1:" not in result
        # But should contain the system prompt content
        assert "expert academic note-taker" in result


class TestFindBackend:
    def test_find_backend_auto_with_anthropic_key(self):
        """Auto mode selects anthropic when ANTHROPIC_API_KEY is set and no CLI available."""
        with mock_env(
            ANTHROPIC_API_KEY="sk-ant-test123",
            OPENAI_API_KEY=None,
            OPENROUTER_API_KEY=None,
            PREFERRED_AI_BACKEND="auto",
            CLAUDE_CLI_PATH=None,
            CODEX_CLI_PATH=None,
        ):
            # Mock shutil.which to return None for all CLIs
            with patch("shutil.which", return_value=None):
                with patch("subprocess.run", side_effect=Exception("no CLI")):
                    backend = find_backend()
                    assert backend["type"] == "anthropic"

    def test_find_backend_auto_with_openai_key(self):
        """Auto mode selects openai when only OPENAI_API_KEY is set."""
        with mock_env(
            ANTHROPIC_API_KEY=None,
            OPENAI_API_KEY="sk-openai-test",
            OPENROUTER_API_KEY=None,
            PREFERRED_AI_BACKEND="auto",
            CLAUDE_CLI_PATH=None,
            CODEX_CLI_PATH=None,
        ):
            with patch("shutil.which", return_value=None):
                with patch("subprocess.run", side_effect=Exception("no CLI")):
                    backend = find_backend()
                    assert backend["type"] == "openai"

    def test_find_backend_preferred_override(self):
        """PREFERRED_AI_BACKEND overrides auto-detection."""
        with mock_env(
            PREFERRED_AI_BACKEND="anthropic",
            ANTHROPIC_API_KEY="sk-ant-test",
        ):
            backend = find_backend()
            assert backend["type"] == "anthropic"

        with mock_env(
            PREFERRED_AI_BACKEND="openai",
            OPENAI_API_KEY="sk-test",
        ):
            backend = find_backend()
            assert backend["type"] == "openai"

    def test_find_backend_no_backends_raises(self):
        """Raises RuntimeError when no backend is available."""
        with mock_env(
            ANTHROPIC_API_KEY=None,
            OPENAI_API_KEY=None,
            OPENROUTER_API_KEY=None,
            PREFERRED_AI_BACKEND="auto",
            CLAUDE_CLI_PATH=None,
            CODEX_CLI_PATH=None,
        ):
            with patch("shutil.which", return_value=None):
                with patch("subprocess.run", side_effect=Exception("no CLI")):
                    with pytest.raises(RuntimeError, match="No AI backend available"):
                        find_backend()


class TestRunWithCli:
    def _make_mock_proc(self, stdout_lines, stderr_lines=None, returncode=0):
        """Create a mock Popen process with the given stdout/stderr lines."""
        proc = MagicMock()
        proc.stdin = MagicMock()
        proc.stdout = iter(stdout_lines)
        proc.stderr = iter(stderr_lines or [])
        proc.returncode = returncode
        proc.wait.return_value = None
        proc.terminate = MagicMock()
        proc.kill = MagicMock()
        return proc

    def test_run_with_cli_streams_and_writes_file(self, tmp_path):
        """Successful CLI run: streams chunks, writes notes.md, rewrites URLs."""
        stdout_lines = ["# Lecture\n", "Content line 1\n", "Content line 2\n"]
        proc = self._make_mock_proc(stdout_lines, returncode=0)

        chunks = []
        with patch("subprocess.Popen", return_value=proc):
            result = _run_with_cli(
                ["fake-cli", "-p"],
                "Generate notes",
                tmp_path,
                on_chunk=chunks.append,
            )

        # Verify streaming happened
        assert chunks == stdout_lines
        # Verify notes.md was written
        notes_path = tmp_path / "notes.md"
        assert notes_path.exists()
        assert notes_path.read_text() == "# Lecture\nContent line 1\nContent line 2\n"
        assert result == str(notes_path)
        # Verify stdin interaction
        proc.stdin.write.assert_called_once_with("Generate notes")
        proc.stdin.close.assert_called_once()

    def test_run_with_cli_nonzero_exit_raises(self, tmp_path):
        """Non-zero exit code raises RuntimeError with stderr content."""
        stdout_lines = ["partial output\n"]
        stderr_lines = ["Error: model unavailable\n"]
        proc = self._make_mock_proc(stdout_lines, stderr_lines, returncode=1)

        with patch("subprocess.Popen", return_value=proc):
            with pytest.raises(RuntimeError, match="exit code 1"):
                _run_with_cli(
                    ["fake-cli"],
                    "prompt",
                    tmp_path,
                    on_chunk=lambda _: None,
                )

    def test_run_with_cli_stop_terminates(self, tmp_path):
        """Setting stop event terminates the process."""
        stop = threading.Event()
        stop.set()  # Pre-set so it terminates on first chunk

        stdout_lines = ["chunk1\n", "chunk2\n"]
        proc = self._make_mock_proc(stdout_lines, returncode=0)

        chunks = []
        with patch("subprocess.Popen", return_value=proc):
            _run_with_cli(
                ["fake-cli"],
                "prompt",
                tmp_path,
                on_chunk=chunks.append,
                stop=stop,
            )

        # Process should have been terminated
        proc.terminate.assert_called_once()
        # Should not raise even with returncode != 0
        # (the function doesn't raise when stopped)

    def test_run_with_cli_url_rewriting(self, tmp_path):
        """file:// URLs in output are rewritten to relative paths."""
        stdout_lines = [
            "![Slide 1](file:///Users/me/slides/slide1.png)\n",
            "![Slide 2](file:///path/with spaces/s2.png)\n",
        ]
        proc = self._make_mock_proc(stdout_lines, returncode=0)

        with patch("subprocess.Popen", return_value=proc):
            _run_with_cli(
                ["fake-cli"],
                "prompt",
                tmp_path,
                on_chunk=lambda _: None,
            )

        content = (tmp_path / "notes.md").read_text()
        assert "(slide1.png)" in content
        assert "(s2.png)" in content
        assert "file://" not in content


class TestRunWithAnthropicApi:
    def _make_png(self, tmp_path, name="slide.png"):
        """Create a minimal valid PNG file."""
        # Minimal 1x1 white PNG
        import base64

        png_data = base64.b64decode(
            "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR4"
            "nGP4z8BQDwAEgAF/pooBPQAAAABJRU5ErkJggg=="
        )
        img_path = tmp_path / name
        img_path.write_bytes(png_data)
        return str(img_path)

    def test_run_with_anthropic_api_sends_images(self, tmp_path):
        """Sends base64-encoded images and text prompt, streams response."""
        keyframe = self._make_png(tmp_path, "s1.png")
        work_dir = tmp_path / "work"
        work_dir.mkdir()

        # Mock the stream context manager
        mock_stream = MagicMock()
        mock_stream.text_stream = iter(["# Notes\n", "Some content\n"])
        mock_stream.__enter__ = MagicMock(return_value=mock_stream)
        mock_stream.__exit__ = MagicMock(return_value=False)

        mock_client = MagicMock()
        mock_client.messages.stream.return_value = mock_stream

        chunks = []
        with _ensure_mock_module("anthropic"):
            with patch("anthropic.Anthropic", return_value=mock_client):
                with mock_env(ANTHROPIC_API_KEY="sk-ant-test"):
                    result = _run_with_anthropic_api(
                        "Generate notes",
                        [keyframe],
                        work_dir,
                        on_chunk=chunks.append,
                    )

        # Verify streaming
        assert chunks == ["# Notes\n", "Some content\n"]
        # Verify file written
        assert (work_dir / "notes.md").exists()
        assert (work_dir / "notes.md").read_text() == "# Notes\nSome content\n"
        # Verify messages.stream was called with image content
        call_kwargs = mock_client.messages.stream.call_args[1]
        messages = call_kwargs["messages"]
        assert len(messages) == 1
        content_blocks = messages[0]["content"]
        # Should have image block + text block
        assert any(b["type"] == "image" for b in content_blocks)
        assert any(b["type"] == "text" for b in content_blocks)

    def test_run_with_anthropic_api_stop_breaks(self, tmp_path):
        """Setting stop event breaks out of streaming."""
        keyframe = self._make_png(tmp_path, "s1.png")
        work_dir = tmp_path / "work"
        work_dir.mkdir()

        stop = threading.Event()
        stop.set()  # Pre-set

        mock_stream = MagicMock()
        mock_stream.text_stream = iter(["chunk1", "chunk2", "chunk3"])
        mock_stream.__enter__ = MagicMock(return_value=mock_stream)
        mock_stream.__exit__ = MagicMock(return_value=False)

        mock_client = MagicMock()
        mock_client.messages.stream.return_value = mock_stream

        chunks = []
        with _ensure_mock_module("anthropic"):
            with patch("anthropic.Anthropic", return_value=mock_client):
                with mock_env(ANTHROPIC_API_KEY="sk-ant-test"):
                    _run_with_anthropic_api(
                        "prompt",
                        [keyframe],
                        work_dir,
                        on_chunk=chunks.append,
                        stop=stop,
                    )

        # Should not have collected any chunks since stop was pre-set
        assert chunks == []


class TestRunWithChatApi:
    def _make_png(self, tmp_path, name="slide.png"):
        """Create a minimal valid PNG file."""
        import base64

        png_data = base64.b64decode(
            "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR4"
            "nGP4z8BQDwAEgAF/pooBPQAAAABJRU5ErkJggg=="
        )
        img_path = tmp_path / name
        img_path.write_bytes(png_data)
        return str(img_path)

    def _make_stream_event(self, content):
        """Create a mock streaming event with the given content."""
        event = MagicMock()
        event.choices = [MagicMock()]
        event.choices[0].delta = MagicMock()
        event.choices[0].delta.content = content
        return event

    def test_run_with_chat_api_openai(self, tmp_path):
        """Sends image_url blocks to OpenAI-compatible API."""
        keyframe = self._make_png(tmp_path, "slide.png")
        work_dir = tmp_path / "work"
        work_dir.mkdir()

        events = [
            self._make_stream_event("# Title\n"),
            self._make_stream_event("Body text\n"),
        ]

        mock_stream = MagicMock()
        mock_stream.__enter__ = MagicMock(return_value=iter(events))
        mock_stream.__exit__ = MagicMock(return_value=False)

        mock_client = MagicMock()
        mock_client.chat.completions.create.return_value = mock_stream

        chunks = []
        with _ensure_mock_module("openai"):
            with patch("openai.OpenAI", return_value=mock_client):
                with mock_env(OPENAI_API_KEY="sk-test"):
                    result = _run_with_chat_api(
                        "Generate notes",
                        [keyframe],
                        work_dir,
                        on_chunk=chunks.append,
                        model="gpt-4o",
                    )

        assert chunks == ["# Title\n", "Body text\n"]
        assert (work_dir / "notes.md").exists()
        assert (work_dir / "notes.md").read_text() == "# Title\nBody text\n"
        # Verify create was called with image_url content
        call_kwargs = mock_client.chat.completions.create.call_args[1]
        messages = call_kwargs["messages"]
        content_parts = messages[0]["content"]
        assert any(p["type"] == "image_url" for p in content_parts)
        assert any(p["type"] == "text" for p in content_parts)

    def test_run_with_chat_api_stop_breaks(self, tmp_path):
        """Setting stop event breaks out of streaming."""
        keyframe = self._make_png(tmp_path, "slide.png")
        work_dir = tmp_path / "work"
        work_dir.mkdir()

        stop = threading.Event()
        stop.set()

        events = [
            self._make_stream_event("chunk1"),
            self._make_stream_event("chunk2"),
        ]

        mock_stream = MagicMock()
        mock_stream.__enter__ = MagicMock(return_value=iter(events))
        mock_stream.__exit__ = MagicMock(return_value=False)

        mock_client = MagicMock()
        mock_client.chat.completions.create.return_value = mock_stream

        chunks = []
        with _ensure_mock_module("openai"):
            with patch("openai.OpenAI", return_value=mock_client):
                with mock_env(OPENAI_API_KEY="sk-test"):
                    _run_with_chat_api(
                        "prompt",
                        [keyframe],
                        work_dir,
                        on_chunk=chunks.append,
                        model="gpt-4o",
                        stop=stop,
                    )

        # Should not have collected any chunks since stop was pre-set
        assert chunks == []


class TestGenerateNotes:
    def test_generate_notes_routes_to_claude_cli(self, tmp_path):
        """generate_notes dispatches to _run_with_cli for claude-cli backend."""
        with patch(
            "engine.notes_generator.find_backend",
            return_value={"type": "claude-cli", "bin": "/usr/bin/claude"},
        ):
            with patch("engine.notes_generator._run_with_cli") as mock_cli:
                mock_cli.return_value = str(tmp_path / "notes.md")
                result = generate_notes(
                    "Test Lecture",
                    ["/slides/s1.png"],
                    tmp_path,
                    on_chunk=lambda _: None,
                )

        mock_cli.assert_called_once()
        call_args = mock_cli.call_args
        # cmd should contain the claude binary
        assert "/usr/bin/claude" in call_args[0][0]
        assert result == str(tmp_path / "notes.md")

    def test_generate_notes_routes_to_anthropic_advanced(self, tmp_path):
        """generate_notes with advanced=True dispatches to _run_with_anthropic_api with images."""
        with patch(
            "engine.notes_generator.find_backend",
            return_value={"type": "anthropic"},
        ):
            with patch("engine.notes_generator._run_with_anthropic_api") as mock_api:
                mock_api.return_value = str(tmp_path / "notes.md")
                generate_notes(
                    "Test Lecture",
                    ["/slides/s1.png"],
                    tmp_path,
                    on_chunk=lambda _: None,
                    advanced=True,
                )

        # Pass 1 call (vision extraction) passes keyframes
        assert mock_api.call_count == 2  # Pass 1 + Pass 2
        pass1_call = mock_api.call_args_list[0]
        assert pass1_call[0][1] == ["/slides/s1.png"]

    def test_generate_notes_budget_default(self, tmp_path):
        """generate_notes default (budget) uses transcript + OCR, no images."""
        # Create a transcript.json so budget mode can load it
        import json
        (tmp_path / "transcript.json").write_text(json.dumps({
            "source": "test", "language": "en",
            "segments": [{"start": 0, "end": 5, "text": "Hello world"}],
        }))
        with patch(
            "engine.notes_generator.find_backend",
            return_value={"type": "anthropic"},
        ):
            with patch("engine.notes_generator._run_with_anthropic_api") as mock_api:
                mock_api.return_value = str(tmp_path / "notes.md")
                with patch("engine.notes_generator._run_ocr", return_value="OCR text"):
                    generate_notes(
                        "Test Lecture",
                        ["/slides/s1.png"],
                        tmp_path,
                        on_chunk=lambda _: None,
                    )

        mock_api.assert_called_once()
        call_args = mock_api.call_args
        # Budget mode: keyframes arg should be empty list (no vision)
        assert call_args[0][1] == []

    def test_generate_notes_routes_to_openai(self, tmp_path):
        """generate_notes dispatches to _run_with_chat_api for openai backend."""
        with patch(
            "engine.notes_generator.find_backend",
            return_value={"type": "openai"},
        ):
            with patch("engine.notes_generator._run_with_chat_api") as mock_chat:
                mock_chat.return_value = str(tmp_path / "notes.md")
                result = generate_notes(
                    "Test Lecture",
                    ["/slides/s1.png"],
                    tmp_path,
                    on_chunk=lambda _: None,
                )

        mock_chat.assert_called_once()
        call_kwargs = mock_chat.call_args[1]
        assert call_kwargs["model"] == "gpt-4o"

    def test_generate_notes_routes_to_openrouter(self, tmp_path):
        """generate_notes dispatches to _run_with_chat_api for openrouter backend."""
        with patch(
            "engine.notes_generator.find_backend",
            return_value={"type": "openrouter"},
        ):
            with patch("engine.notes_generator._run_with_chat_api") as mock_chat:
                mock_chat.return_value = str(tmp_path / "notes.md")
                result = generate_notes(
                    "Test Lecture",
                    ["/slides/s1.png"],
                    tmp_path,
                    on_chunk=lambda _: None,
                )

        mock_chat.assert_called_once()
        call_kwargs = mock_chat.call_args[1]
        assert call_kwargs["model"] == "openai/gpt-4o"
        assert call_kwargs["base_url"] == "https://openrouter.ai/api"
        assert call_kwargs["api_key_env"] == "OPENROUTER_API_KEY"

    def test_generate_notes_routes_to_codex_cli(self, tmp_path):
        """generate_notes dispatches to _run_with_cli for codex-cli backend."""
        with patch(
            "engine.notes_generator.find_backend",
            return_value={"type": "codex-cli", "bin": "/usr/bin/codex"},
        ):
            with patch("engine.notes_generator._run_with_cli") as mock_cli:
                mock_cli.return_value = str(tmp_path / "notes.md")
                result = generate_notes(
                    "Test Lecture",
                    ["/slides/s1.png"],
                    tmp_path,
                    on_chunk=lambda _: None,
                )

        mock_cli.assert_called_once()
        call_args = mock_cli.call_args
        cmd = call_args[0][0]
        assert "/usr/bin/codex" in cmd
        assert "exec" in cmd
        assert "--sandbox" in cmd

    def test_generate_notes_unknown_backend_raises(self, tmp_path):
        """generate_notes raises RuntimeError for unknown backend type."""
        with patch(
            "engine.notes_generator.find_backend",
            return_value={"type": "unknown-backend"},
        ):
            with pytest.raises(RuntimeError, match="Unknown backend type"):
                generate_notes(
                    "Test", ["/s1.png"], tmp_path, on_chunk=lambda _: None,
                )


class TestFindClaude:
    def test_find_claude_env_path(self):
        """find_claude returns CLAUDE_CLI_PATH when set."""
        from engine.notes_generator import find_claude

        with mock_env(CLAUDE_CLI_PATH="/custom/path/claude"):
            result = find_claude()
        assert result == "/custom/path/claude"

    def test_find_claude_on_path(self):
        """find_claude returns shutil.which result when available."""
        from engine.notes_generator import find_claude

        with mock_env(CLAUDE_CLI_PATH=None):
            with patch("shutil.which", return_value="/usr/local/bin/claude"):
                result = find_claude()
        assert result == "/usr/local/bin/claude"

    def test_find_claude_shell_lookup(self, tmp_path):
        """find_claude tries shell lookup when not on PATH."""
        from engine.notes_generator import find_claude

        # Create the fake binary so Path.exists() returns True
        fake_binary = tmp_path / "claude"
        fake_binary.touch()

        def mock_subprocess_run(cmd, **kwargs):
            result = MagicMock()
            result.stdout = str(fake_binary) + "\n"
            return result

        with mock_env(CLAUDE_CLI_PATH=None):
            with patch("shutil.which", return_value=None):
                with patch("subprocess.run", side_effect=mock_subprocess_run):
                    result = find_claude()
        assert result == str(fake_binary)

    def test_find_claude_not_found_raises(self):
        """find_claude raises RuntimeError when CLI not found anywhere."""
        from engine.notes_generator import find_claude

        with mock_env(CLAUDE_CLI_PATH=None):
            with patch("shutil.which", return_value=None):
                with patch("subprocess.run", side_effect=Exception("nope")):
                    with pytest.raises(RuntimeError, match="No claude CLI found"):
                        find_claude()


class TestFindCodex:
    def test_find_codex_env_path(self):
        """find_codex returns CODEX_CLI_PATH when set."""
        from engine.notes_generator import find_codex

        with mock_env(CODEX_CLI_PATH="/custom/codex"):
            result = find_codex()
        assert result == "/custom/codex"

    def test_find_codex_on_path(self):
        """find_codex returns shutil.which result when available."""
        from engine.notes_generator import find_codex

        with mock_env(CODEX_CLI_PATH=None):
            with patch("shutil.which", return_value="/usr/local/bin/codex"):
                result = find_codex()
        assert result == "/usr/local/bin/codex"

    def test_find_codex_not_found_raises(self):
        """find_codex raises RuntimeError when CLI not found anywhere."""
        from engine.notes_generator import find_codex

        with mock_env(CODEX_CLI_PATH=None):
            with patch("shutil.which", return_value=None):
                with patch("subprocess.run", side_effect=Exception("nope")):
                    with pytest.raises(RuntimeError, match="No codex CLI found"):
                        find_codex()


class TestFindBackendAutoOpenrouter:
    def test_find_backend_auto_with_openrouter_key(self):
        """Auto mode selects openrouter when only OPENROUTER_API_KEY is set."""
        with mock_env(
            ANTHROPIC_API_KEY=None,
            OPENAI_API_KEY=None,
            OPENROUTER_API_KEY="sk-or-test123",
            PREFERRED_AI_BACKEND="auto",
            CLAUDE_CLI_PATH=None,
            CODEX_CLI_PATH=None,
        ):
            with patch("shutil.which", return_value=None):
                with patch("subprocess.run", side_effect=Exception("no CLI")):
                    backend = find_backend()
                    assert backend["type"] == "openrouter"

    def test_find_backend_preferred_openrouter(self):
        """PREFERRED_AI_BACKEND=openrouter returns openrouter type."""
        with mock_env(PREFERRED_AI_BACKEND="openrouter"):
            backend = find_backend()
            assert backend["type"] == "openrouter"
