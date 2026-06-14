"""Stub extractor for Plan 1. Emits fake stage events for UI development.
Plan 2 replaces this with real lazy_ocr integration.
"""
from __future__ import annotations
import time
from typing import Callable


STAGES = ["download", "preprocess", "extract"]


def run_extraction(
    job_id: str,
    url: str,
    on_stage: Callable[[str, str], None],
    stop_event=None,
) -> None:
    """Simulate the extraction pipeline with 1s delays per stage."""
    for stage in STAGES:
        if stop_event and stop_event.is_set():
            return
        on_stage(job_id, stage)
        time.sleep(1)  # stub: replaced by real work in Plan 2
