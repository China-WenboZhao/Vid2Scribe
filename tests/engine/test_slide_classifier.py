"""Comprehensive tests for the slide classifier inference and model modules."""

import os
import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

import numpy as np
import pytest
from PIL import Image

# ---------------------------------------------------------------------------
# inference.py tests
# ---------------------------------------------------------------------------


class TestTransformImage:
    """Tests for inference.transform_image."""

    def test_transform_image_shape(self):
        """A 300x200 RGB image should produce output shape (1, 3, 224, 224)."""
        from engine.slide_classifier.inference import transform_image

        image = Image.fromarray(
            np.random.randint(0, 255, (200, 300, 3), dtype=np.uint8)
        )
        result = transform_image(image)
        assert result.shape == (1, 3, 224, 224)
        assert result.dtype == np.float32

    def test_transform_image_normalization(self):
        """Normalized values should be in a reasonable range (not all zeros, abs < 3.5)."""
        from engine.slide_classifier.inference import transform_image

        image = Image.fromarray(
            np.random.randint(0, 255, (200, 300, 3), dtype=np.uint8)
        )
        result = transform_image(image)
        # After ImageNet normalization, values should generally be within [-3, 3]
        assert not np.allclose(result, 0.0)
        assert np.abs(result).max() < 3.5

    def test_transform_image_square_input(self):
        """A 224x224 image should still produce (1, 3, 224, 224) without error."""
        from engine.slide_classifier.inference import transform_image

        image = Image.fromarray(
            np.random.randint(0, 255, (224, 224, 3), dtype=np.uint8)
        )
        result = transform_image(image)
        assert result.shape == (1, 3, 224, 224)

    def test_transform_image_tall_input(self):
        """A tall image (100x800) should still produce (1, 3, 224, 224)."""
        from engine.slide_classifier.inference import transform_image

        image = Image.fromarray(
            np.random.randint(0, 255, (800, 100, 3), dtype=np.uint8)
        )
        result = transform_image(image)
        assert result.shape == (1, 3, 224, 224)


