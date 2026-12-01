# yt-dlp Update Prompt Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** On launch, if PyPI has a newer yt-dlp than the frozen sidecar uses, ask the user. On OK, install it into Application Support so downloads work without an app release.

**Architecture:** A stdlib-only Python module (`engine/ytdlp_updater.py`) checks PyPI. It installs the `yt-dlp` and `yt-dlp-ejs` wheels into `$YTDLP_DIR/<version>/`, smoke-tests them, and flips a `current` pointer file. `sidecar.py --yt-dlp` prepends the active override dir to `sys.path` before `import yt_dlp`; this is verified to take priority in PyInstaller 6.21. Rust only forwards two IPC commands and sets `YTDLP_DIR`. The frontend uses native `ask()`/`message()` dialogs, the same way as `lib/updater.ts`.

**Tech Stack:** Python 3.12 stdlib, Rust/Tauri 2, React 19 + `@tauri-apps/plugin-dialog`, pytest, cargo test, Vitest.

**Spec:** `docs/superpowers/specs/2026-11-30-ytdlp-update-prompt-design.md`

## Global Constraints

- Updater only acts when `getattr(sys, "frozen", False)` is true and `YTDLP_DIR` is set; otherwise `check()` returns `None`.
- Stdlib only in `engine/ytdlp_updater.py` (no `requests`, no `packaging`).
- HTTPS only: `https://pypi.org/pypi/...` metadata, wheel URLs from that metadata.
- Verify SHA-256 of every downloaded wheel against PyPI `digests.sha256`.
- Reject wheel entries with absolute paths or `..` components.
- Version compare: integer tuples (`"2026.12.05"` == `"2026.12.5"`). Never string compare.
- On any install failure, `current` is unchanged and the partial dir is removed.
- IPC: commands `check_ytdlp_update`, `install_ytdlp_update {version}`; events `ytdlp_update_available {current, latest}`, `ytdlp_update_result {ok, version, error}`.
- Frontend timeouts: check 20 s, install 180 s.
- Coverage: Python >90% lines, frontend >90% statements / >85% branches.
- Quality gates in CLAUDE.md must pass before each commit.

## File Structure

| File | Change | Responsibility |
|---|---|---|
| `engine/ytdlp_updater.py` | Create | Version helpers, PyPI check, install, pointer file |
| `tests/engine/test_ytdlp_updater.py` | Create | Unit tests for the above |
| `sidecar.py` | Modify | `--yt-dlp` override loading; two IPC commands |
| `tests/engine/test_sidecar.py` | Modify | Tests for override + IPC dispatch |
| `src-tauri/src/commands.rs` | Modify | `check_ytdlp_update`, `install_ytdlp_update` commands + JSON builders + tests |
| `src-tauri/src/main.rs` | Modify | `YTDLP_DIR` env var; register commands |
| `src/renderer/lib/tauri-bridge.ts` | Modify | `checkYtdlpUpdate`, `installYtdlpUpdate` |
| `src/renderer/lib/ytdlpUpdater.ts` | Create | `promptYtdlpUpdate()` dialog flow |
| `src/renderer/components/App.tsx` | Modify | Call it after `checkForUpdates()` |
| `tests/renderer/ytdlpUpdater.test.ts` | Create | Dialog flow tests |
| `tests/renderer/App.test.tsx` | Modify | Mock + assert call order |

---

### Task 1: Updater — version helpers, pointer file, check()

**Files:**
- Create: `engine/ytdlp_updater.py`
- Test: `tests/engine/test_ytdlp_updater.py`

**Interfaces:**
- Produces:
  - `root_dir() -> Path | None` (from `$YTDLP_DIR`)
  - `current_dir() -> Path | None` (valid active override dir)
  - `parse_version(v: str) -> tuple[int, ...]` (raises `ValueError`)
  - `is_newer(latest: str, current: str) -> bool`
  - `active_version() -> str`
  - `check() -> dict | None` → `{"current": str, "latest": str}`
  - `_get_json(url: str) -> dict` (module-level so tests can patch `engine.ytdlp_updater._get_json`)

- [ ] **Step 1: Write failing tests**

