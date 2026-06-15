"""Apple Vision OCR backend (macOS only, via ``ocrmac``).

Apple Vision via the system framework is ANE-accelerated, has no model
download, and produces clean tokens on printed text. The only quirks
worth knowing:

- The ``score`` returned by Vision in ``accurate`` mode is essentially
  binary 1.0 — even on misreads. The downstream confidence filter is
  effectively a no-op on this backend; rely on upstream filters
  (NN classifier, CNN-feature dedup) to keep the token set clean.
- ``fast`` mode caps scores at 0.5, which would interact badly with our
  default 0.7 confidence floor. We always use ``accurate``.
"""
from __future__ import annotations

import subprocess
import tempfile
from pathlib import Path

from .backend import OcrLine

# Recognition mode for Apple Vision. "accurate" runs the larger model
# (~120 ms/frame on M-series); "fast" runs the smaller one (~50 ms).
# We use accurate because fast mode emits unstable misreads of the same
# pixels across consecutive frames (e.g. "ge5/im/jfoh" on one frame and
# "5qh/c/imhge5" on the next), which collapses text containment on
# visually identical frames and forces the cluster gates to compensate.
# Accurate OCR keeps text containment high on stable slides so the
# cluster logic stays simple.
_VISION_RECOGNITION_LEVEL = "accurate"


class VisionBackend:
    name = "vision"

    def __init__(self) -> None:
        from ocrmac import ocrmac as _ocrmac_module

        # Probe with a 1x1 pixel to surface PyObjC/Vision wiring errors
        # eagerly rather than mid-pipeline.
        with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as f:
            tmp = Path(f.name)
        try:
            subprocess.run(
                ["ffmpeg", "-loglevel", "error",
                 "-f", "lavfi", "-i", "color=c=white:s=1x1",
                 "-frames:v", "1", "-y", str(tmp)],
                check=True, capture_output=True, text=True,
            )
            _ocrmac_module.OCR(str(tmp), recognition_level=_VISION_RECOGNITION_LEVEL).recognize()
        finally:
            tmp.unlink(missing_ok=True)
        self._ocrmac = _ocrmac_module

    def recognize(self, frame: Path) -> list[OcrLine]:
        ann = self._ocrmac.OCR(str(frame), recognition_level=_VISION_RECOGNITION_LEVEL).recognize()
        return [OcrLine(text=text, confidence=float(score)) for text, score, _box in ann]
