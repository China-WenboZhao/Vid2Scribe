from torch import nn


def convert_relu_to_mish(model):
    """Replace ReLU activations with Mish. Not used by the default checkpoint (relu_to_mish=False)."""
    try:
        from mish import mish as Mish
    except ImportError:
        raise ImportError("pip install mish-cuda (only needed if relu_to_mish=True in checkpoint)")
    for child_name, child in model.named_children():
        if isinstance(child, nn.ReLU):
            setattr(model, child_name, Mish(inplace=True))
        else:
            convert_relu_to_mish(child)


def plot_confusion_matrix(*args, **kwargs):
    raise NotImplementedError("plot_confusion_matrix is a training utility and is not available at inference time")
