"""Persistent store for per-frame CNN feature embeddings.

The ResNet-34 classifier produces a 512-dim embedding per kept frame. CNN-cosine
grouping needs these embeddings, but they only live in memory during a run. To
make preprocess resume side-effect-free, we persist them to disk (keyed by frame
index) so a resumed run reconstructs the exact same groups instead of grouping on
zero vectors.

Written atomically (tmp + rename). Deleted once grouping finishes — extract never
uses features, so they need not outlive the preprocess stage.
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Optional

_FILENAME = "_features.npz"


class FeatureStore:
    def __init__(self, work_dir: Path) -> None:
        self.path = work_dir / _FILENAME
        self._feats: dict[int, "object"] = {}

    def add(self, index: int, feat) -> None:
        """Record (a copy of) the embedding for a frame index."""
        import numpy as np
        self._feats[int(index)] = np.asarray(feat, dtype=np.float32).flatten().copy()

    def get(self, index: int):
        """Return the embedding for a frame index, or None if absent."""
        return self._feats.get(int(index))

    def load(self) -> "FeatureStore":
        """Load persisted embeddings from disk (no-op if the file is missing)."""
        import numpy as np
        if not self.path.exists():
            return self
        try:
            data = np.load(self.path)
            # Keys are stringified indices ("f0", "f5", ...) to keep npz happy.
            self._feats = {int(k[1:]): data[k] for k in data.files}
        except Exception:
            self._feats = {}
        return self

    def save(self) -> None:
        """Atomically persist all accumulated embeddings to disk."""
        import numpy as np
        tmp = self.path.with_suffix(".npz.tmp")
        arrays = {f"f{idx}": feat for idx, feat in self._feats.items()}
        with open(tmp, "wb") as fh:
            np.savez(fh, **arrays)
        os.replace(tmp, self.path)

    def delete(self) -> None:
        """Remove the persisted file if present (idempotent)."""
        self.path.unlink(missing_ok=True)
        self._feats = {}
