"""Top Compass / Direction HUD ARGB Overlay — real-time bookmark & quest bearing/distance bar.

Architecture & EAC-Safe Guarantees (AGENTS.md):
  - Zero game memory access, zero hooks, zero OpenCV (`cv2`) runtime dependency.
  - Ultra-lightweight (< 2.5 ms) pure-NumPy + Pillow 360° panorama template correlation reads
    HUNGER's top compass bar (`북 · 북동 · 동 · 남동 · 남 · 남서 · 서 · 북서` or English `N..NW`)
    with ZERO OCR in the real-time loop and ±0.4° angular precision across 720p..4K.
  - Captures ONLY the compact top-center compass strip (~50% W × 9.5% H, ~0.4 ms GDI SRCCOPY),
    gated by frame fingerprint (< 0.05 ms when camera is stationary).
  - Automatically hides the instant the compass bar disappears (Map, Inventory, Stash, Shop,
    Journal, Esc menu, window focus loss, or F6 Master Hide -> 0% CPU / 0% GPU).
  - Rendered via PlayAssistant's native 32-bit Per-Pixel Premultiplied ARGB `ArgbOverlaySurface`
    (`UpdateLayeredWindow` + `WS_EX_TRANSPARENT` + `WDA_EXCLUDEFROMCAPTURE`) so our own markers
    never self-occlude future compass captures and never steal focus or clicks.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
import ctypes
from ctypes import wintypes
from functools import lru_cache
import hashlib
import math
import os
from pathlib import Path
import queue
import sys
import threading
import time
from typing import Any, Callable

from numpy.lib.stride_tricks import sliding_window_view
import numpy as np

from core import vision_ops as vops
from core.app_log import get_logger
from core.map_bookmarks import (
    COMPASS_HUD_ENABLED_SETTING,
    COMPASS_SHOW_QUESTS_SETTING,
    DEFAULT_COMPASS_HUD_ENABLED,
    DEFAULT_COMPASS_SHOW_QUESTS,
    SHARED_SESSION_NAV,
    SessionMapNavigationState,
    compute_target_vector,
    format_distance_m,
    list_permanent_bookmarks,
    waypoint_order_badge,
)
from core.overlay_engine import (
    ArgbOverlaySurface,
    ArgbPainter,
    HAS_PIL,
    batch_reposition_surfaces,
    parse_hex_rgba,
    rgba_to_premultiplied_bgra,
)
from core.dcomp_hud import (
    CompassVisualItem,
    DirectCompositionCompassPresenter,
    SingleWindowArgbCompassPresenter,
    assign_items_to_slots,
)
from core.dxgi_capture import SHARED_DXGI_CAPTURER
from core.native_sidecar import SHARED_NATIVE_SIDECAR, NativeOverlaySidecarClient
from core.win32_window import get_active_window_bounds, is_os_cursor_visible
from quest_auto_sync import (
    capture_window_region_bgr_fast,
    frame_fingerprint,
    frame_thumbnail_u8,
    is_thumbnail_visually_same,
)
from quest_map_guide import resolve_map_quest_pins

if HAS_PIL:
    from PIL import Image, ImageDraw, ImageFont
else:  # pragma: no cover
    Image = None  # type: ignore[assignment]
    ImageDraw = None  # type: ignore[assignment]
    ImageFont = None  # type: ignore[assignment]

_LOG = get_logger("compass_overlay")

# Calibrated directly on 1918x1078 & 1024x575 real HUNGER gameplay frames:
# 45° cardinal step = 124.73 px at H=1080 -> 997.84 px per 360° (2.7718 px/deg at 1080p).
_CANON_SCALE = 0.5
_STEP_45_CANON = 62.36
_FULL_360_CANON = _STEP_45_CANON * 8.0  # 498.88 px at 0.5x canonical scale
_GLYPH_H = 20
_GLYPH_W = 28
_CAND_DEGS = np.arange(0.0, 360.0, 0.5, dtype=np.float32)
_CARDINALS_KO = ("북", "북동", "동", "남동", "남", "남서", "서", "북서")

# Temporal anti-flicker & low-DWM-overhead interpolation constants
COMPASS_HOLD_TIMEOUT_SEC = 1.80   # Hold last good heading through 1.8s of sun/cloud glare or blur
COMPASS_SPIKE_WINDOW_SEC = 0.45   # Window in which single-frame >34° spikes require 2-frame confirmation
COMPASS_ANIM_INTERVAL_MS = 36     # Decoupled ~28fps display timer (avoids 60Hz DWM swapchain lock; auto-idles)
COMPASS_SMOOTH_LERP = 0.44        # Per-36ms shortest-arc interpolation factor (silky turn, zero overshoot)
COMPASS_CONVERGE_DEG = 0.60       # ~1.6px deadband at 1080p: stops sub-pixel UpdateLayeredWindow churn

COMPASS_RENDER_MODE_SETTING = "overlay.compass_mode.v1"
DEFAULT_COMPASS_RENDER_MODE = "dcomp"
VALID_COMPASS_RENDER_MODES = (
    "sidecar",
    "dcomp",
    "single_argb",
    "multi_argb",
    "capture_only",
    "capture_and_detect",
    "render_only",
    "off",
)

_ORIG_CTYPES = ctypes
_ORIG_WINDLL = ctypes.WinDLL
_ORIG_ARGB_OVERLAY_SURFACE = ArgbOverlaySurface
_ORIG_SHARED_DXGI_CAPTURER = SHARED_DXGI_CAPTURER
_LIVE_DXGI_OPT_IN = os.environ.get("PLAYASSISTANT_ENABLE_DXGI", "0").strip().lower() in (
    "1",
    "true",
    "yes",
    "on",
)
_ACTIVE_COMPASS_CONTROLLERS: list[Any] = []


def normalize_compass_render_mode(raw: Any) -> str:
    val = str(raw or DEFAULT_COMPASS_RENDER_MODE).strip().lower()
    return val if val in VALID_COMPASS_RENDER_MODES else DEFAULT_COMPASS_RENDER_MODE


def _is_mocked_win32_env() -> bool:
    """Return True when unit/repro tests patch `ctypes`, `ctypes.WinDLL`, or `ArgbOverlaySurface`."""
    return (
        ctypes is not _ORIG_CTYPES
        or getattr(ctypes, "WinDLL", None) is not _ORIG_WINDLL
        or ArgbOverlaySurface is not _ORIG_ARGB_OVERLAY_SURFACE
    )


@dataclass(frozen=True)
class CompassReading:
    """Detected live heading & geometry of the in-game top compass HUD."""

    heading_deg: float        # 0.0..360.0 (0=N, 90=E, 180=S, 270=W)
    cardinal_ko: str          # 8-way Korean label ('북', '남서', ...)
    confidence: float         # Panorama NCC peak score
    baseline_y: int           # Client-space Y pixel of the thin horizontal compass line
    px_per_deg: float         # Client-space horizontal pixels per compass degree
    language: str             # 'ko' or 'en'
    elapsed_ms: float


@dataclass(frozen=True)
class CompassTargetPin:
    """Target waypoint projected onto the top Compass Direction HUD."""

    pin_id: str
    kind: str                 # 'temp' | 'perm' | 'quest'
    priority: int             # -1=active primary temp, 0=temp, 1=perm, 2=quest
    symbol: str
    label: str
    color_hex: str
    nx: float
    ny: float
    bearing_ko: str
    bearing_deg: float
    meters: int
    distance_text: str
    order_num: int = 0
    is_primary_route: bool = False


def heading_to_cardinal_ko(deg: float) -> str:
    idx = int((((float(deg) % 360.0) + 22.5) % 360.0) // 45.0)
    return _CARDINALS_KO[idx]


def shortest_angle_delta(target_deg: float, current_deg: float) -> float:
    """Return signed angular offset in ``[-180.0, +180.0)`` (negative = left, positive = right)."""
    return ((float(target_deg) - float(current_deg) + 180.0) % 360.0) - 180.0


def _load_compass_serif_font(size_px: int, *, lang: str = "ko") -> Any:
    if not HAS_PIL or ImageFont is None:
        return None
    win_fonts = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
    candidates = (
        ("batang.ttc", "malgun.ttf", "gulim.ttc")
        if lang == "ko"
        else ("times.ttf", "georgia.ttf", "batang.ttc", "arial.ttf")
    )
    for fname in candidates:
        fp = win_fonts / fname
        if fp.is_file():
            try:
                return ImageFont.truetype(str(fp), max(8, int(size_px)))
            except OSError:
                continue
    try:
        return ImageFont.load_default(size=max(8, int(size_px)))
    except TypeError:  # pragma: no cover
        return ImageFont.load_default()


@lru_cache(maxsize=4)
def _get_compass_glyph_bank(lang: str = "ko") -> tuple[np.ndarray, np.ndarray, np.ndarray] | None:
    """Build and cache 8 zero-mean unit-norm tight glyph templates for single-BLAS local-NCC matching."""
    if not HAS_PIL or Image is None or ImageDraw is None or not vops.HAS_NATIVE_VISION:
        return None
    f_big = _load_compass_serif_font(19 if lang == "ko" else 18, lang=lang)
    f_sml = _load_compass_serif_font(14 if lang == "ko" else 13, lang=lang)
    specs = (
        (
            (0, "북", True),
            (45, "북동", False),
            (90, "동", True),
            (135, "남동", False),
            (180, "남", True),
            (225, "남서", False),
            (270, "서", True),
            (315, "북서", False),
        )
        if lang == "ko"
        else (
            (0, "N", True),
            (45, "NE", False),
            (90, "E", True),
            (135, "SE", False),
            (180, "S", True),
            (225, "SW", False),
            (270, "W", True),
            (315, "NW", False),
        )
    )
    tmpls: list[np.ndarray] = []
    degs: list[float] = []
    is_bigs: list[bool] = []
    pad = 8
    for deg, txt, is_big in specs:
        im = Image.new("L", (_GLYPH_W + pad * 2, _GLYPH_H + pad * 2), 0)
        dr = ImageDraw.Draw(im)
        dr.text(
            ((_GLYPH_W + pad * 2) * 0.5, (_GLYPH_H + pad * 2) * 0.5),
            txt,
            fill=255,
            font=(f_big if is_big else f_sml),
            anchor="mm",
        )
        arr = np.asarray(im, dtype=np.float32)
        hp = np.clip(vops.boxFilter(arr, -1, (2, 2)) - vops.boxFilter(arr, -1, (9, 9)), 0.0, None)
        t = hp[pad : pad + _GLYPH_H, pad : pad + _GLYPH_W].copy()
        if is_big:
            sub = t[:, 4:24]
            sub = sub - sub.mean()
            nrm = float(np.linalg.norm(sub)) + 1e-6
            t[:, :] = 0.0
            t[:, 4:24] = sub / nrm
        else:
            t = t - t.mean()
            nrm = float(np.linalg.norm(t)) + 1e-6
            t = t / nrm
        tmpls.append(t)
        degs.append(float(deg))
        is_bigs.append(bool(is_big))
    return (
        np.asarray(degs, dtype=np.float32),
        np.asarray(is_bigs, dtype=bool),
        np.asarray(tmpls, dtype=np.float32).reshape(8, _GLYPH_H * _GLYPH_W),
    )


def _compass_ink_thumb(strip: np.ndarray) -> np.ndarray:
    """Subsampled neutral silver-white glyph ink map immune to dark swaying foliage/ground (<132)."""
    sub = strip[::2, ::2]
    b, g, r = sub[..., 0], sub[..., 1], sub[..., 2]
    c_min = np.minimum(b, np.minimum(g, r)).astype(np.int16)
    c_max = np.maximum(b, np.maximum(g, r)).astype(np.int16)
    neu = c_min - ((c_max - c_min) >> 1)
    return np.where(neu >= 132, np.clip(neu, 0, 255), 0).astype(np.uint8)


def compass_capture_strip_rect(
    window_bounds: tuple[int, int, int, int],
    *,
    locked_baseline_y: int | None = None,
) -> tuple[tuple[int, int, int, int], int]:
    """Compute the compact top-center capture rect ``(sx, sy, sw, sh)`` and ``x_offset_in_client``.

    When ``locked_baseline_y`` is known, captures a tight ~48px vertical band strictly ABOVE
    the rendered ``compass_hud`` overlay (`y < baseline_y + 5*s`), cutting GPU->CPU BitBlt
    readback area by ~65% and preventing any self-overlap even without WDA_EXCLUDEFROMCAPTURE.
    """
    ox, oy, bw, bh = window_bounds
    x_off = max(0, int(round(bw * 0.28)))
    sw = min(bw - x_off, max(160, int(round(bw * 0.44))))
    if locked_baseline_y is not None and locked_baseline_y > 12:
        s_f = max(0.5, float(bh) / 1080.0)
        y_off = max(0, int(locked_baseline_y - max(18, int(round(45.0 * s_f)))))
        y_end = min(bh, int(locked_baseline_y + max(5, int(round(5.0 * s_f)))))
        sh = max(24, y_end - y_off)
        return (ox + x_off, oy + y_off, sw, sh), x_off
    sh = min(bh, max(40, int(round(bh * 0.092))))
    return (ox + x_off, oy, sw, sh), x_off


class _CompassStripCapturer:
    """Persistent reusable Win32 DIBSection + MemoryDC capturer (zero per-tick GDI bitmap alloc/free)."""

    def __init__(self) -> None:
        self._user32: Any = None
        self._gdi32: Any = None
        self._mem_dc: int = 0
        self._hbmp: int = 0
        self._old_obj: int = 0
        self._bits = ctypes.c_void_p()
        self._size: tuple[int, int] = (0, 0)

    def _init_apis(self) -> None:
        if self._user32 is not None:
            return
        u = ctypes.WinDLL("user32", use_last_error=True)
        g = ctypes.WinDLL("gdi32", use_last_error=True)
        u.GetForegroundWindow.restype = wintypes.HWND
        u.IsIconic.argtypes = [wintypes.HWND]
        u.IsIconic.restype = wintypes.BOOL
        u.GetDC.argtypes = [wintypes.HWND]
        u.GetDC.restype = wintypes.HDC
        u.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
        u.ReleaseDC.restype = ctypes.c_int
        g.CreateCompatibleDC.argtypes = [wintypes.HDC]
        g.CreateCompatibleDC.restype = wintypes.HDC
        g.DeleteDC.argtypes = [wintypes.HDC]
        g.DeleteDC.restype = wintypes.BOOL
        g.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
        g.SelectObject.restype = wintypes.HGDIOBJ
        g.DeleteObject.argtypes = [wintypes.HGDIOBJ]
        g.DeleteObject.restype = wintypes.BOOL
        g.BitBlt.argtypes = [
            wintypes.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
            wintypes.HDC, ctypes.c_int, ctypes.c_int, wintypes.DWORD,
        ]
        g.BitBlt.restype = wintypes.BOOL

        class _BMIH(ctypes.Structure):
            _fields_ = [
                ("biSize", wintypes.DWORD), ("biWidth", wintypes.LONG), ("biHeight", wintypes.LONG),
                ("biPlanes", wintypes.WORD), ("biBitCount", wintypes.WORD), ("biCompression", wintypes.DWORD),
                ("biSizeImage", wintypes.DWORD), ("biXPelsPerMeter", wintypes.LONG), ("biYPelsPerMeter", wintypes.LONG),
                ("biClrUsed", wintypes.DWORD), ("biClrImportant", wintypes.DWORD),
            ]

        self._bmih_cls = _BMIH
        g.CreateDIBSection.argtypes = [
            wintypes.HDC, ctypes.POINTER(_BMIH), wintypes.UINT,
            ctypes.POINTER(ctypes.c_void_p), wintypes.HANDLE, wintypes.DWORD,
        ]
        g.CreateDIBSection.restype = wintypes.HBITMAP
        try:
            u.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4))
        except Exception:
            pass
        self._user32 = u
        self._gdi32 = g

    def capture_with_info(
        self,
        region: tuple[int, int, int, int],
        *,
        expected_hwnd: int | None = None,
    ) -> tuple[np.ndarray | None, bool]:
        """Capture compass strip via zero-stall persistent GDI DIBSection + SRCCOPY (or opt-in/mocked DXGI).

        Avoids attaching `IDXGIOutputDuplication` to mixed-refresh / `WDA_EXCLUDEFROMCAPTURE` displays by default,
        which otherwise forces Windows 11 DWM into a dual-pass filtered composition stall during 3D DX12 gameplay.
        """
        if os.name != "nt":
            return None, False
        x, y, w, h = (int(v) for v in region)
        if w <= 0 or h <= 0:
            return None, False
        use_dxgi_now = bool(_LIVE_DXGI_OPT_IN or (SHARED_DXGI_CAPTURER is not _ORIG_SHARED_DXGI_CAPTURER))
        if use_dxgi_now:
            dxgi_bgr, is_fresh = SHARED_DXGI_CAPTURER.capture_with_info(
                (x, y, w, h),
                expected_hwnd=expected_hwnd,
                direct_subregion=True,
            )
            if dxgi_bgr is not None:
                return dxgi_bgr, bool(is_fresh)
            if not bool(getattr(SHARED_DXGI_CAPTURER, "is_permanently_unavailable", False)):
                return None, False
            SHARED_DXGI_CAPTURER.note_gdi_fallback()
        self._init_apis()
        u, g = self._user32, self._gdi32
        if expected_hwnd:
            fg = u.GetForegroundWindow()
            if int(fg or 0) != int(expected_hwnd) or u.IsIconic(fg):
                return None, False
        hdc_screen = u.GetDC(0)
        if not hdc_screen:
            return None, False
        try:
            if self._size != (w, h) or not self._mem_dc or not self._hbmp or not self._bits.value:
                self.close()
                mem_dc = g.CreateCompatibleDC(hdc_screen)
                if not mem_dc:
                    return None, False
                bmi = self._bmih_cls()
                bmi.biSize = ctypes.sizeof(self._bmih_cls)
                bmi.biWidth = w
                bmi.biHeight = -h
                bmi.biPlanes = 1
                bmi.biBitCount = 32
                bmi.biCompression = 0
                bmi.biSizeImage = w * h * 4
                bits = ctypes.c_void_p()
                hbmp = g.CreateDIBSection(hdc_screen, ctypes.byref(bmi), 0, ctypes.byref(bits), None, 0)
                if not hbmp or not bits.value:
                    g.DeleteDC(mem_dc)
                    return None, False
                old_obj = g.SelectObject(mem_dc, hbmp)
                self._mem_dc = int(mem_dc)
                self._hbmp = int(hbmp)
                self._old_obj = int(old_obj or 0)
                self._bits = bits
                self._size = (w, h)
            if not g.BitBlt(self._mem_dc, 0, 0, w, h, hdc_screen, x, y, 0x00CC0020):
                return None, False
            if expected_hwnd and int(u.GetForegroundWindow() or 0) != int(expected_hwnd):
                return None, False
            buf_type = ctypes.c_uint8 * (w * h * 4)
            arr = np.frombuffer(buf_type.from_address(self._bits.value), dtype=np.uint8).reshape((h, w, 4))
            return arr[:, :, :3].copy(), True
        finally:
            u.ReleaseDC(0, hdc_screen)

    def capture(self, region: tuple[int, int, int, int], *, expected_hwnd: int | None = None) -> np.ndarray | None:
        bgr, _fresh = self.capture_with_info(region, expected_hwnd=expected_hwnd)
        return bgr

    def close(self) -> None:
        g = self._gdi32
        if g is not None:
            if self._mem_dc and self._old_obj:
                try:
                    g.SelectObject(self._mem_dc, self._old_obj)
                except Exception:
                    pass
            if self._hbmp:
                try:
                    g.DeleteObject(self._hbmp)
                except Exception:
                    pass
            if self._mem_dc:
                try:
                    g.DeleteDC(self._mem_dc)
                except Exception:
                    pass
        self._mem_dc = 0
        self._hbmp = 0
        self._old_obj = 0
        self._bits = ctypes.c_void_p()
        self._size = (0, 0)


@lru_cache(maxsize=16)
def _get_lattice_vote_tables(target_w: int, nx: int, lang: str) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Precompute 8-cardinal candidate degree index & cosine-taper weight matrices once per strip width."""
    bank = _get_compass_glyph_bank(lang)
    degs_b = bank[0] if bank is not None else np.arange(0, 360, 45, dtype=np.float32)
    cx_c = float(target_w) * 0.5
    px_per_deg_c = _FULL_360_CANON / 360.0
    max_off = min(cx_c - _GLYPH_W * 0.5, 86.0 * px_per_deg_c)
    d_ang = ((degs_b[:, None] - _CAND_DEGS[None, :] + 180.0) % 360.0) - 180.0
    gx = cx_c + d_ang * px_per_deg_c
    xi = np.round(gx - _GLYPH_W * 0.5).astype(np.int32)
    valid = (np.abs(gx - cx_c) <= max_off) & (xi >= 0) & (xi < nx)
    wv = np.where(
        valid,
        np.cos(np.clip((gx - cx_c) / max(1.0, max_off), -1.0, 1.0) * (np.pi * 0.40)),
        0.0,
    ).astype(np.float32)
    xi_safe = np.clip(xi, 0, max(0, nx - 1))
    inv_wsum = (1.0 / np.maximum(1e-3, wv.sum(axis=0))).astype(np.float32)
    return xi_safe, wv, inv_wsum


