"""Load the ResNet-34 slide classifier ONNX model from app data directory."""
from __future__ import annotations

import os
from pathlib import Path

_model_cache: dict = {}


def _get_models_dir() -> Path:
    """Get the models directory from MODELS_DIR env var or default app data location."""
    env_dir = os.environ.get("MODELS_DIR", "")
    if env_dir:
        return Path(env_dir)
    # Fallback: _cache dir next to this file (dev mode)
    return Path(__file__).parent / "_cache"


def get_model_path() -> Path:
    """Return path to ONNX model. Expects it to already be downloaded by the app."""
    models_dir = _get_models_dir()
    model_path = models_dir / "slide_classifier.onnx"
    if model_path.exists():
        return model_path
    # Fallback to _cache for backward compatibility
    cache_path = Path(__file__).parent / "_cache" / "slide_classifier.onnx"
    if cache_path.exists():
        return cache_path
    raise FileNotFoundError(
        "Slide classifier model not found. Please run the app setup first."
    )


def get_model():
    """Return loaded ONNX InferenceSession singleton."""
    model_path = get_model_path()
    key = str(model_path)
    if key in _model_cache:
        return _model_cache[key]
    from .inference import load_model
    model = load_model(str(model_path))
    _model_cache[key] = model
    return model
