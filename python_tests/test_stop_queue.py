import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent.parent))

from engine.pipeline.stop_queue import StopQueue


def test_initially_not_set():
    q = StopQueue()
    assert not q.is_set()


def test_set_makes_it_set():
    q = StopQueue()
    q.set()
    assert q.is_set()


def test_multiple_set_calls_are_idempotent():
    q = StopQueue()
    q.set()
    q.set()
    q.set()
    assert q.is_set()


def test_clear_resets():
    q = StopQueue()
    q.set()
    q.clear()
    assert not q.is_set()


def test_none_stop_queue_never_raises():
    assert StopQueue.is_stop(None) is False


def test_is_stop_returns_false_when_not_set():
    q = StopQueue()
    assert StopQueue.is_stop(q) is False


def test_is_stop_returns_true_when_set():
    q = StopQueue()
    q.set()
    assert StopQueue.is_stop(q) is True