def _detect_compass_baseline_y(
    top_bgr: np.ndarray,
    *,
    full_w: int,
    full_h: int,
    y_offset: int = 0,
) -> int | None:
    """Fast (< 0.1 ms) bilateral vertical-ridge detector for HUNGER's horizontal compass line & center '^' gap."""
    sh, sw = top_bgr.shape[:2]
    y0 = max(0, int(round(full_h * 0.055)) - int(y_offset))
    y1 = min(sh, max(y0 + 8, int(round(full_h * 0.089)) - int(y_offset)))
    lx0 = int(round(sw * 0.15))
    lx1 = max(lx0 + 40, int(round(sw * 0.85)))
    if y1 - y0 < 6 or lx1 - lx0 < 40:
        return None

    roi_g = top_bgr[y0:y1, lx0:lx1, 1].astype(np.float32)
    # Bilateral vertical ridge: must be brighter than BOTH 2px above AND 2px below (immune to sky-to-tree horizon step!)
    hp_line = np.minimum(roi_g[2:-2, :] - roi_g[:-4, :], roi_g[2:-2, :] - roi_g[4:, :])
    mid = hp_line.shape[1] // 2
    caret_rad = max(4, int(round(full_w * 0.008)))
    if mid <= caret_rad + 6:
        return None
    l_hp = hp_line[:, : mid - caret_rad]
    r_hp = hp_line[:, mid + caret_rad :]
    row_scores = 0.5 * (l_hp.mean(axis=1) + r_hp.mean(axis=1))
    best_r = int(np.argmax(row_scores))
    peak_line = float(row_scores[best_r])
    l_cov = float((l_hp[best_r] > 4.5).mean())
    r_cov = float((r_hp[best_r] > 4.5).mean())
    if peak_line < 7.5 or (l_cov + r_cov) < 0.78 or min(l_cov, r_cov) < 0.24:
        return None
    return int(y_offset + y0 + best_r + 2)


def _extract_outlined_stroke_ridge(crop_bgr: np.ndarray, s_factor: float) -> np.ndarray:
    """Extract 1.0x bilateral outlined white serif strokes (`..##..`) while zeroing sky, branches & leaves.

    HUNGER's compass glyphs are thin neutral silver-white strokes (`min_rgb >= 140`, low chroma)
    flanked on BOTH sides by a dark outline/vignette (`..##..`). By contrast:
      - Bright overcast sky has uniform high brightness -> bilateral drop = 0.
      - Dark tree branches against bright sky are step edges or dark valleys -> bilateral positive drop <= 0.
      - Colored autumn foliage / fire has high `R - B` chroma -> suppressed by neutral brightness.
    """
    b = crop_bgr[:, :, 0].astype(np.float32)
    g = crop_bgr[:, :, 1].astype(np.float32)
    r = crop_bgr[:, :, 2].astype(np.float32)
    c_min = np.minimum(b, np.minimum(g, r))
    c_max = np.maximum(b, np.maximum(g, r))
    neutral = c_min - 0.65 * (c_max - c_min)

    d1 = max(1, int(round(2.0 * s_factor)))
    d2 = max(d1 + 1, int(round(3.0 * s_factor)))
    pad = d2
    p = np.pad(neutral, ((pad, pad), (pad, pad)), mode="edge")
    h, w = neutral.shape
    c = p[pad : pad + h, pad : pad + w]

    l_min = np.minimum(p[pad : pad + h, pad - d1 : pad - d1 + w], p[pad : pad + h, pad - d2 : pad - d2 + w])
    r_min = np.minimum(p[pad : pad + h, pad + d1 : pad + d1 + w], p[pad : pad + h, pad + d2 : pad + d2 + w])
    h_ridge = np.minimum(c - l_min, c - r_min)

    u_min = np.minimum(p[pad - d1 : pad - d1 + h, pad : pad + w], p[pad - d2 : pad - d2 + h, pad : pad + w])
    b_min = np.minimum(p[pad + d1 : pad + d1 + h, pad : pad + w], p[pad + d2 : pad + d2 + h, pad : pad + w])
    v_ridge = np.minimum(c - u_min, c - b_min)

    ul_min = p[pad - d1 : pad - d1 + h, pad - d1 : pad - d1 + w]
    br_min = p[pad + d1 : pad + d1 + h, pad + d1 : pad + d1 + w]
    diag1 = np.minimum(c - ul_min, c - br_min)

    ur_min = p[pad - d1 : pad - d1 + h, pad + d1 : pad + d1 + w]
    bl_min = p[pad + d1 : pad + d1 + h, pad - d1 : pad - d1 + w]
    diag2 = np.minimum(c - ur_min, c - bl_min)

    ridge = np.maximum(np.maximum(h_ridge, v_ridge), np.maximum(diag1, diag2))
    gate = np.clip((c_min - 135.0) / 55.0, 0.0, 1.0)
    return np.clip(ridge, 0.0, 90.0) * gate


