"""Game-agnostic Shared Frame & Layout Cache Bus (`SharedFrameBroker`).

Eliminates redundant screen captures and duplicate layout analyses when
hover recognition, full-slot overlay, auto stock sync, and sample collection
coexist on the same foreground game window.

Architecture guarantees:
  - Pluggable CaptureBackend protocol (default: pure SRCCOPY BitBlt; future WGC/DXGI drop-in)
  - Zero captures while paused or when hover OCR marks a short priority window
  - Fingerprint-gated layout cache: static frames return cached ScreenAnalysis in ~0 ms
  - Strictly read-only, non-combat, and zero disk writes
"""

from __future__ import annotations

from dataclasses import dataclass
import inspect
import threading
import time
from typing import Any, Callable, Protocol


def _fn_accepts_expected_hwnd(fn: Callable[..., Any]) -> bool:
    try:
        sig = inspect.signature(fn)
    except (TypeError, ValueError):
        return False
    for p in sig.parameters.values():
        if p.name == "expected_hwnd" or p.kind == inspect.Parameter.VAR_KEYWORD:
            return True
    return False


class CaptureBackend(Protocol):
    """Pluggable screen-region capture interface (GDI BitBlt, WGC, DXGI, or test mock)."""

    name: str

    def capture(self, bounds: tuple[int, int, int, int]) -> Any | None:
        ...


@dataclass(frozen=True)
class FrameSnapshot:
    hwnd: int
    bounds: tuple[int, int, int, int]
    bgr: Any
    fingerprint: bytes
    captured_at: float
    capture_ms: float
    backend_name: str
    from_cache: bool = False


@dataclass
class _CachedLayout:
    hwnd: int
    bounds: tuple[int, int, int, int]
    fingerprint: bytes
    engine_version: int
    analysis: Any
    analyzed_at: float


