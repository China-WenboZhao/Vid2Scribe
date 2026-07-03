"""Inference for the ResNet-34 slide classifier using ONNX Runtime.

Replaces the original PyTorch-based inference with a lightweight ONNX Runtime
backend. Same public API: get_prediction() returns (class_name, class_idx, probs, features).
"""
import threading

import numpy as np
import onnxruntime as ort
from PIL import Image

CLASSES = ["other", "presenter_slide", "slide"]
INPUT_SIZE = 224
_IMAGENET_MEAN = np.array([0.485, 0.456, 0.406], dtype=np.float32)
_IMAGENET_STD = np.array([0.229, 0.224, 0.225], dtype=np.float32)

_inference_lock = threading.Lock()


def load_model(model_path: str) -> ort.InferenceSession:
    """Load the ONNX slide classifier model."""
    return ort.InferenceSession(model_path, providers=["CPUExecutionProvider"])


def transform_image(image: Image.Image, input_size: int = INPUT_SIZE) -> np.ndarray:
    """Preprocess a PIL image to model input tensor (1, 3, 224, 224)."""
    # Resize shortest side to input_size, then center crop
    w, h = image.size
    scale = input_size / min(w, h)
    new_w, new_h = int(w * scale), int(h * scale)
    image = image.resize((new_w, new_h), Image.BILINEAR)

    # Center crop
    left = (new_w - input_size) // 2
    top = (new_h - input_size) // 2
    image = image.crop((left, top, left + input_size, top + input_size))

    # To float32 array, normalize
    arr = np.asarray(image, dtype=np.float32) / 255.0
    arr = (arr - _IMAGENET_MEAN) / _IMAGENET_STD
    # HWC -> CHW, add batch dim
    arr = arr.transpose(2, 0, 1)[np.newaxis, ...]
    return arr


def get_prediction(
    model: ort.InferenceSession,
    image: Image.Image,
    percent: bool = False,
    extract_features: bool = True,
):
    """Run inference on a PIL image.

    Returns (class_name, class_idx, probs_dict, features_array).
    features_array is the 1024-dim penultimate layer output (numpy array).
    """
    tensor = transform_image(image, INPUT_SIZE)

    with _inference_lock:
        outputs = model.run(None, {"image": tensor})

    logits = outputs[0][0]  # (3,)
    features = outputs[1][0] if extract_features else None  # (1024,)

    # Softmax
    exp = np.exp(logits - logits.max())
    probs = exp / exp.sum()

    if percent:
        probs = probs * 100.0

    class_idx = int(np.argmax(logits))
    class_name = CLASSES[class_idx]
    probs_dict = dict(zip(CLASSES, probs.tolist()))

    return class_name, class_idx, probs_dict, features
