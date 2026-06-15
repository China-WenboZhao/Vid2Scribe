"""Tesseract OCR backend (cross-platform, via the ``tesseract`` CLI in TSV mode).

We use TSV mode because plain text mode discards per-word confidence. TSV
emits one row per word with ``conf`` (0..100) which we rescale to 0..1 to
match the protocol. Empirically (see ``ocr-comparison/``), conf >= 60
keeps almost all correct words while dropping ~half of misreads, so the
downstream confidence filter does real work on this backend.

PSM 11 ("sparse text") is used as the segmentation mode — lecture slides
are typically scattered text blocks rather than one uniform column. See
``ocr-comparison/`` for empirical PSM comparison data.
"""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

from .backend import OcrLine

# PSM 11 = sparse text, found across the slide layout. Languages cover
# EN + ZH + math.
_TESSERACT_PSM = "11"
_TESSERACT_LANGS = "eng+chi_sim+chi_tra+equ"


class TesseractBackend:
    name = "tesseract"

    def __init__(self) -> None:
        if shutil.which("tesseract") is None:
            raise RuntimeError("tesseract binary not found on PATH")

    def recognize(self, frame: Path) -> list[OcrLine]:
        proc = subprocess.run(
            ["tesseract", str(frame), "-",
             "--psm", _TESSERACT_PSM, "-l", _TESSERACT_LANGS, "tsv"],
            capture_output=True, check=False,  # tesseract stderr can have non-UTF-8
        )
        rows = proc.stdout.decode("utf-8", errors="replace").splitlines()
        if not rows:
            return []
        header = rows[0].split("\t")
        try:
            i_level = header.index("level")
            i_conf = header.index("conf")
            i_text = header.index("text")
        except ValueError:
            return []  # unexpected TSV header; fail safe to "no tokens"

        out: list[OcrLine] = []
        for line in rows[1:]:
            parts = line.split("\t")
            if len(parts) <= i_text:
                continue
            if parts[i_level] != "5":  # word-level only
                continue
            text = parts[i_text].strip()
            if not text:
                continue
            try:
                conf = float(parts[i_conf])
            except ValueError:
                continue
            # Rescale 0..100 → 0..1 to match the protocol.
            out.append(OcrLine(text=text, confidence=conf / 100.0))
        return out
