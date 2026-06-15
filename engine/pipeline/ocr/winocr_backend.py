"""Windows.Media.Ocr backend (Windows 10+ only, via ``winocr``).

The UWP API doesn't expose per-line confidence, so we fill ``confidence=1.0``
for every recognized line. The pipeline's confidence filter therefore
becomes a no-op on this backend, which is the correct behavior given
that we have no quality signal to discriminate on.
"""
from __future__ import annotations

from pathlib import Path

from .backend import OcrLine


class WinOcrBackend:
    name = "winocr"

    def __init__(self) -> None:
        import winocr  # noqa: F401
        from PIL import Image  # noqa: F401
        self._winocr = winocr

    def recognize(self, frame: Path) -> list[OcrLine]:
        from PIL import Image  # imported lazily; only on Windows path

        with Image.open(str(frame)) as img:
            img = img.convert("RGB")
            result = self._winocr.recognize_pil_sync(img, lang="en")

        # Newer versions of winocr return a dict-like; older return objects.
        # Normalize both to a plain text string. The UWP API returns no
        # per-line confidence, so we surface a single OcrLine with the
        # full text and confidence=1.0.
        text_blob = result.text if hasattr(result, "text") else result.get("text", "")
        if not text_blob:
            return []
        return [OcrLine(text=text_blob, confidence=1.0)]