def compute_fast_fingerprint(bgr: Any) -> bytes:
    """Compute a compact area-averaged thumbnail fingerprint sensitive to single-slot changes."""
    if bgr is None:
        return b""
    if isinstance(bgr, (bytes, bytearray)):
        return bytes(bgr[:256])
    try:
        shape = getattr(bgr, "shape", None)
        if not shape or len(shape) < 2:
            return b""
        h, w = int(shape[0]), int(shape[1])
        if h <= 0 or w <= 0:
            return b""
        from core import vision_ops as cv2

        if getattr(cv2, "HAS_NATIVE_VISION", False) and h >= 18 and w >= 32:
            if h >= 144 and w >= 256:
                from quest_auto_sync import frame_thumbnail_u8

                thumb = frame_thumbnail_u8(bgr, size=(64, 36))
                small = cv2.resize(thumb, (32, 18), interpolation=cv2.INTER_AREA)
            else:
                small = cv2.resize(bgr, (32, 18), interpolation=cv2.INTER_AREA)
            return bytes((small // 4).astype("uint8").tobytes())
        step_y = max(1, h // 18)
        step_x = max(1, w // 32)
        sub = bgr[::step_y, ::step_x]
        if sub.ndim == 3:
            sub = sub[:18, :32, :]
        else:
            sub = sub[:18, :32]
        return bytes((sub // 4).astype("uint8").tobytes())
    except Exception:
        return b""


class FunctionCaptureBackend:
    """Wrap any plain capture callable ``fn(bounds) -> bgr`` as a CaptureBackend."""

    def __init__(self, fn: Callable[..., Any | None], name: str = "gdi_srccopy"):
        self._fn = fn
        self.name = name
        self._takes_hwnd = _fn_accepts_expected_hwnd(fn)

    def capture(self, bounds: tuple[int, int, int, int], *, expected_hwnd: int | None = None) -> Any | None:
        if self._takes_hwnd:
            return self._fn(bounds, expected_hwnd=expected_hwnd)
        return self._fn(bounds)


class SharedFrameBroker:
    """Thread-safe shared frame + layout cache bus for all vision consumers."""

    def __init__(
        self,
        backend: CaptureBackend | Callable[..., Any | None],
        *,
        ttl_sec: float = 0.25,
        fingerprint_fn: Callable[[Any], bytes] = compute_fast_fingerprint,
    ):
        self._backend: CaptureBackend = (
            backend if hasattr(backend, "capture") else FunctionCaptureBackend(backend)  # type: ignore[arg-type]
        )
        self._backend_takes_hwnd = _fn_accepts_expected_hwnd(self._backend.capture)
        self.ttl_sec = max(0.02, float(ttl_sec))
        self._fingerprint_fn = fingerprint_fn
        self._lock = threading.RLock()
        self._last_frame: FrameSnapshot | None = None
        self._last_layout: _CachedLayout | None = None
        self._hover_busy_until: float = 0.0
        # Telemetry counters for performance diagnostics
        self._captures: int = 0
        self._frame_cache_hits: int = 0
        self._layout_cache_hits: int = 0
        self._layout_runs: int = 0
        self._capture_ms_total: float = 0.0

    @property
    def backend_name(self) -> str:
        return getattr(self._backend, "name", "custom")

    def mark_hover_busy(self, duration_sec: float = 0.45) -> None:
        """Temporarily yield background scans while interactive hover OCR is active."""
        with self._lock:
            self._hover_busy_until = max(self._hover_busy_until, time.monotonic() + max(0.0, duration_sec))

    def clear_hover_busy(self) -> None:
        with self._lock:
            self._hover_busy_until = 0.0

    def is_hover_busy(self) -> bool:
        with self._lock:
            return time.monotonic() < self._hover_busy_until

    def invalidate(self) -> None:
        with self._lock:
            self._last_frame = None
            self._last_layout = None

    def get_frame(
        self,
        hwnd: int,
        bounds: tuple[int, int, int, int],
        *,
        max_age_sec: float | None = None,
        force_refresh: bool = False,
    ) -> FrameSnapshot | None:
        """Return a recent cached frame if fresh, otherwise perform ONE shared capture."""
        ttl = self.ttl_sec if max_age_sec is None else max(0.0, float(max_age_sec))
        now = time.monotonic()
        with self._lock:
            last = self._last_frame
            if (
                not force_refresh
                and last is not None
                and last.hwnd == hwnd
                and last.bounds == bounds
                and (now - last.captured_at) <= ttl
            ):
                self._frame_cache_hits += 1
                return FrameSnapshot(
                    hwnd=last.hwnd,
                    bounds=last.bounds,
                    bgr=last.bgr,
                    fingerprint=last.fingerprint,
                    captured_at=last.captured_at,
                    capture_ms=0.0,
                    backend_name=last.backend_name,
                    from_cache=True,
                )

            t0 = time.perf_counter()
            if self._backend_takes_hwnd:
                bgr = self._backend.capture(bounds, expected_hwnd=hwnd)  # type: ignore[call-arg]
            else:
                bgr = self._backend.capture(bounds)
            elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
            if bgr is None:
                return None
            fp = self._fingerprint_fn(bgr)
            snap = FrameSnapshot(
                hwnd=hwnd,
                bounds=bounds,
                bgr=bgr,
                fingerprint=fp,
                captured_at=time.monotonic(),
                capture_ms=elapsed_ms,
                backend_name=self.backend_name,
                from_cache=False,
            )
            self._last_frame = snap
            self._captures += 1
            self._capture_ms_total += elapsed_ms
            return snap

    def get_or_analyze_layout(
        self,
        snap: FrameSnapshot,
        analyze_fn: Callable[[Any], Any],
        *,
        engine_version: int = 0,
    ) -> tuple[Any, bool]:
        """Return ``(analysis, cache_hit)``, reusing cached layout when frame fingerprint is unchanged."""
        with self._lock:
            cached = self._last_layout
            if (
                cached is not None
                and cached.hwnd == snap.hwnd
                and cached.bounds == snap.bounds
                and cached.fingerprint == snap.fingerprint
                and cached.engine_version == engine_version
                and snap.fingerprint != b""
            ):
                self._layout_cache_hits += 1
                return cached.analysis, True

        analysis = analyze_fn(snap.bgr)
        with self._lock:
            self._layout_runs += 1
            self._last_layout = _CachedLayout(
                hwnd=snap.hwnd,
                bounds=snap.bounds,
                fingerprint=snap.fingerprint,
                engine_version=engine_version,
                analysis=analysis,
                analyzed_at=time.monotonic(),
            )
        return analysis, False

    def stats(self) -> dict[str, Any]:
        with self._lock:
            avg_ms = round(self._capture_ms_total / self._captures, 2) if self._captures else 0.0
            return {
                "backend": self.backend_name,
                "ttl_sec": self.ttl_sec,
                "captures": self._captures,
                "frame_cache_hits": self._frame_cache_hits,
                "layout_runs": self._layout_runs,
                "layout_cache_hits": self._layout_cache_hits,
                "avg_capture_ms": avg_ms,
                "hover_busy": time.monotonic() < self._hover_busy_until,
            }
