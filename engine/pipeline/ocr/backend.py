"""OCR backend protocol and shared types.

The pipeline only ever depends on:
  - ``OcrLine`` — a uniform shape for one recognized line/word from any backend.
  - ``OcrBackend`` — a Protocol describing what a backend must implement.

Backends live in sibling modules (``vision.py``, ``winocr.py``, ``tesseract.py``)
and register with the registry. To add a new backend, create a new module that
defines a class with ``name: str`` and ``recognize(frame: Path) -> list[OcrLine]``,
then register it in ``registry.py``. No changes to the pipeline are required.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Protocol


@dataclass(frozen=True)
class OcrLine:
    """One recognized text line/word from any OCR backend.

    Backends that don't expose a ``confidence`` score for each line should
    fill ``1.0`` here. The downstream pipeline applies a configurable
    confidence floor; ``1.0`` means "no score available, treat as
    high-confidence" so the filter is a no-op for that backend instead
    of dropping every line.
    """

    text: str
    confidence: float


class OcrBackend(Protocol):
    """A pluggable OCR engine.

    The backend's only job is recognition + normalization to ``OcrLine``.
    Filtering, tokenization, and clustering are pipeline concerns and
    happen in ``extractor.py``; backends never see them.

    Implementation notes for new backends:

    - ``recognize`` must be safe to call from a ThreadPoolExecutor. Most
      OCR engines serialize internally, so concurrent calls just queue —
      that's fine.
    - Confidence is on a 0..1 scale. Backends with native scores in a
      different range (e.g. tesseract's 0..100) must rescale.
    - If the backend can't return a confidence, fill ``1.0``. The
      pipeline's confidence filter then becomes a no-op for that
      backend, which is the correct behavior.
    - Backend init failures (missing binary, missing python package,
      OS not supported) should raise from the constructor or from a
      lazy-init helper. The registry catches these to fall through the
      auto-pick chain.
    """

    name: str

    def recognize(self, frame: Path) -> list[OcrLine]:
        """Run OCR on ``frame`` and return one ``OcrLine`` per recognized line."""
        ...