```python
"""Tests for engine/ytdlp_updater.py."""
from __future__ import annotations

import sys
from pathlib import Path
from unittest.mock import patch

import pytest

from engine import ytdlp_updater as u
from tests.engine.conftest import mock_env


class _Resp:
    """Minimal urlopen() response: read() + context manager."""
    def __init__(self, data: bytes):
        import io
        self._b = io.BytesIO(data)

    def read(self, n=-1):
        return self._b.read(n)

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def _make_override(root: Path, name: str, version: str) -> Path:
    d = root / name / "yt_dlp"
    d.mkdir(parents=True)
    (d / "version.py").write_text(f"__version__ = '{version}'\n")
    (root / "current").write_text(name)
    return root / name


class TestParseAndCompare:
    def test_parse_version(self):
        assert u.parse_version("2026.12.05") == (2026, 12, 5)

    def test_parse_version_rejects_non_numeric(self):
        with pytest.raises(ValueError):
            u.parse_version("2026.12.05.dev1")

    @pytest.mark.parametrize("latest,current,expected", [
        ("2026.12.5", "2026.11.23", True),
        ("2026.11.23", "2026.11.23", False),
        ("2026.12.5", "2026.12.05", False),
        ("2026.11.1", "2026.11.23", False),
        ("2027.1.1.1", "2027.1.1", True),
        ("garbage", "2026.11.23", False),
        ("2026.12.5", "", False),
    ])
    def test_is_newer(self, latest, current, expected):
        assert u.is_newer(latest, current) is expected


class TestDirs:
    def test_root_dir_unset(self):
        with mock_env(YTDLP_DIR=None):
            assert u.root_dir() is None

    def test_root_dir_set(self, tmp_path):
        with mock_env(YTDLP_DIR=str(tmp_path)):
            assert u.root_dir() == tmp_path

    def test_current_dir_valid(self, tmp_path):
        d = _make_override(tmp_path, "2026.12.5", "2026.12.05")
        with mock_env(YTDLP_DIR=str(tmp_path)):
            assert u.current_dir() == d

    def test_current_dir_no_pointer(self, tmp_path):
        with mock_env(YTDLP_DIR=str(tmp_path)):
            assert u.current_dir() is None

    def test_current_dir_pointer_to_missing_dir(self, tmp_path):
        (tmp_path / "current").write_text("2026.12.5")
        with mock_env(YTDLP_DIR=str(tmp_path)):
            assert u.current_dir() is None

    @pytest.mark.parametrize("bad", ["", "../evil", "a/b", ".hidden"])
    def test_current_dir_rejects_bad_names(self, tmp_path, bad):
        (tmp_path / "current").write_text(bad)
        with mock_env(YTDLP_DIR=str(tmp_path)):
            assert u.current_dir() is None

    def test_current_dir_no_root(self):
        with mock_env(YTDLP_DIR=None):
            assert u.current_dir() is None


class TestActiveVersion:
    def test_uses_override(self, tmp_path):
        _make_override(tmp_path, "2026.12.5", "2026.12.05")
        with mock_env(YTDLP_DIR=str(tmp_path)):
            assert u.active_version() == "2026.12.05"

    def test_falls_back_to_bundled(self, tmp_path):
        import yt_dlp.version
        with mock_env(YTDLP_DIR=str(tmp_path)):
            assert u.active_version() == yt_dlp.version.__version__

    def test_override_without_version_string_falls_back(self, tmp_path):
        d = _make_override(tmp_path, "x1", "1")
        (d / "yt_dlp" / "version.py").write_text("nothing here\n")
        import yt_dlp.version
        with mock_env(YTDLP_DIR=str(tmp_path)):
            assert u.active_version() == yt_dlp.version.__version__


class TestCheck:
    def test_not_frozen_returns_none(self, tmp_path):
        with mock_env(YTDLP_DIR=str(tmp_path)), patch.object(sys, "frozen", False, create=True):
            assert u.check() is None

    def test_no_root_returns_none(self):
        with mock_env(YTDLP_DIR=None), patch.object(sys, "frozen", True, create=True):
            assert u.check() is None

    def test_newer_available(self, tmp_path):
        with mock_env(YTDLP_DIR=str(tmp_path)), patch.object(sys, "frozen", True, create=True), \
             patch.object(u, "active_version", return_value="2026.11.23"), \
             patch.object(u, "_get_json", return_value={"info": {"version": "2026.12.5"}}) as gj:
            assert u.check() == {"current": "2026.11.23", "latest": "2026.12.5"}
            gj.assert_called_once_with("https://pypi.org/pypi/yt-dlp/json")

    def test_up_to_date(self, tmp_path):
        with mock_env(YTDLP_DIR=str(tmp_path)), patch.object(sys, "frozen", True, create=True), \
             patch.object(u, "active_version", return_value="2026.12.05"), \
             patch.object(u, "_get_json", return_value={"info": {"version": "2026.12.5"}}):
            assert u.check() is None

    def test_network_error_returns_none(self, tmp_path):
        with mock_env(YTDLP_DIR=str(tmp_path)), patch.object(sys, "frozen", True, create=True), \
             patch.object(u, "_get_json", side_effect=OSError("offline")):
            assert u.check() is None


class TestGetJson:
    def test_get_json_reads_response(self):
        import json
        with patch("urllib.request.urlopen", return_value=_Resp(json.dumps({"a": 1}).encode())) as uo:
            assert u._get_json("https://pypi.org/x") == {"a": 1}
            assert uo.call_args.kwargs["timeout"] == u.TIMEOUT
```

- [ ] **Step 2: Run tests, verify they fail**

Run: `.venv/bin/python -m pytest tests/engine/test_ytdlp_updater.py -q`
Expected: FAIL — `ImportError: cannot import name 'ytdlp_updater'`

- [ ] **Step 3: Implement**

```python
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
```

- [ ] **Step 4: Run tests, verify they pass**

Run: `.venv/bin/python -m pytest tests/engine/test_ytdlp_updater.py -q`
Expected: all PASS

- [ ] **Step 5: Commit**

```bash
git add engine/ytdlp_updater.py tests/engine/test_ytdlp_updater.py
git commit -m "feat(engine): yt-dlp update check against PyPI"
```

---

### Task 2: Updater — install()

**Files:**
- Modify: `engine/ytdlp_updater.py` (append)
- Test: `tests/engine/test_ytdlp_updater.py` (append)

**Interfaces:**
- Consumes: `root_dir`, `current_dir`, `parse_version`, `_get_json`, `PYPI`, `TIMEOUT` from Task 1.
- Produces: `install(version: str) -> str` (returns installed version; raises `RuntimeError` with a user-readable message on failure).

- [ ] **Step 1: Write failing tests**

Append to `tests/engine/test_ytdlp_updater.py`:

