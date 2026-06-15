"""Vid2Scribe pipeline: forked and instrumented lazy_ocr algorithm.

Stages:
  download   → yt-dlp fetch
  preprocess → ffprobe + sample + classify + CNN-cosine group
  extract    → OCR+pHash + merge + keyframe emit
"""
from .checkpoint import PipelineCheckpoint, load_checkpoint, save_checkpoint
from .stop_queue import StopQueue

__all__ = ["PipelineCheckpoint", "load_checkpoint", "save_checkpoint", "StopQueue"]