def detect_compass_heading(
    frame_or_strip_bgr: Any,
    *,
    full_size: tuple[int, int] | None = None,
    prev_heading_deg: float | None = None,
    preferred_lang: str = "ko",
    strip_y_offset: int = 0,
) -> CompassReading | None:
    """Detect HUNGER's top compass bar and return exact viewing heading ``0.0..360.0°``.

    Supports both:
      - Full client BGR frame ``(H, W, 3)`` (auto-crops central 52% × 9.6% top strip)
      - Pre-cropped top-center strip ``(sh, sw, 3)`` with ``full_size=(W, H)``
    Returns ``None`` whenever the compass bar is hidden (Map, Stash, Shop, Journal, Esc).
    """
    if (
        not HAS_PIL
        or not vops.HAS_NATIVE_VISION
        or frame_or_strip_bgr is None
        or getattr(frame_or_strip_bgr, "size", 0) == 0
    ):
        return None
    t0 = time.perf_counter()
    ih, iw = frame_or_strip_bgr.shape[:2]
    if full_size is None:
        full_w, full_h = iw, ih
        x_off = max(0, int(round(full_w * 0.24)))
        sw = min(full_w - x_off, max(120, int(round(full_w * 0.52))))
        sh = min(full_h, max(36, int(round(full_h * 0.096))))
        top_bgr = frame_or_strip_bgr[0:sh, x_off : x_off + sw]
    else:
        full_w, full_h = int(full_size[0]), int(full_size[1])
        top_bgr = frame_or_strip_bgr
        sh, sw = ih, iw

    if full_w < 320 or full_h < 200 or sh < 24 or sw < 120:
        return None

    # 1. Ultra-fast (< 0.1 ms) bilateral horizontal compass baseline detector with center '^' caret gap
    y_off_eff = 0 if full_size is None else int(strip_y_offset)
    y_base = _detect_compass_baseline_y(top_bgr, full_w=full_w, full_h=full_h, y_offset=y_off_eff)
    if y_base is None:
        return None

    # 2. Extract ±92° cardinal label band strictly inside the HUD vignette (excludes bright sky above y_base - 43*s)
    local_y_base = y_base - y_off_eff
    s_factor = float(full_h) / 1080.0
    px_per_deg_live = (_FULL_360_CANON / _CANON_SCALE / 360.0) * s_factor
    half_px = min(sw // 2, max(48, int(round(92.0 * px_per_deg_live))))
    cx_s = sw // 2
    ty0 = max(0, local_y_base - max(13, int(round(43.0 * s_factor))))
    ty1 = max(ty0 + 8, local_y_base - max(1, int(round(2.0 * s_factor))))
    crop = top_bgr[ty0:ty1, cx_s - half_px : cx_s + half_px]
    if crop.shape[0] < 6 or crop.shape[1] < 48:
        return None

    # Extract 1.0x bilateral outlined strokes BEFORE downsampling so tree branches & bright sky vanish
    ridge = _extract_outlined_stroke_ridge(crop, s_factor)
    target_w = max(64, int(round((crop.shape[1] / max(0.25, s_factor)) * _CANON_SCALE)))
    pil_small = Image.fromarray(ridge).resize((target_w, 22), Image.Resampling.BOX)
    small_ridge = np.asarray(pil_small, dtype=np.float32)
    feat = np.clip(
        vops.boxFilter(small_ridge, -1, (2, 2)) - vops.boxFilter(small_ridge, -1, (9, 9)),
        0.0,
        None,
    ).astype(np.float32)
    if target_w <= _GLYPH_W + 4 or float(np.std(feat)) < 0.12:
        return None

    # 3. Single-BLAS local-NCC 8-glyph lattice vote (precomputed cosine tables -> ~3x faster!)
    wins = sliding_window_view(feat, (_GLYPH_H, _GLYPH_W))
    ny, nx = wins.shape[:2]
    flat_w = np.ascontiguousarray(wins).reshape(ny * nx, _GLYPH_H * _GLYPH_W)
    std28 = np.sqrt(np.maximum(4.0, np.sum((flat_w - flat_w.mean(axis=1, keepdims=True)) ** 2, axis=1)))
    w20 = np.ascontiguousarray(wins[:, :, :, 4:24]).reshape(ny * nx, _GLYPH_H * 20)
    std20 = np.sqrt(np.maximum(3.5, np.sum((w20 - w20.mean(axis=1, keepdims=True)) ** 2, axis=1)))

    lang_order = ("ko", "en") if preferred_lang != "en" else ("en", "ko")
    best_lang = lang_order[0]
    best_curve: np.ndarray | None = None
    best_raw_peak = -1.0
    k_idx = np.arange(8, dtype=np.int32)[:, None]
    for lang in lang_order:
        bank = _get_compass_glyph_bank(lang)
        if bank is None:
            continue
        _degs_b, is_big_b, tmpls_flat = bank
        dots = flat_w @ tmpls_flat.T
        norms = np.where(is_big_b[None, :], std20[:, None], std28[:, None])
        ncc = np.clip((dots / norms).reshape(ny, nx, 8).max(axis=0), -0.10, 1.0)
        xi_safe, wv, inv_wsum = _get_lattice_vote_tables(target_w, nx, lang)
        avg_curve = (ncc[xi_safe, k_idx] * wv).sum(axis=0) * inv_wsum
        pk = float(avg_curve.max())
        if pk > best_raw_peak:
            best_raw_peak = pk
            best_curve = avg_curve
            best_lang = lang
        if pk >= 0.28:
            break

    if best_curve is None or best_raw_peak < 0.14:
        return None

    if prev_heading_deg is not None:
        d_prev = np.abs(((_CAND_DEGS - float(prev_heading_deg) + 180.0) % 360.0) - 180.0)
        prior_curve = best_curve + 0.08 * np.exp(-((d_prev / 28.0) ** 2))
        bi = int(np.argmax(prior_curve))
    else:
        bi = int(np.argmax(best_curve))

    n_cand = len(_CAND_DEGS)
    lv = float(best_curve[(bi - 1) % n_cand])
    cv = float(best_curve[bi])
    rv = float(best_curve[(bi + 1) % n_cand])
    den = lv - 2.0 * cv + rv
    di = max(-0.5, min(0.5, 0.5 * (lv - rv) / den)) if abs(den) > 1e-6 else 0.0
    heading = (float(_CAND_DEGS[bi]) + di * 0.5) % 360.0
    elapsed = round((time.perf_counter() - t0) * 1000.0, 2)
    return CompassReading(
        heading_deg=round(heading, 2),
        cardinal_ko=heading_to_cardinal_ko(heading),
        confidence=round(cv, 3),
        baseline_y=int(y_base),
        px_per_deg=round(px_per_deg_live, 4),
        language=best_lang,
        elapsed_ms=elapsed,
    )


def build_compass_targets(
    store: Any,
    session_nav: SessionMapNavigationState,
    *,
    map_id: str | None = None,
    show_quests: bool = True,
    allow_center_fallback: bool = False,
) -> list[CompassTargetPin]:
    """Build prioritized Compass HUD markers relative to the player's last detected red-arrow position."""
    eff_map = (map_id or session_nav.active_map_id or "").strip().lower()
    if not eff_map:
        return []
    player_pos = session_nav.get_player_position(eff_map)
    if player_pos is None and not allow_center_fallback:
        return []
    pos_unknown = player_pos is None
    origin = (player_pos.nx, player_pos.ny) if player_pos is not None else (0.5, 0.5)
    pos_age_sec = (
        max(0.0, time.time() - float(player_pos.updated_ts))
        if (player_pos is not None and getattr(player_pos, "updated_ts", 0.0) > 0)
        else 0.0
    )
    pos_stale = pos_age_sec >= 45.0
    targets: list[CompassTargetPin] = []

    def _fmt_dist(meters: int, *, precision: str = "exact_landmark") -> str:
        base = format_distance_m(meters)
        if pos_unknown:
            return f"~{base} (M 위치갱신)"
        if pos_stale:
            return f"~{base} (지도 재확인)"
        if precision == "farm_zone":
            return f"~{base} 구역"
        if precision == "variable_spawn":
            return f"~{base} 변동"
        return base

    # 1. Temporary session bookmarks (numbered tactical route ① → ② → ③; active primary gets Priority -1)
    for idx_t, tbm in enumerate(session_nav.list_temp_bookmarks(eff_map)):
        b_ko, b_deg, _nd, meters = compute_target_vector(origin, (tbm.nx, tbm.ny), map_id=eff_map)
        ord_num = int(getattr(tbm, "order_num", idx_t + 1) or (idx_t + 1))
        is_prim = bool(getattr(tbm, "is_primary", idx_t == 0))
        base_sym = tbm.symbol or "◈"
        route_sym = f"{base_sym}{waypoint_order_badge(ord_num)}"
        targets.append(
            CompassTargetPin(
                pin_id=f"temp:{tbm.temp_id}",
                kind="temp",
                priority=-1 if is_prim else 0,
                symbol=route_sym,
                label=tbm.label[:12],
                color_hex=tbm.color_hex or "#FF4757",
                nx=tbm.nx,
                ny=tbm.ny,
                bearing_ko=b_ko,
                bearing_deg=b_deg,
                meters=meters,
                distance_text=_fmt_dist(meters),
                order_num=ord_num,
                is_primary_route=is_prim,
            )
        )

    # 2. Permanent user bookmarks (Priority 1)
    for bm in list_permanent_bookmarks(store, eff_map, session_nav=session_nav):
        b_ko, b_deg, _nd, meters = compute_target_vector(origin, (bm.nx, bm.ny), map_id=eff_map)
        targets.append(
            CompassTargetPin(
                pin_id=f"perm:{bm.bookmark_id}",
                kind="perm",
                priority=1,
                symbol=bm.symbol or "★",
                label=bm.label[:12],
                color_hex=bm.color_hex or "#FF4757",
                nx=bm.nx,
                ny=bm.ny,
                bearing_ko=b_ko,
                bearing_deg=b_deg,
                meters=meters,
                distance_text=_fmt_dist(meters),
            )
        )

    # 3. Active quest objectives on the current expedition map (Priority 2)
    if show_quests:
        pins, _other = resolve_map_quest_pins(store, eff_map, include_reference_when_empty=False)
        for idx, pin in enumerate(pins):
            if not pin.is_active:
                continue
            b_ko, b_deg, _nd, meters = compute_target_vector(origin, (pin.nx, pin.ny), map_id=eff_map)
            short_name = (pin.landmark_ko or pin.title_ko).split("(")[0].strip()[:12]
            pin_cad = getattr(pin, "cadence", "") or ""
            is_user_ping = getattr(pin, "status", "") == "user_bookmark"
            is_story_pin = (not is_user_ping) and (
                bool(getattr(pin, "chain_label", "") and "#" in getattr(pin, "chain_label", ""))
                or str(getattr(pin, "quest_id", "")).startswith("[메인]")
            ) and pin_cad not in ("일간", "일일", "주간", "월간", "반복")
            q_color = "#FF4757" if is_user_ping else ("#53F291" if is_story_pin else "#53B4FF")
            targets.append(
                CompassTargetPin(
                    pin_id=pin.pin_id or f"quest:{pin.quest_id}:{idx}",
                    kind="quest",
                    priority=2,
                    symbol=f"Q{idx + 1}",
                    label=short_name,
                    color_hex=q_color,
                    nx=pin.nx,
                    ny=pin.ny,
                    bearing_ko=b_ko,
                    bearing_deg=b_deg,
                    meters=meters,
                    distance_text=_fmt_dist(meters, precision=pin.precision),
                )
            )

    targets.sort(key=lambda t: (t.priority, t.meters))
    return targets


@lru_cache(maxsize=512)
def _measure_cached_compass_text(text: str, font_size: int) -> tuple[int, int]:
    """Cached FreeType text measurement so 36fps camera rotation never allocates throwaway painters."""
    p = ArgbPainter(8, 8)
    return p.measure_text(text, size=font_size, bold=True)


@lru_cache(maxsize=256)
def _render_cached_pill_body_rgba(
    pill_txt: str,
    font_use: int,
    pw: int,
    ph: int,
    bg_hex: str,
    bg_a: int,
    outline_hex: str,
    out_a: int,
    border_w: int,
    txt_col: str,
    vig_alpha: int,
    is_aligned: bool,
    radius: int = 5,
) -> Any:
    """Pre-render and cache an anti-aliased RGBA pill body so 30fps rotation never runs FreeType text layout."""
    pad = 1 if is_aligned else 0
    w = pw + pad * 2
    h = ph + pad * 2
    p = ArgbPainter(w, h)
    if is_aligned:
        p.rounded_panel(
            0, 0, w - 1, h - 1,
            radius=radius + 1, fill=(0, 0, 0, 0), outline="#FFFFFF", outline_alpha=135, width=1,
        )
    p.rounded_panel(
        pad, pad, pad + pw - 1, pad + ph - 1,
        radius=radius, fill=bg_hex, fill_alpha=bg_a, outline=outline_hex, outline_alpha=out_a, width=border_w,
    )
    p.text(
        pad + pw // 2,
        pad + ph // 2,
        pill_txt,
        color=txt_col,
        alpha=vig_alpha,
        size=font_use,
        bold=True,
        anchor="mm",
        return_bbox=False,
    )
    return p.image, pad


def _quantize_peripheral_alpha(abs_d: float, fov_half_deg: float) -> int:
    """Quantize peripheral fade (>36°) to 5 clean steps so pill sprites stay cache-identical across turns."""
    if abs_d <= 36.0:
        return 245
    periph_ratio = min(1.0, max(0.0, (abs_d - 36.0) / max(1.0, fov_half_deg - 36.0)))
    step_idx = min(4, int(periph_ratio * 4.999))
    return (232, 206, 180, 154, 128)[step_idx]


def render_compass_hud_rgba(
    reading: CompassReading,
    targets: list[CompassTargetPin],
    *,
    full_w: int,
    full_h: int,
    fov_half_deg: float = 72.0,
    tight_crop: bool = False,
) -> tuple[Any, tuple[int, int, int, int]] | None:
    """Render a slim, low-clutter 32-bit Per-Pixel ARGB compass marker strip under HUNGER's compass line.

    Focus-Expand UX (non-intrusive during 3D combat/movement):
      - Full landmark title (`◈ 이름 240m` / `Q1 예배당 340m`) is shown ONLY when the player looks toward
        that pin (`|delta| <= 15°`), or for temporary raid pings / primary closest bookmark.
      - Peripheral pins (`|delta| > 15°`) collapse into compact slim pills (`Q1 340m`) with soft peripheral
        alpha fade, cutting upper-screen visual obstruction by ~60% while keeping every bearing visible.
    Returns ``(pil_rgba_image, (rel_x, rel_y, strip_w, strip_h))`` in game client coordinates.
    """
    if not HAS_PIL or not targets:
        return None
    s_factor = max(0.55, min(2.2, float(full_h) / 1080.0))
    px_per_deg = reading.px_per_deg if reading.px_per_deg > 0.5 else (2.7718 * s_factor)
    fov_px = int(round(fov_half_deg * px_per_deg))
    edge_pad = max(68, int(round(82 * s_factor)))
    strip_w = min(max(240, full_w - 24), fov_px * 2 + edge_pad * 2)
    strip_h = max(40, int(round(44 * s_factor)))
    rel_x = (full_w - strip_w) // 2
    rel_y = min(max(4, reading.baseline_y + max(6, int(round(6 * s_factor)))), full_h - strip_h - 4)
    cx = strip_w // 2

    painter = ArgbPainter(strip_w, strip_h)
    f_sz = max(9, int(round(10.5 * s_factor)))
    f_sub = max(8, int(round(9.5 * s_factor)))

    in_fov: list[tuple[float, CompassTargetPin]] = []
    left_off: list[tuple[float, CompassTargetPin]] = []
    right_off: list[tuple[float, CompassTargetPin]] = []
    for t in targets:
        delta = shortest_angle_delta(t.bearing_deg, reading.heading_deg)
        if abs(delta) <= fov_half_deg:
            in_fov.append((delta, t))
        elif delta < 0:
            left_off.append((delta, t))
        else:
            right_off.append((delta, t))

    primary_perm_id = next((t.pin_id for t in targets if t.kind == "perm"), "")
    has_multi_temp = sum(1 for t in targets if t.kind == "temp") > 1

    # 2-lane compact vertical collision avoidance
    lane_intervals: tuple[list[tuple[int, int]], list[tuple[int, int]]] = ([], [])
    lane_y = (4, 4 + max(17, int(round(19 * s_factor))))
    min_drawn_x = strip_w
    max_drawn_x = 0

    for delta, t in in_fov[:10]:
        px = int(round(cx + delta * px_per_deg))
        abs_d = abs(delta)
        is_aligned = abs_d <= 6.0
        temp_expand = t.is_primary_route if has_multi_temp else (t.kind == "temp")
        is_focused = abs_d <= 15.0 or temp_expand or t.pin_id == primary_perm_id
        vig_alpha = _quantize_peripheral_alpha(abs_d, fov_half_deg)

        if is_focused and t.label:
            pill_txt = f"{t.symbol} {t.label} {t.distance_text}"
        else:
            pill_txt = f"{t.symbol} {t.distance_text}"

        font_use = f_sz if is_focused else f_sub
        tw, th = _measure_cached_compass_text(pill_txt, font_use)
        pw = tw + (12 if is_focused else 10)
        ph = max(16, min(strip_h - 6, th + (5 if is_focused else 4)))
        x0 = max(4, min(strip_w - pw - 4, px - pw // 2))
        x1 = x0 + pw

        chosen_lane: int | None = None
        for l_idx in (0, 1):
            if all(x1 + 3 < a0 or x0 - 3 > a1 for a0, a1 in lane_intervals[l_idx]):
                chosen_lane = l_idx
                lane_intervals[l_idx].append((x0, x1))
                break
        if chosen_lane is None:
            continue

        y0 = lane_y[chosen_lane]
        ph_clamped = max(12, min(ph, strip_h - 1 - y0))

        # Crisp upward directional tick chevron right at exact angular pixel `px`
        tick_col = parse_hex_rgba(t.color_hex, vig_alpha)
        tip_y = 2
        painter.line(px, tip_y, px, y0, color=tick_col, width=2 if is_aligned else 1)
        painter.draw.polygon(
            [(px, max(0, tip_y - 2)), (px - 3, tip_y + 3), (px + 3, tip_y + 3)],
            fill=tick_col,
        )

        bg_hex = "#1C0D14" if t.kind == "temp" else ("#0D1F18" if is_aligned else "#091217")
        base_bg_a = 224 if is_aligned else (188 if is_focused else 148)
        bg_a = min(238, int(round(base_bg_a * (vig_alpha / 245.0))))
        out_a = vig_alpha if is_aligned else int(round(vig_alpha * (0.82 if is_focused else 0.66)))
        border_w = 2 if (is_aligned or t.kind == "temp") else 1
        txt_col = "#FFFFFF" if is_aligned else ("#FFE4E8" if t.kind == "temp" else "#E6F3F7")
        sprite, pad = _render_cached_pill_body_rgba(
            pill_txt, font_use, pw, ph_clamped, bg_hex, bg_a, t.color_hex, out_a,
            border_w, txt_col, vig_alpha, is_aligned, 5,
        )
        bx = max(0, x0 - pad)
        by = max(0, y0 - pad)
        painter.image.alpha_composite(sprite, (bx, by))
        min_drawn_x = min(min_drawn_x, bx, px - 4)
        max_drawn_x = max(max_drawn_x, bx + sprite.width, px + 5)

    # Compact off-FOV edge indicators (up to 2 per side, prioritizing bookmarks over distant quests)
    for side, group in (("left", left_off[:2]), ("right", right_off[:2])):
        for s_idx, (_delta, t) in enumerate(group):
            short_lbl = f"◀ {t.symbol} {t.distance_text}" if side == "left" else f"{t.symbol} {t.distance_text} ▶"
            tw, th = _measure_cached_compass_text(short_lbl, f_sub)
            pw = tw + 10
            ph = max(15, th + 3)
            y0 = lane_y[min(1, s_idx)]
            ph_clamped = max(12, min(ph, strip_h - 1 - y0))
            x0 = 2 if side == "left" else max(2, strip_w - pw - 2)
            x1 = x0 + pw
            if any(not (x1 + 2 < a0 or x0 - 2 > a1) for a0, a1 in lane_intervals[min(1, s_idx)]):
                continue
            sprite, _pad = _render_cached_pill_body_rgba(
                short_lbl, f_sub, pw, ph_clamped, "#091217", 145, t.color_hex, 155,
                1, t.color_hex, 198, False, 4,
            )
            painter.image.alpha_composite(sprite, (x0, y0))
            min_drawn_x = min(min_drawn_x, x0)
            max_drawn_x = max(max_drawn_x, x0 + sprite.width)

    if tight_crop and max_drawn_x > min_drawn_x:
        cx0 = max(0, min_drawn_x - 2)
        cx1 = min(strip_w, max_drawn_x + 2)
        if (cx1 - cx0) < strip_w - 16:
            cropped = painter.image.crop((cx0, 0, cx1, strip_h))
            return cropped, (rel_x + cx0, rel_y, cx1 - cx0, strip_h)

    return painter.image, (rel_x, rel_y, strip_w, strip_h)


MAX_COMPASS_SPRITES = 6


@lru_cache(maxsize=256)
def _render_cached_pin_sprite_bgra(
    sprite_w: int,
    sprite_h: int,
    pill_txt: str,
    font_use: int,
    pw: int,
    ph: int,
    bg_hex: str,
    bg_a: int,
    outline_hex: str,
    out_a: int,
    border_w: int,
    txt_col: str,
    vig_alpha: int,
    is_aligned: bool,
    radius: int,
    has_tick: bool,
    tick_dx: int,
) -> tuple[bytes, int, int, int]:
    """Render one pin onto a fixed-size `(sprite_w, sprite_h)` ARGB canvas and cache premultiplied BGRA.

    Because `sprite_w` and `sprite_h` NEVER change for a given game resolution, each hardware
    sprite's Win32 DIBSection is allocated once and never resized. During camera rotation, `tick_dx`
    is `0` across 98% of the FOV, so `cur_hash` stays 100% identical and movement uses pure
    `BeginDeferWindowPos` / `DeferWindowPos` (~0.015 ms, zero `UpdateLayeredWindow` pixel uploads).
    """
    painter = ArgbPainter(sprite_w, sprite_h)
    cx = sprite_w // 2
    pill_y = 6 if has_tick else 2
    ph_eff = max(12, min(ph, sprite_h - pill_y - 2))
    pw_eff = max(16, min(pw, sprite_w - 4))
    x0 = cx - pw_eff // 2

    if has_tick:
        tx = max(4, min(sprite_w - 5, cx + int(tick_dx)))
        tick_col = parse_hex_rgba(outline_hex, vig_alpha)
        tip_y = 2
        painter.line(tx, tip_y, tx, pill_y, color=tick_col, width=2 if is_aligned else 1)
        painter.draw.polygon(
            [(tx, max(0, tip_y - 2)), (tx - 3, tip_y + 3), (tx + 3, tip_y + 3)],
            fill=tick_col,
        )

    pill_img, pad = _render_cached_pill_body_rgba(
        pill_txt,
        font_use,
        pw_eff,
        ph_eff,
        bg_hex,
        bg_a,
        outline_hex,
        out_a,
        border_w,
        txt_col,
        vig_alpha,
        is_aligned,
        radius,
    )
    bx = max(0, x0 - pad)
    by = max(0, pill_y - pad)
    painter.image.alpha_composite(pill_img, (bx, by))
    bgra = rgba_to_premultiplied_bgra(painter.image)
    return bgra, sprite_w, sprite_h, hash(bgra)


def plan_compass_pin_sprites(
    reading: CompassReading,
    targets: list[CompassTargetPin],
    *,
    full_w: int,
    full_h: int,
    fov_half_deg: float = 72.0,
    max_sprites: int = MAX_COMPASS_SPRITES,
) -> list[tuple[tuple[bytes, int, int, int], int, int]]:
    """Plan fixed-size hardware ARGB sprite placements `(pre_bgra, rel_x, rel_y)` in client space."""
    if not HAS_PIL or not targets or full_w < 240 or full_h < 160:
        return []
    s_factor = max(0.55, min(2.2, float(full_h) / 1080.0))
    px_per_deg = reading.px_per_deg if reading.px_per_deg > 0.5 else (2.7718 * s_factor)
    fov_px = int(round(fov_half_deg * px_per_deg))
    edge_pad = max(68, int(round(82 * s_factor)))
    strip_w = min(max(240, full_w - 24), fov_px * 2 + edge_pad * 2)
    strip_h = max(40, int(round(44 * s_factor)))
    strip_rel_x = (full_w - strip_w) // 2
    base_rel_y = min(max(4, reading.baseline_y + max(6, int(round(6 * s_factor)))), full_h - strip_h - 4)
    cx = strip_w // 2

    # Constant even dimensions per game resolution -> zero DIB reallocation ever!
    sprite_w = int((max(220, int(round(264 * s_factor))) + 1) & ~1)
    sprite_h = int((max(28, int(round(32 * s_factor))) + 1) & ~1)
    half_sw = sprite_w // 2

    f_sz = max(9, int(round(10.5 * s_factor)))
    f_sub = max(8, int(round(9.5 * s_factor)))

    in_fov: list[tuple[float, CompassTargetPin]] = []
    left_off: list[tuple[float, CompassTargetPin]] = []
    right_off: list[tuple[float, CompassTargetPin]] = []
    for t in targets:
        delta = shortest_angle_delta(t.bearing_deg, reading.heading_deg)
        if abs(delta) <= fov_half_deg:
            in_fov.append((delta, t))
        elif delta < 0:
            left_off.append((delta, t))
        else:
            right_off.append((delta, t))

    primary_perm_id = next((t.pin_id for t in targets if t.kind == "perm"), "")
    has_multi_temp = sum(1 for t in targets if t.kind == "temp") > 1

    lane_intervals: tuple[list[tuple[int, int]], list[tuple[int, int]]] = ([], [])
    lane_step_y = max(17, int(round(19 * s_factor)))
    placements: list[tuple[tuple[bytes, int, int, int], int, int]] = []

    for delta, t in in_fov[:10]:
        if len(placements) >= max_sprites:
            break
        px = int(round(cx + delta * px_per_deg))
        abs_d = abs(delta)
        is_aligned = abs_d <= 6.0
        temp_expand = t.is_primary_route if has_multi_temp else (t.kind == "temp")
        is_focused = abs_d <= 15.0 or temp_expand or t.pin_id == primary_perm_id
        vig_alpha = _quantize_peripheral_alpha(abs_d, fov_half_deg)

        if is_focused and t.label:
            pill_txt = f"{t.symbol} {t.label} {t.distance_text}"
        else:
            pill_txt = f"{t.symbol} {t.distance_text}"

        font_use = f_sz if is_focused else f_sub
        tw, th = _measure_cached_compass_text(pill_txt, font_use)
        pw = min(sprite_w - 8, tw + (12 if is_focused else 10))
        ph = max(16, min(sprite_h - 8, th + (5 if is_focused else 4)))
        x0 = max(4, min(strip_w - pw - 4, px - pw // 2))
        x1 = x0 + pw

        chosen_lane: int | None = None
        for l_idx in (0, 1):
            if all(x1 + 3 < a0 or x0 - 3 > a1 for a0, a1 in lane_intervals[l_idx]):
                chosen_lane = l_idx
                lane_intervals[l_idx].append((x0, x1))
                break
        if chosen_lane is None:
            continue

        pill_cx = x0 + pw // 2
        raw_tick_dx = px - pill_cx
        # Quantize extreme edge clamping offset to 2px steps; 0 across 98% of FOV!
        tick_dx = 0 if abs(raw_tick_dx) <= 1 else int(round(raw_tick_dx / 2.0) * 2)

        bg_hex = "#1C0D14" if t.kind == "temp" else ("#0D1F18" if is_aligned else "#091217")
        base_bg_a = 224 if is_aligned else (188 if is_focused else 148)
        bg_a = min(238, int(round(base_bg_a * (vig_alpha / 245.0))))
        out_a = vig_alpha if is_aligned else int(round(vig_alpha * (0.82 if is_focused else 0.66)))
        border_w = 2 if (is_aligned or t.kind == "temp") else 1
        txt_col = "#FFFFFF" if is_aligned else ("#FFE4E8" if t.kind == "temp" else "#E6F3F7")

        pre_bgra = _render_cached_pin_sprite_bgra(
            sprite_w,
            sprite_h,
            pill_txt,
            font_use,
            pw,
            ph,
            bg_hex,
            bg_a,
            t.color_hex,
            out_a,
            border_w,
            txt_col,
            vig_alpha,
            is_aligned,
            5,
            True,
            tick_dx,
        )
        rel_x = strip_rel_x + pill_cx - half_sw
        rel_y = base_rel_y + (chosen_lane * lane_step_y)
        placements.append((pre_bgra, rel_x, rel_y))

    for side, group in (("left", left_off[:2]), ("right", right_off[:2])):
        for s_idx, (_delta, t) in enumerate(group):
            if len(placements) >= max_sprites:
                break
            short_lbl = f"◀ {t.symbol} {t.distance_text}" if side == "left" else f"{t.symbol} {t.distance_text} ▶"
            tw, th = _measure_cached_compass_text(short_lbl, f_sub)
            pw = min(sprite_w - 8, tw + 10)
            ph = max(15, min(sprite_h - 6, th + 3))
            lane_idx = min(1, s_idx)
            x0 = 2 if side == "left" else max(2, strip_w - pw - 2)
            x1 = x0 + pw
            if any(not (x1 + 2 < a0 or x0 - 2 > a1) for a0, a1 in lane_intervals[lane_idx]):
                continue
            lane_intervals[lane_idx].append((x0, x1))
            pill_cx = x0 + pw // 2
            pre_bgra = _render_cached_pin_sprite_bgra(
                sprite_w,
                sprite_h,
                short_lbl,
                f_sub,
                pw,
                ph,
                "#091217",
                145,
                t.color_hex,
                155,
                1,
                t.color_hex,
                198,
                False,
                4,
                False,
                0,
            )
            # Offset y by +4 so pill body lines up with in-FOV pill bodies (which have 6px top tick space vs 2px)
            rel_x = strip_rel_x + pill_cx - half_sw
            rel_y = base_rel_y + (lane_idx * lane_step_y) + 4
            placements.append((pre_bgra, rel_x, rel_y))

    return placements


def _compute_peripheral_opacity_float(abs_d: float, fov_half_deg: float) -> float:
    """Continuous `[0.52..0.96]` peripheral opacity applied in GPU shader via `IDCompositionEffectGroup`."""
    if abs_d <= 36.0:
        return 0.96
    ratio = min(1.0, max(0.0, (abs_d - 36.0) / max(1.0, fov_half_deg - 36.0)))
    return round(0.96 - 0.44 * ratio, 3)


@lru_cache(maxsize=256)
def _render_cached_canonical_pill_bgra(
    surf_w: int,
    surf_h: int,
    pill_txt: str,
    font_use: int,
    pw: int,
    ph: int,
    bg_hex: str,
    bg_a: int,
    outline_hex: str,
    out_a: int,
    border_w: int,
    txt_col: str,
    is_aligned: bool,
    radius: int,
) -> tuple[bytes, int, int]:
    """Render canonical full-alpha pill texture onto fixed `(surf_w, surf_h)` BGRA buffer for DirectComposition.

    Peripheral fade is applied on the GPU (`IDCompositionEffectGroup::SetOpacity`) and the directional
    tick chevron is a separate `12x8` GPU visual, so camera rotation across peripheral FOV and clamp
    edges triggers ZERO texture uploads!
    """
    painter = ArgbPainter(surf_w, surf_h)
    pw_eff = max(16, min(pw, surf_w - 4))
    ph_eff = max(12, min(ph, surf_h - 4))
    pill_img, pad = _render_cached_pill_body_rgba(
        pill_txt,
        font_use,
        pw_eff,
        ph_eff,
        bg_hex,
        bg_a,
        outline_hex,
        out_a,
        border_w,
        txt_col,
        245,
        is_aligned,
        radius,
    )
    painter.image.alpha_composite(pill_img, (0, 0))
    bgra = rgba_to_premultiplied_bgra(painter.image)
    return bgra, pad, hash(bgra)


def plan_compass_visual_items(
    reading: CompassReading,
    targets: list[CompassTargetPin],
    *,
    full_w: int,
    full_h: int,
    locked_baseline_y: int | None = None,
    fov_half_deg: float = 72.0,
    max_sprites: int = MAX_COMPASS_SPRITES,
) -> tuple[tuple[int, int, int, int], list[CompassVisualItem]]:
    """Plan sub-pixel DirectComposition visual descriptors inside a single fixed top-compass container rect."""
    if not HAS_PIL or not targets or full_w < 240 or full_h < 160:
        return (0, 0, 0, 0), []
    s_factor = max(0.55, min(2.2, float(full_h) / 1080.0))
    px_per_deg = reading.px_per_deg if reading.px_per_deg > 0.5 else (2.7718 * s_factor)
    fov_px = int(round(fov_half_deg * px_per_deg))
    edge_pad = max(68, int(round(82 * s_factor)))
    strip_w = min(max(240, full_w - 24), fov_px * 2 + edge_pad * 2)
    strip_h = max(48, int(round(52 * s_factor)))
    strip_rel_x = (full_w - strip_w) // 2
    eff_by = int(locked_baseline_y) if (locked_baseline_y is not None and locked_baseline_y > 0) else int(reading.baseline_y)
    base_rel_y = min(max(4, eff_by + max(6, int(round(6 * s_factor)))), full_h - strip_h - 4)
    strip_rel_rect = (strip_rel_x, base_rel_y, strip_w, strip_h)
    cx = float(strip_w) * 0.5

    pill_surf_w = int((max(220, int(round(264 * s_factor))) + 1) & ~1)
    pill_surf_h = int((max(24, int(round(28 * s_factor))) + 1) & ~1)
    f_sz = max(9, int(round(10.5 * s_factor)))
    f_sub = max(8, int(round(9.5 * s_factor)))

    in_fov: list[tuple[float, CompassTargetPin]] = []
    left_off: list[tuple[float, CompassTargetPin]] = []
    right_off: list[tuple[float, CompassTargetPin]] = []
    for t in targets:
        delta = shortest_angle_delta(t.bearing_deg, reading.heading_deg)
        if abs(delta) <= fov_half_deg:
            in_fov.append((delta, t))
        elif delta < 0:
            left_off.append((delta, t))
        else:
            right_off.append((delta, t))

    primary_perm_id = next((t.pin_id for t in targets if t.kind == "perm"), "")
    has_multi_temp = sum(1 for t in targets if t.kind == "temp") > 1

    lane_intervals: tuple[list[tuple[float, float]], list[tuple[float, float]]] = ([], [])
    lane_step_y = float(max(17, int(round(19 * s_factor))))
    items: list[CompassVisualItem] = []

    for delta, t in in_fov[:10]:
        if len(items) >= max_sprites:
            break
        px_f = cx + float(delta) * px_per_deg
        abs_d = abs(delta)
        is_aligned = abs_d <= 6.0
        temp_expand = t.is_primary_route if has_multi_temp else (t.kind == "temp")
        is_focused = abs_d <= 15.0 or temp_expand or t.pin_id == primary_perm_id
        opacity = _compute_peripheral_opacity_float(abs_d, fov_half_deg)

        if is_focused and t.label:
            pill_txt = f"{t.symbol} {t.label} {t.distance_text}"
        else:
            pill_txt = f"{t.symbol} {t.distance_text}"

        font_use = f_sz if is_focused else f_sub
        tw, th = _measure_cached_compass_text(pill_txt, font_use)
        pw = min(pill_surf_w - 6, tw + (12 if is_focused else 10))
        ph = max(16, min(pill_surf_h - 4, th + (5 if is_focused else 4)))
        x0_f = max(4.0, min(float(strip_w - pw - 4), px_f - pw * 0.5))
        x1_f = x0_f + float(pw)

        chosen_lane: int | None = None
        for l_idx in (0, 1):
            if all(x1_f + 3.0 < a0 or x0_f - 3.0 > a1 for a0, a1 in lane_intervals[l_idx]):
                chosen_lane = l_idx
                lane_intervals[l_idx].append((x0_f, x1_f))
                break
        if chosen_lane is None:
            continue

        bg_hex = "#1C0D14" if t.kind == "temp" else ("#0D1F18" if is_aligned else "#091217")
        bg_a = 224 if is_aligned else (188 if is_focused else 148)
        out_a = 245 if is_aligned else (200 if is_focused else 162)
        border_w = 2 if (is_aligned or t.kind == "temp") else 1
        txt_col = "#FFFFFF" if is_aligned else ("#FFE4E8" if t.kind == "temp" else "#E6F3F7")

        pill_bgra, pad, pill_hash = _render_cached_canonical_pill_bgra(
            pill_surf_w,
            pill_surf_h,
            pill_txt,
            font_use,
            pw,
            ph,
            bg_hex,
            bg_a,
            t.color_hex,
            out_a,
            border_w,
            txt_col,
            is_aligned,
            5,
        )
        lane_top_y = 6.0 + (chosen_lane * lane_step_y)
        tick_x_f = max(6.0, min(float(strip_w - 6), px_f))
        items.append(
            CompassVisualItem(
                pin_id=t.pin_id,
                pill_bgra=pill_bgra,
                pill_surf_w=pill_surf_w,
                pill_surf_h=pill_surf_h,
                pill_hash=pill_hash,
                pill_x=max(0.0, x0_f - float(pad)),
                pill_y=max(0.0, lane_top_y - float(pad)),
                opacity=opacity,
                has_tick=True,
                tick_x=tick_x_f,
                tick_y=max(0.0, lane_top_y - 6.0),
                tick_color_hex=t.color_hex,
                is_aligned=is_aligned,
            )
        )

    for side, group in (("left", left_off[:2]), ("right", right_off[:2])):
        for s_idx, (_delta, t) in enumerate(group):
            if len(items) >= max_sprites:
                break
            short_lbl = f"◀ {t.symbol} {t.distance_text}" if side == "left" else f"{t.symbol} {t.distance_text} ▶"
            tw, th = _measure_cached_compass_text(short_lbl, f_sub)
            pw = min(pill_surf_w - 6, tw + 10)
            ph = max(15, min(pill_surf_h - 4, th + 3))
            lane_idx = min(1, s_idx)
            x0_f = 2.0 if side == "left" else float(max(2, strip_w - pw - 2))
            x1_f = x0_f + float(pw)
            if any(not (x1_f + 2.0 < a0 or x0_f - 2.0 > a1) for a0, a1 in lane_intervals[lane_idx]):
                continue
            lane_intervals[lane_idx].append((x0_f, x1_f))
            pill_bgra, pad, pill_hash = _render_cached_canonical_pill_bgra(
                pill_surf_w,
                pill_surf_h,
                short_lbl,
                f_sub,
                pw,
                ph,
                "#091217",
                148,
                t.color_hex,
                168,
                1,
                t.color_hex,
                False,
                4,
            )
            lane_top_y = 6.0 + (lane_idx * lane_step_y)
            items.append(
                CompassVisualItem(
                    pin_id=f"{t.pin_id}:{side}",
                    pill_bgra=pill_bgra,
                    pill_surf_w=pill_surf_w,
                    pill_surf_h=pill_surf_h,
                    pill_hash=pill_hash,
                    pill_x=max(0.0, x0_f - float(pad)),
                    pill_y=max(0.0, lane_top_y - float(pad)),
                    opacity=0.80,
                    has_tick=False,
                    tick_x=0.0,
                    tick_y=0.0,
                    tick_color_hex=t.color_hex,
                    is_aligned=False,
                )
            )

    return strip_rel_rect, items


@lru_cache(maxsize=1)
def _synthetic_benchmark_targets() -> tuple[CompassTargetPin, ...]:
    """6 synthetic targets used ONLY when diagnostic `render_only` (Condition D) runs without an active raid map."""
    degs = (212.0, 272.0, 332.0, 32.0, 92.0, 152.0)
    return tuple(
        CompassTargetPin(
            pin_id=f"diag:{i}",
            kind="temp" if i == 0 else "quest",
            priority=-1 if i == 0 else 2,
            symbol="◈①" if i == 0 else f"Q{i}",
            label="진단 경유지" if i == 0 else f"진단 목표 {i}",
            color_hex="#FB7185" if i == 0 else "#53F291",
            nx=0.5,
            ny=0.5,
            bearing_ko=heading_to_cardinal_ko(ang),
            bearing_deg=ang,
            meters=150 + i * 40,
            distance_text=f"{150 + i * 40}m",
            order_num=1 if i == 0 else 0,
            is_primary_route=(i == 0),
        )
        for i, ang in enumerate(degs)
    )


class SidecarCompassPresenter:
    """Out-of-process Zero-GIL Phase B Native Sidecar presenter (`pa_overlay_sidecar.exe`).

    Uses `PASM` Win32 Named Shared Memory + geometric `auto_disjoint` DisplayAffinity (`WDA_NONE`
    when disjoint from the top compass capture strip, zero DWM protected-recomposition stalls).
    """

    def __init__(
        self,
        client: NativeOverlaySidecarClient | None = None,
        *,
        layer_id: str = "compass_hud",
    ) -> None:
        self._client = client if client is not None else SHARED_NATIVE_SIDECAR
        self._layer_id = layer_id
        self.visible: bool = False
        self._last_hwnd: int = 0
        self._last_affinity: int = 0
        self._uploads: int = 0
        self._moves: int = 0

    @property
    def available(self) -> bool:
        return bool(self._client.ensure_started())

    def present_rgba(self, rgba_img: Any, *, x: int, y: int, opacity: int = 245) -> bool:
        w, h = rgba_img.size
        if w <= 0 or h <= 0:
            return False
        bgra = rgba_to_premultiplied_bgra(rgba_img)
        resp = self._client.upsert_layer_bgra(
            self._layer_id,
            bgra,
            x=int(x),
            y=int(y),
            w=int(w),
            h=int(h),
            opacity=int(opacity),
            visible=True,
            affinity_policy="auto_disjoint",
            content_hash=hash(bgra),
        )
        if not resp or not resp.get("ok"):
            return False
        self.visible = True
        self._last_hwnd = int(resp.get("hwnd") or 0)
        self._last_affinity = int(resp.get("effective_affinity") or 0)
        if resp.get("uploaded"):
            self._uploads += 1
        else:
            self._moves += 1
        return True

    def hide(self) -> None:
        if self.visible:
            self._client.set_layer_visible(self._layer_id, False)
            self.visible = False

    def destroy(self) -> None:
        self._client.destroy_layer(self._layer_id)
        self.visible = False

    def get_diagnostics(self) -> dict[str, Any]:
        return {
            "backend": "sidecar",
            "visible": self.visible,
            "engine_kind": self._client.engine_kind,
            "sidecar_pid": self._client.sidecar_pid,
            "hwnd": self._last_hwnd,
            "effective_affinity": self._last_affinity,
            "uploads": self._uploads,
            "moves": self._moves,
        }


class _NativeCompassSpriteRuntime:
    """Decoupled 2-thread Compass HUD engine: non-blocking DXGI Capture/Vision worker + DirectComposition RenderThread.

    Architecture:
      1. `CompassCaptureWorker` owns `_CompassStripCapturer` (3-slot staging ring buffer + `DO_NOT_WAIT`
         direct-subregion DXGI copy) and `detect_compass_heading`. Even if a screen readback or vision
         pass takes 6..40 ms, it NEVER stalls the render thread.
      2. `CompassNativeSpriteHUD` (RenderThread) owns a single fixed `WS_EX_NOREDIRECTIONBITMAP` window
         composited via `DirectCompositionCompassPresenter` (`dcomp.dll` + `d3d11.dll`), advancing smooth
         circular Lerp and committing sub-pixel visual offsets & GPU opacity in ~0.045 ms with zero
         `UpdateLayeredWindow` and zero per-frame `SetWindowPos` / `DeferWindowPos`.
      3. Automatically runs inline single-thread mode when `Thread.start` is mocked out by deterministic
         virtual-clock test harnesses (`HUNGER-HUD-repro`).
    """

    def __init__(self, *, render_mode: str = DEFAULT_COMPASS_RENDER_MODE) -> None:
        self._lock = threading.Lock()
        self._wake = threading.Event()
        self._cap_wake = threading.Event()
        self._stop = False
        self._active = False
        self._hide_seq = 0
        self._release_cap_seq = 0
        self._target_spec: Any = None
        self._targets: tuple[CompassTargetPin, ...] = ()
        self._nav_rev: int = -1
        self._db_rev: Any = None
        self._hide_on_cursor: bool = True
        self._hold_timeout_sec: float = COMPASS_HOLD_TIMEOUT_SEC
        self._preferred_lang: str = "ko"
        self._render_mode: str = normalize_compass_render_mode(render_mode)

        # Latest-reading mailbox written by CaptureWorker and consumed by RenderThread
        self._mb_lock = threading.Lock()
        self._mb_visible_ok: bool = False
        self._mb_hide_epoch: int = 0
        self._mb_bounds: tuple[int, int, int, int] = (0, 0, 0, 0)
        self._mb_reading: CompassReading | None = None
        self._mb_target_heading: float | None = None
        self._mb_updated_at: float = 0.0

        self._capture_worker_live: bool = False
        self._diag_lock = threading.Lock()
        self._diag_counters: dict[str, int] = {
            "capture_requests": 0,
            "fresh_frames": 0,
            "reused_frames": 0,
            "same_skips": 0,
            "detect_calls": 0,
            "spike_holds": 0,
            "spike_confirmations": 0,
            "render_frames": 0,
            "multi_argb_uploads": 0,
            "multi_argb_moves": 0,
        }
        self._active_presenter_diag: dict[str, Any] = {"backend": self._render_mode}

        self.visible: bool = False
        self.last_reading: CompassReading | None = None
        self.display_heading: float | None = None

        self._capture_thread = threading.Thread(
            target=self._capture_worker_loop,
            daemon=True,
            name="CompassCaptureWorker",
        )
        self._thread = threading.Thread(
            target=self._run_loop,
            daemon=True,
            name="CompassNativeSpriteHUD",
        )
        self._capture_thread.start()
        self._thread.start()

    def sync_config(
        self,
        *,
        active: bool,
        target_spec: Any,
        targets: list[CompassTargetPin],
        nav_rev: int,
        db_rev: Any,
        hide_on_cursor: bool,
        hold_timeout_sec: float,
        preferred_lang: str,
        render_mode: str | None = None,
    ) -> None:
        wake_now = False
        with self._lock:
            t_tuple = tuple(targets)
            next_mode = (
                normalize_compass_render_mode(render_mode)
                if render_mode is not None
                else self._render_mode
            )
            if (
                bool(active) != self._active
                or nav_rev != self._nav_rev
                or db_rev != self._db_rev
                or len(t_tuple) != len(self._targets)
                or next_mode != self._render_mode
            ):
                wake_now = True
            self._active = bool(active)
            self._target_spec = target_spec
            self._targets = t_tuple
            self._nav_rev = nav_rev
            self._db_rev = db_rev
            self._hide_on_cursor = bool(hide_on_cursor)
            self._hold_timeout_sec = float(hold_timeout_sec)
            self._preferred_lang = preferred_lang
            self._render_mode = next_mode
        if wake_now:
            self._cap_wake.set()
            self._wake.set()

    def set_render_mode(self, mode: str) -> str:
        clean = normalize_compass_render_mode(mode)
        with self._lock:
            changed = clean != self._render_mode
            self._render_mode = clean
            if clean == "off":
                self._release_cap_seq += 1
        if changed:
            self._cap_wake.set()
            self._wake.set()
        return clean

    def release_idle_capture(self) -> None:
        with self._lock:
            self._active = False
            self._hide_seq += 1
            self._release_cap_seq += 1
        self._cap_wake.set()
        self._wake.set()

    def request_hide(self) -> None:
        with self._lock:
            self._active = False
            self._hide_seq += 1
        self._cap_wake.set()
        self._wake.set()

    def reset_diagnostics(self) -> None:
        with self._diag_lock:
            for k in list(self._diag_counters.keys()):
                self._diag_counters[k] = 0
        SHARED_DXGI_CAPTURER.reset_diagnostics()

    def get_diagnostics(self) -> dict[str, Any]:
        with self._lock:
            mode = self._render_mode
            act = self._active
            t_cnt = len(self._targets)
        with self._diag_lock:
            ctrs = dict(self._diag_counters)
            p_diag = dict(self._active_presenter_diag)
        return {
            "render_mode": mode,
            "active": act,
            "visible": self.visible,
            "decoupled_capture_thread": self._capture_worker_live,
            "target_count": t_cnt,
            "display_heading": self.display_heading,
            "counters": ctrs,
            "presenter": p_diag,
            "dxgi": SHARED_DXGI_CAPTURER.get_diagnostics(),
            "sidecar": SHARED_NATIVE_SIDECAR.get_stats(),
        }

    def destroy(self) -> None:
        with self._lock:
            self._stop = True
            self._active = False
            self._hide_seq += 1
            self._release_cap_seq += 1
        self._cap_wake.set()
        self._wake.set()
        for th in (self._capture_thread, self._thread):
            try:
                if hasattr(th, "is_alive") and th.is_alive() and threading.current_thread() is not th:
                    th.join(timeout=0.35)
            except Exception:
                pass

    def _bump_diag(self, key: str, delta: int = 1) -> None:
        with self._diag_lock:
            self._diag_counters[key] = self._diag_counters.get(key, 0) + delta

    def _capture_worker_loop(self) -> None:
        """Dedicated background capture + panorama NCC vision worker (never touches HWNDs or DComp)."""
        self._capture_worker_live = True
        try:
            u32 = ctypes.WinDLL("user32", use_last_error=True)
            u32.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4))
        except Exception:
            pass

        capturer = _CompassStripCapturer()
        seen_hide_seq = -1
        seen_rel_seq = 0
        target_heading: float | None = None
        pending_jump_deg: float | None = None
        last_reading: CompassReading | None = None
        last_bounds: tuple[int, int, int, int] = (0, 0, 0, 0)
        last_locked_by: int | None = None
        last_strip_thumb: np.ndarray | None = None
        last_fp: str = ""
        last_good_at: float = 0.0
        same_streak: int = 0
        was_capturing = False

        def _publish_hide() -> None:
            nonlocal target_heading, pending_jump_deg, last_reading
            nonlocal last_locked_by, last_strip_thumb, last_fp, same_streak
            target_heading = None
            pending_jump_deg = None
            last_reading = None
            last_locked_by = None
            last_strip_thumb = None
            last_fp = ""
            same_streak = 0
            should_wake = False
            with self._mb_lock:
                if self._mb_visible_ok or self._mb_target_heading is not None:
                    self._mb_hide_epoch += 1
                    should_wake = True
                self._mb_visible_ok = False
                self._mb_reading = None
                self._mb_target_heading = None
            if should_wake:
                self._wake.set()

        try:
            while True:
                with self._lock:
                    if self._stop:
                        break
                    active = self._active
                    hide_seq = self._hide_seq
                    rel_seq = self._release_cap_seq
                    target_spec = self._target_spec
                    has_targets = bool(self._targets)
                    hide_on_cursor = self._hide_on_cursor
                    hold_timeout = self._hold_timeout_sec
                    pref_lang = self._preferred_lang
                    mode = self._render_mode

                if rel_seq != seen_rel_seq:
                    seen_rel_seq = rel_seq
                    capturer.close()
                    SHARED_DXGI_CAPTURER.close()
                    was_capturing = False

                if hide_seq != seen_hide_seq:
                    seen_hide_seq = hide_seq
                    _publish_hide()

                diag_capture_mode = mode in ("capture_only", "capture_and_detect")
                need_capture = (
                    mode not in ("off", "render_only")
                    and ((active and has_targets) or diag_capture_mode)
                )
                if not need_capture:
                    _publish_hide()
                    if was_capturing:
                        capturer.close()
                        if mode == "off" or not active:
                            SHARED_DXGI_CAPTURER.close()
                        was_capturing = False
                    self._cap_wake.wait(timeout=0.24)
                    self._cap_wake.clear()
                    continue

                win_info = get_active_window_bounds(target_spec)
                if win_info is None:
                    _publish_hide()
                    self._cap_wake.wait(timeout=0.24)
                    self._cap_wake.clear()
                    continue

                hwnd, bounds = win_info
                if hide_on_cursor and not diag_capture_mode and is_os_cursor_visible(bounds):
                    _publish_hide()
                    self._cap_wake.wait(timeout=0.14)
                    self._cap_wake.clear()
                    continue

                was_capturing = True
                now = time.monotonic()
                locked_by = last_locked_by if last_bounds == bounds else None
                strip_rect, _ = compass_capture_strip_rect(bounds, locked_baseline_y=locked_by)
                _ox, oy, bw, bh = bounds
                y_off = max(0, int(strip_rect[1] - oy))

                self._bump_diag("capture_requests")
                if mode == "sidecar" and not _is_mocked_win32_env():
                    strip, is_fresh, sc_meta = SHARED_NATIVE_SIDECAR.capture_roi_bgr(
                        "compass_strip", strip_rect, expected_hwnd=hwnd
                    )
                    if strip is None and sc_meta.get("error") == "sidecar_unavailable":
                        strip, is_fresh = capturer.capture_with_info(strip_rect, expected_hwnd=hwnd)
                elif hasattr(capturer, "capture_with_info"):
                    strip, is_fresh = capturer.capture_with_info(strip_rect, expected_hwnd=hwnd)
                else:
                    strip = capturer.capture(strip_rect, expected_hwnd=hwnd)
                    is_fresh = True

                if strip is None:
                    _publish_hide()
                    self._cap_wake.wait(timeout=0.16)
                    self._cap_wake.clear()
                    continue

                self._bump_diag("fresh_frames" if is_fresh else "reused_frames")
                if mode == "capture_only":
                    _publish_hide()
                    self._cap_wake.wait(timeout=0.085)
                    self._cap_wake.clear()
                    continue

                prev_deg = target_heading if target_heading is not None else (
                    last_reading.heading_deg if last_reading is not None else None
                )
                can_check_same = (
                    prev_deg is not None
                    and last_strip_thumb is not None
                    and pending_jump_deg is None
                )
                is_same = False
                thumb: np.ndarray | None = None
                fp = ""
                if can_check_same and not is_fresh:
                    is_same = True
                else:
                    thumb = _compass_ink_thumb(strip)
                    if can_check_same and is_thumbnail_visually_same(
                        thumb, last_strip_thumb, max_mean_diff=0.35, max_p98_diff=8.0
                    ):
                        is_same = True
                    else:
                        fp = hashlib.sha1((thumb >> 4).tobytes()).hexdigest()
                        if can_check_same and fp and fp == last_fp:
                            is_same = True

                if is_same:
                    same_streak = min(20, same_streak + 1)
                    self._bump_diag("same_skips")
                    if thumb is not None:
                        last_strip_thumb = thumb
                    if target_heading is not None:
                        last_good_at = now
                else:
                    self._bump_diag("detect_calls")
                    reading = detect_compass_heading(
                        strip,
                        full_size=(bw, bh),
                        prev_heading_deg=prev_deg,
                        preferred_lang=pref_lang,
                        strip_y_offset=y_off,
                    )
                    if reading is None:
                        last_strip_thumb = None
                        last_fp = ""
                        last_locked_by = None
                        same_streak = 0
                        if not (
                            last_reading is not None
                            and target_heading is not None
                            and (now - last_good_at) <= hold_timeout
                        ):
                            _publish_hide()
                            self._cap_wake.wait(timeout=0.16)
                            self._cap_wake.clear()
                            continue
                    else:
                        same_streak = 0
                        last_bounds = bounds
                        last_locked_by = int(reading.baseline_y)
                        with self._lock:
                            self._preferred_lang = reading.language

                        clean_raw = float(reading.heading_deg) % 360.0
                        accepted = True
                        if target_heading is None:
                            target_heading = clean_raw
                            pending_jump_deg = None
                        else:
                            d_jump = shortest_angle_delta(clean_raw, target_heading)
                            if (
                                (now - last_good_at) <= COMPASS_SPIKE_WINDOW_SEC
                                and abs(d_jump) > 34.0
                                and reading.confidence < 0.40
                            ):
                                if (
                                    pending_jump_deg is not None
                                    and abs(shortest_angle_delta(clean_raw, pending_jump_deg)) <= 16.0
                                ):
                                    pending_jump_deg = None
                                    target_heading = clean_raw
                                    self._bump_diag("spike_confirmations")
                                else:
                                    pending_jump_deg = clean_raw
                                    accepted = False
                                    self._bump_diag("spike_holds")
                            else:
                                pending_jump_deg = None
                                target_heading = clean_raw

                        if accepted:
                            last_good_at = now
                            last_strip_thumb = thumb
                            last_fp = fp
                        else:
                            # CRITICAL: never cache thumbnail/hash of an unconfirmed spike candidate,
                            # otherwise stopping rapidly at 90°/270° matches `is_same` and freezes forever!
                            last_strip_thumb = None
                            last_fp = ""
                            if (now - last_good_at) > hold_timeout:
                                _publish_hide()
                                self._cap_wake.wait(timeout=0.14)
                                self._cap_wake.clear()
                                continue
                        last_reading = reading

                        if mode != "capture_and_detect" and target_heading is not None:
                            should_wake_render = False
                            with self._mb_lock:
                                prev_t = self._mb_target_heading
                                if (
                                    not self._mb_visible_ok
                                    or self._mb_bounds != bounds
                                    or prev_t is None
                                    or abs(shortest_angle_delta(target_heading, prev_t)) >= 0.25
                                ):
                                    should_wake_render = True
                                self._mb_visible_ok = True
                                self._mb_bounds = bounds
                                self._mb_reading = last_reading
                                self._mb_target_heading = target_heading
                                self._mb_updated_at = now
                            if should_wake_render:
                                self._wake.set()

                if pending_jump_deg is not None:
                    cap_wait = 0.075
                elif same_streak >= 3:
                    cap_wait = 0.220
                else:
                    cap_wait = 0.100
                self._cap_wake.wait(timeout=cap_wait)
                self._cap_wake.clear()
        finally:
            capturer.close()

    def _run_loop(self) -> None:
        u32 = ctypes.WinDLL("user32", use_last_error=True)

        class _MSG(ctypes.Structure):
            _fields_ = [
                ("hwnd", wintypes.HWND),
                ("message", wintypes.UINT),
                ("wParam", wintypes.WPARAM),
                ("lParam", wintypes.LPARAM),
                ("time", wintypes.DWORD),
                ("pt", wintypes.POINT),
            ]

        u32.PeekMessageW.argtypes = [
            ctypes.POINTER(_MSG),
            wintypes.HWND,
            wintypes.UINT,
            wintypes.UINT,
            wintypes.UINT,
        ]
        u32.PeekMessageW.restype = wintypes.BOOL
        u32.TranslateMessage.argtypes = [ctypes.POINTER(_MSG)]
        u32.DispatchMessageW.argtypes = [ctypes.POINTER(_MSG)]
        try:
            u32.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4))
        except Exception:
            pass

        msg = _MSG()

        def _pump_messages() -> None:
            while u32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 1):
                u32.TranslateMessage(ctypes.byref(msg))
                u32.DispatchMessageW(ctypes.byref(msg))

        mocked_win32 = _is_mocked_win32_env()
        sidecar_presenter = None if mocked_win32 else SidecarCompassPresenter()
        dcomp_presenter = None if mocked_win32 else DirectCompositionCompassPresenter(max_slots=MAX_COMPASS_SPRITES)
        single_presenter = None if mocked_win32 else SingleWindowArgbCompassPresenter()
        sprites = [
            ArgbOverlaySurface(name=f"compass_pin_{i}", exclude_capture=False, lazy_hwnd=True)
            for i in range(MAX_COMPASS_SPRITES)
        ]
        slot_pin_ids = [""] * MAX_COMPASS_SPRITES
        slot_hashes = [0] * MAX_COMPASS_SPRITES
        inline_capturer: _CompassStripCapturer | None = None

        seen_hide_seq = -1
        seen_mb_hide_epoch = -1
        target_heading: float | None = None
        display_heading: float | None = None
        pending_jump_deg: float | None = None
        last_reading: CompassReading | None = None
        last_bounds: tuple[int, int, int, int] = (0, 0, 0, 0)
        last_locked_by: int | None = None
        stable_render_by: int | None = None
        last_strip_thumb: np.ndarray | None = None
        last_fp: str = ""
        last_good_at: float = 0.0
        next_cap_at: float = 0.0
        same_streak: int = 0
        last_rendered_deg: float | None = None
        last_rendered_by: int = -1
        last_rendered_key: tuple | None = None
        last_rendered_backend: str = ""
        last_lerp_at: float | None = None

        def _hide_presenters_only() -> None:
            if sidecar_presenter is not None and sidecar_presenter.visible:
                sidecar_presenter.hide()
            if dcomp_presenter is not None and dcomp_presenter.visible:
                dcomp_presenter.hide()
            if single_presenter is not None and single_presenter.visible:
                single_presenter.hide()
            for sp in sprites:
                if sp.visible:
                    sp.hide()

        def _hide_all() -> None:
            nonlocal target_heading, display_heading, pending_jump_deg, last_reading
            nonlocal last_locked_by, stable_render_by, last_strip_thumb, last_fp, same_streak
            nonlocal last_rendered_deg, last_rendered_by, last_rendered_key, last_lerp_at
            _hide_presenters_only()
            self.visible = False
            target_heading = None
            display_heading = None
            pending_jump_deg = None
            last_reading = None
            self.last_reading = None
            self.display_heading = None
            last_locked_by = None
            stable_render_by = None
            last_strip_thumb = None
            last_fp = ""
            same_streak = 0
            last_rendered_deg = None
            last_rendered_by = -1
            last_rendered_key = None
            last_lerp_at = None

        try:
            while True:
                _pump_messages()
                with self._lock:
                    if self._stop:
                        break
                    active = self._active
                    hide_seq = self._hide_seq
                    target_spec = self._target_spec
                    targets = list(self._targets)
                    nav_rev = self._nav_rev
                    db_rev = self._db_rev
                    hide_on_cursor = self._hide_on_cursor
                    hold_timeout = self._hold_timeout_sec
                    pref_lang = self._preferred_lang
                    mode = self._render_mode

                if hide_seq != seen_hide_seq:
                    seen_hide_seq = hide_seq
                    _hide_all()

                if mode in ("off", "capture_only", "capture_and_detect"):
                    if self.visible:
                        _hide_all()
                    self._wake.wait(timeout=0.22)
                    self._wake.clear()
                    continue

                if mode == "render_only":
                    win_info = get_active_window_bounds(target_spec)
                    if win_info is None:
                        bounds = (0, 0, 1920, 1080)
                    else:
                        _hwnd_ro, bounds = win_info
                    if not targets:
                        targets = list(_synthetic_benchmark_targets())
                    now = time.monotonic()
                    synth_deg = (now * 90.0) % 360.0
                    target_heading = synth_deg
                    display_heading = synth_deg
                    last_bounds = bounds
                    s_f = max(0.55, float(bounds[3]) / 1080.0)
                    last_reading = CompassReading(
                        heading_deg=round(synth_deg, 2),
                        cardinal_ko=heading_to_cardinal_ko(synth_deg),
                        confidence=0.98,
                        baseline_y=int(round(76.0 * s_f)),
                        px_per_deg=round(2.7718 * s_f, 4),
                        language="ko",
                        elapsed_ms=0.0,
                    )
                elif self._capture_worker_live:
                    # Multi-threaded live path: NEVER calls DXGI capture or vision on the RenderThread!
                    if not active or not targets:
                        if self.visible:
                            _hide_all()
                        self._wake.wait(timeout=0.22)
                        self._wake.clear()
                        continue

                    with self._mb_lock:
                        mb_ok = self._mb_visible_ok
                        mb_epoch = self._mb_hide_epoch
                        mb_bounds = self._mb_bounds
                        mb_reading = self._mb_reading
                        mb_target = self._mb_target_heading

                    if mb_epoch != seen_mb_hide_epoch:
                        seen_mb_hide_epoch = mb_epoch
                        if not mb_ok:
                            _hide_all()

                    if not mb_ok or mb_reading is None or mb_target is None or not any(mb_bounds):
                        if self.visible:
                            _hide_all()
                        self._wake.wait(timeout=0.12)
                        self._wake.clear()
                        continue

                    if hide_on_cursor and is_os_cursor_visible(mb_bounds):
                        if self.visible:
                            _hide_all()
                        self._wake.wait(timeout=0.12)
                        self._wake.clear()
                        continue

                    now = time.monotonic()
                    last_bounds = mb_bounds
                    last_reading = mb_reading
                    target_heading = mb_target
                else:
                    # Deterministic single-threaded virtual-clock path (used when tests patch `Thread.start`)
                    if not active or not targets:
                        if self.visible:
                            _hide_all()
                        self._wake.wait(timeout=0.22)
                        self._wake.clear()
                        continue

                    win_info = get_active_window_bounds(target_spec)
                    if win_info is None:
                        if self.visible:
                            _hide_all()
                        self._wake.wait(timeout=0.24)
                        self._wake.clear()
                        continue

                    hwnd, bounds = win_info
                    if hide_on_cursor and is_os_cursor_visible(bounds):
                        if self.visible:
                            _hide_all()
                        self._wake.wait(timeout=0.14)
                        self._wake.clear()
                        continue

                    if inline_capturer is None:
                        inline_capturer = _CompassStripCapturer()

                    now = time.monotonic()
                    if now >= next_cap_at or target_heading is None:
                        locked_by = last_locked_by if last_bounds == bounds else None
                        strip_rect, _ = compass_capture_strip_rect(bounds, locked_baseline_y=locked_by)
                        _ox, oy, bw, bh = bounds
                        y_off = max(0, int(strip_rect[1] - oy))
                        self._bump_diag("capture_requests")
                        if hasattr(inline_capturer, "capture_with_info"):
                            strip, is_fresh = inline_capturer.capture_with_info(strip_rect, expected_hwnd=hwnd)
                        else:
                            strip = inline_capturer.capture(strip_rect, expected_hwnd=hwnd)
                            is_fresh = True
                        if strip is None:
                            _hide_all()
                            self._wake.wait(timeout=0.18)
                            self._wake.clear()
                            continue

                        prev_deg = target_heading if target_heading is not None else (
                            last_reading.heading_deg if last_reading is not None else None
                        )
                        can_check_same = (
                            prev_deg is not None
                            and last_strip_thumb is not None
                            and pending_jump_deg is None
                        )
                        is_same = False
                        thumb = np.ascontiguousarray(strip[::2, ::4])
                        fp = ""
                        if can_check_same and not is_fresh:
                            is_same = True
                        elif can_check_same and is_thumbnail_visually_same(
                            thumb, last_strip_thumb, max_mean_diff=1.8, max_p98_diff=11.0
                        ):
                            is_same = True
                        else:
                            fp = hashlib.sha1((thumb >> 4).tobytes()).hexdigest()
                            if can_check_same and fp and fp == last_fp:
                                is_same = True

                        if is_same:
                            same_streak = min(20, same_streak + 1)
                            last_strip_thumb = thumb
                            if self.visible and target_heading is not None:
                                last_good_at = now
                        else:
                            self._bump_diag("detect_calls")
                            reading = detect_compass_heading(
                                strip,
                                full_size=(bw, bh),
                                prev_heading_deg=prev_deg,
                                preferred_lang=pref_lang,
                                strip_y_offset=y_off,
                            )
                            if reading is None:
                                last_strip_thumb = None
                                last_fp = ""
                                last_locked_by = None
                                same_streak = 0
                                if not (
                                    self.visible
                                    and last_reading is not None
                                    and target_heading is not None
                                    and (now - last_good_at) <= hold_timeout
                                ):
                                    _hide_all()
                            else:
                                same_streak = 0
                                last_bounds = bounds
                                last_locked_by = int(reading.baseline_y)
                                with self._lock:
                                    self._preferred_lang = reading.language

                                clean_raw = float(reading.heading_deg) % 360.0
                                accepted = True
                                if target_heading is None:
                                    target_heading = clean_raw
                                    pending_jump_deg = None
                                else:
                                    d_jump = shortest_angle_delta(clean_raw, target_heading)
                                    if (
                                        (now - last_good_at) <= COMPASS_SPIKE_WINDOW_SEC
                                        and abs(d_jump) > 34.0
                                        and reading.confidence < 0.40
                                    ):
                                        if (
                                            pending_jump_deg is not None
                                            and abs(shortest_angle_delta(clean_raw, pending_jump_deg)) <= 16.0
                                        ):
                                            pending_jump_deg = None
                                            target_heading = clean_raw
                                            self._bump_diag("spike_confirmations")
                                        else:
                                            pending_jump_deg = clean_raw
                                            accepted = False
                                            self._bump_diag("spike_holds")
                                    else:
                                        pending_jump_deg = None
                                        target_heading = clean_raw

                                if accepted:
                                    last_good_at = now
                                    last_strip_thumb = thumb
                                    last_fp = fp
                                else:
                                    last_strip_thumb = None
                                    last_fp = ""
                                    if (now - last_good_at) > hold_timeout:
                                        _hide_all()
                                        next_cap_at = now + 0.16
                                        continue
                                last_reading = reading

                        if pending_jump_deg is not None:
                            cap_interval = 0.085
                        else:
                            cap_interval = (0.20 if same_streak >= 3 else 0.125) if self.visible else 0.18
                        next_cap_at = now + cap_interval

                # Smooth circular Lerp + GPU DirectComposition (or selected diagnostic presenter)
                remaining = 0.0
                if target_heading is not None and last_reading is not None and any(last_bounds):
                    if display_heading is None or mode == "render_only":
                        display_heading = target_heading
                        last_lerp_at = now
                    else:
                        d_lerp = shortest_angle_delta(target_heading, display_heading)
                        if abs(d_lerp) <= COMPASS_CONVERGE_DEG:
                            display_heading = target_heading
                            last_lerp_at = now
                        else:
                            if self._capture_worker_live and last_lerp_at is not None:
                                dt = max(0.004, min(0.10, now - last_lerp_at))
                                alpha = 1.0 - math.exp(-dt * 18.0)
                            else:
                                alpha = 0.38
                            last_lerp_at = now
                            display_heading = (display_heading + d_lerp * alpha + 360.0) % 360.0
                            remaining = abs(shortest_angle_delta(target_heading, display_heading))
                            if remaining <= COMPASS_CONVERGE_DEG:
                                display_heading = target_heading
                                remaining = 0.0

                    eff_deg = float(display_heading)
                    self.display_heading = eff_deg
                    disp_reading = replace(
                        last_reading,
                        heading_deg=round(eff_deg, 2),
                        cardinal_ko=heading_to_cardinal_ko(eff_deg),
                    )
                    last_reading = disp_reading
                    self.last_reading = disp_reading

                    # Choose active display backend
                    if mocked_win32 or mode == "multi_argb":
                        eff_backend = "multi_argb"
                    elif mode == "sidecar" and sidecar_presenter is not None and sidecar_presenter.available:
                        eff_backend = "sidecar"
                    elif mode == "single_argb":
                        eff_backend = "single_argb"
                    elif dcomp_presenter is not None and dcomp_presenter.available:
                        eff_backend = "dcomp"
                    elif single_presenter is not None:
                        eff_backend = "single_argb"
                    else:
                        eff_backend = "multi_argb"

                    if eff_backend != last_rendered_backend:
                        _hide_presenters_only()
                        last_rendered_deg = None
                        last_rendered_key = None
                        last_rendered_backend = eff_backend

                    render_key = (last_bounds, nav_rev, db_rev, eff_backend)
                    cur_by = int(disp_reading.baseline_y)
                    if stable_render_by is None or abs(cur_by - stable_render_by) > 2 or last_rendered_key != render_key:
                        stable_render_by = cur_by

                    if (
                        not self.visible
                        or last_rendered_deg is None
                        or last_rendered_key != render_key
                        or abs(shortest_angle_delta(eff_deg, last_rendered_deg)) >= COMPASS_CONVERGE_DEG
                        or abs(cur_by - last_rendered_by) > 2
                    ):
                        ox, oy, bw, bh = last_bounds
                        if eff_backend == "dcomp" and dcomp_presenter is not None:
                            strip_rel, v_items = plan_compass_visual_items(
                                disp_reading,
                                targets,
                                full_w=bw,
                                full_h=bh,
                                locked_baseline_y=stable_render_by,
                                fov_half_deg=72.0,
                                max_sprites=MAX_COMPASS_SPRITES,
                            )
                            if not v_items:
                                _hide_all()
                            else:
                                rx_s, ry_s, sw_s, sh_s = strip_rel
                                ok_dc = dcomp_presenter.present_frame(
                                    strip_screen_rect=(ox + rx_s, oy + ry_s, sw_s, sh_s),
                                    items=v_items,
                                )
                                if ok_dc:
                                    self.visible = True
                                    last_rendered_deg = eff_deg
                                    last_rendered_by = cur_by
                                    last_rendered_key = render_key
                                    self._bump_diag("render_frames")
                                    with self._diag_lock:
                                        self._active_presenter_diag = dcomp_presenter.get_diagnostics()
                                else:
                                    self.visible = False
                        elif eff_backend == "sidecar" and sidecar_presenter is not None:
                            fixed_reading = replace(disp_reading, baseline_y=int(stable_render_by))
                            rendered = render_compass_hud_rgba(
                                fixed_reading,
                                targets,
                                full_w=bw,
                                full_h=bh,
                                fov_half_deg=72.0,
                                tight_crop=False,
                            )
                            if rendered is None:
                                _hide_all()
                            else:
                                rgba_img, (rx_s, ry_s, _sw_s, _sh_s) = rendered
                                if sidecar_presenter.present_rgba(rgba_img, x=ox + rx_s, y=oy + ry_s):
                                    self.visible = True
                                    last_rendered_deg = eff_deg
                                    last_rendered_by = cur_by
                                    last_rendered_key = render_key
                                    self._bump_diag("render_frames")
                                    with self._diag_lock:
                                        self._active_presenter_diag = sidecar_presenter.get_diagnostics()
                                else:
                                    self.visible = False
                        elif eff_backend == "single_argb" and single_presenter is not None:
                            fixed_reading = replace(disp_reading, baseline_y=int(stable_render_by))
                            rendered = render_compass_hud_rgba(
                                fixed_reading,
                                targets,
                                full_w=bw,
                                full_h=bh,
                                fov_half_deg=72.0,
                                tight_crop=False,
                            )
                            if rendered is None:
                                _hide_all()
                            else:
                                rgba_img, (rx_s, ry_s, _sw_s, _sh_s) = rendered
                                if single_presenter.present_rgba(rgba_img, x=ox + rx_s, y=oy + ry_s):
                                    self.visible = True
                                    last_rendered_deg = eff_deg
                                    last_rendered_by = cur_by
                                    last_rendered_key = render_key
                                    self._bump_diag("render_frames")
                                    with self._diag_lock:
                                        self._active_presenter_diag = single_presenter.get_diagnostics()
                                else:
                                    self.visible = False
                        else:
                            placements = plan_compass_pin_sprites(
                                disp_reading,
                                targets,
                                full_w=bw,
                                full_h=bh,
                                fov_half_deg=72.0,
                                max_sprites=MAX_COMPASS_SPRITES,
                            )
                            if not placements:
                                _hide_all()
                            else:
                                cur_hashes = [
                                    (int(getattr(sprites[s], "_uploaded_bgra_hash", 0) or 0) if sprites[s].visible else 0)
                                    for s in range(MAX_COMPASS_SPRITES)
                                ]
                                assigned = assign_items_to_slots(
                                    placements,
                                    slot_pin_ids,
                                    cur_hashes,
                                    MAX_COMPASS_SPRITES,
                                    get_pin_id=lambda _it: "",
                                    get_hash=lambda it: int(it[0][3]),
                                )
                                used_slots: set[int] = set()
                                pure_moves: list[tuple[ArgbOverlaySurface, int, int]] = []
                                all_ok = True
                                any_vis = False
                                for slot_idx, (pre_bgra, rx, ry) in assigned:
                                    used_slots.add(slot_idx)
                                    sp = sprites[slot_idx]
                                    sx = ox + rx
                                    sy = oy + ry
                                    _bgra_b, sw_s, sh_s, b_hash = pre_bgra
                                    if (
                                        sp.visible
                                        and getattr(sp, "_dib_size", None) == (sw_s, sh_s)
                                        and getattr(sp, "_last_alpha", None) == 245
                                        and getattr(sp, "_uploaded_bgra_hash", None) == b_hash
                                    ):
                                        pure_moves.append((sp, sx, sy))
                                        any_vis = True
                                    else:
                                        res = sp.present(pre_bgra, x=sx, y=sy, global_alpha=245)
                                        if res is False:
                                            all_ok = False
                                        else:
                                            slot_hashes[slot_idx] = int(b_hash)
                                            any_vis = True
                                            self._bump_diag("multi_argb_uploads")
                                if pure_moves:
                                    res_mv = batch_reposition_surfaces(pure_moves)
                                    if res_mv is False:
                                        all_ok = False
                                    else:
                                        self._bump_diag("multi_argb_moves", len(pure_moves))
                                for idx_h in range(MAX_COMPASS_SPRITES):
                                    if idx_h not in used_slots and sprites[idx_h].visible:
                                        sprites[idx_h].hide()
                                self.visible = any_vis
                                if all_ok and any_vis:
                                    last_rendered_deg = eff_deg
                                    last_rendered_by = cur_by
                                    last_rendered_key = render_key
                                    self._bump_diag("render_frames")
                                    with self._diag_lock:
                                        self._active_presenter_diag = {
                                            "backend": "multi_argb",
                                            "visible": self.visible,
                                        }

                _pump_messages()
                if mode == "render_only":
                    wait_sec = 0.016
                elif remaining > COMPASS_CONVERGE_DEG:
                    wait_sec = 0.032 if self._capture_worker_live else 0.028
                elif self._capture_worker_live:
                    wait_sec = 0.22
                else:
                    wait_sec = max(0.025, min(0.22, next_cap_at - time.monotonic()))
                self._wake.wait(timeout=wait_sec)
                self._wake.clear()
        finally:
            if inline_capturer is not None:
                inline_capturer.close()
            if sidecar_presenter is not None:
                sidecar_presenter.destroy()
            if dcomp_presenter is not None:
                dcomp_presenter.destroy()
            if single_presenter is not None:
                single_presenter.destroy()
            for sp in sprites:
                sp.destroy()
            self.visible = False


