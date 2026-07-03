"""Shared fixtures for engine tests."""
from __future__ import annotations

import os
import sys
from contextlib import contextmanager
from pathlib import Path

import pytest

# Ensure the project root is importable
sys.path.insert(0, str(Path(__file__).parent.parent.parent))


@pytest.fixture
def tmp_work_dir(tmp_path: Path) -> Path:
    """Create a temporary working directory and return its path."""
    work = tmp_path / "work"
    work.mkdir()
    return work


@contextmanager
def mock_env(**kwargs):
    """Context manager to temporarily set/unset environment variables.

    Usage:
        with mock_env(FOO="bar", BAZ=None):
            ...
    Setting a value to None removes it from the environment.
    """
    old: dict[str, str | None] = {}
    for key, val in kwargs.items():
        old[key] = os.environ.get(key)
        if val is None:
            os.environ.pop(key, None)
        else:
            os.environ[key] = val
    try:
        yield
    finally:
        for key, prev in old.items():
            if prev is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = prev
