"""Tests for engine.pipeline.feature_store.FeatureStore."""

import numpy as np
import pytest

from engine.pipeline.feature_store import FeatureStore


@pytest.fixture
def work_dir(tmp_path):
    """Provide a temporary working directory for FeatureStore."""
    return tmp_path


class TestFeatureStore:
    def test_add_and_get(self, work_dir):
        """Adding features stores them as flattened float32 arrays."""
        store = FeatureStore(work_dir)
        feat = np.array([[1.0, 2.0], [3.0, 4.0]])  # 2x2 matrix
        store.add(0, feat)

        result = store.get(0)
        assert result is not None
        assert result.dtype == np.float32
        assert result.shape == (4,)  # flattened
        np.testing.assert_array_almost_equal(result, [1.0, 2.0, 3.0, 4.0])

    def test_get_missing_returns_none(self, work_dir):
        """Requesting an index that was never added returns None."""
        store = FeatureStore(work_dir)
        assert store.get(42) is None

    def test_save_and_load(self, work_dir):
        """Save persists to disk; a fresh instance can load the same data."""
        store = FeatureStore(work_dir)
        feat_0 = np.array([1.0, 2.0, 3.0])
        feat_5 = np.array([4.0, 5.0, 6.0])
        store.add(0, feat_0)
        store.add(5, feat_5)
        store.save()

        # Create a new instance pointing to the same directory and load
        store2 = FeatureStore(work_dir).load()
        np.testing.assert_array_almost_equal(store2.get(0), feat_0.astype(np.float32))
        np.testing.assert_array_almost_equal(store2.get(5), feat_5.astype(np.float32))

    def test_load_nonexistent_file(self, work_dir):
        """Loading when no file exists leaves the store empty and returns self."""
        store = FeatureStore(work_dir)
        result = store.load()

        assert result is store
        assert store.get(0) is None

    def test_delete_removes_file(self, work_dir):
        """Delete unlinks the .npz file and clears in-memory features."""
        store = FeatureStore(work_dir)
        store.add(0, np.array([1.0, 2.0]))
        store.save()
        assert store.path.exists()

        store.delete()
        assert not store.path.exists()
        assert store.get(0) is None

    def test_add_overwrites_existing(self, work_dir):
        """Adding the same index twice keeps only the latest value."""
        store = FeatureStore(work_dir)
        store.add(3, np.array([1.0, 1.0]))
        store.add(3, np.array([9.0, 9.0]))

        result = store.get(3)
        np.testing.assert_array_almost_equal(result, [9.0, 9.0])