```python
import hashlib
import io
import subprocess
import zipfile


def _wheel_bytes(files: dict[str, str]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for name, content in files.items():
            z.writestr(name, content)
    return buf.getvalue()


YTDLP_WHL = _wheel_bytes({
    "yt_dlp/__init__.py": "",
    "yt_dlp/version.py": "__version__ = '2026.12.05'\n",
    "yt_dlp-2026.12.5.dist-info/METADATA": "Name: yt-dlp\n",
})
EJS_WHL = _wheel_bytes({"yt_dlp_ejs/__init__.py": ""})


def _meta(filename: str, data: bytes, requires=None, version="1") -> dict:
    return {
        "info": {"version": version, "requires_dist": requires},
        "urls": [
            {"packagetype": "sdist", "filename": "x.tar.gz", "url": "https://files/x.tar.gz",
             "digests": {"sha256": "0"}},
            {"packagetype": "bdist_wheel", "filename": filename,
             "url": f"https://files/{filename}", "digests": {"sha256": hashlib.sha256(data).hexdigest()}},
        ],
    }


@pytest.fixture
def pypi(monkeypatch):
    """Fake PyPI: metadata via _get_json, wheel bytes via urlopen."""
    state = {
        "json": {
            "https://pypi.org/pypi/yt-dlp/2026.12.5/json": _meta(
                "yt_dlp-2026.12.5-py3-none-any.whl", YTDLP_WHL,
                requires=['yt-dlp-ejs==0.9.0; extra == "default"', "brotli; extra == 'default'"],
            ),
            "https://pypi.org/pypi/yt-dlp-ejs/0.9.0/json": _meta(
                "yt_dlp_ejs-0.9.0-py3-none-any.whl", EJS_WHL),
            "https://pypi.org/pypi/yt-dlp-ejs/json": _meta(
                "yt_dlp_ejs-0.9.1-py3-none-any.whl", EJS_WHL),
        },
        "files": {
            "https://files/yt_dlp-2026.12.5-py3-none-any.whl": YTDLP_WHL,
            "https://files/yt_dlp_ejs-0.9.0-py3-none-any.whl": EJS_WHL,
            "https://files/yt_dlp_ejs-0.9.1-py3-none-any.whl": EJS_WHL,
        },
        "fetched": [],
    }

    def get_json(url):
        state["fetched"].append(url)
        return state["json"][url]

    def urlopen(url, timeout=None):
        state["fetched"].append(url)
        return _Resp(state["files"][url])

    monkeypatch.setattr(u, "_get_json", get_json)
    monkeypatch.setattr(u.urllib.request, "urlopen", urlopen)
    return state


@pytest.fixture
def smoke_ok(monkeypatch):
    calls = []

    def run(cmd, env=None, capture_output=None, text=None, timeout=None):
        calls.append((cmd, env))
        return subprocess.CompletedProcess(cmd, 0, stdout="2026.12.05\n", stderr="")

    monkeypatch.setattr(u.subprocess, "run", run)
    return calls


class TestInstall:
    def test_happy_path(self, tmp_path, pypi, smoke_ok):
        with mock_env(YTDLP_DIR=str(tmp_path)):
            assert u.install("2026.12.5") == "2026.12.5"
            assert (tmp_path / "current").read_text() == "2026.12.5"
            assert (tmp_path / "2026.12.5" / "yt_dlp" / "version.py").exists()
            assert (tmp_path / "2026.12.5" / "yt_dlp_ejs" / "__init__.py").exists()
            assert not (tmp_path / "2026.12.5.tmp").exists()
            assert u.current_dir() == tmp_path / "2026.12.5"
        cmd, env = smoke_ok[0]
        assert cmd == [sys.executable, "--yt-dlp", "--version"]
        assert env["YTDLP_OVERRIDE_DIR"] == str(tmp_path / "2026.12.5.tmp")
        assert "https://pypi.org/pypi/yt-dlp-ejs/0.9.0/json" in pypi["fetched"]

    def test_ejs_without_pin_uses_latest(self, tmp_path, pypi, smoke_ok):
        pypi["json"]["https://pypi.org/pypi/yt-dlp/2026.12.5/json"]["info"]["requires_dist"] = None
        with mock_env(YTDLP_DIR=str(tmp_path)):
            u.install("2026.12.5")
        assert "https://pypi.org/pypi/yt-dlp-ejs/json" in pypi["fetched"]

    def test_sha_mismatch_leaves_current_untouched(self, tmp_path, pypi, smoke_ok):
        pypi["files"]["https://files/yt_dlp-2026.12.5-py3-none-any.whl"] = b"tampered"
        (tmp_path / "current").write_text("old")
        with mock_env(YTDLP_DIR=str(tmp_path)):
            with pytest.raises(RuntimeError, match="SHA-256 mismatch"):
                u.install("2026.12.5")
        assert (tmp_path / "current").read_text() == "old"
        assert not (tmp_path / "2026.12.5.tmp").exists()
        assert not (tmp_path / "2026.12.5").exists()

    def test_smoke_test_failure(self, tmp_path, pypi, monkeypatch):
        monkeypatch.setattr(u.subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(
            a[0], 1, stdout="", stderr="ImportError: boom"))
        with mock_env(YTDLP_DIR=str(tmp_path)):
            with pytest.raises(RuntimeError, match="boom"):
                u.install("2026.12.5")
        assert not (tmp_path / "current").exists()
        assert not (tmp_path / "2026.12.5.tmp").exists()

    def test_smoke_test_wrong_version(self, tmp_path, pypi, monkeypatch):
        monkeypatch.setattr(u.subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(
            a[0], 0, stdout="2026.11.23\n", stderr=""))
        with mock_env(YTDLP_DIR=str(tmp_path)):
            with pytest.raises(RuntimeError, match="2026.11.23"):
                u.install("2026.12.5")

    def test_rejects_path_traversal(self, tmp_path, pypi, smoke_ok):
        evil = _wheel_bytes({"../evil.py": "x"})
        pypi["files"]["https://files/yt_dlp-2026.12.5-py3-none-any.whl"] = evil
        pypi["json"]["https://pypi.org/pypi/yt-dlp/2026.12.5/json"] = _meta(
            "yt_dlp-2026.12.5-py3-none-any.whl", evil)
        with mock_env(YTDLP_DIR=str(tmp_path / "root")):
            with pytest.raises(RuntimeError, match="Unsafe path"):
                u.install("2026.12.5")
        assert not (tmp_path / "evil.py").exists()

    def test_rejects_absolute_path(self, tmp_path, pypi, smoke_ok):
        evil = _wheel_bytes({"/abs.py": "x"})
        pypi["files"]["https://files/yt_dlp-2026.12.5-py3-none-any.whl"] = evil
        pypi["json"]["https://pypi.org/pypi/yt-dlp/2026.12.5/json"] = _meta(
            "yt_dlp-2026.12.5-py3-none-any.whl", evil)
        with mock_env(YTDLP_DIR=str(tmp_path)):
            with pytest.raises(RuntimeError, match="Unsafe path"):
                u.install("2026.12.5")

    def test_no_wheel_in_release(self, tmp_path, pypi, smoke_ok):
        meta = pypi["json"]["https://pypi.org/pypi/yt-dlp/2026.12.5/json"]
        meta["urls"] = meta["urls"][:1]  # sdist only
        with mock_env(YTDLP_DIR=str(tmp_path)):
            with pytest.raises(RuntimeError, match="No py3-none-any wheel"):
                u.install("2026.12.5")

    @pytest.mark.parametrize("bad", ["../x", "1.2; rm", "", "abc"])
    def test_rejects_invalid_version(self, tmp_path, bad):
        with mock_env(YTDLP_DIR=str(tmp_path)):
            with pytest.raises(RuntimeError, match="Invalid version"):
                u.install(bad)

    def test_requires_root(self):
        with mock_env(YTDLP_DIR=None):
            with pytest.raises(RuntimeError, match="YTDLP_DIR"):
                u.install("2026.12.5")

    def test_keeps_previous_and_removes_older(self, tmp_path, pypi, smoke_ok):
        _make_override(tmp_path, "2026.11.1", "2026.11.01")
        (tmp_path / "2026.10.1" / "yt_dlp").mkdir(parents=True)
        _make_override(tmp_path, "2026.11.23", "2026.11.23")  # previous (current)
        with mock_env(YTDLP_DIR=str(tmp_path)):
            u.install("2026.12.5")
        names = sorted(p.name for p in tmp_path.iterdir() if p.is_dir())
        assert names == ["2026.11.23", "2026.12.5"]

    def test_stale_tmp_dir_is_replaced(self, tmp_path, pypi, smoke_ok):
        (tmp_path / "2026.12.5.tmp" / "junk").mkdir(parents=True)
        with mock_env(YTDLP_DIR=str(tmp_path)):
            u.install("2026.12.5")
        assert not (tmp_path / "2026.12.5" / "junk").exists()
```

