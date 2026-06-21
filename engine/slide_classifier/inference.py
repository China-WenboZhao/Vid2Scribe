"""Inference helpers for the lecture2notes ResNet-34 slide classifier.

Original: https://github.com/HHousen/lecture2notes (MIT License)
Stripped to inference-only functions.
"""
import threading

import torch
import torch.nn as nn
import torchvision.models as models
import torchvision.transforms as transforms

from .custom_nnmodules import AdaptiveConcatPool2d  # noqa: F401 — needed by checkpoint unpickling
from .slide_classifier_pytorch import SlideClassifier  # noqa: F401

_sm = torch.nn.Softmax(dim=1)
# The model singleton is shared across threads (one per concurrent job). The
# forward hook writes to a closure attribute (_copy.out) that would be
# overwritten by another thread's inference mid-call. Serialize all inference
# through a single lock so each hook read-back sees its own output.
_inference_lock = threading.Lock()


def load_model(model_path: str):
    """Load SlideClassifier from a pytorch-lightning checkpoint."""
    # pretrained=False skips downloading ImageNet weights that get immediately
    # overwritten by the checkpoint anyway — all final weights are in the .ckpt.
    model = SlideClassifier.load_from_checkpoint(model_path, weights_only=False, pretrained=False)
    model.eval()
    return model


def transform_image(image, input_size: int = 224):
    t = transforms.Compose([
        transforms.Resize(input_size),
        transforms.CenterCrop(input_size),
        transforms.ToTensor(),
        transforms.Normalize([0.485, 0.456, 0.406], [0.229, 0.224, 0.225]),
    ])
    return t(image).unsqueeze(0)


def get_prediction(model, image, percent: bool = False, extract_features: bool = True):
    """Run inference on a PIL image.

    Returns (class_name, class_idx, probs_dict, features_array).
    features_array is the 512-dim penultimate layer output (numpy array).
    """
    tensor = transform_image(image, model.hparams.input_size)

    with _inference_lock:
        if extract_features:
            def _copy(m, i, o):
                _copy.out = torch.clone(o.data).detach().cpu().squeeze()

            if model.hparams.arch.startswith("efficientnet"):
                hook = model.classification_model._avg_pooling.register_forward_hook(_copy)
            else:
                hook = model.classification_model[2].register_forward_hook(_copy)

        outputs = model.forward(tensor)

        if extract_features:
            hook.remove()
            extracted_features = _copy.out.numpy().copy()
        else:
            extracted_features = None

    _, y_hat = outputs.max(1)
    probs = _sm(outputs).cpu().detach().numpy().tolist()[0]
    if percent:
        probs = [p * 100 for p in probs]
    probs = dict(zip(model.hparams.classes, probs))
    class_name = model.hparams.classes[int(y_hat.item())]
    return class_name, int(y_hat.item()), probs, extracted_features
