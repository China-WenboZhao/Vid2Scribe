"""Check for and install newer yt-dlp releases for the frozen sidecar.

The frozen sidecar bundles a yt-dlp that goes stale when YouTube changes its
player. Newer pure-Python wheels are installed into $YTDLP_DIR/<version>/ and
`sidecar.py --yt-dlp` puts the active one first on sys.path.
"""
from __future__ import annotations

import json
import os
import re
import sys
import urllib.request
from pathlib import Path

PYPI = "https://pypi.org/pypi"
TIMEOUT = 10
_VERSION_RE = re.compile(r"""__version__\s*=\s*['"]([^'"]+)['"]""")


def root_dir() -> Path | None:
    d = os.environ.get("YTDLP_DIR")
    return Path(d) if d else None


def current_dir() -> Path | None:
    """Return the active override dir, or None if missing/invalid."""
    root = root_dir()
    if root is None:
        return None
    try:
        name = (root / "current").read_text().strip()
    except OSError:
        return None
    if not name or "/" in name or "\\" in name or name.startswith("."):
        return None
    d = root / name
    return d if (d / "yt_dlp").is_dir() else None


def parse_version(v: str) -> tuple[int, ...]:
    return tuple(int(p) for p in v.split("."))


def is_newer(latest: str, current: str) -> bool:
    try:
        return parse_version(latest) > parse_version(current)
    except ValueError:
        return False


def _override_version(d: Path) -> str | None:
    try:
        m = _VERSION_RE.search((d / "yt_dlp" / "version.py").read_text())
    except OSError:
        return None
    return m.group(1) if m else None


def active_version() -> str:
    d = current_dir()
    if d is not None:
        v = _override_version(d)
        if v:
            return v
    import yt_dlp.version
    return yt_dlp.version.__version__


def _get_json(url: str) -> dict:
    with urllib.request.urlopen(url, timeout=TIMEOUT) as resp:
        return json.loads(resp.read())


def check() -> dict | None:
    """Return {"current", "latest"} if PyPI has a newer yt-dlp, else None."""
    if not getattr(sys, "frozen", False) or root_dir() is None:
        return None
    try:
        current = active_version()
        latest = _get_json(f"{PYPI}/yt-dlp/json")["info"]["version"]
    except Exception:
        return None
    if is_newer(latest, current):
        return {"current": current, "latest": latest}
    return None
