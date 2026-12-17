"""Pluggable screen-region capture backends for `SharedFrameBroker`.

Supports:
  - DXGICaptureBackend (`dxcam` Desktop Duplication when installed: ~1-3 ms GPU->CPU grab)
  - GDISrccopyCaptureBackend (built-in Win32 pure SRCCOPY BitBlt: 0 external deps,
    never captures WDA_EXCLUDEFROMCAPTURE overlays)
"""

from __future__ import annotations

import importlib.util
from typing import Any, Callable

from core.frame_broker import CaptureBackend


def detect_capture_backends() -> dict[str, Any]:
    has_dxcam = False
    try:
        has_dxcam = importlib.util.find_spec("dxcam") is not None
    except Exception:
        has_dxcam = False
    return {
        "primary": "dxgi_dxcam" if has_dxcam else "gdi_srccopy",
        "dxgi_dxcam": has_dxcam,
        "gdi_srccopy": True,
    }


class GDISrccopyCaptureBackend:
    """Zero-dependency Win32 pure SRCCOPY capture backend (excludes WDA_EXCLUDEFROMCAPTURE overlays)."""

    name = "gdi_srccopy"

    def __init__(self, capture_fn: Callable[[tuple[int, int, int, int]], Any | None] | None = None):
        self._capture_fn = capture_fn

    def capture(self, bounds: tuple[int, int, int, int]) -> Any | None:
        if self._capture_fn is not None:
            return self._capture_fn(bounds)
        from quest_auto_sync import capture_window_region_bgr_fast

        return capture_window_region_bgr_fast(bounds)


class DXGIDxcamCaptureBackend:
    """Optional high-speed DXGI Desktop Duplication backend via `dxcam` (falls back to GDI on multi-monitor edge)."""

    name = "dxgi_dxcam"

    def __init__(self, fallback: CaptureBackend | None = None):
        self._camera: Any = None
        self._failed_init = False
        self._fallback = fallback or GDISrccopyCaptureBackend()

    def _ensure_camera(self) -> Any | None:
        if self._failed_init:
            return None
        if self._camera is None:
            try:
                import dxcam  # type: ignore[import-not-found]

                self._camera = dxcam.create(output_color="BGR")
            except Exception:
                self._failed_init = True
                self._camera = None
        return self._camera

    def capture(self, bounds: tuple[int, int, int, int]) -> Any | None:
        x, y, w, h = bounds
        if w <= 0 or h <= 0:
            return None
        cam = self._ensure_camera()
        if cam is not None and x >= 0 and y >= 0:
            try:
                region = (int(x), int(y), int(x + w), int(y + h))
                frame = cam.grab(region=region)
                if frame is not None and getattr(frame, "size", 0) > 0:
                    return frame
            except Exception:
                pass
        return self._fallback.capture(bounds)


def create_best_capture_backend(
    *,
    prefer_dxgi: bool = True,
    gdi_fn: Callable[[tuple[int, int, int, int]], Any | None] | None = None,
) -> CaptureBackend:
    """Create the fastest safe CaptureBackend available on the current machine."""
    gdi = GDISrccopyCaptureBackend(capture_fn=gdi_fn)
    if prefer_dxgi and detect_capture_backends()["dxgi_dxcam"]:
        return DXGIDxcamCaptureBackend(fallback=gdi)
    return gdi
