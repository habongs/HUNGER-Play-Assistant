"""v0.6.0 OpenCV + NumPy screen recognition engine (selectable alongside legacy engine)."""

ENGINE_VERSION = "0.6.0"

try:
    import cv2  # noqa: F401
    import numpy  # noqa: F401
    HAS_OPENCV = True
except ImportError:
    HAS_OPENCV = False
