"""Locate the Python interpreter that has Vid2Scribe's dependencies installed.

Priority:
1. VENV_PYTHON env var (set by Electron main before spawning sidecar)
2. .venv inside the repo root (created by: python3 -m venv .venv && pip install -r requirements.txt)
3. 'python3' on PATH (fallback)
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

    # 2. Repo-local venv
    repo_root = Path(__file__).parent.parent
    local_venv = repo_root / ".venv" / "bin" / "python3"
    if local_venv.exists():
        return str(local_venv)

    # 3. PATH fallback
    return shutil.which("python3") or "python3"


if __name__ == "__main__":
    print(find_python())
