"""Tests for engine/pipeline/stop_queue.py — thread-safe stop signal."""
from __future__ import annotations

from engine.pipeline.stop_queue import StopQueue


class TestStopQueue:
    def test_initial_not_set(self):
        """A new StopQueue should not be set."""
        sq = StopQueue()
        assert sq.is_set() is False

    def test_set_marks_as_set(self):
        """Calling set() marks the queue as set."""
        sq = StopQueue()
        sq.set()
        assert sq.is_set() is True

    def test_is_stop_with_none_returns_false(self):
        """Static is_stop(None) returns False (no stop requested)."""
        assert StopQueue.is_stop(None) is False

    def test_is_stop_with_unset_returns_false(self):
        """Static is_stop on unset queue returns False."""
        sq = StopQueue()
        assert StopQueue.is_stop(sq) is False

    def test_is_stop_with_set_returns_true(self):
        """Static is_stop on a set queue returns True."""
        sq = StopQueue()
        sq.set()
        assert StopQueue.is_stop(sq) is True

    def test_clear_resets(self):
        """clear() resets the stop signal so is_set() returns False again."""
        sq = StopQueue()
        sq.set()
        assert sq.is_set() is True
        sq.clear()
        assert sq.is_set() is False
        assert StopQueue.is_stop(sq) is False