class TestGetPrediction:
    """Tests for inference.get_prediction with mocked ONNX runtime."""

    def _make_mock_model(self, logits, features=None):
        """Create a mock model that returns given logits and features."""
        mock_model = MagicMock()
        outputs = [np.array([logits], dtype=np.float32)]
        if features is not None:
            outputs.append(np.array([features], dtype=np.float32))
        else:
            outputs.append(np.array([[0.0] * 512], dtype=np.float32))
        mock_model.run.return_value = outputs
        return mock_model

    def test_get_prediction_slide(self):
        """When logits favor class index 2 ('slide'), class_name should be 'slide'."""
        from engine.slide_classifier.inference import get_prediction

        # logits: other=-1, presenter_slide=0, slide=5 (clearly highest)
        mock_model = self._make_mock_model(logits=[-1.0, 0.0, 5.0])
        image = Image.fromarray(
            np.random.randint(0, 255, (224, 224, 3), dtype=np.uint8)
        )

        class_name, class_idx, probs_dict, features = get_prediction(
            mock_model, image
        )

        assert class_name == "slide"
        assert class_idx == 2
        assert "slide" in probs_dict
        assert probs_dict["slide"] > probs_dict["other"]
        assert probs_dict["slide"] > probs_dict["presenter_slide"]
        assert features is not None

    def test_get_prediction_other(self):
        """When logits favor class index 0 ('other'), class_name should be 'other'."""
        from engine.slide_classifier.inference import get_prediction

        mock_model = self._make_mock_model(logits=[10.0, -1.0, -2.0])
        image = Image.fromarray(
            np.random.randint(0, 255, (224, 224, 3), dtype=np.uint8)
        )

        class_name, class_idx, probs_dict, _ = get_prediction(mock_model, image)

        assert class_name == "other"
        assert class_idx == 0

    def test_get_prediction_presenter_slide(self):
        """When logits favor index 1, class_name should be 'presenter_slide'."""
        from engine.slide_classifier.inference import get_prediction

        mock_model = self._make_mock_model(logits=[-2.0, 8.0, 1.0])
        image = Image.fromarray(
            np.random.randint(0, 255, (224, 224, 3), dtype=np.uint8)
        )

        class_name, class_idx, probs_dict, _ = get_prediction(mock_model, image)

        assert class_name == "presenter_slide"
        assert class_idx == 1

    def test_get_prediction_percent_mode(self):
        """When percent=True, probabilities should sum to approximately 100."""
        from engine.slide_classifier.inference import get_prediction

        mock_model = self._make_mock_model(logits=[1.0, 2.0, 3.0])
        image = Image.fromarray(
            np.random.randint(0, 255, (224, 224, 3), dtype=np.uint8)
        )

        _, _, probs_dict, _ = get_prediction(mock_model, image, percent=True)

        total = sum(probs_dict.values())
        assert abs(total - 100.0) < 0.01

    def test_get_prediction_no_percent(self):
        """When percent=False (default), probabilities should sum to approximately 1."""
        from engine.slide_classifier.inference import get_prediction

        mock_model = self._make_mock_model(logits=[1.0, 2.0, 3.0])
        image = Image.fromarray(
            np.random.randint(0, 255, (224, 224, 3), dtype=np.uint8)
        )

        _, _, probs_dict, _ = get_prediction(mock_model, image, percent=False)

        total = sum(probs_dict.values())
        assert abs(total - 1.0) < 0.001

    def test_get_prediction_no_features(self):
        """When extract_features=False, features should be None."""
        from engine.slide_classifier.inference import get_prediction

        mock_model = MagicMock()
        # Only return logits output (features output still in list but should be ignored)
        mock_model.run.return_value = [
            np.array([[1.0, 2.0, 3.0]], dtype=np.float32),
            np.array([[0.0] * 512], dtype=np.float32),
        ]
        image = Image.fromarray(
            np.random.randint(0, 255, (224, 224, 3), dtype=np.uint8)
        )

        _, _, _, features = get_prediction(
            mock_model, image, extract_features=False
        )

        assert features is None

    def test_get_prediction_probs_are_valid(self):
        """All probability values should be between 0 and 1 (or 0 and 100 for percent)."""
        from engine.slide_classifier.inference import get_prediction

        mock_model = self._make_mock_model(logits=[1.0, 2.0, 3.0])
        image = Image.fromarray(
            np.random.randint(0, 255, (224, 224, 3), dtype=np.uint8)
        )

        _, _, probs_dict, _ = get_prediction(mock_model, image, percent=False)

        for v in probs_dict.values():
            assert 0.0 <= v <= 1.0


# ---------------------------------------------------------------------------
# model.py tests
# ---------------------------------------------------------------------------


