"""OCR backend registry: name lookup + auto-pick chain.

Adding a new backend is a 3-step change:
  1. Create ``ocr/<name>.py`` with a class implementing the ``OcrBackend``
     protocol from ``backend.py``.
  2. Add the class to ``_BACKEND_CLASSES`` below.
  3. Optionally add the name to ``_AUTO_PICK_CHAIN`` if it should be
     selectable as a fallback.

The pipeline calls ``get_backend()`` once per process. The result is
cached, so subsequent calls are free. Backends may be expensive to
construct (model loads, binary probes); the lazy-init pattern keeps that
cost off the import path.
"""
from __future__ import annotations

import threading
from typing import Callable

from .backend import OcrBackend
from .tesseract import TesseractBackend
from .vision import VisionBackend
from .winocr_backend import WinOcrBackend


# Map of backend name → constructor. To plug in a new backend, add an
# entry here. The constructor MUST raise on init failure (missing
# binary, unsupported OS, missing python package) so the auto-pick
# chain can fall through.
_BACKEND_CLASSES: dict[str, Callable[[], OcrBackend]] = {
    "vision": VisionBackend,
    "winocr": WinOcrBackend,
    "tesseract": TesseractBackend,
}


# Auto-pick chain in priority order. Each backend is tried in turn; the
# first one that initializes successfully wins.
#
#   vision     → Apple Vision (macOS only, ANE-accelerated)
#   winocr     → Windows.Media.Ocr (Windows 10+ only)
#   tesseract  → cross-platform fallback. Requires the ``tesseract``
#                binary on PATH.
_AUTO_PICK_CHAIN: tuple[str, ...] = ("vision", "winocr", "tesseract")


VALID_BACKENDS: tuple[str, ...] = tuple(_BACKEND_CLASSES.keys())


_active: OcrBackend | None = None
_active_lock = threading.Lock()


def get_backend(preferred: str | None = None) -> OcrBackend:
    """Return the active OCR backend, initializing it on first call.

    With ``preferred=None`` (default) auto-picks the first backend from
    ``_AUTO_PICK_CHAIN`` whose constructor doesn't raise.

    With an explicit ``preferred`` (one of ``VALID_BACKENDS``), only that
    backend is tried — no fallback. If it fails to construct, the
    exception is re-raised wrapped in a RuntimeError.

    The choice is cached for the process. Re-calling with a different
    ``preferred`` after init raises.
    """
    global _active

    if preferred is not None and preferred not in _BACKEND_CLASSES:
        raise ValueError(
            f"Invalid ocr_backend {preferred!r}. "
            f"Must be one of {VALID_BACKENDS} or None for auto-pick."
        )

    if _active is not None:
        if preferred is not None and preferred != _active.name:
            raise RuntimeError(
                f"OCR backend already initialized as {_active.name!r}; "
                f"cannot switch to {preferred!r} mid-process."
            )
        return _active

    with _active_lock:
        # Re-check after taking the lock (another thread may have raced us).
        if _active is not None:
            return _active

        if preferred is not None:
            # Explicit choice — no fallback.
            try:
                _active = _BACKEND_CLASSES[preferred]()
            except Exception as e:  # noqa: BLE001
                raise RuntimeError(
                    f"Requested OCR backend {preferred!r} failed to initialize: {e}"
                ) from e
            return _active

        # Auto-pick.
        last_err: Exception | None = None
        for name in _AUTO_PICK_CHAIN:
            try:
                _active = _BACKEND_CLASSES[name]()
                return _active
            except Exception as e:  # noqa: BLE001
                last_err = e
                continue

        raise RuntimeError(
            "No OCR backend available. Install one of: "
            "`ocrmac` (macOS), `winocr` (Windows), or the `tesseract` binary "
            "(any platform; brew install tesseract / apt install tesseract-ocr)."
        ) from last_err


def reset_for_testing() -> None:
    """Drop the cached backend. ONLY for tests that need to swap backends
    within a single process."""
    global _active
    with _active_lock:
        _active = None