- [ ] **Step 2: Run tests, verify they fail**

Run: `.venv/bin/python -m pytest tests/engine/test_ytdlp_updater.py -q -k Install`
Expected: FAIL — `AttributeError: module 'engine.ytdlp_updater' has no attribute 'install'`

- [ ] **Step 3: Implement**

Add `hashlib`, `shutil`, `subprocess`, `tempfile`, `zipfile` to the imports at the top of `engine/ytdlp_updater.py`, then append:

```python
_EJS_PIN_RE = re.compile(r"^yt-dlp-ejs\s*==\s*([0-9][0-9.]*)")
_VALID_VERSION_RE = re.compile(r"^[0-9]+(\.[0-9]+)*$")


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


def _write_current(root: Path, name: str) -> None:
    tmp = root / "current.tmp"
    tmp.write_text(name)
    os.replace(tmp, root / "current")


def install(version: str) -> str:
    """Install yt-dlp `version` (+ matching yt-dlp-ejs) and make it active."""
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
        _write_current(root, version)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    keep = {version, previous.name if previous else None}
    for d in root.iterdir():
        if d.is_dir() and d.name not in keep:
            shutil.rmtree(d, ignore_errors=True)
    return version
```

- [ ] **Step 4: Run tests, verify they pass**

Run: `.venv/bin/python -m pytest tests/engine/test_ytdlp_updater.py -q --cov=engine.ytdlp_updater --cov-report=term-missing`
Expected: all PASS, coverage ≥95% for `engine/ytdlp_updater.py`

- [ ] **Step 5: Commit**

```bash
git add engine/ytdlp_updater.py tests/engine/test_ytdlp_updater.py
git commit -m "feat(engine): install verified yt-dlp wheels into override dir"
```

---

### Task 3: Sidecar — override loading + IPC commands

**Files:**
- Modify: `sidecar.py` (the `if __name__ == "__main__":` block at the bottom, and `main()` command dispatch near the `fetch_title` branch)
- Test: `tests/engine/test_sidecar.py` (append)

**Interfaces:**
- Consumes: `engine.ytdlp_updater.current_dir`, `.check`, `.install`.
- Produces:
  - `use_ytdlp_override() -> str | None` in `sidecar.py` (inserts dir into `sys.path[0]`, returns it)
  - IPC: `{"type":"check_ytdlp_update"}` → maybe emits `{"type":"ytdlp_update_available","current":str,"latest":str}`
  - IPC: `{"type":"install_ytdlp_update","version":str}` → emits `{"type":"ytdlp_update_result","ok":bool,"version":str,"error":str}`

- [ ] **Step 1: Write failing tests**

Append to `tests/engine/test_sidecar.py`:

```python
class TestYtdlpOverride:
    def test_env_override_inserted(self, tmp_path, monkeypatch):
        from sidecar import use_ytdlp_override
        (tmp_path / "yt_dlp").mkdir()
        monkeypatch.setenv("YTDLP_OVERRIDE_DIR", str(tmp_path))
        monkeypatch.setattr(sys, "path", list(sys.path))
        assert use_ytdlp_override() == str(tmp_path)
        assert sys.path[0] == str(tmp_path)

    def test_current_dir_used_when_no_env(self, tmp_path, monkeypatch):
        from sidecar import use_ytdlp_override
        (tmp_path / "yt_dlp").mkdir()
        monkeypatch.delenv("YTDLP_OVERRIDE_DIR", raising=False)
        monkeypatch.setattr(sys, "path", list(sys.path))
        with patch("engine.ytdlp_updater.current_dir", return_value=tmp_path):
            assert use_ytdlp_override() == str(tmp_path)

    def test_invalid_override_ignored(self, tmp_path, monkeypatch):
        from sidecar import use_ytdlp_override
        monkeypatch.setenv("YTDLP_OVERRIDE_DIR", str(tmp_path))  # no yt_dlp/ inside
        monkeypatch.setattr(sys, "path", list(sys.path))
        before = list(sys.path)
        assert use_ytdlp_override() is None
        assert sys.path == before

    def test_no_override(self, monkeypatch):
        from sidecar import use_ytdlp_override
        monkeypatch.delenv("YTDLP_OVERRIDE_DIR", raising=False)
        with patch("engine.ytdlp_updater.current_dir", return_value=None):
            assert use_ytdlp_override() is None


class TestYtdlpUpdateCommands:
    def _run(self, cmd: dict) -> list[dict]:
        events: list[dict] = []
        with patch("sidecar.emit", side_effect=lambda e: events.append(e)):
            main(stdin=io.StringIO(json.dumps(cmd) + "\n"))
            time.sleep(0.3)
        return events

    def test_check_emits_available(self):
        with patch("engine.ytdlp_updater.check", return_value={"current": "1.1", "latest": "1.2"}):
            events = self._run({"type": "check_ytdlp_update"})
        assert events == [{"type": "ytdlp_update_available", "current": "1.1", "latest": "1.2"}]

    def test_check_up_to_date_emits_nothing(self):
        with patch("engine.ytdlp_updater.check", return_value=None):
            events = self._run({"type": "check_ytdlp_update"})
        assert events == []

    def test_install_success(self):
        with patch("engine.ytdlp_updater.install", return_value="1.2") as inst:
            events = self._run({"type": "install_ytdlp_update", "version": "1.2"})
        inst.assert_called_once_with("1.2")
        assert events == [{"type": "ytdlp_update_result", "ok": True, "version": "1.2", "error": ""}]

    def test_install_failure(self):
        with patch("engine.ytdlp_updater.install", side_effect=RuntimeError("SHA-256 mismatch")):
            events = self._run({"type": "install_ytdlp_update", "version": "1.2"})
        assert events == [{"type": "ytdlp_update_result", "ok": False, "version": "1.2",
                           "error": "SHA-256 mismatch"}]
```

- [ ] **Step 2: Run tests, verify they fail**

Run: `.venv/bin/python -m pytest tests/engine/test_sidecar.py -q -k "Ytdlp"`
Expected: FAIL — `ImportError: cannot import name 'use_ytdlp_override'`

- [ ] **Step 3: Implement**

In `sidecar.py`, add above `def main(`:

```python
def use_ytdlp_override() -> str | None:
    """Put a user-installed yt-dlp ahead of the bundled one on sys.path."""
    override = os.environ.get("YTDLP_OVERRIDE_DIR")
    if not override:
        from engine.ytdlp_updater import current_dir
        d = current_dir()
        override = str(d) if d else None
    if override and os.path.isdir(os.path.join(override, "yt_dlp")):
        sys.path.insert(0, override)
        return override
    return None
```

Make sure `import os` is present at the top of `sidecar.py`; add it if missing.

In `main()`, add after the `elif t == "fetch_title":` block:

```python
        elif t == "check_ytdlp_update":
            def _check():
                from engine import ytdlp_updater
                info = ytdlp_updater.check()
                if info:
                    emit({"type": "ytdlp_update_available", **info})
            threading.Thread(target=_check, daemon=True).start()
        elif t == "install_ytdlp_update":
            version = cmd.get("version", "")
            def _install(v=version):
                from engine import ytdlp_updater
                try:
                    installed = ytdlp_updater.install(v)
                    emit({"type": "ytdlp_update_result", "ok": True, "version": installed, "error": ""})
                except Exception as exc:
                    emit({"type": "ytdlp_update_result", "ok": False, "version": v, "error": str(exc)})
            threading.Thread(target=_install, daemon=True).start()
```

In the `__main__` block, change the `--yt-dlp` branch to:

```python
    if len(sys.argv) > 1 and sys.argv[1] == "--yt-dlp":
        sys.argv = ["yt-dlp"] + sys.argv[2:]
        use_ytdlp_override()
        import yt_dlp
        yt_dlp.main()
```

- [ ] **Step 4: Run tests, verify they pass**

Run: `.venv/bin/python -m pytest tests/engine/ -q --cov=engine --cov=sidecar --cov-report=term-missing | tail -15`
Expected: all PASS, total ≥90%

- [ ] **Step 5: Commit**

```bash
git add sidecar.py tests/engine/test_sidecar.py
git commit -m "feat(sidecar): load user-installed yt-dlp; update IPC commands"
```

---

### Task 4: Rust — commands + YTDLP_DIR

**Files:**
- Modify: `src-tauri/src/commands.rs` (new commands after `open_external`; new pure builders after `next_stage`; tests in `mod tests`)
- Modify: `src-tauri/src/main.rs` (`env_vars` vec ~line 127; `generate_handler!` ~line 149)

