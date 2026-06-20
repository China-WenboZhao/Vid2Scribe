"""Download and cache the ResNet-34 slide classifier checkpoint."""
from __future__ import annotations

import subprocess
from pathlib import Path

_CHECKPOINT_URL = (
    "https://huggingface.co/HHousen/lecture2notes/resolve/main/"
    "Slide%20Classifier%20Median%20Weights/three-category/epoch%3D8.ckpt"
)
_CACHE_DIR = Path(__file__).parent / "_cache"
_CHECKPOINT_PATH = _CACHE_DIR / "three_category_epoch8.ckpt"

_model_cache: dict = {}


def get_checkpoint() -> Path:
    """Return path to checkpoint, downloading from HuggingFace if not cached."""
    if _CHECKPOINT_PATH.exists():
        return _CHECKPOINT_PATH
    _CACHE_DIR.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        ["curl", "-sSLf", _CHECKPOINT_URL, "-o", str(_CHECKPOINT_PATH)],
        check=True,
    )
    return _CHECKPOINT_PATH


def get_model():
    """Return loaded SlideClassifier singleton."""
    key = str(_CHECKPOINT_PATH)
    if key in _model_cache:
        return _model_cache[key]
    from .inference import load_model
    ckpt = get_checkpoint()
    model = load_model(str(ckpt))
    _model_cache[key] = model
    return model
