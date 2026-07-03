"""Tests for engine/pipeline/ocr/registry.py — backend selection and caching."""
from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest

from engine.pipeline.ocr.registry import get_backend, reset_for_testing, VALID_BACKENDS


class TestOcrRegistry:
    def setup_method(self):
        reset_for_testing()

    def teardown_method(self):
        reset_for_testing()

    def test_get_backend_auto_pick_first_available(self):
        """Auto-pick selects the first backend that doesn't raise on init."""
        mock_vision = MagicMock()
        mock_vision.name = "vision"

        mock_classes = {
            "vision": MagicMock(return_value=mock_vision),
            "winocr": MagicMock(side_effect=OSError("not windows")),
            "tesseract": MagicMock(side_effect=OSError("not installed")),
        }

        with patch("engine.pipeline.ocr.registry._BACKEND_CLASSES", mock_classes):
            result = get_backend()

        assert result is mock_vision
        mock_classes["vision"].assert_called_once()
        mock_classes["winocr"].assert_not_called()

    def test_get_backend_auto_pick_fallthrough(self):
        """Falls through to tesseract when vision and winocr fail."""
        mock_tesseract = MagicMock()
        mock_tesseract.name = "tesseract"

        mock_classes = {
            "vision": MagicMock(side_effect=OSError("not macOS")),
            "winocr": MagicMock(side_effect=OSError("not windows")),
            "tesseract": MagicMock(return_value=mock_tesseract),
        }

        with patch("engine.pipeline.ocr.registry._BACKEND_CLASSES", mock_classes):
            result = get_backend()

        assert result is mock_tesseract
        mock_classes["vision"].assert_called_once()
        mock_classes["winocr"].assert_called_once()
        mock_classes["tesseract"].assert_called_once()

    def test_get_backend_preferred_explicit(self):
        """Explicit preferred backend is used directly."""
        mock_winocr = MagicMock()
        mock_winocr.name = "winocr"

        mock_classes = {
            "vision": MagicMock(side_effect=OSError("should not be called")),
            "winocr": MagicMock(return_value=mock_winocr),
            "tesseract": MagicMock(side_effect=OSError("should not be called")),
        }

        with patch("engine.pipeline.ocr.registry._BACKEND_CLASSES", mock_classes):
            result = get_backend(preferred="winocr")

        assert result is mock_winocr
        mock_classes["vision"].assert_not_called()
        mock_classes["winocr"].assert_called_once()
        mock_classes["tesseract"].assert_not_called()

    def test_get_backend_preferred_invalid_raises(self):
        """Invalid preferred name raises ValueError."""
        with pytest.raises(ValueError, match="Invalid ocr_backend"):
            get_backend(preferred="nonexistent_backend")

    def test_get_backend_caches_result(self):
        """Second call returns cached backend without re-init."""
        mock_vision = MagicMock()
        mock_vision.name = "vision"
        constructor = MagicMock(return_value=mock_vision)

        mock_classes = {
            "vision": constructor,
            "winocr": MagicMock(side_effect=OSError),
            "tesseract": MagicMock(side_effect=OSError),
        }

        with patch("engine.pipeline.ocr.registry._BACKEND_CLASSES", mock_classes):
            first = get_backend()
            second = get_backend()

        assert first is second
        # Constructor only called once despite two get_backend calls
        constructor.assert_called_once()

    def test_get_backend_all_fail_raises(self):
        """RuntimeError when all backends fail to init."""
        mock_classes = {
            "vision": MagicMock(side_effect=OSError("no macOS")),
            "winocr": MagicMock(side_effect=OSError("no windows")),
            "tesseract": MagicMock(side_effect=FileNotFoundError("not on PATH")),
        }

        with patch("engine.pipeline.ocr.registry._BACKEND_CLASSES", mock_classes):
            with pytest.raises(RuntimeError, match="No OCR backend available"):
                get_backend()

    def test_get_backend_switch_after_init_raises(self):
        """Requesting different preferred after init raises RuntimeError."""
        mock_vision = MagicMock()
        mock_vision.name = "vision"

        mock_classes = {
            "vision": MagicMock(return_value=mock_vision),
            "winocr": MagicMock(side_effect=OSError),
            "tesseract": MagicMock(side_effect=OSError),
        }

        with patch("engine.pipeline.ocr.registry._BACKEND_CLASSES", mock_classes):
            get_backend(preferred="vision")

            with pytest.raises(RuntimeError, match="cannot switch"):
                get_backend(preferred="tesseract")
