"""v2.2.0 Custom Lightweight SIMD screen recognition engine (Zero-OpenCV: NumPy + Pillow)."""

from core import vision_ops as cv2  # noqa: F401

ENGINE_VERSION = "0.6.1"
NATIVE_BACKEND_VERSION = "2.2.0"
VISION_BACKEND = cv2.BACKEND_NAME
HAS_VISION_ENGINE = bool(cv2.HAS_NATIVE_VISION)
# Backward-compatible capability flag used across UI/API/tests
HAS_OPENCV = HAS_VISION_ENGINE