**Interfaces:**
- Consumes: IPC contract from Task 3.
- Produces: Tauri commands `check_ytdlp_update()` and `install_ytdlp_update(version: String)`, both `-> Result<(), String>`.

- [ ] **Step 1: Write failing tests** (in `commands.rs` `mod tests`)

```rust
    #[test]
    fn test_ytdlp_check_cmd() {
        assert_eq!(ytdlp_check_cmd(), json!({"type": "check_ytdlp_update"}));
    }

    #[test]
    fn test_ytdlp_install_cmd() {
        assert_eq!(
            ytdlp_install_cmd("2026.12.5"),
            json!({"type": "install_ytdlp_update", "version": "2026.12.5"})
        );
    }
```

- [ ] **Step 2: Run, verify failure**

Run: `cd src-tauri && cargo test ytdlp 2>&1 | tail -5`
Expected: compile error `cannot find function ytdlp_check_cmd`

- [ ] **Step 3: Implement**

In `commands.rs`, after `fn next_stage`:

```rust
fn ytdlp_check_cmd() -> Value {
    json!({"type": "check_ytdlp_update"})
}

fn ytdlp_install_cmd(version: &str) -> Value {
    json!({"type": "install_ytdlp_update", "version": version})
}
```

(If `Value` is not already imported in `commands.rs`, use `serde_json::Value`.)

After `open_external`:

```rust
// --- yt-dlp Update Commands ---

#[tauri::command]
pub async fn check_ytdlp_update(state: State<'_, AppState>) -> Result<(), String> {
    let sidecar = state.sidecar.lock().await;
    let s = sidecar.as_ref().ok_or("Sidecar not running")?;
    s.send(&ytdlp_check_cmd()).await;
    Ok(())
}

#[tauri::command]
pub async fn install_ytdlp_update(version: String, state: State<'_, AppState>) -> Result<(), String> {
    let sidecar = state.sidecar.lock().await;
    let s = sidecar.as_ref().ok_or("Sidecar not running")?;
    s.send(&ytdlp_install_cmd(&version)).await;
    Ok(())
}
```

In `main.rs`, add to `env_vars`:

```rust
                ("YTDLP_DIR".to_string(), app_data.join("yt-dlp").to_string_lossy().to_string()),
```

and register in `generate_handler!` after `commands::get_models_dir,`:

```rust
            commands::check_ytdlp_update,
            commands::install_ytdlp_update,
```

Check that `app_data` is still in scope at the `env_vars` site. It is used just above, in `find_sidecar_command(&resource_dir, &app_data)`.

- [ ] **Step 4: Run, verify pass**

Run: `cd src-tauri && cargo check 2>&1 | grep -E "^(warning|error)" ; cargo test 2>&1 | grep "test result"`
Expected: no warnings or errors; all `test result: ok`

- [ ] **Step 5: Commit**

```bash
git add src-tauri/src/commands.rs src-tauri/src/main.rs
git commit -m "feat(tauri): yt-dlp update commands and YTDLP_DIR"
```

---

### Task 5: Frontend — prompt flow

**Files:**
- Modify: `src/renderer/lib/tauri-bridge.ts`
- Create: `src/renderer/lib/ytdlpUpdater.ts`
- Modify: `src/renderer/components/App.tsx` (the first `useEffect`)
- Create: `tests/renderer/ytdlpUpdater.test.ts`
- Modify: `tests/renderer/App.test.tsx`

**Interfaces:**
- Consumes: Tauri commands from Task 4; events from Task 3 delivered on `job-event`.
- Produces: `promptYtdlpUpdate(opts?: { checkTimeoutMs?: number; installTimeoutMs?: number }): Promise<void>`.

- [ ] **Step 1: Write failing tests**

`tests/renderer/ytdlpUpdater.test.ts`:

