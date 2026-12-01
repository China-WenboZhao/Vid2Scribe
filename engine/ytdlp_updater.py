"""Check for and install newer yt-dlp releases for the frozen sidecar.

The frozen sidecar bundles a yt-dlp that goes stale when YouTube changes its
player. Newer pure-Python wheels are installed into $YTDLP_DIR/<version>/ and
`sidecar.py --yt-dlp` puts the active one first on sys.path.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.request
import zipfile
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


def bundled_version() -> str:
    import yt_dlp.version
    return yt_dlp.version.__version__


def prune_stale() -> bool:
    """Remove the override if it is not newer than the bundled yt-dlp.

    Returns True if the override was removed, False otherwise.
    Never raises.
    """
    try:
        d = current_dir()
        if d is None:
            return False
        ov = _override_version(d)
        if ov is not None and is_newer(ov, bundled_version()):
            return False
        # Stale (or unreadable): remove pointer and version dir.
        root = root_dir()
        if root is not None:
            try:
                (root / "current").unlink(missing_ok=True)
            except Exception:
                pass
        shutil.rmtree(d, ignore_errors=True)
        return True
    except Exception:
        return False


def active_version() -> str:
    d = current_dir()
    if d is not None:
        v = _override_version(d)
        if v and is_newer(v, bundled_version()):
            return v
    return bundled_version()


def _get_json(url: str) -> dict:
    _require_https(url)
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


_EJS_PIN_RE = re.compile(r"^yt-dlp-ejs\s*==\s*([0-9][0-9.]*)")
_VALID_VERSION_RE = re.compile(r"^[0-9]+(\.[0-9]+)*$")


def _require_https(url: str) -> None:
    if not url.startswith("https://"):
        raise RuntimeError(f"Refusing non-HTTPS URL: {url}")


def _pick_wheel(meta: dict) -> tuple[str, str]:
    for f in meta.get("urls", []):
        if f.get("packagetype") == "bdist_wheel" and f["filename"].endswith("-py3-none-any.whl"):
            return f["url"], f["digests"]["sha256"]
    raise RuntimeError("No py3-none-any wheel found on PyPI")


def _ejs_pin(requires_dist: list[str] | None) -> str | None:
    for req in requires_dist or []:
        m = _EJS_PIN_RE.match(req)
        if m:
            return m.group(1)
    return None


def _download(url: str, sha256: str, dest: Path) -> None:
    _require_https(url)
    h = hashlib.sha256()
    with urllib.request.urlopen(url, timeout=TIMEOUT) as resp, open(dest, "wb") as out:
        while chunk := resp.read(1 << 16):
            h.update(chunk)
            out.write(chunk)
    if h.hexdigest() != sha256:
        raise RuntimeError(f"SHA-256 mismatch for {url.rsplit('/', 1)[-1]}")


def _safe_extract(whl: Path, target: Path) -> None:
    with zipfile.ZipFile(whl) as z:
        for name in z.namelist():
            p = Path(name)
            if p.is_absolute() or ".." in p.parts:
                raise RuntimeError(f"Unsafe path in wheel: {name}")
        z.extractall(target)


def _smoke_test(d: Path, version: str) -> None:
    env = dict(os.environ, YTDLP_OVERRIDE_DIR=str(d))
    out = subprocess.run([sys.executable, "--yt-dlp", "--version"],
                         env=env, capture_output=True, text=True, timeout=60)
    got = (out.stdout or "").strip()
    try:
        ok = out.returncode == 0 and parse_version(got) == parse_version(version)
    except ValueError:
        ok = False
    if not ok:
        detail = (got or (out.stderr or "").strip())[-300:]
        raise RuntimeError(f"New yt-dlp failed self-test: {detail}")
    # Second check: impersonate Chrome via curl_cffi.  A new yt-dlp that needs
    # a newer curl_cffi than the bundle has passes --version but breaks downloads.
    imp = subprocess.run([sys.executable, "--yt-dlp", "--list-impersonate-targets"],
                         env=env, capture_output=True, text=True, timeout=60)
    if imp.returncode != 0:
        raise RuntimeError("New yt-dlp cannot impersonate Chrome (curl_cffi incompatible)")
    chrome_ok = any(
        line.strip().lower().startswith("chrome") and "(unavailable)" not in line.lower()
        for line in imp.stdout.splitlines()
    )
    if not chrome_ok:
        raise RuntimeError("New yt-dlp cannot impersonate Chrome (curl_cffi incompatible)")


def _write_current(root: Path, name: str) -> None:
    tmp = root / "current.tmp"
    tmp.write_text(name)
    os.replace(tmp, root / "current")


def install(version: str) -> str:
    """Install yt-dlp `version` (+ matching yt-dlp-ejs) and make it active."""
    if not getattr(sys, "frozen", False):
        raise RuntimeError("yt-dlp updates are only supported in the packaged app")
    root = root_dir()
    if root is None:
        raise RuntimeError("YTDLP_DIR is not set")
    if not _VALID_VERSION_RE.match(version):
        raise RuntimeError(f"Invalid version: {version!r}")
    root.mkdir(parents=True, exist_ok=True)

    meta = _get_json(f"{PYPI}/yt-dlp/{version}/json")
    pin = _ejs_pin(meta.get("info", {}).get("requires_dist"))
    ejs_meta = _get_json(f"{PYPI}/yt-dlp-ejs/{pin}/json" if pin else f"{PYPI}/yt-dlp-ejs/json")
    wheels = [_pick_wheel(meta), _pick_wheel(ejs_meta)]

    previous = current_dir()
    final = root / version
    tmp = root / f"{version}.tmp"
    shutil.rmtree(tmp, ignore_errors=True)
    try:
        tmp.mkdir()
        with tempfile.TemporaryDirectory() as dl:
            for i, (url, sha) in enumerate(wheels):
                whl = Path(dl) / f"{i}.whl"
                _download(url, sha, whl)
                _safe_extract(whl, tmp)
        _smoke_test(tmp, version)
        shutil.rmtree(final, ignore_errors=True)
        tmp.rename(final)
        try:
            _write_current(root, version)
        except Exception:
            shutil.rmtree(final, ignore_errors=True)
            raise
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    keep = {version, previous.name if previous else None}
    for d in root.iterdir():
        if d.is_dir() and d.name not in keep:
            shutil.rmtree(d, ignore_errors=True)
    return version