class TestGetModelPath:
    """Tests for model.get_model_path."""

    @pytest.fixture(autouse=True)
    def clear_model_cache(self):
        """Clear the model cache before each test."""
        from engine.slide_classifier import model

        model._model_cache.clear()
        yield
        model._model_cache.clear()

    def test_get_model_path_from_env(self, tmp_path):
        """When MODELS_DIR env var points to a dir with the .onnx file, return that path."""
        from engine.slide_classifier.model import get_model_path

        model_file = tmp_path / "slide_classifier.onnx"
        model_file.write_bytes(b"fake onnx model data")

        with patch.dict(os.environ, {"MODELS_DIR": str(tmp_path)}):
            result = get_model_path()

        assert result == model_file

    def test_get_model_path_env_dir_without_file_falls_back_to_cache(self, tmp_path):
        """When MODELS_DIR is set but file missing, fall back to _cache dir."""
        from engine.slide_classifier import model as model_module
        from engine.slide_classifier.model import get_model_path

        # Create a _cache directory next to model.py with the onnx file
        cache_dir = Path(model_module.__file__).parent / "_cache"
        cache_dir.mkdir(exist_ok=True)
        cache_file = cache_dir / "slide_classifier.onnx"
        created_cache = False
        if not cache_file.exists():
            cache_file.write_bytes(b"fake onnx")
            created_cache = True

        try:
            empty_dir = tmp_path / "empty"
            empty_dir.mkdir()
            with patch.dict(os.environ, {"MODELS_DIR": str(empty_dir)}):
                result = get_model_path()
            assert result == cache_file
        finally:
            if created_cache:
                cache_file.unlink()
                # Only remove dir if we created it and it's empty
                try:
                    cache_dir.rmdir()
                except OSError:
                    pass

    def test_get_model_path_missing_raises(self, tmp_path):
        """When no model file exists anywhere, raise FileNotFoundError."""
        from engine.slide_classifier.model import get_model_path

        empty_dir = tmp_path / "no_model_here"
        empty_dir.mkdir()

        with patch.dict(os.environ, {"MODELS_DIR": str(empty_dir)}):
            # Patch __file__ so _cache resolves to a non-existent location
            with patch(
                "engine.slide_classifier.model.__file__",
                str(tmp_path / "model.py"),
            ):
                with pytest.raises(FileNotFoundError, match="not found"):
                    get_model_path()

    def test_get_model_path_missing_no_env(self, tmp_path):
        """When MODELS_DIR not set and _cache doesn't have the file, raise FileNotFoundError."""
        from engine.slide_classifier.model import get_model_path

        with patch.dict(os.environ, {}, clear=False):
            # Remove MODELS_DIR if it exists
            os.environ.pop("MODELS_DIR", None)
            # Patch __file__ so _cache resolves to a non-existent location
            with patch(
                "engine.slide_classifier.model.__file__",
                str(tmp_path / "model.py"),
            ):
                with pytest.raises(FileNotFoundError):
                    get_model_path()


class TestGetModel:
    """Tests for model.get_model (caching behavior)."""

    @pytest.fixture(autouse=True)
    def clear_model_cache(self):
        """Clear the model cache before each test."""
        from engine.slide_classifier import model

        model._model_cache.clear()
        yield
        model._model_cache.clear()

    def test_get_model_caches(self, tmp_path):
        """Calling get_model twice should only invoke load_model once (caching)."""
        from engine.slide_classifier import model as model_module

        model_file = tmp_path / "slide_classifier.onnx"
        model_file.write_bytes(b"fake onnx")

        mock_session = MagicMock()

        with patch.dict(os.environ, {"MODELS_DIR": str(tmp_path)}):
            with patch(
                "engine.slide_classifier.inference.load_model",
                return_value=mock_session,
            ) as mock_load:
                first = model_module.get_model()
                second = model_module.get_model()

        assert first is second
        mock_load.assert_called_once()

    def test_get_model_returns_session(self, tmp_path):
        """get_model should return whatever load_model returns."""
        from engine.slide_classifier import model as model_module

        model_file = tmp_path / "slide_classifier.onnx"
        model_file.write_bytes(b"fake onnx")

        mock_session = MagicMock(name="FakeOnnxSession")

        with patch.dict(os.environ, {"MODELS_DIR": str(tmp_path)}):
            with patch(
                "engine.slide_classifier.inference.load_model",
                return_value=mock_session,
            ):
                result = model_module.get_model()

        assert result is mock_session


class TestLoadModel:
    """Tests for inference.load_model with mocked onnxruntime."""

    def test_load_model_calls_inference_session(self):
        """load_model should create an InferenceSession with CPUExecutionProvider."""
        with patch("engine.slide_classifier.inference.ort") as mock_ort:
            mock_session = MagicMock()
            mock_ort.InferenceSession.return_value = mock_session

            from engine.slide_classifier.inference import load_model

            result = load_model("/path/to/model.onnx")

            mock_ort.InferenceSession.assert_called_once_with(
                "/path/to/model.onnx", providers=["CPUExecutionProvider"]
            )
            assert result is mock_session