```ts
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { ask, message } from '@tauri-apps/plugin-dialog'
import { promptYtdlpUpdate } from '../../src/renderer/lib/ytdlpUpdater'

vi.mock('@tauri-apps/plugin-dialog', () => ({ ask: vi.fn(), message: vi.fn() }))

let listeners: Array<(e: unknown) => void>
const emit = (e: unknown) => listeners.forEach(l => l(e))

beforeEach(() => {
  listeners = []
  vi.mocked(ask).mockReset()
  vi.mocked(message).mockReset()
  vi.stubGlobal('vid2scribe', {
    onJobEvent: vi.fn((cb: (e: unknown) => void) => {
      listeners.push(cb)
      return () => { listeners = listeners.filter(l => l !== cb) }
    }),
    checkYtdlpUpdate: vi.fn().mockResolvedValue(undefined),
    installYtdlpUpdate: vi.fn().mockResolvedValue(undefined),
  })
})

const fast = { checkTimeoutMs: 50, installTimeoutMs: 50 }

describe('promptYtdlpUpdate', () => {
  it('does nothing when no update event arrives', async () => {
    await promptYtdlpUpdate(fast)
    expect(window.vid2scribe.checkYtdlpUpdate).toHaveBeenCalled()
    expect(ask).not.toHaveBeenCalled()
    expect(listeners).toHaveLength(0)
  })

  it('subscribes before sending the check', async () => {
    vi.mocked(window.vid2scribe.checkYtdlpUpdate).mockImplementation(async () => {
      expect(listeners).toHaveLength(1)
    })
    await promptYtdlpUpdate(fast)
  })

  it('ignores unrelated events', async () => {
    vi.mocked(window.vid2scribe.checkYtdlpUpdate).mockImplementation(async () => {
      emit({ type: 'progress' })
    })
    await promptYtdlpUpdate(fast)
    expect(ask).not.toHaveBeenCalled()
  })

  it('asks and stops when user cancels', async () => {
    vi.mocked(window.vid2scribe.checkYtdlpUpdate).mockImplementation(async () => {
      emit({ type: 'ytdlp_update_available', current: '2026.11.23', latest: '2026.12.5' })
    })
    vi.mocked(ask).mockResolvedValue(false)
    await promptYtdlpUpdate(fast)
    expect(vi.mocked(ask).mock.calls[0][0]).toContain('2026.12.5')
    expect(window.vid2scribe.installYtdlpUpdate).not.toHaveBeenCalled()
    expect(message).not.toHaveBeenCalled()
  })

  it('installs and reports success', async () => {
    vi.mocked(window.vid2scribe.checkYtdlpUpdate).mockImplementation(async () => {
      emit({ type: 'ytdlp_update_available', current: '2026.11.23', latest: '2026.12.5' })
    })
    vi.mocked(ask).mockResolvedValue(true)
    vi.mocked(window.vid2scribe.installYtdlpUpdate).mockImplementation(async () => {
      emit({ type: 'ytdlp_update_result', ok: true, version: '2026.12.5', error: '' })
    })
    await promptYtdlpUpdate(fast)
    expect(window.vid2scribe.installYtdlpUpdate).toHaveBeenCalledWith('2026.12.5')
    expect(vi.mocked(message).mock.calls[0][0]).toBe('yt-dlp updated to 2026.12.5.')
  })

  it('reports install failure', async () => {
    vi.mocked(window.vid2scribe.checkYtdlpUpdate).mockImplementation(async () => {
      emit({ type: 'ytdlp_update_available', current: '1', latest: '2' })
    })
    vi.mocked(ask).mockResolvedValue(true)
    vi.mocked(window.vid2scribe.installYtdlpUpdate).mockImplementation(async () => {
      emit({ type: 'ytdlp_update_result', ok: false, version: '2', error: 'SHA-256 mismatch' })
    })
    await promptYtdlpUpdate(fast)
    expect(vi.mocked(message).mock.calls[0][0]).toBe('yt-dlp update failed: SHA-256 mismatch')
  })

  it('reports timeout when install never answers', async () => {
    vi.mocked(window.vid2scribe.checkYtdlpUpdate).mockImplementation(async () => {
      emit({ type: 'ytdlp_update_available', current: '1', latest: '2' })
    })
    vi.mocked(ask).mockResolvedValue(true)
    await promptYtdlpUpdate(fast)
    expect(vi.mocked(message).mock.calls[0][0]).toBe('yt-dlp update failed: timed out')
  })

  it('swallows errors from the bridge', async () => {
    vi.mocked(window.vid2scribe.checkYtdlpUpdate).mockRejectedValue(new Error('Sidecar not running'))
    await expect(promptYtdlpUpdate(fast)).resolves.toBeUndefined()
    expect(listeners).toHaveLength(0)
  })
})
```

In `tests/renderer/App.test.tsx`, add near the other `vi.mock` calls:

```ts
vi.mock('../../src/renderer/lib/updater', () => ({ checkForUpdates: vi.fn().mockResolvedValue(undefined) }))
vi.mock('../../src/renderer/lib/ytdlpUpdater', () => ({ promptYtdlpUpdate: vi.fn().mockResolvedValue(undefined) }))
```

and add the test:

```ts
  it('prompts for yt-dlp update after the app update check', async () => {
    const { checkForUpdates } = await import('../../src/renderer/lib/updater')
    const { promptYtdlpUpdate } = await import('../../src/renderer/lib/ytdlpUpdater')
    render(<App />)
    await waitFor(() => expect(promptYtdlpUpdate).toHaveBeenCalled())
    expect(vi.mocked(checkForUpdates).mock.invocationCallOrder[0])
      .toBeLessThan(vi.mocked(promptYtdlpUpdate).mock.invocationCallOrder[0])
  })
```

- [ ] **Step 2: Run, verify failure**

Run: `npx vitest run tests/renderer/ytdlpUpdater.test.ts tests/renderer/App.test.tsx`
Expected: FAIL. The `ytdlpUpdater` module can't be resolved, and the App test fails because `promptYtdlpUpdate` is never called.

- [ ] **Step 3: Implement**

`src/renderer/lib/tauri-bridge.ts`, inside `bridge` after `getModelsDir`:

```ts
  checkYtdlpUpdate: () => invoke<void>('check_ytdlp_update'),
  installYtdlpUpdate: (version: string) => invoke<void>('install_ytdlp_update', { version }),
```

`src/renderer/lib/ytdlpUpdater.ts`:

```ts
import { ask, message } from '@tauri-apps/plugin-dialog'

type Ev = { type?: string; [k: string]: unknown }

function waitForEvent<T extends Ev>(type: string, send: () => Promise<void>, timeoutMs: number): Promise<T | null> {
  return new Promise((resolve, reject) => {
    let done = false
    const finish = (v: T | null) => {
      if (done) return
      done = true
      clearTimeout(timer)
      unsub()
      resolve(v)
    }
    const unsub = window.vid2scribe.onJobEvent((e: unknown) => {
      if ((e as Ev)?.type === type) finish(e as T)
    })
    const timer = setTimeout(() => finish(null), timeoutMs)
    send().catch(err => {
      if (done) return
      done = true
      clearTimeout(timer)
      unsub()
      reject(err)
    })
  })
}

export async function promptYtdlpUpdate(
  { checkTimeoutMs = 20_000, installTimeoutMs = 180_000 } = {},
): Promise<void> {
  try {
    const avail = await waitForEvent<{ type: string; latest: string }>(
      'ytdlp_update_available', () => window.vid2scribe.checkYtdlpUpdate(), checkTimeoutMs)
    if (!avail) return

    const yes = await ask(
      `A newer version of yt-dlp (${avail.latest}) is available. Video sites change often, and updating keeps downloads working. Update now?`,
      { title: 'yt-dlp Update Available', kind: 'info' },
    )
    if (!yes) return

    const result = await waitForEvent<{ type: string; ok: boolean; version: string; error: string }>(
      'ytdlp_update_result', () => window.vid2scribe.installYtdlpUpdate(avail.latest), installTimeoutMs)
    if (result?.ok) {
      await message(`yt-dlp updated to ${result.version}.`, { title: 'yt-dlp Updated', kind: 'info' })
    } else {
      await message(`yt-dlp update failed: ${result ? result.error : 'timed out'}`,
        { title: 'yt-dlp Update Failed', kind: 'error' })
    }
  } catch {
    // Silent: update prompts must never break app startup
  }
}
```

