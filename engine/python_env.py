"""Locate the Python interpreter that has lazy_ocr's dependencies installed.

Priority:
1. VENV_PYTHON env var (set by Electron main before spawning sidecar)
2. Sibling video2slides venv: <repo_root>/../video2slides/.venv/bin/python3
3. 'python3' on PATH (fallback — may lack deps)
"""
from __future__ import annotations

import os
import shutil
from pathlib import Path


def find_python() -> str:
    # 1. Explicit env var from Electron
    env_python = os.environ.get("VENV_PYTHON")
    if env_python:
        return env_python

    # 2. Sibling video2slides venv
    repo_root = Path(__file__).parent.parent
    candidates = [
        repo_root / "vendor" / "video2slides" / ".venv" / "bin" / "python3",
        repo_root.parent / "video2slides" / ".venv" / "bin" / "python3",
    ]
    for candidate in candidates:
        if candidate.exists():
            return str(candidate)

    # 3. PATH fallback
    return shutil.which("python3") or "python3"


if __name__ == "__main__":
    print(find_python())
