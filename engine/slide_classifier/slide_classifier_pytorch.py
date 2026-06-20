"""SlideClassifier — inference-only subset of lecture2notes SlideClassifier.

Stripped to the parts needed for load_from_checkpoint + forward pass.
Original: https://github.com/HHousen/lecture2notes (MIT License)
"""
import logging
import sys
from argparse import Namespace

import pytorch_lightning as pl
import torch
import torch.nn as nn
import torchvision.models as models

from .custom_nnmodules import AdaptiveConcatPool2d
from .slide_classifier_helpers import convert_relu_to_mish

logger = logging.getLogger(__name__)


class SlideClassifier(pl.LightningModule):

    def __init__(self, hparams):
        super().__init__()
        if not isinstance(hparams, Namespace):
            hparams = Namespace(**hparams)
        self.hparams_obj = hparams
        # pytorch-lightning >=1.0 uses self.save_hyperparameters(); older versions
        # expose hparams directly. Support both.
        try:
            self.save_hyperparameters(hparams)
        except Exception:
            self.hparams = hparams

        self.classification_model = None
        if hasattr(hparams, "num_classes") and hparams.num_classes is not None:
            self.classification_model = self.initialize_model(hparams.num_classes)
        self.hparams.input_size = self.get_input_size()

    def forward(self, *args, **kwargs):
        return self.classification_model(*args, **kwargs)

    def set_parameter_requires_grad(self, model):
        feature_extract = getattr(self.hparams, "feature_extract", None)
        if feature_extract and feature_extract != "none":
            for module in model.modules():
                for param in module.parameters():
                    if feature_extract == "advanced" and isinstance(module, nn.BatchNorm2d):
                        param.requires_grad = True
                    else:
                        param.requires_grad = False

    def initialize_model(self, num_classes):
        arch = self.hparams.arch
        pretrained = getattr(self.hparams, "pretrained", False)
        feature_extract = getattr(self.hparams, "feature_extract", None)
        relu_to_mish = getattr(self.hparams, "relu_to_mish", False)

        if arch.startswith("efficientnet"):
            try:
                from efficientnet_pytorch import EfficientNet
                from efficientnet_pytorch.utils import MemoryEfficientSwish
            except ImportError:
                raise ImportError("pip install efficientnet_pytorch  (required for efficientnet checkpoints)")
            model_ft = (EfficientNet.from_pretrained(arch, num_classes=num_classes)
                        if pretrained else
                        EfficientNet.from_name(arch, override_params={"num_classes": num_classes}))
            self.set_parameter_requires_grad(model_ft)
            num_ftrs = model_ft._fc.in_features
            bn_eps = model_ft._bn1.eps
            bn_mom = model_ft._bn1.momentum
            if feature_extract == "advanced":
                model_ft._avg_pooling = AdaptiveConcatPool2d(1)
                model_ft._fc = nn.Sequential(
                    nn.Flatten(),
                    nn.Linear(num_ftrs * 2, 512),
                    MemoryEfficientSwish(),
                    nn.BatchNorm1d(512, eps=bn_eps, momentum=bn_mom),
                    nn.Dropout(0.5),
                    nn.Linear(512, num_classes),
                )
            else:
                model_ft._fc = nn.Linear(num_ftrs, num_classes)

        elif arch.startswith("resnet"):
            model_ft = models.__dict__[arch](pretrained=pretrained)
            self.set_parameter_requires_grad(model_ft)
            num_ftrs = model_ft.fc.in_features
            if feature_extract == "advanced":
                model_ft = nn.Sequential(*list(model_ft.children())[:-2])
                head = nn.Sequential(
                    AdaptiveConcatPool2d(1),
                    nn.Flatten(),
                    nn.BatchNorm1d(1024),
                    nn.Dropout(0.25),
                    nn.Linear(1024, 512),
                    nn.ReLU(inplace=True),
                    nn.BatchNorm1d(512),
                    nn.Dropout(0.5),
                    nn.Linear(512, num_classes),
                )
                model_ft = nn.Sequential(model_ft, *head)
            else:
                model_ft.fc = nn.Linear(num_ftrs, num_classes)

        elif arch.startswith("alexnet"):
            model_ft = models.__dict__[arch](pretrained=pretrained)
            self.set_parameter_requires_grad(model_ft)
            num_ftrs = model_ft.classifier[6].in_features
            model_ft.classifier[6] = nn.Linear(num_ftrs, num_classes)

        elif arch.startswith("vgg"):
            model_ft = models.__dict__[arch](pretrained=pretrained)
            self.set_parameter_requires_grad(model_ft)
            num_ftrs = model_ft.classifier[6].in_features
            model_ft.classifier[6] = nn.Linear(num_ftrs, num_classes)

        elif arch.startswith("squeezenet"):
            model_ft = models.__dict__[arch](pretrained=pretrained)
            self.set_parameter_requires_grad(model_ft)
            model_ft.classifier[1] = nn.Conv2d(512, num_classes, kernel_size=(1, 1), stride=(1, 1))
            model_ft.num_classes = num_classes

        elif arch.startswith("densenet"):
            model_ft = models.__dict__[arch](pretrained=pretrained)
            self.set_parameter_requires_grad(model_ft)
            num_ftrs = model_ft.classifier.in_features
            model_ft.classifier = nn.Linear(num_ftrs, num_classes)

        elif arch.startswith("inception"):
            model_ft = models.__dict__[arch](pretrained=pretrained)
            self.set_parameter_requires_grad(model_ft)
            num_ftrs = model_ft.AuxLogits.fc.in_features
            model_ft.AuxLogits.fc = nn.Linear(num_ftrs, num_classes)
            num_ftrs = model_ft.fc.in_features
            model_ft.fc = nn.Linear(num_ftrs, num_classes)

        else:
            logger.critical("Invalid model name: %s", arch)
            sys.exit()

        if relu_to_mish:
            convert_relu_to_mish(model_ft)

        self.classification_model = model_ft
        self.hparams.num_classes = num_classes
        return model_ft

    def get_input_size(self):
        arch = self.hparams.arch
        if arch.startswith("efficientnet"):
            model_type = arch.split("-", 1)[-1]
            if model_type.startswith("b"):
                input_size = [224, 240, 260, 300, 380, 456, 528, 600, 672][int(model_type[-1])]
            else:
                input_size = 224
        elif arch.startswith("inception"):
            input_size = 299
        else:
            input_size = 224
        self.hparams.input_size = input_size
        return input_size