`src/renderer/components/App.tsx`: add `import { promptYtdlpUpdate } from '../lib/ytdlpUpdater'` and change the first `useEffect` body's `checkForUpdates()` line to:

```ts
    checkForUpdates().finally(() => promptYtdlpUpdate())
```

- [ ] **Step 4: Run, verify pass + gates**

Run: `npx vitest run --coverage 2>&1 | grep -E "Test Files|Tests|All files|ytdlpUpdater"` and `npx tsc --noEmit -p tsconfig.web.json --composite false`
Expected: all tests pass; statements >90%, branches >85%; tsc prints nothing

- [ ] **Step 5: Commit**

```bash
git add src/renderer/lib/tauri-bridge.ts src/renderer/lib/ytdlpUpdater.ts src/renderer/components/App.tsx tests/renderer/ytdlpUpdater.test.ts tests/renderer/App.test.tsx
git commit -m "feat(ui): prompt to update yt-dlp on launch"
```

---

### Task 6: End-to-end verification with the real frozen sidecar

**Files:** none (verification only). Delete `coverage/` from the project root if it exists (see CLAUDE.md pitfalls).

- [ ] **Step 1: All quality gates**

```bash
npx tsc --noEmit -p tsconfig.web.json --composite false
(cd src-tauri && cargo check 2>&1 | grep -E "^(warning|error)"; cargo test 2>&1 | grep "test result")
python3 -c "import ast; ast.parse(open('sidecar.py').read()); ast.parse(open('engine/notes_generator.py').read())"
npx vitest run --coverage 2>&1 | grep -E "Tests|All files"
.venv/bin/python -m pytest tests/engine/ -q --cov=engine --cov=sidecar 2>&1 | tail -3
rm -rf coverage
```

Expected: all green and coverage thresholds met.

- [ ] **Step 2: Rebuild the sidecar**

Run: `./scripts/bundle-sidecar.sh > /tmp/bundle.log 2>&1; echo $?`
Expected: `0`

- [ ] **Step 3: Real install against PyPI using the frozen binary**

Downgrade the target to force a "newer" install. Point at a temp `YTDLP_DIR` and run the updater inside the frozen sidecar over IPC:

```bash
T=$(mktemp -d /tmp/ytdlp-e2e.XXXX); B=$PWD/src-tauri/binaries
LATEST=$(curl -fsS https://pypi.org/pypi/yt-dlp/json | python3 -c 'import sys,json;print(json.load(sys.stdin)["info"]["version"])')
cd /tmp && printf '{"type":"install_ytdlp_update","version":"%s"}\n' "$LATEST" | \
  (cat; sleep 60) | YTDLP_DIR=$T $B/sidecar-aarch64-apple-darwin | grep ytdlp_update_result
cat $T/current; ls $T
YTDLP_DIR=$T $B/sidecar-aarch64-apple-darwin --yt-dlp --version
YTDLP_DIR=$T $B/sidecar-aarch64-apple-darwin --yt-dlp --no-update --no-js-runtimes \
  --js-runtimes "quickjs:$B/qjs-aarch64-apple-darwin" --simulate --print "%(title)s" \
  "https://www.youtube.com/watch?v=jNQXAC9IVRw"
```

Expected: `{"type": "ytdlp_update_result", "ok": true, ...}`; `current` names the version dir; `--version` prints the latest; the title `Me at the zoo` prints.

- [ ] **Step 4: Verify the override takes effect**

Edit `$T/$(cat $T/current)/yt_dlp/version.py` to `__version__ = '9999.1.1'` and run `YTDLP_DIR=$T $B/sidecar-aarch64-apple-darwin --yt-dlp --version`.
Expected: `9999.1.1`. This proves the override wins over the bundled copy. Then `rm -rf $T`.

- [ ] **Step 5: App smoke test**

Run `npm run build`, open `src-tauri/target/release/bundle/macos/Vid2Scribe.app`. With the bundled yt-dlp already latest, no prompt should appear. To see the prompt, write a fake older override:

```bash
A="$HOME/Library/Application Support/$(defaults read "$PWD/src-tauri/target/release/bundle/macos/Vid2Scribe.app/Contents/Info" CFBundleIdentifier)/yt-dlp"
mkdir -p "$A/2020.1.1/yt_dlp"
cp -R "$(.venv/bin/python -c 'import yt_dlp,os;print(os.path.dirname(yt_dlp.__file__))')/." "$A/2020.1.1/yt_dlp/"
sed -i '' "s/__version__ = '[^']*'/__version__ = '2020.01.01'/" "$A/2020.1.1/yt_dlp/version.py"
echo -n 2020.1.1 > "$A/current"
```

Relaunch the app. Expected: the "yt-dlp Update Available" dialog. OK → "yt-dlp updated to …". `"$A/current"` now names the latest version, and `2020.1.1` is kept as the previous version.
