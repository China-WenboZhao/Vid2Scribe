"""Thread-safe stop signal with de-duplication for pause/resume."""
from __future__ import annotations
import threading
from typing import Optional


class StopQueue:
    """Set-once event. Multiple set() calls are idempotent. None-safe via is_stop()."""

    def __init__(self) -> None:
        self._event = threading.Event()

    def set(self) -> None:
        self._event.set()

    def clear(self) -> None:
        self._event.clear()

    def is_set(self) -> bool:
        return self._event.is_set()

    @staticmethod
    def is_stop(sq: Optional["StopQueue"]) -> bool:
        """Safe check: returns False when sq is None (no stop requested)."""
        return sq is not None and sq.is_set()
