"""Download and cache the ResNet-34 slide classifier ONNX model."""
from __future__ import annotations

import subprocess
from pathlib import Path

_MODEL_URL = (
    "https://huggingface.co/HHousen/lecture2notes/resolve/main/"
    "Slide%20Classifier%20Median%20Weights/three-category/slide_classifier.onnx"
)
_CACHE_DIR = Path(__file__).parent / "_cache"
_MODEL_PATH = _CACHE_DIR / "slide_classifier.onnx"

_model_cache: dict = {}


def get_model_path() -> Path:
    """Return path to ONNX model, downloading if not cached."""
    if _MODEL_PATH.exists():
        return _MODEL_PATH
    _CACHE_DIR.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        ["curl", "-sSLf", _MODEL_URL, "-o", str(_MODEL_PATH)],
        check=True,
    )
    return _MODEL_PATH


def get_model():
    """Return loaded ONNX InferenceSession singleton."""
    key = str(_MODEL_PATH)
    if key in _model_cache:
        return _model_cache[key]
    from .inference import load_model
    model_path = get_model_path()
    model = load_model(str(model_path))
    _model_cache[key] = model
    return model
