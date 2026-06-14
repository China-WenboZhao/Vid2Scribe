import os
import sys
from pathlib import Path
import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))

from engine.python_env import find_python


def test_env_var_takes_priority(tmp_path, monkeypatch):
    fake_python = tmp_path / "python3"
    fake_python.write_text("#!/bin/sh\necho 'fake'")
    fake_python.chmod(0o755)
    monkeypatch.setenv("VENV_PYTHON", str(fake_python))
    result = find_python()
    assert result == str(fake_python)


def test_returns_string(monkeypatch):
    monkeypatch.delenv("VENV_PYTHON", raising=False)
    result = find_python()
    assert isinstance(result, str)
    assert len(result) > 0


def test_fallback_is_executable(monkeypatch):
    monkeypatch.delenv("VENV_PYTHON", raising=False)
    result = find_python()
    assert Path(result).exists() or result == "python3"
