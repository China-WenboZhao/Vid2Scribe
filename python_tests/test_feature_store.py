import sys
from pathlib import Path
import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))

from engine.pipeline.feature_store import FeatureStore


@pytest.fixture
def work_dir(tmp_path):
    return tmp_path


def test_add_get_roundtrip_in_memory(work_dir):
    store = FeatureStore(work_dir)
    feat = np.arange(512, dtype=np.float32)
    store.add(3, feat)
    np.testing.assert_array_equal(store.get(3), feat)


def test_get_missing_returns_none(work_dir):
    store = FeatureStore(work_dir)
    assert store.get(99) is None


def test_save_and_reload_roundtrip(work_dir):
    store = FeatureStore(work_dir)
    feat0 = np.ones(512, dtype=np.float32)
    feat5 = np.full(512, 0.5, dtype=np.float32)
    store.add(0, feat0)
    store.add(5, feat5)
    store.save()

    reloaded = FeatureStore(work_dir).load()
    np.testing.assert_array_equal(reloaded.get(0), feat0)
    np.testing.assert_array_equal(reloaded.get(5), feat5)
    assert reloaded.get(1) is None


def test_load_when_missing_is_empty(work_dir):
    store = FeatureStore(work_dir).load()
    assert store.get(0) is None


def test_delete_removes_file(work_dir):
    store = FeatureStore(work_dir)
    store.add(0, np.zeros(512, dtype=np.float32))
    store.save()
    assert store.path.exists()
    store.delete()
    assert not store.path.exists()


def test_delete_is_idempotent(work_dir):
    store = FeatureStore(work_dir)
    store.delete()  # no file yet — should not raise
    store.delete()


def test_save_overwrites_with_accumulated_state(work_dir):
    store = FeatureStore(work_dir)
    store.add(0, np.ones(512, dtype=np.float32))
    store.save()
    store.add(1, np.full(512, 2.0, dtype=np.float32))
    store.save()

    reloaded = FeatureStore(work_dir).load()
    np.testing.assert_array_equal(reloaded.get(0), np.ones(512, dtype=np.float32))
    np.testing.assert_array_equal(reloaded.get(1), np.full(512, 2.0, dtype=np.float32))