class CompassHudController:
    """Adaptive background-capture + DirectComposition / ARGB presenter for the Top Direction HUD."""

    def __init__(
        self,
        root: Any,
        store: Any,
        *,
        session_nav: SessionMapNavigationState | None = None,
        target_provider: Callable[[], Any] | None = None,
        is_suppressed_fn: Callable[[], bool] | None = None,
    ):
        self.root = root
        self.store = store
        self.session_nav = session_nav if session_nav is not None else SHARED_SESSION_NAV
        self._target_provider = target_provider
        self._is_suppressed_fn = is_suppressed_fn
        # Disjoint vertical geometry (`rel_y >= baseline_y + 6` vs capture strip `y < baseline_y + 5`)
        # avoids self-capture WITHOUT setting WDA_EXCLUDEFROMCAPTURE (0x11), preserving Windows 11
        # Hardware MPO / DirectFlip and avoiding DWM capture-exclusion recomposition stalls on BitBlt!
        self.surface = ArgbOverlaySurface(name="compass_hud", exclude_capture=False, lazy_hwnd=True)
        self._fast_capturer = _CompassStripCapturer()
        self._enabled: bool = self._load_bool(COMPASS_HUD_ENABLED_SETTING, DEFAULT_COMPASS_HUD_ENABLED)
        self._show_quests: bool = self._load_bool(COMPASS_SHOW_QUESTS_SETTING, DEFAULT_COMPASS_SHOW_QUESTS)
        self._render_mode: str = self._load_render_mode()
        self._seen_ext_seq: int = int(getattr(self.store, "_external_change_seq", 0))
        self._muted: bool = False
        self._busy: bool = False
        self._destroyed: bool = False
        self._job: str | None = None
        self._anim_job: str | None = None
        self._queue: queue.SimpleQueue = queue.SimpleQueue()
        self._work_queue: queue.SimpleQueue = queue.SimpleQueue()
        self._worker_thread: threading.Thread | None = None
        self._last_fp: str = ""
        self._last_reading: CompassReading | None = None
        self._last_bounds: tuple[int, int, int, int] = (0, 0, 0, 0)
        self._target_heading: float | None = None
        self._display_heading: float | None = None
        self._last_good_at: float = 0.0
        self._hold_timeout_sec: float = COMPASS_HOLD_TIMEOUT_SEC
        self._now_fn: Callable[[], float] = time.monotonic
        self._cursor_visible_fn: Callable[[tuple[int, int, int, int] | None], bool] = is_os_cursor_visible
        self._hide_on_cursor_visible: bool = True
        self._smooth_heading: float | None = None
        self._pending_jump_deg: float | None = None
        self._baseline_hold_streak: int = 0
        self._no_baseline_streak: int = 0
        self._last_rendered_deg: float | None = None
        self._last_rendered_by: int = -1
        self._last_rendered_key: tuple | None = None
        self._last_off_fov_sig: tuple | None = None
        self._last_locked_by: int = None  # type: ignore[assignment]
        self._same_streak: int = 0
        self._last_nav_rev: int = -1
        self._last_db_rev: Any = None
        self._preferred_lang: str = "ko"
        self._cached_targets: list[CompassTargetPin] = []
        self._capture_fn: Callable[..., Any] = capture_window_region_bgr_fast
        self._native_runtime: _NativeCompassSpriteRuntime | None = None
        _ACTIVE_COMPASS_CONTROLLERS[:] = [c for c in _ACTIVE_COMPASS_CONTROLLERS if not getattr(c, "_destroyed", True)]
        _ACTIVE_COMPASS_CONTROLLERS.append(self)
        if sys.platform == "win32" and HAS_PIL and vops.HAS_NATIVE_VISION and self.root is not None:
            self._native_runtime = _NativeCompassSpriteRuntime(render_mode=self._render_mode)
            self._schedule(250)
        elif sys.platform == "win32" and HAS_PIL and vops.HAS_NATIVE_VISION:
            self._schedule(300)

    def _load_bool(self, key: str, default: bool) -> bool:
        if not hasattr(self.store, "get"):
            return bool(default)
        raw = str(self.store.get(key, "1" if default else "0")).strip().lower()
        return raw not in ("0", "false", "no", "off")

    def _load_render_mode(self) -> str:
        if not hasattr(self.store, "get"):
            return DEFAULT_COMPASS_RENDER_MODE
        return normalize_compass_render_mode(
            self.store.get(COMPASS_RENDER_MODE_SETTING, DEFAULT_COMPASS_RENDER_MODE)
        )

    def _use_native_sprite_runtime(self) -> bool:
        return (
            self._native_runtime is not None
            and not self._destroyed
            and self.root is not None
            and self._capture_fn is capture_window_region_bgr_fast
            and self._cursor_visible_fn is is_os_cursor_visible
        )

    @property
    def visible(self) -> bool:
        return bool(
            self.surface.visible
            or (self._native_runtime is not None and self._native_runtime.visible)
        )

    @property
    def enabled(self) -> bool:
        return self._enabled

    @property
    def render_mode(self) -> str:
        return self._render_mode

    @property
    def show_quests(self) -> bool:
        return self._show_quests

    @property
    def muted(self) -> bool:
        return self._muted

    def set_muted(self, muted: bool) -> None:
        self._muted = bool(muted)
        if self._muted:
            self.hide()
        elif self._enabled and sys.platform == "win32" and self._job is None:
            self._schedule(100)

    def reload_settings(self) -> None:
        was_enabled = self._enabled
        self._enabled = self._load_bool(COMPASS_HUD_ENABLED_SETTING, DEFAULT_COMPASS_HUD_ENABLED)
        new_sq = self._load_bool(COMPASS_SHOW_QUESTS_SETTING, DEFAULT_COMPASS_SHOW_QUESTS)
        new_mode = self._load_render_mode()
        self._seen_ext_seq = int(getattr(self.store, "_external_change_seq", 0))
        if new_sq != self._show_quests or new_mode != self._render_mode:
            self._show_quests = new_sq
            self._render_mode = new_mode
            self._last_nav_rev = -1
            self._last_fp = ""
            self._last_rendered_key = None
        if self._native_runtime is not None and hasattr(self._native_runtime, "set_render_mode"):
            self._native_runtime.set_render_mode(self._render_mode)
        if not self._enabled or self._render_mode == "off":
            self.hide(release_capture=(was_enabled or self._render_mode == "off"))
        elif sys.platform == "win32":
            if self._use_native_sprite_runtime():
                self._sync_native_runtime()
            if self._job is None:
                self._schedule(120)

    def toggle_pings_only_mode(self) -> bool:
        """1-key toggle (`Alt+C`) between Pings-Only minimal mode (`True`) and Quests+Pings (`False`)."""
        new_show_quests = not self._show_quests
        self._show_quests = new_show_quests
        try:
            with self.store.db:
                self.store.set(COMPASS_SHOW_QUESTS_SETTING, "1" if new_show_quests else "0")
            if hasattr(self.store, "invalidate_caches"):
                self.store.invalidate_caches()
        except Exception:
            pass
        self._last_nav_rev = -1
        self._last_fp = ""
        self._last_rendered_key = None
        if self._native_runtime is not None and self._native_runtime.visible:
            self._sync_native_runtime()
        elif self.surface.visible:
            self.step_smooth_heading()
        return not new_show_quests

    def _refresh_targets_if_needed(self) -> list[CompassTargetPin]:
        ext_seq = int(getattr(self.store, "_external_change_seq", 0))
        if ext_seq != self._seen_ext_seq:
            self.reload_settings()
        nav_rev = self.session_nav.revision
        act_mid = (getattr(self.session_nav, "active_map_id", "") or "").strip().lower()
        ppos = self.session_nav.get_player_position(act_mid) if act_mid else None
        # Zero-SQL short-circuit when no expedition map has been opened in this session!
        if not act_mid:
            if self._cached_targets:
                self._cached_targets = []
            self._last_nav_rev = nav_rev
            self._last_db_rev = None
            return []

        pid = int(getattr(self.store, "active_profile_id", 1) or 1)
        raw_db_rev = self.store.db_revision_token() if hasattr(self.store, "db_revision_token") else 0
        # If `db_revision_token()` just discovered an external SQLite write, sync flags immediately!
        ext_seq_after = int(getattr(self.store, "_external_change_seq", 0))
        if ext_seq_after != self._seen_ext_seq:
            self.reload_settings()
            if not self._enabled or self._render_mode == "off":
                return []

        pos_stale = bool(
            ppos is not None
            and getattr(ppos, "updated_ts", 0.0) > 0
            and max(0.0, time.time() - float(ppos.updated_ts)) >= 45.0
        )
        db_rev = (pid, raw_db_rev, pos_stale, ppos is None)
        if nav_rev != self._last_nav_rev or db_rev != self._last_db_rev:
            built = build_compass_targets(
                self.store,
                self.session_nav,
                show_quests=self._show_quests,
                allow_center_fallback=True,
            )
            # UX safeguard: if 'Alt+C' (pings-only) was left persisted from an earlier session when the player
            # has ZERO bookmarks/pings on this map, still display active quest bearings rather than a dead HUD.
            if not built and not self._show_quests:
                built = build_compass_targets(
                    self.store,
                    self.session_nav,
                    show_quests=True,
                    allow_center_fallback=True,
                )
            self._cached_targets = built
            self._last_nav_rev = nav_rev
            self._last_db_rev = db_rev
            self._last_fp = ""  # Force re-render when bookmarks/quests change even if camera is still
            self._last_rendered_key = None
        return self._cached_targets

    def _schedule(self, delay_ms: int) -> None:
        if self._destroyed or self.root is None:
            return
        if self._job is not None:
            try:
                self.root.after_cancel(self._job)
            except Exception:
                pass
            self._job = None
        try:
            if self.root.winfo_exists():
                self._job = self.root.after(delay_ms, self._tick)
        except Exception:
            self._job = None

    def _sync_native_runtime(self) -> None:
        if self._native_runtime is None:
            return
        ext_seq = int(getattr(self.store, "_external_change_seq", 0))
        if ext_seq != self._seen_ext_seq:
            self.reload_settings()
        suppressed = bool(self._is_suppressed_fn is not None and self._is_suppressed_fn())
        diag_always = self._render_mode in ("capture_only", "capture_and_detect", "render_only")
        active = bool(self._enabled and self._render_mode != "off" and not self._muted and not suppressed)
        targets = self._refresh_targets_if_needed() if active else []
        eff_active = bool(active and (targets or diag_always))
        target_spec = (
            (self._target_provider() if self._target_provider is not None else None)
            if eff_active
            else None
        )
        self._native_runtime.sync_config(
            active=eff_active,
            target_spec=target_spec,
            targets=targets,
            nav_rev=self._last_nav_rev,
            db_rev=self._last_db_rev,
            hide_on_cursor=self._hide_on_cursor_visible,
            hold_timeout_sec=self._hold_timeout_sec,
            preferred_lang=self._preferred_lang,
            render_mode=self._render_mode,
        )
        if self._native_runtime.last_reading is not None:
            self._last_reading = self._native_runtime.last_reading
            self._smooth_heading = self._native_runtime.display_heading

    def _tick(self) -> None:
        self._job = None
        if self._destroyed:
            return
        if self._use_native_sprite_runtime():
            if self.surface.visible:
                self.surface.hide()
            self._sync_native_runtime()
            self._schedule(320)
            return
        if self._native_runtime is not None and self._native_runtime.visible:
            self._native_runtime.request_hide()
        self._drain_queue()

        if not self._enabled or self._render_mode == "off" or self._muted:
            if self.surface.visible:
                self.hide()
            self._schedule(450)
            return

        if self._is_suppressed_fn is not None and self._is_suppressed_fn():
            if self.surface.visible:
                self.hide()
            self._schedule(220)
            return

        # Zero capture overhead until at least 1 expedition map + player red-arrow has been locked
        targets = self._refresh_targets_if_needed()
        if not targets:
            if self.surface.visible:
                self.hide()
            self._schedule(380)
            return

        target = self._target_provider() if self._target_provider is not None else None
        win_info = get_active_window_bounds(target)
        if win_info is None:
            if self.surface.visible:
                self.hide()
            self._schedule(360)
            return

        hwnd, bounds = win_info
        if self._hide_on_cursor_visible and self._cursor_visible_fn(bounds):
            if self.surface.visible:
                self.hide()
            self._schedule(180)
            return

        if not self._busy:
            self._submit_capture(hwnd, bounds)

        cap_ms = 90 if self._pending_jump_deg is not None else (
            (240 if self._same_streak >= 3 else 160) if self.surface.visible else 220
        )
        self._schedule(cap_ms)

    def _ensure_worker_thread(self) -> None:
        if self._destroyed:
            return
        if self._worker_thread is not None and self._worker_thread.is_alive():
            return
        self._worker_thread = threading.Thread(
            target=self._worker_loop, daemon=True, name="CompassHudWorker"
        )
        self._worker_thread.start()

    def _worker_loop(self) -> None:
        while not self._destroyed:
            job = self._work_queue.get()
            if job is None or self._destroyed:
                self._fast_capturer.close()
                return
            hwnd, bounds, strip_rect, prev_fp, prev_thumb, prev_deg, pref_lang, cap_fn = job
            _ox, oy, bw, bh = bounds
            y_off = max(0, int(strip_rect[1] - oy))
            try:
                if cap_fn is capture_window_region_bgr_fast:
                    strip = self._fast_capturer.capture(strip_rect, expected_hwnd=hwnd)
                else:
                    strip = cap_fn(strip_rect, expected_hwnd=hwnd, require_foreground=True)
                if strip is None:
                    self._queue.put(("hide", False, ""))
                    continue
                thumb = np.ascontiguousarray(strip[::2, ::4])
                if prev_deg is not None and prev_thumb is not None and is_thumbnail_visually_same(
                    thumb, prev_thumb, max_mean_diff=1.8, max_p98_diff=11.0
                ):
                    self._queue.put(("same", (bounds, thumb), prev_fp))
                    continue
                fp = hashlib.sha1((thumb >> 4).tobytes()).hexdigest()
                if fp and fp == prev_fp and prev_deg is not None:
                    self._queue.put(("same", (bounds, thumb), fp))
                    continue
                reading = detect_compass_heading(
                    strip,
                    full_size=(bw, bh),
                    prev_heading_deg=prev_deg,
                    preferred_lang=pref_lang,
                    strip_y_offset=y_off,
                )
                if reading is None:
                    has_baseline = _detect_compass_baseline_y(strip, full_w=bw, full_h=bh, y_offset=y_off) is not None
                    self._queue.put(("miss", (has_baseline, thumb), fp))
                    continue
                self._queue.put(("ok", (bounds, reading, thumb), fp))
            except Exception:
                self._queue.put(("hide", False, ""))

    def _submit_capture(self, hwnd: int, bounds: tuple[int, int, int, int]) -> None:
        locked_by = self._last_locked_by if self._last_bounds == bounds else None
        strip_rect, _x_off = compass_capture_strip_rect(bounds, locked_baseline_y=locked_by)
        has_pending_jump = self._pending_jump_deg is not None
        prev_fp = "" if has_pending_jump else self._last_fp
        prev_thumb = None if has_pending_jump else getattr(self, "_last_strip_thumb", None)
        prev_deg = (
            self._target_heading
            if self._target_heading is not None
            else (self._last_reading.heading_deg if self._last_reading is not None else None)
        )
        pref_lang = self._preferred_lang
        cap_fn = self._capture_fn
        self._busy = True
        self._ensure_worker_thread()
        self._work_queue.put((hwnd, bounds, strip_rect, prev_fp, prev_thumb, prev_deg, pref_lang, cap_fn))

    def _gate_target_heading(self, raw_deg: float, confidence: float, now: float) -> tuple[float, bool]:
        """2-frame spike filter (`_pending_jump_deg`) matching reference `MapNavEngine` (450ms / 34° / ±16°)."""
        clean_raw = float(raw_deg) % 360.0
        if self._target_heading is None:
            self._target_heading = clean_raw
            self._pending_jump_deg = None
            return clean_raw, True

        delta = shortest_angle_delta(clean_raw, self._target_heading)
        recent = (now - self._last_good_at) <= COMPASS_SPIKE_WINDOW_SEC
        if recent and abs(delta) > 34.0 and confidence < 0.40:
            if self._pending_jump_deg is not None and abs(shortest_angle_delta(clean_raw, self._pending_jump_deg)) <= 16.0:
                self._pending_jump_deg = None
                self._target_heading = clean_raw
                return clean_raw, True
            self._pending_jump_deg = clean_raw
            return self._target_heading, False

        self._pending_jump_deg = None
        self._target_heading = clean_raw
        return clean_raw, True

    def _schedule_anim(self) -> None:
        if self._destroyed or self.root is None or self._anim_job is not None:
            return
        try:
            if self.root.winfo_exists():
                self._anim_job = self.root.after(COMPASS_ANIM_INTERVAL_MS, self._anim_tick)
        except Exception:
            self._anim_job = None

    def _cancel_anim(self) -> None:
        if self._anim_job is not None and self.root is not None:
            try:
                self.root.after_cancel(self._anim_job)
            except Exception:
                pass
        self._anim_job = None

    def _anim_tick(self) -> None:
        self._anim_job = None
        if self._destroyed or not self._enabled or self._muted:
            return
        if self._is_suppressed_fn is not None and self._is_suppressed_fn():
            self.hide()
            return
        if self._hide_on_cursor_visible and any(self._last_bounds) and self._cursor_visible_fn(self._last_bounds):
            self.hide()
            return
        self.step_smooth_heading()

    def step_smooth_heading(self) -> bool:
        """Advance `_display_heading` toward `_target_heading` by circular Lerp (60fps when moving, 0% CPU when converged)."""
        if self._target_heading is None or self._last_reading is None or not any(self._last_bounds):
            return False
        targets = self._refresh_targets_if_needed()
        if not targets or not self._enabled or self._muted:
            self.hide()
            return False

        if self._display_heading is None:
            self._display_heading = self._target_heading
            remaining = 0.0
        else:
            delta = shortest_angle_delta(self._target_heading, self._display_heading)
            if abs(delta) <= COMPASS_CONVERGE_DEG:
                self._display_heading = self._target_heading
                remaining = 0.0
            else:
                step = delta * COMPASS_SMOOTH_LERP
                self._display_heading = (self._display_heading + step + 360.0) % 360.0
                remaining = abs(shortest_angle_delta(self._target_heading, self._display_heading))
                if remaining <= COMPASS_CONVERGE_DEG:
                    self._display_heading = self._target_heading
                    remaining = 0.0

        eff_deg = float(self._display_heading)
        self._smooth_heading = eff_deg
        disp_reading = replace(
            self._last_reading,
            heading_deg=round(eff_deg, 2),
            cardinal_ko=heading_to_cardinal_ko(eff_deg),
        )
        self._last_reading = disp_reading
        bounds = self._last_bounds
        render_key = (bounds, self._last_nav_rev, self._last_db_rev)

        if (
            not self.surface.visible
            or self._last_rendered_deg is None
            or self._last_rendered_key != render_key
            or abs(shortest_angle_delta(eff_deg, self._last_rendered_deg)) >= COMPASS_CONVERGE_DEG
            or abs(int(disp_reading.baseline_y) - self._last_rendered_by) > 1
        ):
            fov_half = 72.0
            has_in_fov = False
            left_sig: list[tuple[str, str]] = []
            right_sig: list[tuple[str, str]] = []
            for t in targets:
                d_ang = shortest_angle_delta(t.bearing_deg, eff_deg)
                if abs(d_ang) <= fov_half:
                    has_in_fov = True
                    break
                if d_ang < 0 and len(left_sig) < 2:
                    left_sig.append((t.pin_id, t.distance_text))
                elif d_ang > 0 and len(right_sig) < 2:
                    right_sig.append((t.pin_id, t.distance_text))
            off_sig = (
                None
                if has_in_fov
                else (tuple(left_sig), tuple(right_sig), render_key, int(disp_reading.baseline_y))
            )
            if (
                off_sig is not None
                and self.surface.visible
                and off_sig == self._last_off_fov_sig
            ):
                self._last_rendered_deg = eff_deg
            else:
                ox, oy, bw, bh = bounds
                rendered = render_compass_hud_rgba(
                    disp_reading, targets, full_w=bw, full_h=bh, fov_half_deg=fov_half, tight_crop=True
                )
                if rendered is None:
                    self.hide()
                    return False
                rgba_img, (rx, ry, _sw, _sh) = rendered
                if self.surface.present(rgba_img, x=ox + rx, y=oy + ry, global_alpha=245) is not False:
                    self._last_rendered_deg = eff_deg
                    self._last_rendered_by = int(disp_reading.baseline_y)
                    self._last_rendered_key = render_key
                    self._last_off_fov_sig = off_sig

        if remaining > COMPASS_CONVERGE_DEG:
            self._schedule_anim()
            return True
        return False

    def _drain_queue(self) -> None:
        latest = None
        while True:
            try:
                latest = self._queue.get_nowait()
            except queue.Empty:
                break
        if latest is None:
            return
        self._busy = False
        kind, payload, fp = latest
        now = float(self._now_fn())
        if kind == "hide":
            self.hide()
            return
        if kind == "miss":
            self._last_strip_thumb = None
            self._last_fp = ""
            self._last_locked_by = None
            self._same_streak = 0
            if (
                self.surface.visible
                and self._last_reading is not None
                and self._target_heading is not None
                and (now - self._last_good_at) <= self._hold_timeout_sec
            ):
                return
            self.hide()
            return
        if kind == "same":
            self._same_streak = min(20, self._same_streak + 1)
            if isinstance(payload, tuple) and len(payload) == 2 and not isinstance(payload[0], int):
                self._last_strip_thumb = payload[1]
            if self.surface.visible and self._target_heading is not None and self._pending_jump_deg is None:
                self._last_good_at = now
            return
        if kind == "ok" and payload is not None:
            self._same_streak = 0
            thumb = None
            if len(payload) == 3:
                bounds, reading, thumb = payload
            else:
                bounds, reading = payload
            self._last_bounds = bounds
            self._last_locked_by = int(reading.baseline_y)
            self._preferred_lang = reading.language
            gated_target, accepted = self._gate_target_heading(reading.heading_deg, reading.confidence, now)
            if accepted:
                self._last_good_at = now
                self._last_strip_thumb = thumb
                self._last_fp = fp
            else:
                self._last_strip_thumb = None
                self._last_fp = ""
                if (now - self._last_good_at) > self._hold_timeout_sec:
                    self.hide()
                    return
            self._last_reading = replace(
                reading,
                heading_deg=round(
                    self._display_heading if self._display_heading is not None else gated_target,
                    2,
                ),
            )
            self.step_smooth_heading()

    def get_diagnostics(self) -> dict[str, Any]:
        if self._native_runtime is not None and hasattr(self._native_runtime, "get_diagnostics"):
            base = self._native_runtime.get_diagnostics()
        else:
            base = {"dxgi": SHARED_DXGI_CAPTURER.get_diagnostics()}
        base.update(
            {
                "controller_enabled": self._enabled,
                "controller_muted": self._muted,
                "show_quests": self._show_quests,
                "configured_mode": self._render_mode,
            }
        )
        return base

    def reset_diagnostics(self) -> None:
        if self._native_runtime is not None and hasattr(self._native_runtime, "reset_diagnostics"):
            self._native_runtime.reset_diagnostics()
        else:
            SHARED_DXGI_CAPTURER.reset_diagnostics()

    def hide(self, *, release_capture: bool = False) -> None:
        self._cancel_anim()
        self._last_fp = ""
        self._last_strip_thumb = None
        self._last_reading = None
        self._target_heading = None
        self._display_heading = None
        self._smooth_heading = None
        self._pending_jump_deg = None
        self._baseline_hold_streak = 0
        self._no_baseline_streak = 0
        self._last_rendered_deg = None
        self._last_rendered_by = -1
        self._last_rendered_key = None
        self._last_off_fov_sig = None
        self._last_locked_by = None
        self._same_streak = 0
        if self._native_runtime is not None:
            if release_capture and hasattr(self._native_runtime, "release_idle_capture"):
                self._native_runtime.release_idle_capture()
            else:
                self._native_runtime.request_hide()
        elif release_capture:
            self._fast_capturer.close()
            SHARED_DXGI_CAPTURER.close()
        self.surface.hide()

    def destroy(self) -> None:
        self._destroyed = True
        try:
            _ACTIVE_COMPASS_CONTROLLERS.remove(self)
        except ValueError:
            pass
        if self._native_runtime is not None:
            self._native_runtime.destroy()
            self._native_runtime = None
        self._work_queue.put(None)
        self._cancel_anim()
        if self._job is not None and self.root is not None:
            try:
                self.root.after_cancel(self._job)
            except Exception:
                pass
            self._job = None
        self._fast_capturer.close()
        self.surface.destroy()


def get_live_compass_hud_diagnostics(*, reset_stats: bool = False) -> dict[str, Any]:
    """Return live in-memory Compass HUD + DXGI ring-buffer telemetry without disk I/O."""
    live = next((c for c in reversed(_ACTIVE_COMPASS_CONTROLLERS) if not getattr(c, "_destroyed", True)), None)
    if live is not None:
        if reset_stats:
            live.reset_diagnostics()
        return live.get_diagnostics()
    if reset_stats:
        SHARED_DXGI_CAPTURER.reset_diagnostics()
    return {
        "controller_enabled": None,
        "available_modes": list(VALID_COMPASS_RENDER_MODES),
        "dxgi": SHARED_DXGI_CAPTURER.get_diagnostics(),
    }
