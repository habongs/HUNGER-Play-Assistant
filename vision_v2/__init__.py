"""Experimental v0.6.0 computer-vision engine (OpenCV + NumPy).

Developed alongside the existing v0.5.x engine without deleting or altering
legacy user data or the 75-byte icon signature format.
"""

ENGINE_VERSION = "0.6.0-exp"

try:
    import cv2  # noqa: F401
    import numpy as np  # noqa: F401
    HAS_OPENCV = True
except ImportError:
    HAS_OPENCV = False

__all__ = ["ENGINE_VERSION", "HAS_OPENCV"]
