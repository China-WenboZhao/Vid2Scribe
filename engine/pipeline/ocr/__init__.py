"""Pluggable OCR backends for the lazy_ocr extractor.

Public surface:
  - ``OcrLine`` — uniform shape for one recognized line.
  - ``OcrBackend`` — Protocol describing a backend.
  - ``get_backend(preferred=None)`` — singleton accessor.
  - ``VALID_BACKENDS`` — tuple of registered backend names.

The pipeline only ever imports from this package. Backend implementation
modules (``vision.py``, ``winocr_backend.py``, ``tesseract.py``) are
internal details.
"""
from .backend import OcrBackend, OcrLine
from .registry import VALID_BACKENDS, get_backend, reset_for_testing

__all__ = [
    "OcrBackend",
    "OcrLine",
    "VALID_BACKENDS",
    "get_backend",
    "reset_for_testing",
]
