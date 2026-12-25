"""On-demand `]` key in-game map quest pin & permanent bookmark overlay (v2.6.0).

Architecture (Leaflet CRS.Simple / 2D Similarity Camera + OCR Landmark Anchor):
  - Strictly on-demand & EAC-safe: ZERO background capture/OCR when hidden (0% CPU/FPS)
  - Models the in-game map as a continuous 2D similarity camera ``(tx, ty, sx, sy)`` over
    the FULL game client window ``(ox, oy, bw, bh)``, handling BOTH 1.0x centered square
    maps AND zoomed wide/full-screen 16:9 maps (1.0x -> 4.5x) seamlessly!
  - Multi-path reference map resolution works identically in dev AND frozen PyInstaller EXE
    (plus automatic local 1.0x reference caching under %LOCALAPPDATA%\\HungerLocalAssistant\\maps).
  - Fast incremental center-patch multi-scale 2D FFT registration (~25ms) with parabolic
    sub-pixel peak refinement + printed English map-landmark OCR cross-check.
  - Clicking/hovering a quest pin renders a sleek dark-glass card WITH a crisp 4x magnified
    tactical map inset (or custom user spot screenshot in %LOCALAPPDATA%\\...\\pin_thumbs\\).
  - Instant <30ms hide on M / Esc / ] / F6 / focus loss / profile switch.
"""

from __future__ import annotations

import ctypes
from ctypes import wintypes
from dataclasses import dataclass
import math
from pathlib import Path
import queue
import re
import sys
import tempfile
import threading
import time
import tkinter as tk
from typing import Any, Callable

from core import vision_ops as cv2

if cv2.HAS_NATIVE_VISION:
    import numpy as np
    HAS_CV2 = True
else:  # pragma: no cover
    cv2 = None  # type: ignore[assignment]
    np = None  # type: ignore[assignment]
    HAS_CV2 = False

try:
    from PIL import Image, ImageDraw, ImageTk
    HAS_PIL_TK = True
except Exception:  # pragma: no cover
    Image = None  # type: ignore[assignment]
    ImageDraw = None  # type: ignore[assignment]
    ImageTk = None  # type: ignore[assignment]
    HAS_PIL_TK = False

from core.app_log import get_logger
from core.map_bookmarks import (
    DEFAULT_MAP_AUTO_OPEN,
    DEFAULT_MAP_BOOKMARK_DELETE_KEY,
    DEFAULT_MAP_BOOKMARK_KEY,
    DEFAULT_MAP_TEMP_BOOKMARK_KEY,
    MAP_AUTO_OPEN_SETTING,
    MAP_BOOKMARK_DELETE_KEY_SETTING,
    MAP_BOOKMARK_KEY_SETTING,
    MAP_TEMP_BOOKMARK_KEY_SETTING,
    SHARED_SESSION_NAV,
    PermanentMapBookmark,
    PlayerMapPosition,
    SessionMapNavigationState,
    TemporaryMapBookmark,
    cardinal_bearing_from,
    compute_target_vector,
    delete_permanent_bookmark,
    format_distance_m,
    list_permanent_bookmarks,
    map_bookmark_delete_key_meta,
    map_bookmark_key_meta,
    map_temp_bookmark_key_meta,
    save_permanent_bookmark,
    waypoint_order_badge,
)
from core.overlay_engine import (
    ArgbOverlaySurface,
    ArgbPainter,
    HAS_PIL as HAS_ARGB_PIL,
    enforce_clickthrough_hwnd,
    parse_hex_rgba,
)
from core.paths import app_home_dir
from core.win32_window import find_visible_game_window, get_active_window_bounds, is_os_cursor_visible
from hover_border import _MASK, _window_api, exclude_from_capture
from quest_auto_sync import (
    capture_window_region_bgr_fast,
    frame_fingerprint,
    frame_thumbnail_u8,
    is_thumbnail_visually_same,
)
from quest_map_guide import (
    EXPEDITION_MAPS,
    MAP_LANDMARKS,
    PRECISION_LABELS,
    ResolvedMapPin,
    identify_map_id_from_text,
    resolve_map_quest_pins,
)

_LOG = get_logger("map_overlay")

_REF_MAP_SIZE = 256
_MAP_REF_FILES: dict[str, str] = {
    "jacques_bridge": "Jacques Bridge.png",
    "sarlat_farm": "Sarlat Farm.png",
    "sombre_forest": "Sombre Forest.png",
}
_REF_GRAY_CACHE: dict[str, Any] = {}
_REF_ASPECT_CACHE: dict[str, float] = {}
_REF_PIL_CACHE: dict[str, Any] = {}
_FULL_VIEWPORT: tuple[float, float, float, float] = (0.0, 0.0, 1.0, 1.0)


@dataclass(frozen=True)
class MapCamera:
    """2D similarity projection mapping normalized map ``(nx, ny) in [0,1]^2`` to client pixels."""

    tx: float
    ty: float
    sx: float
    sy: float
    score: float = 1.0
    method: str = "fft"

    def to_viewport(self, frame_w: int, frame_h: int) -> tuple[float, float, float, float]:
        """Express this camera as a normalized viewport ``(vx0, vy0, vw, vh)`` over ``(0, 0, frame_w, frame_h)``."""
        sx = max(10.0, float(self.sx))
        sy = max(10.0, float(self.sy))
        return (
            round(-float(self.tx) / sx, 5),
            round(-float(self.ty) / sy, 5),
            round(float(frame_w) / sx, 5),
            round(float(frame_h) / sy, 5),
        )

    @classmethod
    def from_viewport(
        cls,
        viewport: tuple[float, float, float, float],
        frame_w: int,
        frame_h: int,
        *,
        score: float = 1.0,
    ) -> "MapCamera":
        vx0, vy0, vw, vh = viewport
        sx = float(frame_w) / max(0.05, float(vw))
        sy = float(frame_h) / max(0.05, float(vh))
        return cls(tx=-float(vx0) * sx, ty=-float(vy0) * sy, sx=sx, sy=sy, score=score)


@dataclass(frozen=True)
class DetectedPlayerArrow:
    """Visually detected crimson player arrowhead on the expedition parchment map."""

    nx: float
    ny: float
    screen_xy: tuple[int, int]
    area: int
    confidence: float = 1.0


@dataclass(frozen=True)
class DetectedInGameMap:
    map_id: str
    map_rect: tuple[int, int, int, int]   # Overlay rect in client coordinates (full window when camera-tracked)
    title_raw: str
    elapsed_ms: float
    viewport: tuple[float, float, float, float] = _FULL_VIEWPORT
    viewport_score: float = 0.0
    camera: MapCamera | None = None
    player_arrow: DetectedPlayerArrow | None = None


def _candidate_ref_dirs() -> list[Path]:
    """Search both source workspace, PyInstaller frozen EXE ancestors, CWD, and %LOCALAPPDATA% cache."""
    dirs: list[Path] = []
    here = Path(__file__).resolve().parent
    dirs.append(here / "Import" / "지도")
    try:
        exe_dir = Path(sys.executable).resolve().parent
        dirs.append(exe_dir / "Import" / "지도")
        dirs.append(exe_dir.parent / "Import" / "지도")
        dirs.append(exe_dir.parent.parent / "Import" / "지도")
    except Exception:
        pass
    try:
        dirs.append(Path.cwd() / "Import" / "지도")
    except Exception:
        pass
    try:
        dirs.append(app_home_dir() / "maps")
    except Exception:
        pass
    # Deduplicate preserving priority order
    seen: set[str] = set()
    uniq: list[Path] = []
    for d in dirs:
        key = str(d).lower()
        if key not in seen:
            seen.add(key)
            uniq.append(d)
    return uniq


def _find_ref_map_path(map_id: str) -> Path | None:
    mid = (map_id or "").strip().lower()
    fname = _MAP_REF_FILES.get(mid)
    if not fname:
        return None
    for folder in _candidate_ref_dirs():
        for cand_name in (fname, f"{mid}.png"):
            p = folder / cand_name
            if p.is_file():
                return p
    return None


def _cache_live_reference_map(map_id: str, parch_bgr: Any) -> None:
    """When no Import/지도 file exists on this PC, cache a clean 1.0x capture for future zoom tracking."""
    if not HAS_CV2 or parch_bgr is None or getattr(parch_bgr, "size", 0) == 0:
        return
    mid = (map_id or "").strip().lower()
    if mid not in _MAP_REF_FILES:
        return
    try:
        maps_dir = app_home_dir() / "maps"
        maps_dir.mkdir(parents=True, exist_ok=True)
        out_path = maps_dir / f"{mid}.png"
        if out_path.is_file():
            return
        ok, buf = cv2.imencode(".png", parch_bgr)
        if ok:
            out_path.write_bytes(buf.tobytes())
            # Clear negative cache entries so the freshly cached map loads immediately
            _REF_GRAY_CACHE.pop(mid, None)
            _REF_ASPECT_CACHE.pop(mid, None)
            _REF_PIL_CACHE.pop(mid, None)
            _LOG.info("Cached live 1.0x reference map for %s -> %s", mid, out_path)
    except Exception:
        pass


def _load_ref_map_gray(map_id: str) -> Any:
    """Load and cache the downscaled grayscale reference expedition map for zoom/pan tracking."""
    if not HAS_CV2:
        return None
    mid = (map_id or "").strip().lower()
    if mid in _REF_GRAY_CACHE and _REF_GRAY_CACHE[mid] is not None:
        return _REF_GRAY_CACHE[mid]
    raw_bytes: bytes | None = None
    target = _find_ref_map_path(mid)
    if target is not None:
        try:
            raw_bytes = target.read_bytes()
        except Exception:
            raw_bytes = None
    if raw_bytes is None:
        fname = _MAP_REF_FILES.get(mid)
        if fname:
            try:
                from core.asset_vault import get_vault_bytes

                raw_bytes = get_vault_bytes(f"Import/지도/{fname}") or get_vault_bytes(f"maps/{fname}")
            except Exception:
                raw_bytes = None
    if not raw_bytes:
        return None
    try:
        arr = cv2.imdecode(raw_bytes, cv2.IMREAD_COLOR)
        if arr is None or arr.size == 0:
            return None
        rh, rw = arr.shape[:2]
        gray = cv2.cvtColor(arr, cv2.COLOR_BGR2GRAY)
        small = cv2.resize(gray, (_REF_MAP_SIZE, _REF_MAP_SIZE), interpolation=cv2.INTER_AREA).astype(np.float32)
        _REF_GRAY_CACHE[mid] = small
        _REF_ASPECT_CACHE[mid] = float(rh) / max(1.0, float(rw))
        if HAS_PIL_TK and Image is not None:
            _REF_PIL_CACHE[mid] = Image.fromarray(arr[:, :, ::-1]).convert("RGB")
        return small
    except Exception:
        return None


def _get_ref_map_aspect(map_id: str) -> float:
    mid = (map_id or "").strip().lower()
    if mid not in _REF_ASPECT_CACHE:
        _load_ref_map_gray(mid)
    return float(_REF_ASPECT_CACHE.get(mid, 1.0))


def _get_ref_map_pil(map_id: str) -> Any:
    mid = (map_id or "").strip().lower()
    if mid not in _REF_PIL_CACHE:
        _load_ref_map_gray(mid)
    return _REF_PIL_CACHE.get(mid)


def prepare_ref_map_gray(ref_bgr: Any) -> Any:
    """Convert any reference map BGR image to the canonical ``_REF_MAP_SIZE`` float32 template."""
    if not HAS_CV2 or ref_bgr is None or getattr(ref_bgr, "size", 0) == 0:
        return None
    gray = cv2.cvtColor(ref_bgr, cv2.COLOR_BGR2GRAY) if ref_bgr.ndim == 3 else ref_bgr
    return cv2.resize(gray, (_REF_MAP_SIZE, _REF_MAP_SIZE), interpolation=cv2.INTER_AREA).astype(np.float32)


def _parchment_occupancy_ratio(parch_bgr: Any) -> float:
    """Quickly verify the parchment map is still open (~0.3 ms)."""
    if not HAS_CV2 or parch_bgr is None or getattr(parch_bgr, "size", 0) == 0:
        return 0.0
    sub = parch_bgr[::8, ::8]
    if sub.size == 0:
        return 0.0
    b = sub[:, :, 0].astype(np.int16)
    g = sub[:, :, 1].astype(np.int16)
    r = sub[:, :, 2].astype(np.int16)
    parch = (r >= 105) & (g >= 98) & (b >= 82) & (np.abs(r - b) <= 58) & (r >= b - 18)
    return float(np.mean(parch))


def _parabolic_subpixel(res: Any, px: int, py: int) -> tuple[float, float]:
    """Sub-pixel parabolic peak refinement in the 3x3 neighborhood of ``(px, py)``."""
    rh, rw = res.shape[:2]
    dx = 0.0
    dy = 0.0
    if 0 < px < rw - 1:
        l_v, c_v, r_v = float(res[py, px - 1]), float(res[py, px]), float(res[py, px + 1])
        denom = (l_v - 2.0 * c_v + r_v)
        if abs(denom) > 1e-6:
            dx = max(-0.5, min(0.5, 0.5 * (l_v - r_v) / denom))
    if 0 < py < rh - 1:
        u_v, c_v, d_v = float(res[py - 1, px]), float(res[py, px]), float(res[py + 1, px])
        denom = (u_v - 2.0 * c_v + d_v)
        if abs(denom) > 1e-6:
            dy = max(-0.5, min(0.5, 0.5 * (u_v - d_v) / denom))
    return float(px) + dx, float(py) + dy


def estimate_map_camera(
    patch_or_frame_bgr: Any,
    ref_gray: Any,
    *,
    frame_size: tuple[int, int] | None = None,
    patch_center_xy: tuple[float, float] | None = None,
    ref_aspect: float = 1.0,
    prev_camera: MapCamera | None = None,
    min_score: float = 0.44,
) -> MapCamera | None:
    """Estimate exact 2D similarity camera ``(tx, ty, sx, sy)`` via center-patch multi-scale 2D FFT.

    Works identically whether the in-game map is 1.0x centered square, 1.5x expanded, or
    2.0x..4.5x full-screen 16:9 — zero dependence on map borders or aspect ratio!

    Supports both:
      - Full game frame ``(1920x1080)`` (auto-crops clean center square patch)
      - Pre-cropped center square patch ``(480x480)`` with explicit ``patch_center_xy`` (4x faster live capture!)
    """
    if not HAS_CV2 or patch_or_frame_bgr is None or ref_gray is None:
        return None
    ih, iw = patch_or_frame_bgr.shape[:2]
    if ih < 96 or iw < 96:
        return None

    if patch_center_xy is None:
        fw, fh = (iw, ih) if frame_size is None else frame_size
        ps = min(480, max(120, int(round(min(iw, ih) * 0.46))))
        cx, cy = iw * 0.5, ih * 0.5
        x0 = max(0, int(round(cx - ps * 0.5)))
        y0 = max(0, int(round(cy - ps * 0.5)))
        patch = patch_or_frame_bgr[y0 : y0 + ps, x0 : x0 + ps]
        ps_w, ps_h = patch.shape[1], patch.shape[0]
        pcx = x0 + ps_w * 0.5
        pcy = y0 + ps_h * 0.5
    else:
        fw, fh = frame_size if frame_size is not None else (iw, ih)
        patch = patch_or_frame_bgr
        ps_w, ps_h = iw, ih
        pcx, pcy = float(patch_center_xy[0]), float(patch_center_xy[1])

    if ps_w < 64 or ps_h < 64:
        return None
    patch_gray = cv2.cvtColor(patch, cv2.COLOR_BGR2GRAY) if patch.ndim == 3 else patch
    patch_base = cv2.resize(patch_gray, (144, 144), interpolation=cv2.INTER_AREA)
    ref_h, ref_w = ref_gray.shape[:2]
    aspect = max(0.75, min(1.35, float(ref_aspect or 1.0)))

    min_s = max(float(ps_w) * 1.05, float(fh) * 0.72)
    max_s = float(fh) * 4.6

    # Two-stage coarse-to-fine 2D FFT pyramid:
    #   Stage A searches scales on a 128x128 coarse reference (~1.4ms/probe vs ~11ms at 256x256, ~7x faster!)
    #   Stage B refines ONLY the winning scale at full 256x256 resolution with parabolic subpixel precision.
    use_pyramid = ref_w >= 192 and ref_h >= 192
    if use_pyramid:
        c_rw, c_rh = ref_w // 2, ref_h // 2
        ref_coarse = cv2.resize(ref_gray, (c_rw, c_rh), interpolation=cv2.INTER_AREA).astype(np.float32)
        patch_coarse = cv2.resize(patch_base, (96, 96), interpolation=cv2.INTER_AREA)
        coarse_best_sc = -1.0
        coarse_best_s = float(fh)
        coarse_tried: set[tuple[int, int]] = set()

        def _probe_coarse(scale_px: float) -> None:
            nonlocal coarse_best_sc, coarse_best_s
            ctw = int(round(float(c_rw) * float(ps_w) / scale_px))
            cth = int(round(float(c_rh) * float(ps_h) / (scale_px * aspect)))
            if ctw < 11 or cth < 11 or ctw >= c_rw - 1 or cth >= c_rh - 1:
                return
            if (ctw, cth) in coarse_tried:
                return
            coarse_tried.add((ctw, cth))
            qc = cv2.resize(patch_coarse, (ctw, cth), interpolation=cv2.INTER_AREA).astype(np.float32)
            res_c = cv2.matchTemplate(ref_coarse, qc, cv2.TM_CCOEFF_NORMED)
            _, max_vc, _, _ = cv2.minMaxLoc(res_c)
            if float(max_vc) > coarse_best_sc:
                coarse_best_sc = float(max_vc)
                coarse_best_s = float(scale_px)

        coarse_locked = False
        if prev_camera is not None and min_s <= prev_camera.sx <= max_s:
            s_prev = float(prev_camera.sx)
            # Pan-first fast path: if zoom scale did not change (1.0x open or LMB map drag),
            # a single coarse probe at s_prev locks >= 0.78 in ~1.2 ms and skips 11 zoom FFTs!
            _probe_coarse(s_prev)
            if coarse_best_sc >= 0.78:
                coarse_locked = True
            else:
                for mult in (0.72, 0.80, 0.88, 0.94, 0.97, 1.03, 1.06, 1.12, 1.20, 1.30, 1.42):
                    cand = s_prev * mult
                    if min_s <= cand <= max_s:
                        _probe_coarse(cand)

        if coarse_best_sc < 0.62:
            for mult in np.geomspace(min_s, max_s, 24):
                _probe_coarse(float(mult))

        if coarse_best_sc < min_score * 0.76:
            return None

    best_score = -1.0
    best_s = coarse_best_s if use_pyramid else float(fh)
    best_pt: tuple[float, float] = (0.0, 0.0)
    best_tw_th: tuple[float, float] = (float(ref_w) * 0.5, float(ref_h) * 0.5)
    tried_sizes: set[tuple[int, int]] = set()

    def _probe(scale_px: float) -> None:
        nonlocal best_score, best_s, best_pt, best_tw_th
        tw_f = float(ref_w) * float(ps_w) / scale_px
        th_f = float(ref_h) * float(ps_h) / (scale_px * aspect)
        tw = int(round(tw_f))
        th = int(round(th_f))
        if tw < 22 or th < 22 or tw >= ref_w - 2 or th >= ref_h - 2:
            return
        if (tw, th) in tried_sizes:
            return
        tried_sizes.add((tw, th))
        q = cv2.resize(patch_base, (tw, th), interpolation=cv2.INTER_AREA).astype(np.float32)
        res = cv2.matchTemplate(ref_gray, q, cv2.TM_CCOEFF_NORMED)
        _, max_v, _, max_loc = cv2.minMaxLoc(res)
        if float(max_v) > best_score:
            best_score = float(max_v)
            best_s = float(scale_px)
            best_pt = _parabolic_subpixel(res, int(max_loc[0]), int(max_loc[1]))
            best_tw_th = (float(tw), float(th))

    if use_pyramid:
        s0 = coarse_best_s
        fine_mults = (0.99, 1.00, 1.01) if coarse_locked else (0.94, 0.97, 0.99, 1.00, 1.01, 1.03, 1.06)
        for mult in fine_mults:
            cand = s0 * mult
            if min_s <= cand <= max_s:
                _probe(cand)
    else:
        if prev_camera is not None and min_s <= prev_camera.sx <= max_s:
            s_prev = float(prev_camera.sx)
            for mult in (0.72, 0.80, 0.88, 0.94, 0.97, 1.00, 1.03, 1.06, 1.12, 1.20, 1.30, 1.42):
                cand = s_prev * mult
                if min_s <= cand <= max_s:
                    _probe(cand)
        if best_score < 0.65:
            for mult in np.geomspace(min_s, max_s, 30):
                _probe(float(mult))
        if best_score >= min_score * 0.85:
            s0 = best_s
            for mult in (0.93, 0.955, 0.975, 0.99, 1.01, 1.025, 1.045, 1.07):
                cand = s0 * mult
                if min_s <= cand <= max_s:
                    _probe(cand)

    if best_score < min_score:
        return None

    # Reconstruct exact full-map scale & translation from matched template size
    tw_used, th_used = best_tw_th
    sx = float(ref_w) * float(ps_w) / tw_used
    sy = float(ref_h) * float(ps_h) / th_used
    uc = (best_pt[0] + tw_used * 0.5) / float(ref_w)
    vc = (best_pt[1] + th_used * 0.5) / float(ref_h)
    tx = pcx - uc * sx
    ty = pcy - vc * sy
    return MapCamera(
        tx=round(tx, 2),
        ty=round(ty, 2),
        sx=round(sx, 2),
        sy=round(sy, 2),
        score=round(best_score, 4),
        method="fft_center",
    )


def solve_camera_from_ocr_landmarks(
    ocr_boxes: list[dict[str, Any]],
    map_id: str,
    *,
    ref_aspect: float = 1.0,
) -> MapCamera | None:
    """Compute a 2D similarity camera directly from >= 2 OCR-detected printed map place names.

    Provides an independent landmark-anchored geometric fallback when zoomed deep (> 3.5x)
    or when no reference map image exists yet.
    """
    landmarks = MAP_LANDMARKS.get((map_id or "").strip().lower(), ())
    if not landmarks or not ocr_boxes:
        return None

    matches: list[tuple[float, float, float, float]] = []  # (nx, ny, sx_px, sy_px)
    used_labels: set[str] = set()
    for b in ocr_boxes:
        txt = re.sub(r"[^a-zA-Z' ]+", " ", str(b.get("text") or "")).strip().lower()
        if len(txt) < 4:
            continue
        bx = float(b.get("x", 0)) + float(b.get("w", 0)) * 0.5
        by = float(b.get("y", 0)) + float(b.get("h", 0)) * 0.5
        for lm in landmarks:
            lbl = str(lm["label"])
            if lbl in used_labels:
                continue
            aliases = lm.get("aliases", ())
            if any(al in txt for al in aliases if len(al) >= 4):
                matches.append((float(lm["nx"]), float(lm["ny"]), bx, by))
                used_labels.add(lbl)
                break
    if len(matches) < 2:
        return None

    # Pairwise scale estimation (median of valid pairs with sufficient separation)
    scales: list[float] = []
    aspect = max(0.75, min(1.35, float(ref_aspect or 1.0)))
    for i in range(len(matches)):
        for j in range(i + 1, len(matches)):
            dnx = matches[j][0] - matches[i][0]
            dny = (matches[j][1] - matches[i][1]) * aspect
            dnorm = math.hypot(dnx, dny)
            if dnorm < 0.08:
                continue
            dsx = matches[j][2] - matches[i][2]
            dsy = matches[j][3] - matches[i][3]
            dpx = math.hypot(dsx, dsy)
            if dpx >= 80.0:
                scales.append(dpx / dnorm)
    if not scales:
        return None
    scales.sort()
    sx = scales[len(scales) // 2]
    sy = sx * aspect
    if not (500.0 <= sx <= 6500.0):
        return None
    txs = [m[2] - m[0] * sx for m in matches]
    tys = [m[3] - m[1] * sy for m in matches]
    txs.sort()
    tys.sort()
    tx = txs[len(txs) // 2]
    ty = tys[len(tys) // 2]
    return MapCamera(tx=round(tx, 2), ty=round(ty, 2), sx=round(sx, 2), sy=round(sy, 2), score=0.72, method="ocr_landmarks")


def _ocr_landmark_camera_from_bgr(
    full_bgr: Any,
    map_id: str,
    *,
    ref_aspect: float = 1.0,
) -> MapCamera | None:
    """Recover a 2D map camera via English WinRT OCR landmark anchors on a full map frame."""
    if not HAS_CV2 or full_bgr is None or getattr(full_bgr, "size", 0) == 0:
        return None
    try:
        from games.hunger.growth_ocr import _ocr_bgr_boxes

        en_boxes = _ocr_bgr_boxes(full_bgr, scale=1, language="en")
        return solve_camera_from_ocr_landmarks(en_boxes, map_id, ref_aspect=ref_aspect)
    except Exception:
        return None


def estimate_map_viewport(
    parch_bgr: Any,
    ref_gray: Any,
    *,
    min_score: float = 0.46,
) -> tuple[tuple[float, float, float, float], float] | None:
    """Estimate visible normalized viewport ``(vx0, vy0, vw, vh)`` on the zoomed/panned in-game map.

    Backward-compatible API used by unit tests and cropped-parchment diagnostics; internally powered
    by the higher-accuracy ``estimate_map_camera`` engine.
    """
    if not HAS_CV2 or parch_bgr is None or ref_gray is None:
        return None
    h, w = parch_bgr.shape[:2]
    if h < 100 or w < 100:
        return None
    cam = estimate_map_camera(parch_bgr, ref_gray, frame_size=(w, h), ref_aspect=1.0, min_score=min_score)
    if cam is None:
        return None
    vx0, vy0, vw, vh = cam.to_viewport(w, h)
    # Snap tiny ~1.0x border rounding noise back to exact full viewport
    if 0.94 <= vw <= 1.06 and 0.94 <= vh <= 1.06 and abs(vx0) <= 0.035 and abs(vy0) <= 0.035:
        return _FULL_VIEWPORT, cam.score
    return (round(vx0, 4), round(vy0, 4), round(vw, 4), round(vh, 4)), cam.score


def identify_map_visually(
    frame_or_parch_bgr: Any,
    *,
    hint_camera: MapCamera | None = None,
    square_1x_rect: tuple[int, int, int, int] | None = None,
) -> tuple[str, MapCamera] | None:
    """Identify which expedition map is shown even when zoomed in past the top-left title banner."""
    if not HAS_CV2 or frame_or_parch_bgr is None:
        return None

    # 0.3ms 64x64 global correlation pre-ranker when full 1.0x parchment square is visible
    if square_1x_rect is not None:
        mx, my, mw, mh = square_1x_rect
        parch = frame_or_parch_bgr[my : my + mh, mx : mx + mw]
        if parch.size > 0 and parch.shape[0] >= 64 and parch.shape[1] >= 64:
            pg = cv2.cvtColor(parch, cv2.COLOR_BGR2GRAY) if parch.ndim == 3 else parch
            q64 = cv2.resize(pg, (64, 64), interpolation=cv2.INTER_AREA).astype(np.float32)
            q64 -= float(q64.mean())
            qn = float(np.linalg.norm(q64))
            if qn > 1e-3:
                q64 /= qn
                pre_ranked: list[tuple[float, str]] = []
                for mid in _MAP_REF_FILES:
                    rg = _load_ref_map_gray(mid)
                    if rg is None:
                        continue
                    r64 = cv2.resize(rg, (64, 64), interpolation=cv2.INTER_AREA).astype(np.float32)
                    r64 -= float(r64.mean())
                    rn = float(np.linalg.norm(r64))
                    if rn > 1e-3:
                        pre_ranked.append((float(np.sum(q64 * (r64 / rn))), mid))
                pre_ranked.sort(key=lambda t: t[0], reverse=True)
                if pre_ranked and pre_ranked[0][0] >= 0.55:
                    sec = pre_ranked[1][0] if len(pre_ranked) > 1 else 0.0
                    if (pre_ranked[0][0] - sec) >= 0.18:
                        win_mid = pre_ranked[0][1]
                        win_ref = _load_ref_map_gray(win_mid)
                        if win_ref is not None:
                            win_cam = estimate_map_camera(
                                frame_or_parch_bgr,
                                win_ref,
                                ref_aspect=_get_ref_map_aspect(win_mid),
                                prev_camera=hint_camera,
                                min_score=0.58,
                            )
                            if win_cam is not None:
                                return win_mid, win_cam

    ranked: list[tuple[float, str, MapCamera]] = []
    for mid in _MAP_REF_FILES:
        ref_g = _load_ref_map_gray(mid)
        if ref_g is None:
            continue
        cam = estimate_map_camera(
            frame_or_parch_bgr,
            ref_g,
            ref_aspect=_get_ref_map_aspect(mid),
            prev_camera=hint_camera,
            min_score=0.50,
        )
        if cam is not None:
            ranked.append((cam.score, mid, cam))
    if not ranked:
        return None
    ranked.sort(key=lambda t: t[0], reverse=True)
    top_sc, top_mid, top_cam = ranked[0]
    second_sc = ranked[1][0] if len(ranked) > 1 else 0.0
    if top_sc >= 0.58 and (top_sc - second_sc) >= 0.09:
        return top_mid, top_cam
    return None


def project_norm_to_screen(
    nx: float,
    ny: float,
    viewport: tuple[float, float, float, float],
    map_screen_rect: tuple[int, int, int, int],
) -> tuple[int, int, bool]:
    """Project normalized map ``(nx, ny)`` through visible ``viewport`` into screen coords.

    Returns ``(screen_x, screen_y, is_onscreen)``. Off-screen pins clamp to the overlay border.
    """
    vx0, vy0, vw, vh = viewport
    mx, my, mw, mh = map_screen_rect
    vw = max(0.05, float(vw))
    vh = max(0.05, float(vh))
    u = (float(nx) - float(vx0)) / vw
    v = (float(ny) - float(vy0)) / vh
    onscreen = (-0.01 <= u <= 1.01) and (-0.01 <= v <= 1.01)
    cu = max(0.025, min(0.975, u))
    cv = max(0.045, min(0.975, v))
    sx = mx + int(round(cu * mw))
    sy = my + int(round(cv * mh))
    return sx, sy, onscreen


def screen_to_norm_map(
    cursor_xy: tuple[int, int],
    viewport: tuple[float, float, float, float],
    map_screen_rect: tuple[int, int, int, int],
) -> tuple[float, float] | None:
    """Inverse-project screen cursor coordinates onto normalized full-map coordinates ``(nx, ny)``."""
    cx, cy = cursor_xy
    mx, my, mw, mh = map_screen_rect
    if mw <= 10 or mh <= 10:
        return None
    if not (mx <= cx <= mx + mw and my <= cy <= my + mh):
        return None
    vx0, vy0, vw, vh = viewport
    u = (cx - mx) / float(mw)
    v = (cy - my) / float(mh)
    nx = float(vx0) + u * float(vw)
    ny = float(vy0) + v * float(vh)
    if not (-0.02 <= nx <= 1.02 and -0.02 <= ny <= 1.02):
        return None
    return round(max(0.005, min(0.995, nx)), 4), round(max(0.005, min(0.995, ny)), 4)


def detect_ingame_map_rect(bgr) -> tuple[int, int, int, int] | None:
    """Detect the parchment expedition map border ``(mx, my, mw, mh)`` in a BGR frame.

    Accepts BOTH:
      - 1.0x centered square parchment maps (``aspect 0.86..1.18``)
      - Zoomed expanded / full-screen 16:9 parchment maps (``aspect 1.18..2.20``, ``fill >= 0.65``, ``rh >= 0.72*H``)
    Strictly rejects portrait Journal parchment (``aspect < 0.82``) and dark inventory/combat screens.
    """
    if not HAS_CV2 or bgr is None or getattr(bgr, "size", 0) == 0:
        return None
    h, w = bgr.shape[:2]
    if h < 200 or w < 200:
        return None

    scale = min(1.0, 480.0 / float(h))
    if scale < 0.99:
        small = cv2.resize(bgr, (int(round(w * scale)), int(round(h * scale))), interpolation=cv2.INTER_AREA)
    else:
        small = bgr
        scale = 1.0
    sh, sw = small.shape[:2]

    b = small[:, :, 0].astype(np.int16)
    g = small[:, :, 1].astype(np.int16)
    r = small[:, :, 2].astype(np.int16)
    parch = (
        (r >= 112)
        & (g >= 106)
        & (b >= 90)
        & (np.abs(r - b) <= 56)
        & (r >= b - 16)
    ).astype(np.uint8) * 255

    kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (7, 7))
    closed = cv2.morphologyEx(parch, cv2.MORPH_CLOSE, kernel)
    num_labels, labels, stats, _centroids = cv2.connectedComponentsWithStats(closed, connectivity=8)
    if num_labels <= 1:
        return None

    best_lbl = None
    best_rect = None
    best_area = 0
    min_h = int(sh * 0.42)
    for lbl in range(1, num_labels):
        rx = int(stats[lbl, cv2.CC_STAT_LEFT])
        ry = int(stats[lbl, cv2.CC_STAT_TOP])
        rw = int(stats[lbl, cv2.CC_STAT_WIDTH])
        rh = int(stats[lbl, cv2.CC_STAT_HEIGHT])
        area = int(stats[lbl, cv2.CC_STAT_AREA])
        if rh < min_h or rw < min_h:
            continue
        aspect = rw / max(1.0, float(rh))
        fill_ratio = area / max(1.0, float(rw * rh))
        is_square_map = (0.86 <= aspect <= 1.18) and (fill_ratio >= 0.58)
        is_zoomed_wide_map = (1.18 < aspect <= 2.25) and (rh >= int(sh * 0.72)) and (fill_ratio >= 0.65)
        if not (is_square_map or is_zoomed_wide_map):
            continue
        if area > best_area:
            best_area = area
            best_lbl = lbl
            best_rect = (rx, ry, rw, rh)

    if best_rect is None or best_lbl is None:
        return None

    rx, ry, rw, rh = best_rect
    comp_mask = (labels[ry : ry + rh, rx : rx + rw] == best_lbl)
    row_cov = comp_mask.mean(axis=1)
    col_cov = comp_mask.mean(axis=0)
    good_rows = np.where(row_cov >= 0.42)[0]
    good_cols = np.where(col_cov >= 0.42)[0]
    if good_rows.size >= int(rh * 0.70) and good_cols.size >= int(rw * 0.70):
        tx0, tx1 = int(good_cols[0]), int(good_cols[-1]) + 1
        ty0, ty1 = int(good_rows[0]), int(good_rows[-1]) + 1
        tw_trim, th_trim = tx1 - tx0, ty1 - ty0
        if 0.86 <= (tw_trim / max(1.0, float(th_trim))) <= 2.25:
            rx, ry, rw, rh = rx + tx0, ry + ty0, tw_trim, th_trim

    mx = max(0, int(round(rx / scale)))
    my = max(0, int(round(ry / scale)))
    mw = min(w - mx, int(round(rw / scale)))
    mh = min(h - my, int(round(rh / scale)))
    return (mx, my, mw, mh)


_BANNER_NATIVE_OCR: Any = None


def _ocr_map_banner(banner_bgr) -> str:
    """Fallback Windows OCR read on the top-left map title cartouche (in-memory WinRT first, then win_ocr)."""
    global _BANNER_NATIVE_OCR
    if banner_bgr is None or banner_bgr.size == 0:
        return ""
    img = cv2.resize(banner_bgr, None, fx=2.0, fy=2.0, interpolation=cv2.INTER_CUBIC)
    border_val = tuple(int(v) for v in np.median(img[0], axis=0))
    img = cv2.copyMakeBorder(img, 12, 12, 16, 16, cv2.BORDER_CONSTANT, value=border_val)

    # 1. Try zero-subprocess in-memory Native WinRT OCR (~20ms, 0 disk I/O) if available
    try:
        if _BANNER_NATIVE_OCR is None:
            from core.native_ocr import NativeWinRtOcrEngine

            _BANNER_NATIVE_OCR = NativeWinRtOcrEngine()
        if getattr(_BANNER_NATIVE_OCR, "available", False):
            en_res = _BANNER_NATIVE_OCR.recognize_bgr(img, language="en")
            if en_res and identify_map_id_from_text(en_res.text):
                return en_res.text.strip()
            ko_res = _BANNER_NATIVE_OCR.recognize_bgr(img, language="ko")
            if ko_res and ko_res.text.strip():
                return ko_res.text.strip()
    except Exception:
        pass

    # 2. Universal fallback via win_ocr
    from win_ocr import recognize

    with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as tf:
        tmp_path = Path(tf.name)
    try:
        ok, buf = cv2.imencode(".png", img)
        if not ok:
            return ""
        tmp_path.write_bytes(buf.tobytes())
        lines = recognize(path=tmp_path, language="en")
        text = " ".join(lines).strip()
        if identify_map_id_from_text(text):
            return text
        ko_lines = recognize(path=tmp_path, language="ko")
        ko_text = " ".join(ko_lines).strip()
        return ko_text or text
    finally:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass


def detect_ingame_map(
    bgr,
    *,
    ocr_fn: Callable[[Any], str] | None = None,
    preferred_map_id: str | None = None,
) -> DetectedInGameMap | None:
    """Detect the in-game expedition map, identify map ID, and compute exact 2D similarity camera.

    Visual-First Architecture (zero `powershell.exe` OCR hitch in live gameplay):
      1. When `ocr_fn is None` and reference maps are cached, identifies the map AND camera in
         ~15-35ms purely via 2D FFT template matching (`preferred_map_id` fast check -> 3-map check).
      2. Falls back to top-left cartouche OCR (`_ocr_map_banner`) only when `ocr_fn` is explicitly
         injected (unit tests) or when no reference map exists yet on disk (auto-caching 1.0x capture).
    """
    t0 = time.perf_counter()
    rect = detect_ingame_map_rect(bgr)
    if rect is None:
        return None
    fh, fw = bgr.shape[:2]
    mx, my, mw, mh = rect
    is_square_1x = 0.86 <= (mw / max(1.0, float(mh))) <= 1.18 and mw < int(fw * 0.82)

    title_raw = ""
    map_id: str | None = None
    camera: MapCamera | None = None

    # 1. Visual-First zero-OCR fast path (~8-30ms vs ~2,000ms cold PowerShell OCR!)
    hint_cam = (
        MapCamera(tx=float(mx), ty=float(my), sx=float(mw), sy=float(mh), score=0.5, method="rect_hint")
        if is_square_1x
        else None
    )
    if ocr_fn is None:
        pref_mid = (preferred_map_id or "").strip().lower()
        if pref_mid in _MAP_REF_FILES:
            pref_ref = _load_ref_map_gray(pref_mid)
            if pref_ref is not None:
                pref_cam = estimate_map_camera(
                    bgr,
                    pref_ref,
                    frame_size=(fw, fh),
                    ref_aspect=_get_ref_map_aspect(pref_mid),
                    prev_camera=hint_cam,
                    min_score=0.74,
                )
                if pref_cam is not None and pref_cam.score >= 0.74:
                    map_id = pref_mid
                    camera = pref_cam
                    title_raw = f"visual_fast:{pref_mid}"
        if map_id is None:
            vis = identify_map_visually(
                bgr,
                hint_camera=hint_cam,
                square_1x_rect=rect if is_square_1x else None,
            )
            if vis is not None:
                map_id, camera = vis
                title_raw = f"visual:{map_id}"

    # 2. Banner OCR path (explicit `ocr_fn` unit tests OR first-run auto-cache when no ref PNG exists)
    if map_id is None and is_square_1x:
        bx0 = mx + int(round(mw * 0.015))
        by0 = my + int(round(mh * 0.015))
        bx1 = min(mx + mw, mx + int(round(mw * 0.40)))
        by1 = min(my + mh, my + int(round(mh * 0.115)))
        banner = bgr[by0:by1, bx0:bx1]
        reader = ocr_fn or _ocr_map_banner
        title_raw = (reader(banner) or "").strip()
        map_id = identify_map_id_from_text(title_raw)
        if map_id is not None:
            ref_g = _load_ref_map_gray(map_id)
            if ref_g is None:
                _cache_live_reference_map(map_id, bgr[my : my + mh, mx : mx + mw])
                ref_g = _load_ref_map_gray(map_id)
            if ref_g is not None:
                camera = estimate_map_camera(
                    bgr,
                    ref_g,
                    frame_size=(fw, fh),
                    ref_aspect=_get_ref_map_aspect(map_id),
                )

    # 3. Deep-zoom / missing-ref fallback
    if map_id is None:
        if ocr_fn is not None:
            vis = identify_map_visually(bgr)
            if vis is not None:
                map_id, camera = vis
                title_raw = title_raw or f"visual:{map_id}"
        if map_id is None and ocr_fn is None:
            try:
                from games.hunger.growth_ocr import _ocr_bgr_boxes

                en_boxes = _ocr_bgr_boxes(bgr, scale=1, language="en")
                for cand_mid in _MAP_REF_FILES:
                    cam_ocr = solve_camera_from_ocr_landmarks(
                        en_boxes, cand_mid, ref_aspect=_get_ref_map_aspect(cand_mid)
                    )
                    if cam_ocr is not None:
                        map_id = cand_mid
                        camera = cam_ocr
                        title_raw = f"ocr_landmarks:{cand_mid}"
                        break
            except Exception:
                pass
        if map_id is None:
            return None

    # Compute full-frame viewport when camera is known, else exact 1.0x rect viewport
    if camera is not None:
        overlay_rect = (0, 0, fw, fh)
        viewport = camera.to_viewport(fw, fh)
        vp_score = camera.score
    else:
        # Clean fallback (e.g., synthetic uniform test image with no reference features)
        overlay_rect = rect
        viewport = _FULL_VIEWPORT
        vp_score = 0.0
        camera = MapCamera(tx=float(mx), ty=float(my), sx=float(mw), sy=float(mh), score=0.0, method="rect_1x")

    player_arrow = detect_player_arrow_on_map(bgr, viewport, overlay_rect)
    elapsed = round((time.perf_counter() - t0) * 1000.0, 2)
    return DetectedInGameMap(
        map_id=map_id,
        map_rect=overlay_rect,
        title_raw=title_raw,
        elapsed_ms=elapsed,
        viewport=viewport,
        viewport_score=vp_score,
        camera=camera,
        player_arrow=player_arrow,
    )


def detect_player_arrow_on_map(
    bgr: Any,
    viewport: tuple[float, float, float, float] = _FULL_VIEWPORT,
    map_rect: tuple[int, int, int, int] | None = None,
) -> DetectedPlayerArrow | None:
    """Detect the crimson player position arrowhead on an open expedition parchment map.

    Calibrated directly against real HUNGER gameplay frames (e.g. ``Sombre Forest`` 1918x1078
    arrowhead ``area=116, rect=(1057,284,17,16), R-max(G,B)=25..71, R/max(G,B)=1.45..3.00``):
      - Strict crimson dominance eliminates brown/sepia map ink and parchment shadows (0 FP).
      - Parchment neighborhood check rejects any red HUD icons outside the parchment sheet.
      - Zoom- and resolution-adaptive size bounds work across 720p..4K and 1.0x..3.5x zoom.
    """
    if not HAS_CV2 or bgr is None or getattr(bgr, "size", 0) == 0:
        return None
    fh, fw = bgr.shape[:2]
    if fh < 160 or fw < 160:
        return None
    eff_rect = map_rect if map_rect is not None else (0, 0, fw, fh)
    rx0 = max(0, int(eff_rect[0]))
    ry0 = max(0, int(eff_rect[1]))
    rx1 = min(fw, rx0 + int(eff_rect[2]))
    ry1 = min(fh, ry0 + int(eff_rect[3]))
    if rx1 - rx0 < 100 or ry1 - ry0 < 100:
        return None

    full_roi = bgr[ry0:ry1, rx0:rx1]
    b_u8 = full_roi[:, :, 0]
    g_u8 = full_roi[:, :, 1]
    r_u8 = full_roi[:, :, 2]
    max_gb_u8 = np.maximum(g_u8, b_u8)
    # Fast uint8 pre-filter rejects >99.95% of sepia/dark pixels in ~2ms without allocating 20MB int16 arrays!
    # Supports both dark crimson arrowheads (over dark forest ink) and bright scarlet anti-aliased arrowheads
    # over bright cream/wheat parchment (e.g. Sarlat Farm / Jacques Bridge where G,B blend up to ~150).
    pre_mask = (
        (r_u8 >= 54)
        & (g_u8 <= 156)
        & (b_u8 <= 152)
        & (r_u8 >= np.minimum(np.uint8(233), max_gb_u8) + np.uint8(22))
    )
    ys_hit, xs_hit = np.nonzero(pre_mask)
    if ys_hit.size < 5:
        return None

    res_s = max(0.45, float(fh) / 1080.0)
    pad_crop = max(20, int(round(28.0 * res_s)))
    sub_y0 = max(0, int(ys_hit.min()) - pad_crop)
    sub_y1 = min(full_roi.shape[0], int(ys_hit.max()) + pad_crop + 1)
    sub_x0 = max(0, int(xs_hit.min()) - pad_crop)
    sub_x1 = min(full_roi.shape[1], int(xs_hit.max()) + pad_crop + 1)

    roi = full_roi[sub_y0:sub_y1, sub_x0:sub_x1]
    rx0 += sub_x0
    ry0 += sub_y0
    b = roi[:, :, 0].astype(np.int16)
    g = roi[:, :, 1].astype(np.int16)
    r = roi[:, :, 2].astype(np.int16)
    max_gb = np.maximum(g, b)
    diff = r - max_gb
    crimson = (
        (
            (diff >= 22)
            & (r >= 54)
            & (r * 100 >= max_gb * 138)
            & (g <= 122)
            & (b <= 126)
        )
        | (
            (diff >= 34)
            & (r >= 135)
            & (r * 100 >= max_gb * 132)
            & (g <= 156)
            & (b <= 152)
        )
    ).astype(np.uint8) * 255

    kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (3, 3))
    closed = cv2.morphologyEx(crimson, cv2.MORPH_CLOSE, kernel)
    num_labels, labels, stats, _centroids = cv2.connectedComponentsWithStats(closed, connectivity=8)
    if num_labels <= 1:
        return None

    vh = max(0.15, min(1.4, float(viewport[3])))
    zoom = min(3.6, max(0.85, 1.0 / vh))
    min_area = max(7, int(round(13.0 * (res_s ** 2))))
    max_area = max(90, int(round(980.0 * ((res_s * max(1.0, zoom * 0.85)) ** 2))))
    min_dim = max(4, int(round(6.0 * res_s)))
    max_dim = max(24, int(round(72.0 * res_s * max(1.0, zoom * 0.75))))

    best: tuple[float, float, float, int] | None = None  # (score, abs_cx, abs_cy, area)
    rh_roi, rw_roi = roi.shape[:2]
    for lbl in range(1, num_labels):
        area = int(stats[lbl, cv2.CC_STAT_AREA])
        if not (min_area <= area <= max_area):
            continue
        cx0 = int(stats[lbl, cv2.CC_STAT_LEFT])
        cy0 = int(stats[lbl, cv2.CC_STAT_TOP])
        cw = int(stats[lbl, cv2.CC_STAT_WIDTH])
        ch = int(stats[lbl, cv2.CC_STAT_HEIGHT])
        if not (min_dim <= cw <= max_dim and min_dim <= ch <= max_dim):
            continue
        aspect = float(cw) / max(1.0, float(ch))
        if not (0.42 <= aspect <= 2.35):
            continue
        fill = float(area) / max(1.0, float(cw * ch))
        if not (0.20 <= fill <= 0.88):
            continue

        # Surrounding ring must sit on actual parchment map paper (never black sidebar or HUD)
        pad = max(12, int(round(18.0 * res_s)))
        px0 = max(0, cx0 - pad)
        py0 = max(0, cy0 - pad)
        px1 = min(rw_roi, cx0 + cw + pad)
        py1 = min(rh_roi, cy0 + ch + pad)
        if _parchment_occupancy_ratio(roi[py0:py1, px0:px1]) < 0.30:
            continue

        comp_mask = labels[cy0 : cy0 + ch, cx0 : cx0 + cw] == lbl
        comp_diff = np.maximum(1, diff[cy0 : cy0 + ch, cx0 : cx0 + cw]) * comp_mask
        w_sum = float(comp_diff.sum())
        if w_sum <= 0:
            continue
        ys_loc, xs_loc = np.nonzero(comp_mask)
        weights = comp_diff[ys_loc, xs_loc].astype(np.float64)
        w_cx = float(rx0 + cx0) + float(np.sum(xs_loc * weights) / np.sum(weights))
        w_cy = float(ry0 + cy0) + float(np.sum(ys_loc * weights) / np.sum(weights))

        norm_xy = screen_to_norm_map((int(round(w_cx)), int(round(w_cy))), viewport, eff_rect)
        if norm_xy is None:
            continue
        nx, ny = norm_xy
        if not (0.012 <= nx <= 0.988 and 0.012 <= ny <= 0.988):
            continue

        peak_diff = float(diff[cy0 : cy0 + ch, cx0 : cx0 + cw][comp_mask].max())
        mean_diff = float(diff[cy0 : cy0 + ch, cx0 : cx0 + cw][comp_mask].mean())
        cand_score = peak_diff * 1.4 + mean_diff + min(160.0, float(area)) * 0.35
        if best is None or cand_score > best[0]:
            best = (cand_score, w_cx, w_cy, area)

    if best is None:
        return None

    sc_val, abs_x, abs_y, best_area = best
    sx_i, sy_i = int(round(abs_x)), int(round(abs_y))
    norm_xy = screen_to_norm_map((sx_i, sy_i), viewport, eff_rect)
    if norm_xy is None:
        return None
    conf = round(min(1.0, max(0.45, sc_val / 135.0)), 3)
    return DetectedPlayerArrow(
        nx=norm_xy[0],
        ny=norm_xy[1],
        screen_xy=(sx_i, sy_i),
        area=best_area,
        confidence=conf,
    )


def build_pin_preview_pil(
    map_id: str,
    pin: ResolvedMapPin,
    *,
    width: int = 236,
    height: int = 136,
) -> Any:
    """Build a crisp 4x magnified tactical map inset (or load user spot photo) for hover cards.

    Checks ``%LOCALAPPDATA%\\HungerLocalAssistant\\pin_thumbs\\<slug>.png|.jpg`` first so players
    can optionally drop custom first-person spot screenshots; otherwise automatically crops a
    high-contrast zoomed tactical view right around ``(pin.nx, pin.ny)`` from the local reference map!
    """
    if not HAS_PIL_TK or Image is None or ImageDraw is None:
        return None
    # 1. Optional user-supplied local spot screenshot
    try:
        slug = re.sub(r"[^0-9a-zA-Z]+", "_", (pin.title_en or pin.quest_id or "")).strip("_").lower()
        thumb_dir = app_home_dir() / "pin_thumbs"
        if slug and thumb_dir.is_dir():
            for ext in (".png", ".jpg", ".jpeg", ".webp"):
                cand = thumb_dir / f"{slug}{ext}"
                if cand.is_file():
                    im = Image.open(cand).convert("RGB")
                    im = im.resize((width, height), Image.Resampling.LANCZOS)
                    return im
    except Exception:
        pass

    # 2. Automatic 4x magnified tactical crop around (pin.nx, pin.ny) from reference map
    ref_pil = _get_ref_map_pil(map_id)
    if ref_pil is None:
        return None
    rw, rh = ref_pil.size
    # Crop ~16% width x ~9.5% height around pin (~4x visual magnification of the building/doorway!)
    half_w = max(48, int(round(rw * 0.085)))
    half_h = max(32, int(round(half_w * (height / max(1.0, float(width))))))
    px = int(round(pin.nx * rw))
    py = int(round(pin.ny * rh))
    x0 = max(0, min(rw - half_w * 2, px - half_w))
    y0 = max(0, min(rh - half_h * 2, py - half_h))
    x1 = min(rw, x0 + half_w * 2)
    y1 = min(rh, y0 + half_h * 2)
    if x1 - x0 < 24 or y1 - y0 < 24:
        return None
    crop = ref_pil.crop((x0, y0, x1, y1)).resize((width, height), Image.Resampling.LANCZOS)
    # Draw crisp target crosshair at the exact pin pixel inside the zoomed inset!
    tx = int(round((px - x0) / max(1.0, float(x1 - x0)) * width))
    ty = int(round((py - y0) / max(1.0, float(y1 - y0)) * height))
    dr = ImageDraw.Draw(crop)
    ring_col = (83, 242, 145) if pin.is_active else (251, 191, 36)
    dr.line([(tx - 16, ty), (tx - 6, ty)], fill=(14, 24, 30), width=4)
    dr.line([(tx + 6, ty), (tx + 16, ty)], fill=(14, 24, 30), width=4)
    dr.line([(tx, ty - 16), (tx, ty - 6)], fill=(14, 24, 30), width=4)
    dr.line([(tx, ty + 6), (tx, ty + 16)], fill=(14, 24, 30), width=4)
    dr.line([(tx - 15, ty), (tx - 6, ty)], fill=ring_col, width=2)
    dr.line([(tx + 6, ty), (tx + 15, ty)], fill=ring_col, width=2)
    dr.line([(tx, ty - 15), (tx, ty - 6)], fill=ring_col, width=2)
    dr.line([(tx, ty + 6), (tx, ty + 15)], fill=ring_col, width=2)
    dr.ellipse([tx - 7, ty - 7, tx + 7, ty + 7], outline=(14, 24, 30), width=4)
    dr.ellipse([tx - 7, ty - 7, tx + 7, ty + 7], outline=ring_col, width=2)
    dr.ellipse([tx - 2, ty - 2, tx + 2, ty + 2], fill=(255, 64, 112))
    dr.rectangle([0, 0, width - 1, height - 1], outline=ring_col, width=2)
    return crop


def declutter_pin_positions(
    raw_coords: list[tuple[int, int]],
    map_rect: tuple[int, int, int, int],
    *,
    min_dist: int = 28,
    spread_radius: int = 18,
) -> list[tuple[int, int]]:
    """Radially spread overlapping pins sitting on the same building so numbers never hide each other."""
    mx, my, mw, mh = map_rect
    n = len(raw_coords)
    if n <= 1:
        return list(raw_coords)
    visited = [False] * n
    out = list(raw_coords)
    md2 = min_dist * min_dist
    for i in range(n):
        if visited[i]:
            continue
        cluster = [i]
        visited[i] = True
        for j in range(i + 1, n):
            if visited[j]:
                continue
            dx = raw_coords[j][0] - raw_coords[i][0]
            dy = raw_coords[j][1] - raw_coords[i][1]
            if dx * dx + dy * dy < md2:
                cluster.append(j)
                visited[j] = True
        if len(cluster) > 1:
            cx = sum(raw_coords[k][0] for k in cluster) / len(cluster)
            cy = sum(raw_coords[k][1] for k in cluster) / len(cluster)
            rad = spread_radius + (3 if len(cluster) >= 4 else 0)
            for pos, k in enumerate(cluster):
                ang = -math.pi / 2.0 + (2.0 * math.pi * pos / len(cluster))
                nx = int(round(max(mx + 18, min(mx + mw - 18, cx + math.cos(ang) * rad))))
                ny = int(round(max(my + 36, min(my + mh - 18, cy + math.sin(ang) * rad))))
                out[k] = (nx, ny)
    return out


class _TagTrackerCanvas:
    """Zero-Tk tag registry preserving `ov.canvas.find_withtag(...)` compatibility for ARGB surfaces."""

    def __init__(self) -> None:
        self._base_tags: set[str] = set()
        self._hover_tags: set[str] = set()

    def clear_all(self) -> None:
        self._base_tags.clear()
        self._hover_tags.clear()

    def clear_hover(self) -> None:
        self._hover_tags.clear()

    def add_base(self, *tags: str) -> None:
        for t in tags:
            if t:
                self._base_tags.add(t)

    def add_hover(self, *tags: str) -> None:
        for t in tags:
            if t:
                self._hover_tags.add(t)

    def find_withtag(self, tag: str) -> tuple[int, ...]:
        if tag == "all":
            return (1,) if (self._base_tags or self._hover_tags) else ()
        return (1,) if (tag in self._base_tags or tag in self._hover_tags) else ()


def _wrap_text_lines(painter: ArgbPainter, text: str, max_w: int, *, size: int, bold: bool = False) -> list[str]:
    """Fast cached word/character line wrapper using ArgbPainter.measure_text (< 0.05 ms)."""
    out: list[str] = []
    limit = max(60, int(max_w))
    for raw_para in str(text or "").splitlines():
        para = raw_para.strip()
        if not para:
            continue
        if painter.measure_text(para, size=size, bold=bold)[0] <= limit:
            out.append(para)
            continue
        cur = ""
        for ch in para:
            cand = cur + ch
            if cur and painter.measure_text(cand, size=size, bold=bold)[0] > limit:
                out.append(cur.rstrip())
                cur = ch.lstrip()
            else:
                cur = cand
        if cur:
            out.append(cur)
    return out or [""]


def _draw_dashed_line_argb(
    painter: ArgbPainter,
    x0: int,
    y0: int,
    x1: int,
    y1: int,
    *,
    color: str,
    alpha: int = 235,
    width: int = 2,
    dash_px: int = 6,
    gap_px: int = 4,
) -> None:
    dx = float(x1 - x0)
    dy = float(y1 - y0)
    dist = math.hypot(dx, dy)
    if dist < 1.0:
        return
    ux, uy = dx / dist, dy / dist
    step = max(2.0, float(dash_px + gap_px))
    pos = 0.0
    while pos < dist:
        end = min(dist, pos + float(dash_px))
        painter.line(
            int(round(x0 + ux * pos)),
            int(round(y0 + uy * pos)),
            int(round(x0 + ux * end)),
            int(round(y0 + uy * end)),
            color=color,
            alpha=alpha,
            width=width,
        )
        pos += step


def _draw_dashed_circle_argb(
    painter: ArgbPainter,
    cx: int,
    cy: int,
    radius: int,
    *,
    color: str,
    alpha: int = 240,
    width: int = 2,
    segments: int = 10,
) -> None:
    col = parse_hex_rgba(color, alpha)
    bbox = (cx - radius, cy - radius, cx + radius, cy + radius)
    arc_span = 360.0 / max(4, segments)
    draw_deg = arc_span * 0.58
    for i in range(max(4, segments)):
        a0 = i * arc_span
        painter.draw.arc(bbox, start=a0, end=a0 + draw_deg, fill=col, width=width)


class MapQuestOverlayWindow:
    """Dual-surface native Win32 32-bit Per-Pixel ARGB map overlay (zero LWA_COLORKEY DWM stutter).

    * ``_base_surface`` (``map_pins``): static map boundary, header pill, player lock ring,
      permanent/temp bookmarks, and quest pins. Redrawn ONLY on map open, viewport pan/zoom,
      or bookmark edit (0.00 ms during mouse hover).
    * ``_hover_surface`` (``map_hover``): compact local hover ring + tactical 4x inset detail card
      (~420x350 tight bounding box). Never touches full-screen 1920x1080 pixels on pin hover!
    """

    def __init__(self, root: tk.Misc):
        self.root = root
        self._use_argb = bool(sys.platform == "win32" and HAS_ARGB_PIL)
        self._base_surface: ArgbOverlaySurface | None = ArgbOverlaySurface("map_pins") if self._use_argb else None
        self._hover_surface: ArgbOverlaySurface | None = ArgbOverlaySurface("map_hover") if self._use_argb else None
        self.win: tk.Toplevel | None = None
        self.canvas: Any = _TagTrackerCanvas() if self._use_argb else None
        if not self._use_argb:
            self.win = tk.Toplevel(root, bg=_MASK, takefocus=False)
            self.win.withdraw()
            self.win.overrideredirect(True)
            self.win.geometry("1x1+0+0")
            self.canvas = tk.Canvas(self.win, bg=_MASK, highlightthickness=0, borderwidth=0)
            self.canvas.pack(fill="both", expand=True)
        self._visible = False
        self._map_id: str = ""
        self._screen_rect: tuple[int, int, int, int] = (0, 0, 0, 0)
        self._viewport: tuple[float, float, float, float] = _FULL_VIEWPORT
        self._pins: list[ResolvedMapPin] = []
        self._bookmarks: list[PermanentMapBookmark] = []
        self._temp_bookmarks: list[TemporaryMapBookmark] = []
        self._player_pos: PlayerMapPosition | None = None
        self._pin_coords: list[tuple[int, int]] = []
        self._raw_pin_coords: list[tuple[int, int]] = []
        self._pin_onscreen: list[bool] = []
        self._bm_coords: list[tuple[int, int]] = []
        self._bm_onscreen: list[bool] = []
        self._temp_coords: list[tuple[int, int]] = []
        self._temp_onscreen: list[bool] = []
        self._player_coord: tuple[int, int] | None = None
        self._player_onscreen: bool = False
        self._other_counts: dict[str, int] = {}
        self._bm_key_short: str = "Alt+B"
        self._temp_key_short: str = "휠클릭/Alt+T"
        self._del_key_short: str = "Del/Alt+X"
        self._auto_open: bool = True
        self._hovered_idx: int | None = None
        self._hovered_bm_idx: int | None = None
        self._hovered_temp_idx: int | None = None
        self._hover_photo: Any = None
        self._preview_cache: dict[tuple[str, str, float, float], Any] = {}
        self._pil_preview_cache: dict[tuple[str, str, float, float], Any] = {}
        if sys.platform == "win32":
            self.api = _window_api()
            self.api.GetCursorPos.argtypes = [ctypes.POINTER(wintypes.POINT)]
            self.api.GetCursorPos.restype = wintypes.BOOL
            self.api.GetAsyncKeyState.argtypes = [ctypes.c_int]
            self.api.GetAsyncKeyState.restype = ctypes.c_short
            if self.win is not None:
                self.win.attributes("-transparentcolor", _MASK)
                self.win.update_idletasks()
        else:
            self.api = None

    @property
    def visible(self) -> bool:
        return self._visible

    @property
    def viewport(self) -> tuple[float, float, float, float]:
        return self._viewport

    def hovered_bookmark_target(self) -> tuple[str, int] | None:
        """Return ``('temp', idx)`` or ``('perm', idx)`` when a bookmark is currently hovered."""
        if self._hovered_temp_idx is not None and 0 <= self._hovered_temp_idx < len(self._temp_bookmarks):
            return ("temp", self._hovered_temp_idx)
        if self._hovered_bm_idx is not None and 0 <= self._hovered_bm_idx < len(self._bookmarks):
            return ("perm", self._hovered_bm_idx)
        return None

    def find_bookmark_near(self, cursor_xy: tuple[int, int], *, radius_px: int = 26) -> tuple[str, int] | None:
        """Locate the nearest temporary or permanent bookmark within ``radius_px`` of ``cursor_xy``."""
        cx, cy = cursor_xy
        r2 = radius_px * radius_px
        best_kind: str | None = None
        best_idx: int = -1
        best_d2: int = r2 + 1
        for tidx, (tx, ty) in enumerate(self._temp_coords):
            d2 = (cx - tx) ** 2 + (cy - ty) ** 2
            if d2 <= r2 and d2 < best_d2:
                best_d2 = d2
                best_kind = "temp"
                best_idx = tidx
        for bidx, (bx, by) in enumerate(self._bm_coords):
            d2 = (cx - bx) ** 2 + (cy - by) ** 2
            if d2 <= r2 and d2 < best_d2:
                best_d2 = d2
                best_kind = "perm"
                best_idx = bidx
        return (best_kind, best_idx) if best_kind is not None else None

    def _recompute_projected_coords(self) -> None:
        raw_pins: list[tuple[int, int]] = []
        on_pins: list[bool] = []
        for p in self._pins:
            sx, sy, on = project_norm_to_screen(p.nx, p.ny, self._viewport, self._screen_rect)
            raw_pins.append((sx, sy))
            on_pins.append(on)
        self._raw_pin_coords = raw_pins
        self._pin_onscreen = on_pins
        self._pin_coords = declutter_pin_positions(raw_pins, self._screen_rect)

        bm_coords: list[tuple[int, int]] = []
        bm_on: list[bool] = []
        for bm in self._bookmarks:
            sx, sy, on = project_norm_to_screen(bm.nx, bm.ny, self._viewport, self._screen_rect)
            bm_coords.append((sx, sy))
            bm_on.append(on)
        self._bm_coords = bm_coords
        self._bm_onscreen = bm_on

        t_coords: list[tuple[int, int]] = []
        t_on: list[bool] = []
        for tbm in self._temp_bookmarks:
            sx, sy, on = project_norm_to_screen(tbm.nx, tbm.ny, self._viewport, self._screen_rect)
            t_coords.append((sx, sy))
            t_on.append(on)
        self._temp_coords = t_coords
        self._temp_onscreen = t_on

        if self._player_pos is not None:
            psx, psy, pon = project_norm_to_screen(
                self._player_pos.nx, self._player_pos.ny, self._viewport, self._screen_rect
            )
            self._player_coord = (psx, psy)
            self._player_onscreen = pon
        else:
            self._player_coord = None
            self._player_onscreen = False

    def show_map_pins(
        self,
        map_id: str,
        map_screen_rect: tuple[int, int, int, int],
        pins: list[ResolvedMapPin],
        other_counts: dict[str, int],
        *,
        bookmarks: list[PermanentMapBookmark] | None = None,
        temp_bookmarks: list[TemporaryMapBookmark] | None = None,
        player_pos: PlayerMapPosition | None = None,
        viewport: tuple[float, float, float, float] = _FULL_VIEWPORT,
        bookmark_key_short: str = "Alt+B",
        temp_key_short: str = "휠클릭/Alt+T",
        del_key_short: str = "Del/Alt+X",
        auto_open: bool = True,
    ) -> None:
        if sys.platform != "win32":
            raise RuntimeError("맵 퀘스트 오버레이는 Windows에서만 사용할 수 있습니다.")
        mx, my, mw, mh = map_screen_rect
        if mw < 120 or mh < 120:
            self.hide()
            return
        self._map_id = map_id
        self._screen_rect = map_screen_rect
        self._viewport = viewport
        self._pins = list(pins)
        self._bookmarks = list(bookmarks or [])
        self._temp_bookmarks = list(temp_bookmarks or [])
        self._player_pos = player_pos
        self._other_counts = dict(other_counts)
        self._bm_key_short = str(bookmark_key_short or "Alt+B")
        self._temp_key_short = str(temp_key_short or "OFF")
        self._del_key_short = str(del_key_short or "OFF")
        self._auto_open = bool(auto_open)
        self._hovered_idx = None
        self._hovered_bm_idx = None
        self._hovered_temp_idx = None
        self._hover_photo = None
        self._recompute_projected_coords()
        self._redraw()

    def update_viewport(
        self,
        viewport: tuple[float, float, float, float],
        *,
        bookmarks: list[PermanentMapBookmark] | None = None,
        temp_bookmarks: list[TemporaryMapBookmark] | None = None,
        player_pos: PlayerMapPosition | None = None,
        auto_open: bool | None = None,
    ) -> None:
        """Dynamically re-project pins, permanent/temp bookmarks, and player position on zoom/pan."""
        changed = False
        was_offset = getattr(self, "_drag_offset", (0, 0)) != (0, 0)
        self._drag_offset = (0, 0)
        if bookmarks is not None:
            self._bookmarks = list(bookmarks)
            changed = True
        if temp_bookmarks is not None:
            self._temp_bookmarks = list(temp_bookmarks)
            changed = True
        if player_pos is not None and player_pos != self._player_pos:
            self._player_pos = player_pos
            changed = True
        if auto_open is not None and bool(auto_open) != self._auto_open:
            self._auto_open = bool(auto_open)
            changed = True
        if any(abs(a - b) > 0.0025 for a, b in zip(viewport, self._viewport)):
            self._viewport = viewport
            changed = True
        if changed and self._visible:
            if self._hovered_bm_idx is not None and self._hovered_bm_idx >= len(self._bookmarks):
                self._hovered_bm_idx = None
            if self._hovered_temp_idx is not None and self._hovered_temp_idx >= len(self._temp_bookmarks):
                self._hovered_temp_idx = None
            self._recompute_projected_coords()
            self._redraw()
        elif was_offset and self._visible:
            self.reset_drag_translation()

    def translate_during_drag(self, dx: int, dy: int) -> None:
        """Zero-upload Win32 surface translation during active LMB/RMB map panning."""
        if not self._visible or not self._use_argb or self._base_surface is None:
            return
        if getattr(self, "_drag_offset", (0, 0)) == (int(dx), int(dy)):
            return
        if self._hover_surface is not None and self._hover_surface.visible:
            self._hover_surface.hide()
        mx, my, _mw, _mh = self._screen_rect
        if self._base_surface.visible:
            batch_reposition_surfaces([(self._base_surface, int(mx + dx), int(my + dy))])
            self._drag_offset = (int(dx), int(dy))

    def reset_drag_translation(self) -> None:
        if not self._visible or not self._use_argb or self._base_surface is None:
            self._drag_offset = (0, 0)
            return
        mx, my, _mw, _mh = self._screen_rect
        if self._base_surface.visible:
            batch_reposition_surfaces([(self._base_surface, int(mx), int(my))])
        self._drag_offset = (0, 0)

    def update_hover_point(self, cursor_xy: tuple[int, int]) -> int | None:
        """Update hovered pin, temporary bookmark, or permanent bookmark; redraws ONLY on change."""
        if not self._visible:
            return None
        cx, cy = cursor_xy
        # Prioritize temporary & permanent bookmarks slightly when cursor is right on top of them
        # so the user can hover-delete bookmarks effortlessly even near quest buildings!
        best_temp: int | None = None
        temp_d2 = 25 * 25
        for tidx, (tx, ty) in enumerate(self._temp_coords):
            d2 = (cx - tx) ** 2 + (cy - ty) ** 2
            if d2 <= temp_d2:
                temp_d2 = d2
                best_temp = tidx

        best_bm: int | None = None
        if best_temp is None:
            bm_d2 = 25 * 25
            for bidx, (bx, by) in enumerate(self._bm_coords):
                d2 = (cx - bx) ** 2 + (cy - by) ** 2
                if d2 <= bm_d2:
                    bm_d2 = d2
                    best_bm = bidx

        best_idx: int | None = None
        if best_temp is None and best_bm is None:
            best_d2 = 26 * 26
            for idx, (px, py) in enumerate(self._pin_coords):
                d2 = (cx - px) ** 2 + (cy - py) ** 2
                if d2 <= best_d2:
                    best_d2 = d2
                    best_idx = idx

        if (
            best_idx != self._hovered_idx
            or best_bm != self._hovered_bm_idx
            or best_temp != self._hovered_temp_idx
        ):
            self._hovered_idx = best_idx
            self._hovered_bm_idx = best_bm
            self._hovered_temp_idx = best_temp
            self._redraw_hover_only()
        return best_idx

    def _redraw_hover_only(self) -> None:
        """Incremental <1.5ms hover ring + detail card update on isolated `map_hover` ARGB surface."""
        if not self._visible:
            return
        if self._use_argb and self._hover_surface is not None:
            self._redraw_hover_argb()
            return
        mx, my, mw, mh = self._screen_rect
        canvas = self.canvas
        for tag in ("hover_ring", "card_bg", "card_txt", "card_img"):
            canvas.delete(tag)
        self._hover_photo = None

        if self._hovered_temp_idx is not None and 0 <= self._hovered_temp_idx < len(self._temp_bookmarks):
            if self._temp_onscreen[self._hovered_temp_idx]:
                stx, sty = self._temp_coords[self._hovered_temp_idx]
                rx, ry = stx - mx, sty - my
                rad = 13
                canvas.create_oval(
                    rx - rad - 5, ry - rad - 5, rx + rad + 5, ry + rad + 5,
                    outline="#FFFFFF", width=2, tags="hover_ring",
                )
            self._draw_temp_bookmark_card(canvas, self._hovered_temp_idx, mw, mh, mx, my)
        elif self._hovered_bm_idx is not None and 0 <= self._hovered_bm_idx < len(self._bookmarks):
            if self._bm_onscreen[self._hovered_bm_idx]:
                sbx, sby = self._bm_coords[self._hovered_bm_idx]
                rx, ry = sbx - mx, sby - my
                rad = 11
                canvas.create_oval(
                    rx - rad - 4, ry - rad - 4, rx + rad + 4, ry + rad + 4,
                    outline="#FFFFFF", width=2, tags="hover_ring",
                )
            self._draw_bookmark_card(canvas, self._hovered_bm_idx, mw, mh, mx, my)
        elif self._hovered_idx is not None and 0 <= self._hovered_idx < len(self._pins):
            if self._pin_onscreen[self._hovered_idx]:
                spx, spy = self._pin_coords[self._hovered_idx]
                rx, ry = spx - mx, spy - my
                rad = 13
                canvas.create_oval(
                    rx - rad - 4, ry - rad - 4, rx + rad + 4, ry + rad + 4,
                    outline="#FFFFFF", width=2, tags="hover_ring",
                )
            self._draw_detail_card(canvas, self._hovered_idx, mw, mh, mx, my)

    def _get_pin_preview_pil(self, pin: ResolvedMapPin) -> Any:
        if not HAS_ARGB_PIL or Image is None:
            return None
        key = (self._map_id, pin.quest_id, round(pin.nx, 4), round(pin.ny, 4))
        if key in self._pil_preview_cache:
            return self._pil_preview_cache[key]
        pil_im = build_pin_preview_pil(self._map_id, pin, width=236, height=136)
        if pil_im is None:
            return None
        rgba = pil_im.convert("RGBA")
        if len(self._pil_preview_cache) > 40:
            self._pil_preview_cache.clear()
        self._pil_preview_cache[key] = rgba
        return rgba

    def _build_hover_card_spec(self, mw: int, mh: int, mx: int, my: int) -> dict[str, Any] | None:
        probe = ArgbPainter(16, 16)
        ring_xy_r: tuple[int, int, int] | None = None
        preview_rgba: Any = None
        caption_txt = ""

        if self._hovered_temp_idx is not None and 0 <= self._hovered_temp_idx < len(self._temp_bookmarks):
            tidx = self._hovered_temp_idx
            tbm = self._temp_bookmarks[tidx]
            stx, sty = self._temp_coords[tidx]
            rx, ry = stx - mx, sty - my
            if self._temp_onscreen[tidx]:
                ring_xy_r = (rx, ry, 18)
            accent = tbm.color_hex or "#FB7185"
            bg_hex = "#170D13"
            card_w = min(370, max(260, mw - 40))
            del_hint = (
                f"즉시 삭제: {self._del_key_short} (또는 {self._temp_key_short} 재클릭 · Alt+Shift+X 임시 전체 지우기)"
                if self._del_key_short != "OFF"
                else "웹 [퀘스트 & 지도]에서 임시 북마크 관리 가능"
            )
            ord_num = int(getattr(tbm, "order_num", tidx + 1) or (tidx + 1))
            ord_badge = waypoint_order_badge(ord_num)
            is_prim = bool(getattr(tbm, "is_primary", tidx == 0))
            route_note = (
                f"경유지 {ord_badge} · 현재 우선 목표 (Alt+N으로 다음 경유지 전환)"
                if is_prim and len(self._temp_bookmarks) > 1
                else (
                    f"경유지 {ord_badge} · 대기 경유지 (Alt+N으로 우선 목표 전환)"
                    if len(self._temp_bookmarks) > 1
                    else "이번 세션/원정 한정 임시 북마크 (상단 방향 HUD 자동 연동)"
                )
            )
            raw_lines: list[tuple[str, int, bool, str]] = [
                (f"{tbm.symbol}{ord_badge} [임시] {tbm.label}", 13, True, "#FFFFFF"),
                (route_note, 11, True, accent),
                (self._distance_bearing_line(tbm.nx, tbm.ny), 11, True, "#FFE4E8"),
            ]
            if tbm.memo:
                raw_lines.append((tbm.memo, 11, False, "#E6F0F3"))
            raw_lines.append((del_hint, 10, True, "#FBBF24"))
            tail_lines: list[tuple[str, int, bool, str]] = []
            pin_gap = 20
        elif self._hovered_bm_idx is not None and 0 <= self._hovered_bm_idx < len(self._bookmarks):
            bidx = self._hovered_bm_idx
            bm = self._bookmarks[bidx]
            sbx, sby = self._bm_coords[bidx]
            rx, ry = sbx - mx, sby - my
            if self._bm_onscreen[bidx]:
                ring_xy_r = (rx, ry, 15)
            accent = bm.color_hex or "#38BDF8"
            bg_hex = "#101D23"
            card_w = min(370, max(260, mw - 40))
            scope_ko = "계정 공용 영구 북마크" if bm.shared else "현재 캐릭터 영구 북마크"
            del_hint = (
                f"오버레이에서 바로 삭제: 이 핀 위에서 [{self._del_key_short}] 키"
                if self._del_key_short != "OFF"
                else "웹 [퀘스트 & 지도]에서 편집/삭제 가능"
            )
            raw_lines = [
                (f"{bm.symbol} {bm.label}", 13, True, "#FFFFFF"),
                (f"{bm.category_label}  ·  {scope_ko} (상단 방향 HUD 표시)", 11, True, accent),
                (self._distance_bearing_line(bm.nx, bm.ny), 11, True, "#7DD3FC"),
            ]
            if bm.memo:
                raw_lines.append((bm.memo, 11, False, "#E6F0F3"))
            raw_lines.append((del_hint, 10, True, "#FBBF24"))
            raw_lines.append((f"좌표 ({bm.nx:.3f}, {bm.ny:.3f}) · 웹 [퀘스트 & 지도]에서 이름/분류 변경 가능", 10, False, "#8FA5AD"))
            tail_lines = []
            pin_gap = 20
        elif self._hovered_idx is not None and 0 <= self._hovered_idx < len(self._pins):
            idx = self._hovered_idx
            pin = self._pins[idx]
            spx, spy = self._pin_coords[idx]
            rx, ry = spx - mx, spy - my
            if self._pin_onscreen[idx]:
                ring_xy_r = (rx, ry, 17)
            accent = "#53F291" if pin.is_active else "#FBBF24"
            bg_hex = "#101D23"
            card_w = min(410, max(300, mw - 40))
            prec_ko = PRECISION_LABELS.get(pin.precision, "참고")
            status_ko = "진행 중" if pin.is_active else "참고 퀘스트"
            raw_lines = [
                (f"{idx + 1}. {pin.title_ko}  ({pin.title_en})", 13, True, "#FFFFFF"),
                (f"의뢰인: {pin.giver or '-'}  ·  {status_ko}  ·  {prec_ko}", 11, True, accent),
                (
                    f"지점: {pin.landmark_ko}" + (f" ({pin.landmark_en})" if pin.landmark_en else "")
                    + f"  ·  {self._distance_bearing_line(pin.nx, pin.ny)}",
                    11,
                    True,
                    "#7DD3FC",
                ),
                (pin.summary_ko, 11, False, "#E6F0F3"),
            ]
            if pin.stock_lines:
                raw_lines.append(("필요 아이템 · 현재 캐릭터 보유량:", 11, True, "#FBBF24"))
                for sl in pin.stock_lines:
                    raw_lines.append((sl, 11, False, "#D8E7EC"))
            preview_rgba = self._get_pin_preview_pil(pin)
            if preview_rgba is not None:
                caption_txt = "▶ 확대 위치 참고 (4× 정밀 지점 · pin_thumbs 커스텀 사진 지원)"
            tail_lines = [(pin.source_note, 10, False, "#8FA5AD")] if pin.source_note else []
            pin_gap = 22
        else:
            return None

        pad = 12
        wrap = card_w - pad * 2 - 6
        wrapped_top: list[tuple[str, int, bool, str, int]] = []
        cy = pad
        for txt, sz, bld, col in raw_lines:
            for seg in _wrap_text_lines(probe, txt, wrap, size=sz, bold=bld):
                _tw, th = probe.measure_text(seg or " ", size=sz, bold=bld)
                wrapped_top.append((seg, sz, bld, col, cy))
                cy += max(sz + 3, th + 3)
            cy += 2

        cap_y = 0
        img_y = 0
        if preview_rgba is not None:
            cap_y = cy + 2
            _cw, ch = probe.measure_text(caption_txt, size=10, bold=True)
            img_y = cap_y + max(14, ch + 4)
            cy = img_y + preview_rgba.height + 6

        wrapped_tail: list[tuple[str, int, bool, str, int]] = []
        for txt, sz, bld, col in tail_lines:
            for seg in _wrap_text_lines(probe, txt, wrap, size=sz, bold=bld):
                _tw, th = probe.measure_text(seg or " ", size=sz, bold=bld)
                wrapped_tail.append((seg, sz, bld, col, cy))
                cy += max(sz + 2, th + 2)

        card_h = cy + pad - 2
        cx = rx + pin_gap if (rx + pin_gap + card_w <= mw - 8) else max(8, rx - pin_gap - card_w)
        cy_top = max(46, min(ry - card_h // 3, mh - card_h - 8))
        return {
            "ring": ring_xy_r,
            "cx": cx,
            "cy_top": cy_top,
            "card_w": card_w,
            "card_h": card_h,
            "pad": pad,
            "bg_hex": bg_hex,
            "accent": accent,
            "wrapped_top": wrapped_top,
            "caption_txt": caption_txt,
            "cap_y": cap_y,
            "preview_rgba": preview_rgba,
            "img_y": img_y,
            "wrapped_tail": wrapped_tail,
        }

    def _redraw_hover_argb(self) -> None:
        assert self._hover_surface is not None
        tags: _TagTrackerCanvas = self.canvas
        tags.clear_hover()
        mx, my, mw, mh = self._screen_rect
        spec = self._build_hover_card_spec(mw, mh, mx, my)
        if spec is None:
            self._hover_surface.hide()
            return

        cx = int(spec["cx"])
        cy_top = int(spec["cy_top"])
        card_w = int(spec["card_w"])
        card_h = int(spec["card_h"])
        ring = spec["ring"]

        bx0, by0 = cx, cy_top
        bx1, by1 = cx + card_w, cy_top + card_h
        if ring is not None:
            rrx, rry, rrad = ring
            bx0 = min(bx0, rrx - rrad - 4)
            by0 = min(by0, rry - rrad - 4)
            bx1 = max(bx1, rrx + rrad + 4)
            by1 = max(by1, rry + rrad + 4)
        bx0 = max(0, bx0 - 2)
        by0 = max(0, by0 - 2)
        bx1 = min(mw, bx1 + 2)
        by1 = min(mh, by1 + 2)
        sw = max(16, bx1 - bx0)
        sh = max(16, by1 - by0)

        p = ArgbPainter(sw, sh)
        if ring is not None:
            rrx, rry, rrad = ring
            p.circle(rrx - bx0, rry - by0, rrad, fill=None, outline="#FFFFFF", outline_alpha=248, width=2)
            tags.add_hover("hover_ring")

        lcx = cx - bx0
        lcy = cy_top - by0
        pad = int(spec["pad"])
        p.rounded_panel(
            lcx,
            lcy,
            lcx + card_w - 1,
            lcy + card_h - 1,
            radius=9,
            fill=spec["bg_hex"],
            fill_alpha=242,
            outline=spec["accent"],
            outline_alpha=240,
            width=1,
        )
        p.rounded_panel(
            lcx + 2,
            lcy + 4,
            lcx + 6,
            lcy + card_h - 5,
            radius=2,
            fill=spec["accent"],
            fill_alpha=255,
            outline=None,
            width=0,
        )
        tags.add_hover("card_bg")

        for seg, sz, bld, col, ly in spec["wrapped_top"]:
            p.text(lcx + pad + 4, lcy + ly, seg, color=col, alpha=255, size=sz, bold=bld, anchor="lt")
            tags.add_hover("card_txt")

        prev_im = spec["preview_rgba"]
        if prev_im is not None:
            p.text(
                lcx + pad + 4,
                lcy + int(spec["cap_y"]),
                spec["caption_txt"],
                color="#7DD3FC",
                alpha=255,
                size=10,
                bold=True,
                anchor="lt",
            )
            p.image.paste(prev_im, (lcx + pad + 4, lcy + int(spec["img_y"])), prev_im)
            tags.add_hover("card_txt", "card_img")

        for seg, sz, bld, col, ly in spec["wrapped_tail"]:
            p.text(lcx + pad + 4, lcy + ly, seg, color=col, alpha=255, size=sz, bold=bld, anchor="lt")
            tags.add_hover("card_txt")

        self._hover_surface.present(p.image, x=mx + bx0, y=my + by0, global_alpha=250)

    @staticmethod
    def _edge_arrow(nx: float, ny: float, vp: tuple[float, float, float, float]) -> str:
        vx0, vy0, vw, vh = vp
        cx, cy = vx0 + vw * 0.5, vy0 + vh * 0.5
        dx, dy = nx - cx, ny - cy
        if abs(dx) > abs(dy):
            return "▶" if dx > 0 else "◀"
        return "▼" if dy > 0 else "▲"

    def _distance_bearing_line(self, tx_norm: float, ty_norm: float) -> str:
        if self._player_pos is not None:
            b_ko, _b_deg, _nd, meters = compute_target_vector(
                (self._player_pos.nx, self._player_pos.ny), (tx_norm, ty_norm), map_id=self._map_id
            )
            return f"내 위치 기준: {b_ko}  ·  약 {format_distance_m(meters)}"
        b_ko, _b_deg = cardinal_bearing_from((0.5, 0.5), (tx_norm, ty_norm))
        return f"맵 중앙 기준: {b_ko}"

    def _get_pin_preview_photo(self, pin: ResolvedMapPin) -> Any:
        if not HAS_PIL_TK or ImageTk is None:
            return None
        key = (self._map_id, pin.quest_id, round(pin.nx, 4), round(pin.ny, 4))
        if key in self._preview_cache:
            return self._preview_cache[key]
        pil_im = build_pin_preview_pil(self._map_id, pin, width=236, height=136)
        if pil_im is None:
            return None
        photo = ImageTk.PhotoImage(pil_im, master=self.win)
        if len(self._preview_cache) > 32:
            self._preview_cache.clear()
        self._preview_cache[key] = photo
        return photo

    def _redraw_argb(self) -> None:
        assert self._base_surface is not None and self._hover_surface is not None
        mx, my, mw, mh = self._screen_rect
        tags: _TagTrackerCanvas = self.canvas
        tags.clear_all()
        p = ArgbPainter(mw, mh)

        def _pill_label(
            lx: int,
            ly: int,
            text: str,
            *,
            fg: str,
            bg: str,
            border: str,
            size: int = 10,
            bold: bool = True,
            anchor: str = "lm",
            pad_x: int = 5,
            pad_y: int = 2,
            bg_alpha: int = 224,
        ) -> tuple[int, int, int, int]:
            tw, th = p.measure_text(text, size=size, bold=bold)
            if anchor == "rm":
                x0, x1 = lx - tw - pad_x * 2, lx
                tx = lx - pad_x
            elif anchor == "mm":
                half = (tw + pad_x * 2) // 2
                x0, x1 = lx - half, lx + half
                tx = lx
            else:
                x0, x1 = lx, lx + tw + pad_x * 2
                tx = lx + pad_x
            half_h = max(8, (th + pad_y * 2) // 2)
            y0, y1 = ly - half_h, ly + half_h
            p.rounded_panel(
                x0, y0, x1, y1, radius=4, fill=bg, fill_alpha=bg_alpha, outline=border, outline_alpha=225, width=1
            )
            p.text(tx, ly, text, color=fg, alpha=255, size=size, bold=bold, anchor=anchor)
            return (x0, y0, x1, y1)

        # 1. Crisp map boundary frame projected from true [0..1, 0..1] map corners
        vx0, vy0, vw, vh = self._viewport
        fx0 = max(1, min(mw - 2, int(round((0.0 - vx0) / max(0.05, vw) * mw))))
        fy0 = max(1, min(mh - 2, int(round((0.0 - vy0) / max(0.05, vh) * mh))))
        fx1 = max(2, min(mw - 2, int(round((1.0 - vx0) / max(0.05, vw) * mw))))
        fy1 = max(2, min(mh - 2, int(round((1.0 - vy0) / max(0.05, vh) * mh))))
        if fx1 - fx0 >= 80 and fy1 - fy0 >= 80:
            p.rect(fx0, fy0, fx1, fy1, fill=None, outline="#53F291", outline_alpha=185, width=2)
            tags.add_base("frame")

        # Top-right header status pill
        info = EXPEDITION_MAPS.get(self._map_id)
        map_title = info.name_ko if info else self._map_id
        zoom = 1.0 / max(0.1, float(vh))
        zoom_tag = f" · {zoom:.1f}×" if zoom >= 1.08 else ""
        mode_tag = "자동" if self._auto_open else "수동"
        pos_tag = " · 내위치✓" if self._player_pos is not None else ""
        active_cnt = sum(1 for pin in self._pins if pin.is_active)
        bm_parts: list[str] = []
        if self._bookmarks:
            bm_parts.append(f"영구 {len(self._bookmarks)}")
        if self._temp_bookmarks:
            bm_parts.append(f"임시 {len(self._temp_bookmarks)}")
        bm_tag = f" · 북마크({'/'.join(bm_parts)})" if bm_parts else ""
        hints: list[str] = []
        if self._temp_key_short and self._temp_key_short != "OFF":
            hints.append(f"{self._temp_key_short} 임시핑")
        if self._bm_key_short and self._bm_key_short != "OFF":
            hints.append(f"{self._bm_key_short} 영구")
        if self._del_key_short and self._del_key_short != "OFF" and (self._bookmarks or self._temp_bookmarks):
            hints.append(f"{self._del_key_short} 삭제")
        hints.append("Alt+] 자동/수동")
        hint_str = (" · " + " · ".join(hints)) if hints else ""
        if active_cnt > 0:
            hdr_text = f"[{map_title}{zoom_tag} · {mode_tag}{pos_tag}] 진행 {active_cnt}곳{bm_tag}{hint_str} · M/]/Esc 닫기"
            hdr_color = "#53F291"
        else:
            hdr_text = f"[{map_title}{zoom_tag} · {mode_tag}{pos_tag}] 참고 {len(self._pins)}곳{bm_tag}{hint_str} · M/]/Esc 닫기"
            hdr_color = "#FBBF24"
        if self._other_counts:
            others = ", ".join(
                f"{EXPEDITION_MAPS[k].name_ko} {v}" for k, v in self._other_counts.items() if k in EXPEDITION_MAPS
            )
            if others:
                hdr_text += f"  |  타 맵: {others}"

        hdr_right = min(mw - 18, max(360, fx1 - 14))
        hdr_y = max(22, fy0 + 22)
        _pill_label(
            hdr_right,
            hdr_y,
            hdr_text,
            fg="#F4F9FB",
            bg="#111E24",
            border=hdr_color,
            size=11,
            bold=True,
            anchor="rm",
            pad_x=10,
            pad_y=5,
            bg_alpha=232,
        )
        tags.add_base("hdr", "hdr_bg")

        # 1b. Subtle player red-arrow lock indicator ('내 위치')
        if self._player_coord is not None and self._player_onscreen:
            prx = self._player_coord[0] - mx
            pry = self._player_coord[1] - my
            _draw_dashed_circle_argb(p, prx, pry, 16, color="#FF4D6D", alpha=235, width=2)
            _pill_label(
                prx,
                max(16, pry - 24),
                "내 위치",
                fg="#FF8FA3",
                bg="#140C10",
                border="#FF4D6D",
                size=10,
                bold=True,
                anchor="mm",
                pad_x=4,
                pad_y=1,
            )
            tags.add_base("player_pos", "player_pos_lbl", "player_pos_bg")

        # 2. Draw permanent user bookmarks
        for bm, (sbx, sby), on_scr in zip(self._bookmarks, self._bm_coords, self._bm_onscreen):
            rx = sbx - mx
            ry = sby - my
            col = bm.color_hex or "#38BDF8"
            rad = 9
            if not on_scr:
                arr = self._edge_arrow(bm.nx, bm.ny, self._viewport)
                tag_txt = f"{arr}{bm.symbol} {bm.label[:10]}"
                ex = max(20, min(mw - 20, rx))
                ey = max(44, min(mh - 16, ry))
                ear = "rm" if ex > mw // 2 else "lm"
                _pill_label(ex, ey, tag_txt, fg=col, bg="#0E191E", border=col, size=10, bold=True, anchor=ear)
                tags.add_base("bookmark", "bookmark_bg")
                continue
            if bm.shape == "triangle":
                pts = [(rx, ry - rad - 1), (rx - rad, ry + rad - 2), (rx + rad, ry + rad - 2)]
                p.polygon(pts, fill="#111E24", fill_alpha=235, outline=col, outline_alpha=245, width=2)
            elif bm.shape == "diamond":
                pts = [(rx, ry - rad - 1), (rx + rad + 1, ry), (rx, ry + rad + 1), (rx - rad - 1, ry)]
                p.polygon(pts, fill="#111E24", fill_alpha=235, outline=col, outline_alpha=245, width=2)
            else:
                p.circle(rx, ry, rad, fill="#111E24", fill_alpha=235, outline=col, outline_alpha=245, width=2)
            p.text(rx, ry, bm.symbol, color=col, alpha=255, size=10, bold=True, anchor="mm")
            lbl_x = rx + rad + 5
            anchor = "lm"
            if lbl_x + 115 > mw:
                lbl_x = rx - rad - 5
                anchor = "rm"
            _pill_label(lbl_x, ry, bm.label[:14], fg=col, bg="#0E191E", border=col, size=10, bold=True, anchor=anchor)
            tags.add_base("bookmark", "bookmark_lbl", "bookmark_bg")

        # 2b. Draw session-only temporary bookmarks & numbered route polyline
        if len(self._temp_bookmarks) >= 2:
            route_pts = [
                (stx - mx, sty - my)
                for (stx, sty), on_scr in zip(self._temp_coords, self._temp_onscreen)
                if on_scr
            ]
            for (x_a, y_a), (x_b, y_b) in zip(route_pts, route_pts[1:]):
                _draw_dashed_line_argb(p, x_a, y_a, x_b, y_b, color="#FF4757", alpha=230, width=2)
            if len(route_pts) >= 2:
                tags.add_base("temp_bm_route")

        multi_temp = len(self._temp_bookmarks) > 1
        for tidx, (tbm, (stx, sty), on_scr) in enumerate(
            zip(self._temp_bookmarks, self._temp_coords, self._temp_onscreen)
        ):
            rx = stx - mx
            ry = sty - my
            ord_num = int(getattr(tbm, "order_num", tidx + 1) or (tidx + 1))
            ord_badge = waypoint_order_badge(ord_num)
            is_prim = bool(getattr(tbm, "is_primary", tidx == 0))
            col = tbm.color_hex or "#FF4757"
            rad = 13 if (multi_temp and is_prim) else 11
            if not on_scr:
                arr = self._edge_arrow(tbm.nx, tbm.ny, self._viewport)
                tag_txt = f"{arr}{tbm.symbol}{ord_badge} {tbm.label[:10]}"
                ex = max(20, min(mw - 20, rx))
                ey = max(44, min(mh - 16, ry))
                ear = "rm" if ex > mw // 2 else "lm"
                _pill_label(ex, ey, tag_txt, fg=col, bg="#1A0E14", border=col, size=10, bold=True, anchor=ear)
                tags.add_base("temp_bm", "temp_bm_bg")
                continue
            if multi_temp and is_prim:
                p.circle(rx, ry, rad + 4, fill=None, outline="#FBBF24", outline_alpha=240, width=2)
            pts = [(rx, ry - rad - 2), (rx + rad + 2, ry), (rx, ry + rad + 2), (rx - rad - 2, ry)]
            p.polygon(pts, fill="#1E0F17", fill_alpha=238, outline=col, outline_alpha=248, width=2)
            p.text(rx, ry, str(ord_num), color="#FFFFFF" if is_prim else "#FFE4E8", alpha=255, size=10, bold=True, anchor="mm")
            lbl_x = rx + rad + 6
            anchor = "lm"
            if lbl_x + 130 > mw:
                lbl_x = rx - rad - 6
                anchor = "rm"
            prim_tag = "★" if (multi_temp and is_prim) else ""
            _pill_label(
                lbl_x,
                ry,
                f"[{ord_badge}{prim_tag} 임시] {tbm.label[:12]}",
                fg="#FFE4E8",
                bg="#1E0F17",
                border=col,
                size=10,
                bold=True,
                anchor=anchor,
            )
            tags.add_base("temp_bm", "temp_bm_lbl", "temp_bm_bg")

        # 3. Draw all quest pins (exact spot crosshair + badge + de-clutter tether)
        for idx, (pin, (spx, spy), (rpx, rpy), on_scr) in enumerate(
            zip(self._pins, self._pin_coords, getattr(self, "_raw_pin_coords", self._pin_coords), self._pin_onscreen)
        ):
            rx = spx - mx
            ry = spy - my
            tx = rpx - mx
            ty = rpy - my
            pin_cad = getattr(pin, "cadence", "") or ""
            is_user_ping = getattr(pin, "status", "") == "user_bookmark"
            is_story_pin = (not is_user_ping) and (
                bool(getattr(pin, "chain_label", "") and "#" in getattr(pin, "chain_label", ""))
                or str(getattr(pin, "quest_id", "")).startswith("[메인]")
            ) and pin_cad not in ("일간", "일일", "주간", "월간", "반복")
            is_repeat_pin = (not is_user_ping) and (not is_story_pin)
            color = "#FF4757" if is_user_ping else ("#53B4FF" if is_repeat_pin else "#53F291")
            if not on_scr:
                if not pin.is_active:
                    continue
                arr = self._edge_arrow(pin.nx, pin.ny, self._viewport)
                ex = max(24, min(mw - 24, rx))
                ey = max(44, min(mh - 16, ry))
                ear = "rm" if ex > mw // 2 else "lm"
                _pill_label(
                    ex, ey, f"{arr} #{idx + 1} {pin.title_ko[:10]}", fg=color, bg="#0E191E", border=color, size=10, bold=True, anchor=ear
                )
                tags.add_base("pin", "pin_bg")
                continue
            if (rx - tx) ** 2 + (ry - ty) ** 2 > 9:
                _draw_dashed_line_argb(p, tx, ty, rx, ry, color=color, alpha=210, width=1, dash_px=3, gap_px=3)
                p.circle(tx, ty, 3, fill=color, fill_alpha=245, outline="#111E24", outline_alpha=245, width=1)
            rad = 11 if pin.is_active else 9
            p.circle(rx, ry, rad, fill="#111E24", fill_alpha=238, outline=color, outline_alpha=248, width=2)
            p.text(rx, ry, str(idx + 1), color=color, alpha=255, size=11, bold=True, anchor="mm")
            cad_tag = "일일" if pin_cad == "일간" else (pin_cad if pin_cad not in ("", "탐험", "메인") else ("반복" if is_repeat_pin else ""))
            cad_prefix = f"[{cad_tag}] " if (is_repeat_pin and cad_tag) else ""
            short_lbl = f"{cad_prefix}{pin.title_ko}"[:18]
            lbl_x = rx + rad + 5
            anchor = "lm"
            if lbl_x + 135 > mw:
                lbl_x = rx - rad - 5
                anchor = "rm"
            _pill_label(
                lbl_x,
                ry,
                short_lbl,
                fg="#F4F9FB",
                bg="#0E191E",
                border=color,
                size=11,
                bold=bool(pin.is_active),
                anchor=anchor,
            )
            tags.add_base("pin", "pin_lbl", "pin_bg")

        if not self._base_surface.present(p.image, x=mx, y=my, global_alpha=248):
            self.hide()
            raise RuntimeError("네이티브 ARGB 레이어를 표시할 수 없어 맵 퀘스트 오버레이를 숨겼습니다.")
        self._visible = True
        self._redraw_hover_argb()

    def _redraw(self) -> None:
        if self._use_argb and self._base_surface is not None:
            self._redraw_argb()
            return
        mx, my, mw, mh = self._screen_rect
        canvas = self.canvas
        canvas.delete("all")
        self._hover_photo = None
        rect_now = (mx, my, mw, mh)
        if getattr(self, "_last_geom_rect", None) != rect_now:
            self.win.geometry(f"{mw}x{mh}+{mx}+{my}")
            canvas.configure(width=mw, height=mh)
            self.win.update_idletasks()
            self._last_geom_rect = rect_now

        # 1. Crisp map boundary frame projected from true [0..1, 0..1] map corners
        vx0, vy0, vw, vh = self._viewport
        fx0 = max(1, min(mw - 2, int(round((0.0 - vx0) / max(0.05, vw) * mw))))
        fy0 = max(1, min(mh - 2, int(round((0.0 - vy0) / max(0.05, vh) * mh))))
        fx1 = max(2, min(mw - 2, int(round((1.0 - vx0) / max(0.05, vw) * mw))))
        fy1 = max(2, min(mh - 2, int(round((1.0 - vy0) / max(0.05, vh) * mh))))
        if fx1 - fx0 >= 80 and fy1 - fy0 >= 80:
            canvas.create_rectangle(fx0, fy0, fx1, fy1, outline="#53F291", width=2, tags="frame")

        # Top-right header status pill (zoom + auto/manual + temp/perm/delete shortcut hints!)
        info = EXPEDITION_MAPS.get(self._map_id)
        map_title = info.name_ko if info else self._map_id
        zoom = 1.0 / max(0.1, float(vh))
        zoom_tag = f" · {zoom:.1f}×" if zoom >= 1.08 else ""
        mode_tag = "자동" if self._auto_open else "수동"
        pos_tag = " · 내위치✓" if self._player_pos is not None else ""
        active_cnt = sum(1 for p in self._pins if p.is_active)
        bm_parts: list[str] = []
        if self._bookmarks:
            bm_parts.append(f"영구 {len(self._bookmarks)}")
        if self._temp_bookmarks:
            bm_parts.append(f"임시 {len(self._temp_bookmarks)}")
        bm_tag = f" · 북마크({'/'.join(bm_parts)})" if bm_parts else ""
        hints: list[str] = []
        if self._temp_key_short and self._temp_key_short != "OFF":
            hints.append(f"{self._temp_key_short} 임시핑")
        if self._bm_key_short and self._bm_key_short != "OFF":
            hints.append(f"{self._bm_key_short} 영구")
        if self._del_key_short and self._del_key_short != "OFF" and (self._bookmarks or self._temp_bookmarks):
            hints.append(f"{self._del_key_short} 삭제")
        hints.append("Alt+] 자동/수동")
        hint_str = (" · " + " · ".join(hints)) if hints else ""
        if active_cnt > 0:
            hdr_text = f"[{map_title}{zoom_tag} · {mode_tag}{pos_tag}] 진행 {active_cnt}곳{bm_tag}{hint_str} · M/]/Esc 닫기"
            hdr_color = "#53F291"
        else:
            hdr_text = f"[{map_title}{zoom_tag} · {mode_tag}{pos_tag}] 참고 {len(self._pins)}곳{bm_tag}{hint_str} · M/]/Esc 닫기"
            hdr_color = "#FBBF24"
        if self._other_counts:
            others = ", ".join(
                f"{EXPEDITION_MAPS[k].name_ko} {v}" for k, v in self._other_counts.items() if k in EXPEDITION_MAPS
            )
            if others:
                hdr_text += f"  |  타 맵: {others}"

        hdr_right = min(mw - 18, max(360, fx1 - 14))
        hdr_y = max(22, fy0 + 22)
        tid = canvas.create_text(
            hdr_right, hdr_y, text=hdr_text, anchor="e", fill="#F4F9FB",
            font=("맑은 고딕", -11, "bold"), tags="hdr",
        )
        hb = canvas.bbox(tid) or (hdr_right - 380, hdr_y - 10, hdr_right, hdr_y + 10)
        canvas.create_rectangle(
            hb[0] - 12, hb[1] - 5, hb[2] + 10, hb[3] + 5,
            fill="#111E24", outline=hdr_color, width=1, tags="hdr_bg",
        )
        canvas.tag_raise(tid)

        # 1b. Subtle player red-arrow lock indicator ('내 위치') without obscuring the in-game red arrow
        if self._player_coord is not None and self._player_onscreen:
            prx = self._player_coord[0] - mx
            pry = self._player_coord[1] - my
            canvas.create_oval(
                prx - 16, pry - 16, prx + 16, pry + 16,
                outline="#FF4D6D", width=2, dash=(4, 3), tags="player_pos",
            )
            pt_id = canvas.create_text(
                prx, max(16, pry - 24), text="내 위치", fill="#FF8FA3",
                font=("맑은 고딕", -10, "bold"), tags="player_pos_lbl",
            )
            pb = canvas.bbox(pt_id)
            if pb:
                canvas.create_rectangle(
                    pb[0] - 4, pb[1] - 1, pb[2] + 4, pb[3] + 1,
                    fill="#140C10", outline="#FF4D6D", width=1, tags="player_pos_bg",
                )
                canvas.tag_raise(pt_id)

        # 2. Draw permanent user bookmarks
        for bidx, (bm, (sbx, sby), on_scr) in enumerate(
            zip(self._bookmarks, self._bm_coords, self._bm_onscreen)
        ):
            rx = sbx - mx
            ry = sby - my
            is_hov = (bidx == self._hovered_bm_idx)
            col = bm.color_hex or "#38BDF8"
            rad = 11 if is_hov else 9
            if not on_scr:
                arr = self._edge_arrow(bm.nx, bm.ny, self._viewport)
                tag_txt = f"{arr}{bm.symbol} {bm.label[:10]}"
                bt = canvas.create_text(
                    max(14, min(mw - 14, rx)), max(42, min(mh - 14, ry)),
                    text=tag_txt, fill=col, font=("맑은 고딕", -10, "bold"), tags="bookmark",
                )
                bb = canvas.bbox(bt)
                if bb:
                    canvas.create_rectangle(
                        bb[0] - 4, bb[1] - 2, bb[2] + 4, bb[3] + 2,
                        fill="#0E191E", outline=col, width=1, tags="bookmark_bg",
                    )
                    canvas.tag_raise(bt)
                continue
            if is_hov:
                canvas.create_oval(
                    rx - rad - 4, ry - rad - 4, rx + rad + 4, ry + rad + 4,
                    outline="#FFFFFF", width=2, tags="hover_ring",
                )
            if bm.shape == "triangle":
                pts = [rx, ry - rad - 1, rx - rad, ry + rad - 2, rx + rad, ry + rad - 2]
                canvas.create_polygon(pts, fill="#111E24", outline=col, width=2, tags="bookmark")
            elif bm.shape == "diamond":
                pts = [rx, ry - rad - 1, rx + rad + 1, ry, rx, ry + rad + 1, rx - rad - 1, ry]
                canvas.create_polygon(pts, fill="#111E24", outline=col, width=2, tags="bookmark")
            else:
                canvas.create_oval(
                    rx - rad, ry - rad, rx + rad, ry + rad,
                    fill="#111E24", outline=col, width=2, tags="bookmark",
                )
            canvas.create_text(
                rx, ry, text=bm.symbol, fill=col,
                font=("맑은 고딕", -10, "bold"), tags="bookmark",
            )
            lbl_x = rx + rad + 5
            anchor = "w"
            if lbl_x + 110 > mw:
                lbl_x = rx - rad - 5
                anchor = "e"
            lt = canvas.create_text(
                lbl_x, ry, text=bm.label[:14], anchor=anchor, fill=col,
                font=("맑은 고딕", -10, "bold"), tags="bookmark_lbl",
            )
            lb = canvas.bbox(lt)
            if lb:
                canvas.create_rectangle(
                    lb[0] - 4, lb[1] - 2, lb[2] + 4, lb[3] + 2,
                    fill="#0E191E", outline=col, width=1, tags="bookmark_bg",
                )
                canvas.tag_raise(lt)

        # 2b. Draw session-only temporary bookmarks & numbered route polyline (① ⇢ ② ⇢ ③)
        if len(self._temp_bookmarks) >= 2:
            route_pts: list[tuple[int, int]] = [
                (stx - mx, sty - my)
                for (stx, sty), on_scr in zip(self._temp_coords, self._temp_onscreen)
                if on_scr
            ]
            for (x_a, y_a), (x_b, y_b) in zip(route_pts, route_pts[1:]):
                canvas.create_line(
                    x_a, y_a, x_b, y_b,
                    fill="#FB7185", width=2, dash=(6, 4), tags="temp_bm_route",
                )

        multi_temp = len(self._temp_bookmarks) > 1
        for tidx, (tbm, (stx, sty), on_scr) in enumerate(
            zip(self._temp_bookmarks, self._temp_coords, self._temp_onscreen)
        ):
            rx = stx - mx
            ry = sty - my
            is_hov = (tidx == self._hovered_temp_idx)
            ord_num = int(getattr(tbm, "order_num", tidx + 1) or (tidx + 1))
            ord_badge = waypoint_order_badge(ord_num)
            is_prim = bool(getattr(tbm, "is_primary", tidx == 0))
            col = tbm.color_hex or "#FF4757"
            rad = 13 if (is_hov or (multi_temp and is_prim)) else 11
            if not on_scr:
                arr = self._edge_arrow(tbm.nx, tbm.ny, self._viewport)
                tag_txt = f"{arr}{tbm.symbol}{ord_badge} {tbm.label[:10]}"
                tt = canvas.create_text(
                    max(16, min(mw - 16, rx)), max(44, min(mh - 16, ry)),
                    text=tag_txt, fill=col, font=("맑은 고딕", -10, "bold"), tags="temp_bm",
                )
                tb = canvas.bbox(tt)
                if tb:
                    canvas.create_rectangle(
                        tb[0] - 4, tb[1] - 2, tb[2] + 4, tb[3] + 2,
                        fill="#1A0E14", outline=col, width=1, tags="temp_bm_bg",
                    )
                    canvas.tag_raise(tt)
                continue
            if is_hov:
                canvas.create_oval(
                    rx - rad - 5, ry - rad - 5, rx + rad + 5, ry + rad + 5,
                    outline="#FFFFFF", width=2, tags="hover_ring",
                )
            elif multi_temp and is_prim:
                canvas.create_oval(
                    rx - rad - 4, ry - rad - 4, rx + rad + 4, ry + rad + 4,
                    outline="#FBBF24", width=2, tags="temp_bm",
                )
            pts = [rx, ry - rad - 2, rx + rad + 2, ry, rx, ry + rad + 2, rx - rad - 2, ry]
            canvas.create_polygon(pts, fill="#1E0F17", outline=col, width=2, tags="temp_bm")
            canvas.create_text(
                rx, ry, text=str(ord_num), fill="#FFFFFF" if is_prim else "#FFE4E8",
                font=("맑은 고딕", -10, "bold"), tags="temp_bm",
            )
            lbl_x = rx + rad + 6
            anchor = "w"
            if lbl_x + 120 > mw:
                lbl_x = rx - rad - 6
                anchor = "e"
            prim_tag = "★" if (multi_temp and is_prim) else ""
            lt = canvas.create_text(
                lbl_x, ry, text=f"[{ord_badge}{prim_tag} 임시] {tbm.label[:12]}", anchor=anchor, fill="#FFE4E8",
                font=("맑은 고딕", -10, "bold"), tags="temp_bm_lbl",
            )
            lb = canvas.bbox(lt)
            if lb:
                canvas.create_rectangle(
                    lb[0] - 4, lb[1] - 2, lb[2] + 4, lb[3] + 2,
                    fill="#1E0F17", outline=col, width=1, tags="temp_bm_bg",
                )
                canvas.tag_raise(lt)

        # 3. Draw all quest pins (exact spot crosshair + badge + de-clutter tether)
        for idx, (pin, (spx, spy), (rpx, rpy), on_scr) in enumerate(
            zip(self._pins, self._pin_coords, getattr(self, "_raw_pin_coords", self._pin_coords), self._pin_onscreen)
        ):
            rx = spx - mx
            ry = spy - my
            tx = rpx - mx
            ty = rpy - my
            is_hov = (idx == self._hovered_idx)
            pin_cad = getattr(pin, "cadence", "") or ""
            is_user_ping = getattr(pin, "status", "") == "user_bookmark"
            is_story_pin = (not is_user_ping) and (
                bool(getattr(pin, "chain_label", "") and "#" in getattr(pin, "chain_label", ""))
                or str(getattr(pin, "quest_id", "")).startswith("[메인]")
            ) and pin_cad not in ("일간", "일일", "주간", "월간", "반복")
            is_repeat_pin = (not is_user_ping) and (not is_story_pin)
            color = "#FF4757" if is_user_ping else ("#53B4FF" if is_repeat_pin else "#53F291")
            if not on_scr:
                if not pin.is_active and not is_hov:
                    continue
                arr = self._edge_arrow(pin.nx, pin.ny, self._viewport)
                et = canvas.create_text(
                    max(24, min(mw - 24, rx)), max(44, min(mh - 16, ry)),
                    text=f"{arr} #{idx + 1} {pin.title_ko[:10]}",
                    fill=color, font=("맑은 고딕", -10, "bold"), tags="pin",
                )
                eb = canvas.bbox(et)
                if eb:
                    canvas.create_rectangle(
                        eb[0] - 4, eb[1] - 2, eb[2] + 4, eb[3] + 2,
                        fill="#0E191E", outline=color, width=1, tags="pin_bg",
                    )
                    canvas.tag_raise(et)
                continue
            if (rx - tx) ** 2 + (ry - ty) ** 2 > 9:
                canvas.create_line(tx, ty, rx, ry, fill=color, width=1, dash=(2, 2), tags="pin")
                canvas.create_oval(tx - 3, ty - 3, tx + 3, ty + 3, fill=color, outline="#111E24", width=1, tags="pin")
            rad = 13 if is_hov else (11 if pin.is_active else 9)
            if is_hov:
                canvas.create_oval(
                    rx - rad - 4, ry - rad - 4, rx + rad + 4, ry + rad + 4,
                    outline="#FFFFFF", width=2, tags="hover_ring",
                )
            canvas.create_oval(
                rx - rad, ry - rad, rx + rad, ry + rad,
                fill="#111E24", outline=color, width=2, tags="pin",
            )
            canvas.create_text(
                rx, ry, text=str(idx + 1), fill=color,
                font=("맑은 고딕", -11, "bold"), tags="pin",
            )
            cad_prefix = f"[{pin_cad}] " if is_repeat_active else ""
            short_lbl = f"{cad_prefix}{pin.title_ko}"[:18]
            lbl_x = rx + rad + 5
            anchor = "w"
            if lbl_x + 120 > mw:
                lbl_x = rx - rad - 5
                anchor = "e"
            lt = canvas.create_text(
                lbl_x, ry, text=short_lbl, anchor=anchor, fill="#F4F9FB",
                font=("맑은 고딕", -11, "bold" if pin.is_active else "normal"), tags="pin_lbl",
            )
            lb = canvas.bbox(lt)
            if lb:
                canvas.create_rectangle(
                    lb[0] - 4, lb[1] - 2, lb[2] + 4, lb[3] + 2,
                    fill="#0E191E", outline=color, width=1, tags="pin_bg",
                )
                canvas.tag_raise(lt)

        # 4. Draw rich hover detail card
        if self._hovered_temp_idx is not None and 0 <= self._hovered_temp_idx < len(self._temp_bookmarks):
            self._draw_temp_bookmark_card(canvas, self._hovered_temp_idx, mw, mh, mx, my)
        elif self._hovered_bm_idx is not None and 0 <= self._hovered_bm_idx < len(self._bookmarks):
            self._draw_bookmark_card(canvas, self._hovered_bm_idx, mw, mh, mx, my)
        elif self._hovered_idx is not None and 0 <= self._hovered_idx < len(self._pins):
            self._draw_detail_card(canvas, self._hovered_idx, mw, mh, mx, my)

        user = self.api
        hwnd = user.GetAncestor(self.win.winfo_id(), 2)
        if not hwnd:
            raise ctypes.WinError(ctypes.get_last_error())
        if not enforce_clickthrough_hwnd(hwnd):
            self.hide()
            raise RuntimeError("클릭 통과 스타일을 적용할 수 없어 맵 퀘스트 오버레이를 숨겼습니다.")
        rect_now = (mx, my, mw, mh)
        if (not self._visible) or (getattr(self, "_last_pos_rect", None) != rect_now):
            flags = 0x10 | (0x40 if not self._visible else 0)
            if not user.SetWindowPos(hwnd, -1, mx, my, mw, mh, flags):
                raise ctypes.WinError(ctypes.get_last_error())
            self._last_pos_rect = rect_now
        self._visible = True

    def _draw_temp_bookmark_card(self, canvas: tk.Canvas, tidx: int, mw: int, mh: int, mx: int, my: int) -> None:
        tbm = self._temp_bookmarks[tidx]
        stx, sty = self._temp_coords[tidx]
        rx, ry = stx - mx, sty - my
        accent = tbm.color_hex or "#FB7185"
        del_hint = (
            f"🗑 즉시 삭제: {self._del_key_short} (또는 {self._temp_key_short} 재클릭 · Alt+Shift+X 임시 전체 지우기)"
            if self._del_key_short != "OFF"
            else "웹 [퀘스트 & 지도]에서 임시 북마크 관리 가능"
        )
        card_w = min(370, max(260, mw - 40))
        pad = 12
        wrap = card_w - pad * 2 - 4
        ord_num = int(getattr(tbm, "order_num", tidx + 1) or (tidx + 1))
        ord_badge = waypoint_order_badge(ord_num)
        is_prim = bool(getattr(tbm, "is_primary", tidx == 0))
        route_note = (
            f"경유지 {ord_badge} · 현재 우선 목표 (Alt+N으로 다음 경유지 전환)"
            if is_prim and len(self._temp_bookmarks) > 1
            else (
                f"경유지 {ord_badge} · 대기 경유지 (Alt+N으로 우선 목표 전환)"
                if len(self._temp_bookmarks) > 1
                else "이번 세션/원정 한정 임시 북마크 (상단 방향 HUD 자동 연동)"
            )
        )
        lines_spec: list[tuple[str, tuple, str]] = [
            (f"{tbm.symbol}{ord_badge} [임시] {tbm.label}", ("맑은 고딕", -13, "bold"), "#FFFFFF"),
            (route_note, ("맑은 고딕", -11, "bold"), accent),
            (self._distance_bearing_line(tbm.nx, tbm.ny), ("맑은 고딕", -11, "bold"), "#FFE4E8"),
        ]
        if tbm.memo:
            lines_spec.append((tbm.memo, ("맑은 고딕", -11), "#E6F0F3"))
        lines_spec.append((del_hint, ("맑은 고딕", -10, "bold"), "#FBBF24"))

        items = []
        cy = pad
        for txt, font, fg in lines_spec:
            it = canvas.create_text(
                pad + 4, cy, text=txt, anchor="nw", width=wrap, fill=fg, font=font, tags="card_txt",
            )
            bb = canvas.bbox(it) or (pad, cy, pad + wrap, cy + 16)
            cy = bb[3] + 5
            items.append(it)
        card_h = cy + pad - 2
        cx = rx + 20 if (rx + 20 + card_w <= mw - 8) else max(8, rx - 20 - card_w)
        cy_top = max(46, min(ry - card_h // 3, mh - card_h - 8))
        bg = canvas.create_rectangle(
            cx, cy_top, cx + card_w, cy_top + card_h,
            fill="#170D13", outline=accent, width=1, tags="card_bg",
        )
        bar = canvas.create_rectangle(
            cx, cy_top, cx + 5, cy_top + card_h,
            fill=accent, outline="", tags="card_bg",
        )
        for it in items:
            canvas.move(it, cx, cy_top)
        canvas.tag_raise(bg)
        canvas.tag_raise(bar)
        for it in items:
            canvas.tag_raise(it)

    def _draw_bookmark_card(self, canvas: tk.Canvas, bidx: int, mw: int, mh: int, mx: int, my: int) -> None:
        bm = self._bookmarks[bidx]
        sbx, sby = self._bm_coords[bidx]
        rx, ry = sbx - mx, sby - my
        accent = bm.color_hex or "#38BDF8"
        scope_ko = "계정 공용 영구 북마크" if bm.shared else "현재 캐릭터 영구 북마크"
        del_hint = (
            f"🗑 오버레이에서 바로 삭제: 이 핀 위에서 [{self._del_key_short}] 키"
            if self._del_key_short != "OFF"
            else "웹 [퀘스트 & 지도]에서 편집/삭제 가능"
        )

        card_w = min(370, max(260, mw - 40))
        pad = 12
        wrap = card_w - pad * 2 - 4
        lines_spec: list[tuple[str, tuple, str]] = [
            (f"{bm.symbol} {bm.label}", ("맑은 고딕", -13, "bold"), "#FFFFFF"),
            (f"{bm.category_label}  ·  {scope_ko} (상단 방향 HUD 표시)", ("맑은 고딕", -11, "bold"), accent),
            (self._distance_bearing_line(bm.nx, bm.ny), ("맑은 고딕", -11, "bold"), "#7DD3FC"),
        ]
        if bm.memo:
            lines_spec.append((bm.memo, ("맑은 고딕", -11), "#E6F0F3"))
        lines_spec.append((del_hint, ("맑은 고딕", -10, "bold"), "#FBBF24"))
        lines_spec.append((f"좌표 ({bm.nx:.3f}, {bm.ny:.3f}) · 웹 [퀘스트 & 지도]에서 이름/분류 변경 가능", ("맑은 고딕", -10), "#8FA5AD"))

        items = []
        cy = pad
        for txt, font, fg in lines_spec:
            it = canvas.create_text(
                pad + 4, cy, text=txt, anchor="nw", width=wrap, fill=fg, font=font, tags="card_txt",
            )
            bb = canvas.bbox(it) or (pad, cy, pad + wrap, cy + 16)
            cy = bb[3] + 5
            items.append(it)
        card_h = cy + pad - 2
        cx = rx + 20 if (rx + 20 + card_w <= mw - 8) else max(8, rx - 20 - card_w)
        cy_top = max(46, min(ry - card_h // 3, mh - card_h - 8))
        bg = canvas.create_rectangle(
            cx, cy_top, cx + card_w, cy_top + card_h,
            fill="#101D23", outline=accent, width=1, tags="card_bg",
        )
        bar = canvas.create_rectangle(
            cx, cy_top, cx + 5, cy_top + card_h,
            fill=accent, outline="", tags="card_bg",
        )
        for it in items:
            canvas.move(it, cx, cy_top)
        canvas.tag_raise(bg)
        canvas.tag_raise(bar)
        for it in items:
            canvas.tag_raise(it)

    def _draw_detail_card(self, canvas: tk.Canvas, idx: int, mw: int, mh: int, mx: int, my: int) -> None:
        pin = self._pins[idx]
        spx, spy = self._pin_coords[idx]
        rx, ry = spx - mx, spy - my
        accent = "#53F291" if pin.is_active else "#FBBF24"
        prec_ko = PRECISION_LABELS.get(pin.precision, "참고")
        status_ko = "진행 중" if pin.is_active else "참고 퀘스트"

        card_w = min(410, max(300, mw - 40))
        pad = 12
        wrap = card_w - pad * 2 - 4

        lines_spec: list[tuple[str, tuple, str]] = [
            (f"{idx + 1}. {pin.title_ko}  ({pin.title_en})", ("맑은 고딕", -13, "bold"), "#FFFFFF"),
            (f"의뢰인: {pin.giver or '-'}  ·  {status_ko}  ·  {prec_ko}", ("맑은 고딕", -11, "bold"), accent),
            (
                f"지점: {pin.landmark_ko}" + (f" ({pin.landmark_en})" if pin.landmark_en else "")
                + f"  ·  {self._distance_bearing_line(pin.nx, pin.ny)}",
                ("맑은 고딕", -11, "bold"),
                "#7DD3FC",
            ),
            (pin.summary_ko, ("맑은 고딕", -11), "#E6F0F3"),
        ]
        if getattr(pin, "tip_ko", ""):
            lines_spec.append((f"💡 실전 팁: {pin.tip_ko}", ("맑은 고딕", -11, "bold"), "#FDE68A"))
        if pin.stock_lines:
            lines_spec.append(("필요 아이템 · 현재 캐릭터 보유량:", ("맑은 고딕", -11, "bold"), "#FBBF24"))
            for sl in pin.stock_lines:
                lines_spec.append((sl, ("맑은 고딕", -11), "#D8E7EC"))

        items = []
        cy = pad
        for txt, font, fg in lines_spec:
            it = canvas.create_text(
                pad + 4, cy, text=txt, anchor="nw", width=wrap, fill=fg, font=font, tags="card_txt",
            )
            bb = canvas.bbox(it) or (pad, cy, pad + wrap, cy + 16)
            cy = bb[3] + 5
            items.append(it)

        # Embed 4x magnified tactical map inset (or user custom spot image!) right inside the card!
        preview_photo = self._get_pin_preview_photo(pin)
        if preview_photo is not None:
            self._hover_photo = preview_photo
            cap = canvas.create_text(
                pad + 4, cy + 2, text="▶ 확대 위치 참고 (4× 정밀 지점 · pin_thumbs 커스텀 사진 지원)",
                anchor="nw", fill="#7DD3FC", font=("맑은 고딕", -10, "bold"), tags="card_txt",
            )
            cb = canvas.bbox(cap) or (pad, cy + 2, pad + wrap, cy + 16)
            items.append(cap)
            cy = cb[3] + 4
            img_item = canvas.create_image(pad + 4, cy, anchor="nw", image=preview_photo, tags="card_img")
            items.append(img_item)
            cy += 140

        src_it = canvas.create_text(
            pad + 4, cy, text=pin.source_note, anchor="nw", width=wrap,
            fill="#8FA5AD", font=("맑은 고딕", -10), tags="card_txt",
        )
        sbb = canvas.bbox(src_it) or (pad, cy, pad + wrap, cy + 14)
        items.append(src_it)
        card_h = sbb[3] + pad

        cx = rx + 22 if (rx + 22 + card_w <= mw - 8) else max(8, rx - 22 - card_w)
        cy_top = max(46, min(ry - card_h // 3, mh - card_h - 8))

        bg = canvas.create_rectangle(
            cx, cy_top, cx + card_w, cy_top + card_h,
            fill="#101D23", outline=accent, width=1, tags="card_bg",
        )
        bar = canvas.create_rectangle(
            cx, cy_top, cx + 5, cy_top + card_h,
            fill=accent, outline="", tags="card_bg",
        )
        for it in items:
            canvas.move(it, cx, cy_top)
        canvas.tag_raise(bg)
        canvas.tag_raise(bar)
        for it in items:
            canvas.tag_raise(it)

    def hide(self) -> None:
        self._visible = False
        self._last_pos_rect = None
        self._last_geom_rect = None
        self._hovered_idx = None
        self._hovered_bm_idx = None
        self._hovered_temp_idx = None
        self._hover_photo = None
        if self._use_argb:
            if isinstance(self.canvas, _TagTrackerCanvas):
                self.canvas.clear_all()
            if self._hover_surface is not None:
                self._hover_surface.hide()
            if self._base_surface is not None:
                self._base_surface.hide()
            return
        if self.win is not None:
            try:
                self.win.withdraw()
            except tk.TclError:
                pass

    def destroy(self) -> None:
        self.hide()
        self._preview_cache.clear()
        self._pil_preview_cache.clear()
        if self._hover_surface is not None:
            self._hover_surface.destroy()
            self._hover_surface = None
        if self._base_surface is not None:
            self._base_surface.destroy()
            self._base_surface = None
        if self.win is not None:
            try:
                self.win.destroy()
            except tk.TclError:
                pass


def _combo_is_down(user_api: Any, combos: tuple[tuple[int, int], ...]) -> bool:
    """Check if any ``(vk, mod_vk)`` shortcut combination is currently pressed."""
    for vk, mod_vk in combos:
        if vk <= 0:
            continue
        if mod_vk > 0 and not bool(user_api.GetAsyncKeyState(int(mod_vk)) & 0x8000):
            continue
        if bool(user_api.GetAsyncKeyState(int(vk)) & 0x8000):
            return True
    return False


class MapQuestOverlayController:
    """Auto-open & `]` manual-toggle map controller with red-arrow player tracking & bookmark CRUD."""

    def __init__(
        self,
        app,
        status: Callable[[str], None],
        toast: Callable[..., None],
        *,
        session_nav: SessionMapNavigationState | None = None,
        target_provider: Callable[[], Any] | None = None,
        is_suppressed_fn: Callable[[], bool] | None = None,
        on_activated: Callable[[], None] | None = None,
    ):
        self.app = app
        self.status = status
        self.toast = toast
        self.session_nav = session_nav if session_nav is not None else SHARED_SESSION_NAV
        self._target_provider = target_provider
        self._is_suppressed_fn = is_suppressed_fn
        self._on_activated = on_activated
        self.overlay: MapQuestOverlayWindow | None = None
        self._busy = False
        self._m_open_grace_until: float = 0.0
        self._destroyed: bool = False
        self._queue: queue.SimpleQueue = queue.SimpleQueue()
        self._poll_job: str | None = None
        self._hover_job: str | None = None
        self._auto_watch_job: str | None = None
        self._auto_probe_busy: bool = False
        self._auto_probe_tick: int = 0
        self._auto_m_was_down: bool = False
        self._suppressed_until_map_close: bool = False
        self._auto_reopen_cooldown_until: float = 0.0
        self._vp_closed_streak: int = 0
        self._muted: bool = False
        self._auto_open_enabled: bool = self._load_auto_open_setting()
        self._target_hwnd: int = 0
        self._bounds: tuple[int, int, int, int] = (0, 0, 0, 0)
        self._epoch: int = -1
        self._map_id: str = ""
        self._map_screen_rect: tuple[int, int, int, int] = (0, 0, 0, 0)
        self._last_camera: MapCamera | None = None
        self._last_nav_rev: int = -1
        self._last_hover_cursor_xy: tuple[int, int] | None = None
        self._resolved_cache_key: tuple[int, str, str] | None = None
        self._resolved_cache_val: tuple[list[ResolvedMapPin], dict[str, int], list[PermanentMapBookmark]] | None = None
        self._vp_tick: int = 0
        self._vp_busy: bool = False
        self._vp_last_fp: str = ""
        self._vp_queue: queue.SimpleQueue = queue.SimpleQueue()
        self._vp_work_queue: queue.SimpleQueue = queue.SimpleQueue()
        self._vp_worker_thread: threading.Thread | None = None
        self._bm_key_was_down: bool = False
        self._temp_key_was_down: bool = False
        self._del_key_was_down: bool = False
        self._clear_temp_was_down: bool = False
        self._dismiss_m_was_down: bool = False
        self._dismiss_esc_was_down: bool = False
        self._bm_key_meta: dict[str, Any] = map_bookmark_key_meta(DEFAULT_MAP_BOOKMARK_KEY)
        self._temp_key_meta: dict[str, Any] = map_temp_bookmark_key_meta(DEFAULT_MAP_TEMP_BOOKMARK_KEY)
        self._del_key_meta: dict[str, Any] = map_bookmark_delete_key_meta(DEFAULT_MAP_BOOKMARK_DELETE_KEY)
        self._ocr_fallback_score_threshold: float = 0.52
        self._ocr_fallback_cooldown_sec: float = 1.2
        self._ocr_fallback_cooldown_until: float = 0.0
        self._ocr_fallback_fn: Callable[..., MapCamera | None] = _ocr_landmark_camera_from_bgr
        self._capture_region_fn: Callable[..., Any] = capture_window_region_bgr_fast
        self._cursor_visible_fn: Callable[[tuple[int, int, int, int] | None], bool] = is_os_cursor_visible
        if sys.platform == "win32" and getattr(self.app, "root", None) is not None:
            self._watch_api = _window_api()
            self._watch_api.GetAsyncKeyState.argtypes = [ctypes.c_int]
            self._watch_api.GetAsyncKeyState.restype = ctypes.c_short
            self._schedule_auto_watch(350)
        else:
            self._watch_api = None

    def _load_auto_open_setting(self) -> bool:
        s = getattr(self.app, "s", None)
        getter = getattr(s, "get", None)
        if not callable(getter):
            return DEFAULT_MAP_AUTO_OPEN
        raw = str(getter(MAP_AUTO_OPEN_SETTING, "1" if DEFAULT_MAP_AUTO_OPEN else "0")).strip().lower()
        return raw not in ("0", "false", "no", "off")

    @property
    def visible(self) -> bool:
        return bool(self.overlay and self.overlay.visible)

    @property
    def is_active_or_probing(self) -> bool:
        """True while Map HUD is visible, detecting, or within the M-key open grace window."""
        return bool(self.visible or self._busy or time.monotonic() < self._m_open_grace_until)

    def _notify_activated(self) -> None:
        if self._on_activated is not None:
            try:
                self._on_activated()
            except Exception:
                pass

    @property
    def auto_open_enabled(self) -> bool:
        return self._auto_open_enabled

    @property
    def muted(self) -> bool:
        return self._muted

    def set_muted(self, muted: bool) -> None:
        self._muted = bool(muted)
        if self._muted and self.visible:
            self.hide()

    def reload_settings(self) -> None:
        new_auto = self._load_auto_open_setting()
        s = getattr(self.app, "s", None)
        getter = getattr(s, "get", None)
        raw_bmk = getter(MAP_BOOKMARK_KEY_SETTING, DEFAULT_MAP_BOOKMARK_KEY) if callable(getter) else DEFAULT_MAP_BOOKMARK_KEY
        raw_tmp = getter(MAP_TEMP_BOOKMARK_KEY_SETTING, DEFAULT_MAP_TEMP_BOOKMARK_KEY) if callable(getter) else DEFAULT_MAP_TEMP_BOOKMARK_KEY
        raw_del = getter(MAP_BOOKMARK_DELETE_KEY_SETTING, DEFAULT_MAP_BOOKMARK_DELETE_KEY) if callable(getter) else DEFAULT_MAP_BOOKMARK_DELETE_KEY
        self._bm_key_meta = map_bookmark_key_meta(raw_bmk)
        self._temp_key_meta = map_temp_bookmark_key_meta(raw_tmp, permanent_key=raw_bmk)
        self._del_key_meta = map_bookmark_delete_key_meta(raw_del)
        if new_auto != self._auto_open_enabled:
            self._auto_open_enabled = new_auto
            if self.visible and self.overlay is not None:
                self.overlay.update_viewport(self.overlay.viewport, auto_open=new_auto)
        if self._auto_open_enabled and sys.platform == "win32" and getattr(self.app, "root", None) is not None and self._auto_watch_job is None:
            self._schedule_auto_watch(220)

    def set_auto_open(self, enabled: bool, *, announce: bool = True) -> bool:
        val = bool(enabled)
        self._auto_open_enabled = val
        self._suppressed_until_map_close = False
        if hasattr(self.app, "s"):
            try:
                with self.app.s.db:
                    self.app.s.set(MAP_AUTO_OPEN_SETTING, "1" if val else "0")
            except Exception:
                pass
        if self.visible and self.overlay is not None:
            self.overlay.update_viewport(self.overlay.viewport, auto_open=val)
        if val and sys.platform == "win32":
            self._schedule_auto_watch(120)
        if announce:
            mode_txt = "자동 켜짐 ON (M 지도 열면 자동 표시 · ]로 수동 닫기)" if val else "수동 모드 (] 키를 누를 때만 표시)"
            msg = f"[Alt+]] 지도 오버레이 모드 전환: {mode_txt}"
            self.status(msg)
            target = self._target_provider() if self._target_provider is not None else None
            win_info = get_active_window_bounds(target)
            b_hint = win_info[1] if win_info is not None else (self._bounds if any(self._bounds) else None)
            self.toast(msg, bounds=b_hint, color="#53F291" if val else "#FBBF24", duration_ms=2400)
        return val

    def toggle_auto_open(self, *, announce: bool = True) -> bool:
        return self.set_auto_open(not self._auto_open_enabled, announce=announce)

    def _schedule_auto_watch(self, delay_ms: int = 150) -> None:
        if self._auto_watch_job is not None:
            try:
                self.app.root.after_cancel(self._auto_watch_job)
            except Exception:
                pass
            self._auto_watch_job = None
        try:
            if self.app.root.winfo_exists():
                self._auto_watch_job = self.app.root.after(delay_ms, self._tick_auto_watch)
        except Exception:
            self._auto_watch_job = None

    def _tick_auto_watch(self) -> None:
        self._auto_watch_job = None
        if sys.platform != "win32" or not HAS_CV2 or self._watch_api is None:
            return
        if not self._auto_open_enabled or self._muted:
            self._auto_m_was_down = False
            self._schedule_auto_watch(500)
            return
        if self.visible or self._busy or self._auto_probe_busy:
            if self._watch_api is not None:
                self._auto_m_was_down = bool(self._watch_api.GetAsyncKeyState(0x4D) & 0x8000)
            self._schedule_auto_watch(240)
            return

        target = self._target_provider() if self._target_provider is not None else None
        win_info = get_active_window_bounds(target)
        if win_info is None:
            self._auto_m_was_down = False
            self._suppressed_until_map_close = False
            self._schedule_auto_watch(420)
            return

        hwnd, bounds = win_info
        m_down = bool(self._watch_api.GetAsyncKeyState(0x4D) & 0x8000)
        m_rising = m_down and not self._auto_m_was_down
        self._auto_m_was_down = m_down

        if time.monotonic() < self._auto_reopen_cooldown_until:
            self._schedule_auto_watch(160)
            return

        if m_rising:
            self._suppressed_until_map_close = False
            self._m_open_grace_until = time.monotonic() + 0.70
            self._notify_activated()
            # Wait ~65ms for HUNGER's parchment map UI frame to finish opening, then probe immediately
            self._auto_watch_job = self.app.root.after(65, lambda: self._probe_and_auto_open(hwnd, bounds))
            return

        # Skip periodic 160x160 BitBlt probes while an inventory/stash/shop/growth/radial overlay is already open!
        if self._is_suppressed_fn is not None and self._is_suppressed_fn():
            self._auto_probe_tick = 0
            self._schedule_auto_watch(240)
            return

        # Zero 3D-Combat Capture Gate: when OS mouse cursor is hidden (1st-person aiming/walking),
        # the expedition map CANNOT be open — perform 0 thread spawns and 0 GDI BitBlt captures!
        if not self._cursor_visible_fn(bounds):
            self._auto_probe_tick = 0
            self._suppressed_until_map_close = False
            self._schedule_auto_watch(200)
            return

        self._auto_probe_tick += 1
        if self._auto_probe_tick >= 3:  # ~420ms lightweight 160x160 center-parchment check (<0.2ms!)
            self._auto_probe_tick = 0
            self._probe_and_auto_open(hwnd, bounds)
            return

        self._schedule_auto_watch(140)

    def _probe_and_auto_open(self, hwnd: int, bounds: tuple[int, int, int, int]) -> None:
        self._auto_watch_job = None
        if (
            self.visible
            or self._busy
            or self._auto_probe_busy
            or not self._auto_open_enabled
            or self._muted
            or time.monotonic() < self._auto_reopen_cooldown_until
        ):
            self._schedule_auto_watch(220)
            return
        ox, oy, bw, bh = bounds
        if bw < 320 or bh < 240:
            self._schedule_auto_watch(400)
            return
        ps = 160
        center_rect = (ox + (bw - ps) // 2, oy + (bh - ps) // 2, ps, ps)
        cap_fn = self._capture_region_fn
        self._auto_probe_busy = True

        def _probe_worker() -> None:
            is_open = False
            try:
                patch = cap_fn(center_rect, expected_hwnd=hwnd, require_foreground=True)
                if patch is not None:
                    occ = _parchment_occupancy_ratio(patch)
                    if self._suppressed_until_map_close:
                        if occ < 0.22:
                            self._suppressed_until_map_close = False
                    elif occ >= 0.50:
                        is_open = True
            except Exception:
                is_open = False
            finally:
                self._auto_probe_busy = False
            try:
                self.app.root.after(0, lambda: self._on_auto_probe_done(is_open, hwnd, bounds))
            except Exception:
                pass

        threading.Thread(target=_probe_worker, daemon=True, name="MapAutoOpenProbe").start()

    def _on_auto_probe_done(self, is_open: bool, hwnd: int, bounds: tuple[int, int, int, int]) -> None:
        if is_open and not self.visible and not self._busy and self._auto_open_enabled and not self._muted:
            self._start_detect(hwnd, bounds, require_fg=True, silent_on_miss=True)
        self._schedule_auto_watch(220 if is_open else 140)

    def toggle(self, *, target=None, allow_visible: bool = False) -> None:
        # Manual `]` press always unmutes map interaction
        self._muted = False
        if self.visible:
            # User explicitly hid the overlay while the map may still be open -> don't re-pop until map closes!
            self._suppressed_until_map_close = True
            self.hide("맵 퀘스트 오버레이를 숨겼습니다 (] 키로 다시 표시 · Alt+] 자동/수동 전환).")
            return
        if self._busy or not HAS_CV2 or sys.platform != "win32":
            return
        win_info = get_active_window_bounds(target)
        require_fg = True
        if win_info is None and allow_visible:
            vis = find_visible_game_window(target)
            if vis is not None and not vis[2]:
                win_info = (vis[0], vis[1])
                require_fg = False
        if win_info is None:
            msg = "HUNGER 창에서 인게임 지도를 연 뒤 ] 키를 누르세요."
            self.status(msg)
            self.toast(f"[]] {msg}", color="#FBBF24")
            return
        self._suppressed_until_map_close = False
        hwnd, bounds = win_info
        self._start_detect(hwnd, bounds, require_fg=require_fg, silent_on_miss=False)

    def _start_detect(
        self,
        hwnd: int,
        bounds: tuple[int, int, int, int],
        *,
        require_fg: bool = True,
        silent_on_miss: bool = False,
    ) -> None:
        if self._busy or self.visible:
            return
        self._busy = True
        self._notify_activated()
        epoch = getattr(self.app.s, "profile_epoch", 0)
        self._epoch = epoch
        self._target_hwnd = hwnd
        self._bounds = bounds
        if not silent_on_miss:
            self.status("인게임 지도 카메라·맵 종류·내 위치를 판별하는 중...")
            self.toast("[]] 인게임 지도·내 위치 탐색 중...", bounds=bounds, color="#53B4FF", duration_ms=1600)
        cap_fn = self._capture_region_fn
        pref_mid = self.session_nav.active_map_id or self._map_id or None

        def worker():
            try:
                bgr = cap_fn(bounds, expected_hwnd=hwnd, require_foreground=require_fg)
                if bgr is None:
                    self._queue.put(("msg", "캡처 중 게임 창 상태가 바뀌어 중단했습니다.", epoch, silent_on_miss))
                    return
                detected = detect_ingame_map(bgr, preferred_map_id=pref_mid)
                if detected is None:
                    self._queue.put(
                        ("msg", "현재 화면에서 원정 지도를 찾지 못했습니다. 지도를 켠 상태에서 ] 키를 누르세요.", epoch, silent_on_miss)
                    )
                    return
                self._queue.put(("ok", detected, epoch, silent_on_miss))
            except Exception as exc:
                _LOG.exception("Map overlay detection worker failed")
                self._queue.put(("err", exc, epoch, silent_on_miss))

        threading.Thread(target=worker, daemon=True, name="MapOverlayDetectWorker").start()
        self._poll_job = self.app.root.after(65, self._poll_detect)

    def _poll_detect(self) -> None:
        self._poll_job = None
        try:
            item = self._queue.get_nowait()
            if len(item) == 4:
                kind, payload, epoch, silent_on_miss = item
            else:
                kind, payload, epoch = item
                silent_on_miss = False
        except queue.Empty:
            if self._busy:
                self._poll_job = self.app.root.after(65, self._poll_detect)
            return
        self._busy = False
        if epoch != getattr(self.app.s, "profile_epoch", 0):
            return
        if kind == "err":
            if not silent_on_miss:
                self.status(f"맵 퀘스트 오버레이 오류 · {payload}")
                self.toast(f"[]] 맵 판별 오류: {payload}", bounds=self._bounds, color="#FF6068")
            return
        if kind == "msg":
            if not silent_on_miss:
                self.status(str(payload))
                self.toast(f"[]] {payload}", bounds=self._bounds, color="#FBBF24")
            return

        detected: DetectedInGameMap = payload
        self.session_nav.set_active_map(detected.map_id)
        if detected.player_arrow is not None:
            self.session_nav.set_player_position(
                detected.map_id,
                detected.player_arrow.nx,
                detected.player_arrow.ny,
                confidence=detected.player_arrow.confidence,
            )
        player_pos = self.session_nav.get_player_position(detected.map_id)
        s_obj = self.app.s
        pid_now = int(getattr(s_obj, "active_profile_id", 1))
        rev_fn = getattr(s_obj, "db_revision_token", None)
        rev_tok = str(rev_fn()) if callable(rev_fn) else str(getattr(s_obj, "_cache_version", 0))
        cache_key = (pid_now, rev_tok, detected.map_id)
        if self._resolved_cache_key == cache_key and self._resolved_cache_val is not None:
            pins, other_counts, bookmarks = self._resolved_cache_val
        else:
            pins, other_counts = resolve_map_quest_pins(s_obj, detected.map_id)
            bookmarks = list_permanent_bookmarks(s_obj, detected.map_id, session_nav=self.session_nav)
            self._resolved_cache_key = cache_key
            self._resolved_cache_val = (pins, other_counts, bookmarks)
        temp_bookmarks = self.session_nav.list_temp_bookmarks(detected.map_id)
        ox, oy, _bw, _bh = self._bounds
        mx, my, mw, mh = detected.map_rect
        map_screen_rect = (ox + mx, oy + my, mw, mh)
        self._map_id = detected.map_id
        self._map_screen_rect = map_screen_rect
        self._last_camera = detected.camera
        self._last_nav_rev = self.session_nav.revision
        self._last_hover_cursor_xy = None
        self._vp_tick = 0
        self._vp_busy = False
        self._vp_last_fp = ""
        self._vp_last_thumb = None
        self._vp_closed_streak = 0
        self._ocr_fallback_cooldown_until = 0.0
        self._notify_activated()
        self.reload_settings()

        if self.overlay is None:
            self.overlay = MapQuestOverlayWindow(self.app.root)
        # Latch live key states on open so a still-held 'M' from opening the map never auto-closes it!
        user = self.overlay.api
        if user is not None:
            self._dismiss_m_was_down = bool(user.GetAsyncKeyState(0x4D) & 0x8000)
            self._dismiss_esc_was_down = bool(user.GetAsyncKeyState(0x1B) & 0x8000)
            self._bm_key_was_down = False
            self._temp_key_was_down = _combo_is_down(user, self._temp_key_meta.get("combos", ()))
            self._del_key_was_down = _combo_is_down(user, self._del_key_meta.get("combos", ()))
            self._clear_temp_was_down = False
        else:
            self._dismiss_m_was_down = False
            self._dismiss_esc_was_down = False
            self._bm_key_was_down = False
            self._temp_key_was_down = False
            self._del_key_was_down = False
            self._clear_temp_was_down = False

        self.overlay.show_map_pins(
            detected.map_id,
            map_screen_rect,
            pins,
            other_counts,
            bookmarks=bookmarks,
            temp_bookmarks=temp_bookmarks,
            player_pos=player_pos,
            viewport=detected.viewport,
            bookmark_key_short=self._bm_key_meta["short"],
            temp_key_short=self._temp_key_meta["short"],
            del_key_short=self._del_key_meta["short"],
            auto_open=self._auto_open_enabled,
        )
        info = EXPEDITION_MAPS.get(detected.map_id)
        mname = info.name_ko if info else detected.map_id
        act_cnt = sum(1 for p in pins if p.is_active)
        pos_s = f"({player_pos.nx:.3f},{player_pos.ny:.3f})" if player_pos else "offscreen"
        _LOG.info(
            "Map quest overlay shown: map=%s rect=%s cam=%s vp=%s player=%s active=%d perm_bm=%d temp_bm=%d (%.1fms)",
            detected.map_id,
            detected.map_rect,
            f"({detected.camera.tx:.1f},{detected.camera.ty:.1f},S={detected.camera.sx:.1f},sc={detected.camera.score:.3f})" if detected.camera else "-",
            detected.viewport,
            pos_s,
            act_cnt,
            len(bookmarks),
            len(temp_bookmarks),
            detected.elapsed_ms,
        )
        pos_ko = f" · 내 위치 감지됨" if detected.player_arrow is not None else ""
        self.status(
            f"맵 퀘스트 표시 중 [{mname}]{pos_ko} · 진행 {act_cnt}곳 · 영구 {len(bookmarks)} / 임시 {len(temp_bookmarks)}개 · "
            f"{self._temp_key_meta['short']} 임시핑 · {self._bm_key_meta['short']} 영구 · {self._del_key_meta['short']} 삭제"
        )
        self._schedule_hover_poll()

    def add_bookmark_at_cursor(self, cursor_xy: tuple[int, int]) -> bool:
        """Drop a permanent bookmark at the live cursor coordinate (2D camera zoom/pan aware)."""
        if not self.visible or self.overlay is None or not self._map_id:
            return False
        norm_xy = screen_to_norm_map(cursor_xy, self.overlay.viewport, self._map_screen_rect)
        if norm_xy is None:
            return False
        nx, ny = norm_xy
        ppos = self.session_nav.get_player_position(self._map_id)
        origin = (ppos.nx, ppos.ny) if ppos is not None else (0.5, 0.5)
        b_ko, b_deg = cardinal_bearing_from(origin, (nx, ny))
        existing = list_permanent_bookmarks(self.app.s, self._map_id)
        label = f"북마크 #{len(existing) + 1} ({b_ko})"
        key_short = self._bm_key_meta.get("short", "Alt+B")
        bm = save_permanent_bookmark(
            self.app.s,
            map_id=self._map_id,
            nx=nx,
            ny=ny,
            label=label,
            category="bookmark",
            memo=f"인게임 지도에서 {key_short} 키로 저장 ({b_ko} {b_deg}°)",
            shared=True,
        )
        updated = list_permanent_bookmarks(self.app.s, self._map_id, session_nav=self.session_nav)
        self._resolved_cache_key = None
        self.overlay.update_viewport(self.overlay.viewport, bookmarks=updated)
        msg = f"[{key_short}] 영구 북마크 저장: {bm.label} ({nx:.2f}, {ny:.2f}) · 상단 방향 HUD 연동"
        self.status(msg)
        self.toast(msg, bounds=self._bounds, color=bm.color_hex, duration_ms=2200)
        return True

    def toggle_temp_bookmark_at_cursor(self, cursor_xy: tuple[int, int]) -> bool:
        """Add a session-only temporary raid bookmark at cursor (or toggle-remove if hovering an existing temp pin)."""
        if not self.visible or self.overlay is None or not self._map_id:
            return False
        near = self.overlay.find_bookmark_near(cursor_xy, radius_px=24)
        key_short = self._temp_key_meta.get("short", "휠클릭/Alt+T")
        if near is not None and near[0] == "temp":
            shown_temps = list(getattr(self.overlay, "_temp_bookmarks", None) or ())
            if not shown_temps:
                shown_temps = self.session_nav.list_temp_bookmarks(self._map_id)
            if 0 <= near[1] < len(shown_temps):
                target_tbm = shown_temps[near[1]]
                removed = self.session_nav.delete_temp_bookmark(target_tbm.temp_id, map_id=self._map_id)
                self._last_nav_rev = self.session_nav.revision
                self.overlay.update_viewport(
                    self.overlay.viewport,
                    temp_bookmarks=self.session_nav.list_temp_bookmarks(self._map_id),
                )
                if removed:
                    msg = f"[{key_short}] 임시 북마크 해제: {target_tbm.label}"
                    self.status(msg)
                    self.toast(msg, bounds=self._bounds, color="#FBBF24", duration_ms=1800)
                return True

        norm_xy = screen_to_norm_map(cursor_xy, self.overlay.viewport, self._map_screen_rect)
        if norm_xy is None:
            return False
        nx, ny = norm_xy
        tbm = self.session_nav.add_temp_bookmark(
            map_id=self._map_id,
            nx=nx,
            ny=ny,
            memo=f"이번 세션 임시 북마크 ({key_short})",
        )
        self._last_nav_rev = self.session_nav.revision
        self.overlay.update_viewport(
            self.overlay.viewport,
            temp_bookmarks=self.session_nav.list_temp_bookmarks(self._map_id),
        )
        msg = f"[{key_short}] 임시 북마크 추가: {tbm.label} · 상단 방향 HUD 표시"
        self.status(msg)
        self.toast(msg, bounds=self._bounds, color=tbm.color_hex, duration_ms=2200)
        return True

    def delete_hovered_bookmark(self, cursor_xy: tuple[int, int]) -> bool:
        """Delete whichever temporary or permanent bookmark is hovered under ``cursor_xy``."""
        if not self.visible or self.overlay is None or not self._map_id:
            return False
        self.overlay.update_hover_point(cursor_xy)
        target = self.overlay.hovered_bookmark_target() or self.overlay.find_bookmark_near(cursor_xy, radius_px=28)
        del_short = self._del_key_meta.get("short", "Del/Alt+X")
        if target is None:
            msg = f"[{del_short}] 삭제할 영구/임시 북마크 핀 위에 마우스를 올린 뒤 누르세요."
            self.status(msg)
            self.toast(msg, bounds=self._bounds, color="#FBBF24", duration_ms=2000)
            return False

        kind, idx = target
        if kind == "temp":
            disp_temps = getattr(self.overlay, "_temp_bookmarks", None)
            tbm = (
                disp_temps[idx]
                if (disp_temps is not None and 0 <= idx < len(disp_temps))
                else None
            )
            if tbm is None:
                cur_temps = self.session_nav.list_temp_bookmarks(self._map_id)
                if 0 <= idx < len(cur_temps):
                    tbm = cur_temps[idx]
            if tbm is not None:
                removed = self.session_nav.delete_temp_bookmark(tbm.temp_id, map_id=self._map_id)
                self._last_nav_rev = self.session_nav.revision
                self.overlay.update_viewport(
                    self.overlay.viewport,
                    temp_bookmarks=self.session_nav.list_temp_bookmarks(self._map_id),
                )
                if removed is not None:
                    msg = f"[{del_short}] 임시 북마크 삭제됨: {tbm.label}"
                    self.status(msg)
                    self.toast(msg, bounds=self._bounds, color="#FB7185", duration_ms=2000)
                    return True
            return False

        disp_bms = getattr(self.overlay, "_bookmarks", None)
        bm = (
            disp_bms[idx]
            if (disp_bms is not None and 0 <= idx < len(disp_bms))
            else None
        )
        if bm is None:
            cur_bms = list_permanent_bookmarks(self.app.s, self._map_id, session_nav=self.session_nav)
            if 0 <= idx < len(cur_bms):
                bm = cur_bms[idx]
        if bm is not None:
            deleted = delete_permanent_bookmark(self.app.s, bm.bookmark_id)
            self._resolved_cache_key = None
            updated = list_permanent_bookmarks(self.app.s, self._map_id, session_nav=self.session_nav)
            self.overlay.update_viewport(self.overlay.viewport, bookmarks=updated)
            if deleted:
                msg = f"[{del_short}] 영구 북마크 삭제됨: {bm.label}"
                self.status(msg)
                self.toast(msg, bounds=self._bounds, color="#FF6068", duration_ms=2200)
                return True
        return False

    def clear_temp_bookmarks_on_current_map(self) -> int:
        if not self._map_id:
            return 0
        removed = self.session_nav.clear_temp_bookmarks(self._map_id)
        self._last_nav_rev = self.session_nav.revision
        if self.visible and self.overlay is not None:
            self.overlay.update_viewport(self.overlay.viewport, temp_bookmarks=[])
        msg = f"[Alt+Shift+X] 현재 지도 임시 북마크 {removed}개를 모두 지웠습니다." if removed else "지울 임시 북마크가 없습니다."
        self.status(msg)
        self.toast(msg, bounds=self._bounds, color="#FB7185" if removed else "#FBBF24", duration_ms=2000)
        return removed

    def refresh_temp_route_now(self) -> None:
        if self.visible and self.overlay is not None and self._map_id:
            self._last_nav_rev = self.session_nav.revision
            self.overlay.update_viewport(
                self.overlay.viewport,
                temp_bookmarks=self.session_nav.list_temp_bookmarks(self._map_id),
            )

    def _ensure_vp_worker_thread(self) -> None:
        if self._destroyed:
            return
        if self._vp_worker_thread is not None and self._vp_worker_thread.is_alive():
            return
        self._vp_worker_thread = threading.Thread(
            target=self._vp_worker_loop, daemon=True, name="MapViewportTrackWorker"
        )
        self._vp_worker_thread.start()

    def _vp_worker_loop(self) -> None:
        while not self._destroyed:
            job = self._vp_work_queue.get()
            if job is None or self._destroyed:
                return
            (
                patch_screen_rect,
                hwnd,
                prev_fp,
                prev_thumb,
                prev_cam,
                ref_g,
                bw,
                bh,
                pcx,
                pcy,
                aspect,
                map_id,
                epoch,
                score_thresh,
                cap_fn,
                ocr_fb_fn,
                need_player_arrow,
                ox,
                oy,
            ) = job
            try:
                patch = cap_fn(patch_screen_rect, expected_hwnd=hwnd, require_foreground=True)
                if patch is None:
                    self._vp_queue.put(("skip", None, prev_fp, epoch, None))
                    continue
                thumb = frame_thumbnail_u8(patch, size=(48, 48))
                if is_thumbnail_visually_same(thumb, prev_thumb, max_mean_diff=2.2, max_p98_diff=14.0):
                    self._vp_queue.put(("skip_thumb", thumb, prev_fp, epoch, None))
                    continue
                fp = frame_fingerprint(patch)
                if fp and fp == prev_fp:
                    self._vp_queue.put(("skip_thumb", thumb, fp, epoch, None))
                    continue
                if _parchment_occupancy_ratio(patch) < 0.28:
                    self._vp_queue.put(("closed_cand", thumb, fp, epoch, None))
                    continue
                cam = estimate_map_camera(
                    patch,
                    ref_g,
                    frame_size=(bw, bh),
                    patch_center_xy=(pcx, pcy),
                    ref_aspect=aspect,
                    prev_camera=prev_cam,
                )
                arrow = None
                full_bgr = None
                if cam is None or cam.score < score_thresh:
                    now_m = time.monotonic()
                    if now_m >= self._ocr_fallback_cooldown_until:
                        self._ocr_fallback_cooldown_until = now_m + self._ocr_fallback_cooldown_sec
                        full_bgr = cap_fn((ox, oy, bw, bh), expected_hwnd=hwnd, require_foreground=True)
                        if full_bgr is not None:
                            ocr_cam = ocr_fb_fn(full_bgr, map_id, ref_aspect=aspect)
                            if ocr_cam is not None:
                                _LOG.info(
                                    "Map viewport recovered via OCR landmarks: map=%s S=%.1f (fft_score=%.3f)",
                                    map_id,
                                    ocr_cam.sx,
                                    cam.score if cam is not None else 0.0,
                                )
                                cam = ocr_cam
                if cam is not None and need_player_arrow and full_bgr is not None and full_bgr.shape[:2] == (bh, bw):
                    arrow = detect_player_arrow_on_map(full_bgr, cam.to_viewport(bw, bh), (0, 0, bw, bh))
                self._vp_queue.put(("cam", (cam, thumb), fp, epoch, arrow))
            except Exception:
                self._vp_queue.put(("skip", None, prev_fp, epoch, None))

    def _submit_viewport_refresh(self) -> None:
        if self._vp_busy or not self.visible or not self._map_id:
            return
        ref_g = _load_ref_map_gray(self._map_id)
        if ref_g is None:
            return
        ox, oy, bw, bh = self._bounds
        if bw < 200 or bh < 200:
            return
        # Compact 320x320 center patch halves GDI BitBlt readback bandwidth while feeding 144x144 FFT cleanly
        ps = min(320, max(160, int(round(min(bw, bh) * 0.34))))
        px0 = (bw - ps) // 2
        py0 = (bh - ps) // 2
        patch_screen_rect = (ox + px0, oy + py0, ps, ps)
        pcx = px0 + ps * 0.5
        pcy = py0 + ps * 0.5
        hwnd = self._target_hwnd
        prev_fp = self._vp_last_fp
        prev_thumb = getattr(self, "_vp_last_thumb", None)
        prev_cam = self._last_camera
        aspect = _get_ref_map_aspect(self._map_id)
        map_id = self._map_id
        epoch = self._epoch
        score_thresh = self._ocr_fallback_score_threshold
        cap_fn = self._capture_region_fn
        ocr_fb_fn = self._ocr_fallback_fn
        need_player_arrow = self.session_nav.get_player_position(map_id) is None
        self._vp_busy = True
        self._ensure_vp_worker_thread()
        self._vp_work_queue.put(
            (
                patch_screen_rect,
                hwnd,
                prev_fp,
                prev_thumb,
                prev_cam,
                ref_g,
                bw,
                bh,
                pcx,
                pcy,
                aspect,
                map_id,
                epoch,
                score_thresh,
                cap_fn,
                ocr_fb_fn,
                need_player_arrow,
                ox,
                oy,
            )
        )

    def _drain_viewport_queue(self) -> None:
        try:
            item = self._vp_queue.get_nowait()
            if len(item) == 5:
                kind, payload, fp, epoch, arrow = item
            else:
                kind, payload, fp, epoch = item
                arrow = None
        except queue.Empty:
            return
        self._vp_busy = False
        if not self.visible or epoch != self._epoch or self.overlay is None:
            return
        self._vp_last_fp = fp
        if kind == "skip_thumb":
            self._vp_last_thumb = payload
            self._vp_closed_streak = 0
            return
        if kind in ("closed", "closed_cand"):
            if kind == "closed_cand":
                self._vp_closed_streak += 1
                if self._vp_closed_streak < 2:
                    # Wait 1 confirming tick so dark forest map zoom or 1-frame tear never blinks the map off!
                    self._vp_last_fp = ""
                    self._vp_last_thumb = None
                    return
            self._vp_closed_streak = 0
            self._suppressed_until_map_close = False
            self.hide("인게임 지도가 닫혀 맵 오버레이를 자동으로 숨겼습니다.")
            return
        self._vp_closed_streak = 0
        if isinstance(payload, tuple) and len(payload) == 2:
            cam_obj, thumb_new = payload
            self._vp_last_thumb = thumb_new
        else:
            cam_obj = payload
        ppos_new = None
        if isinstance(arrow, DetectedPlayerArrow) and self._map_id:
            ppos_new = self.session_nav.set_player_position(
                self._map_id, arrow.nx, arrow.ny, confidence=arrow.confidence
            )
            self._last_nav_rev = self.session_nav.revision
        if kind == "cam" and isinstance(cam_obj, MapCamera):
            self._last_camera = cam_obj
            if getattr(self, "_drag_anchor_xy", None) is not None:
                self._drag_anchor_xy = getattr(self, "_last_cursor_xy", None)
            ox, oy, bw, bh = self._bounds
            if self._map_screen_rect != (ox, oy, bw, bh):
                self._map_screen_rect = (ox, oy, bw, bh)
                self.overlay._screen_rect = (ox, oy, bw, bh)
            vp = cam_obj.to_viewport(bw, bh)
            self.overlay.update_viewport(vp, player_pos=ppos_new)
        elif ppos_new is not None:
            self.overlay.update_viewport(self.overlay.viewport, player_pos=ppos_new)
        elif getattr(self.overlay, "_drag_offset", (0, 0)) != (0, 0):
            self.overlay.reset_drag_translation()

    def _schedule_hover_poll(self) -> None:
        if self._hover_job is not None:
            try:
                self.app.root.after_cancel(self._hover_job)
            except tk.TclError:
                pass
            self._hover_job = None
        if not self.visible:
            return
        self._hover_job = self.app.root.after(45, self._tick_hover)

    def _tick_hover(self) -> None:
        self._hover_job = None
        if not self.visible or self.overlay is None or self.overlay.api is None:
            return
        if self._epoch != getattr(self.app.s, "profile_epoch", 0):
            self.hide()
            return
        user = self.overlay.api
        try:
            user.GetForegroundWindow.restype = wintypes.HWND
            fg = int(user.GetForegroundWindow() or 0)
            if self._target_hwnd and fg != self._target_hwnd:
                self.hide()
                return
            # Instant <30ms close when player presses M or Esc to close the in-game map!
            m_down = bool(user.GetAsyncKeyState(0x4D) & 0x8000)
            esc_down = bool(user.GetAsyncKeyState(0x1B) & 0x8000)
            if (m_down and not self._dismiss_m_was_down) or (esc_down and not self._dismiss_esc_was_down):
                self._dismiss_m_was_down = m_down
                self._dismiss_esc_was_down = esc_down
                self._suppressed_until_map_close = False
                key_lbl = "M" if m_down else "Esc"
                self.hide(f"인게임 지도 종료({key_lbl}) 감지 — 맵 오버레이를 즉시 숨겼습니다.")
                return
            self._dismiss_m_was_down = m_down
            self._dismiss_esc_was_down = esc_down

            # Sync external Web UI temporary bookmark edits live if changed
            cur_rev = self.session_nav.revision
            if cur_rev != self._last_nav_rev and self._map_id:
                self._last_nav_rev = cur_rev
                self.overlay.update_viewport(
                    self.overlay.viewport,
                    temp_bookmarks=self.session_nav.list_temp_bookmarks(self._map_id),
                    player_pos=self.session_nav.get_player_position(self._map_id),
                )

            dragging = bool((user.GetAsyncKeyState(0x01) & 0x8000) or (user.GetAsyncKeyState(0x02) & 0x8000))
            pt = wintypes.POINT()
            if user.GetCursorPos(ctypes.byref(pt)):
                cxy = (int(pt.x), int(pt.y))
                self._last_cursor_xy = cxy
                active_pan = False
                if dragging and any(self._map_screen_rect):
                    mx_r, my_r, mw_r, mh_r = self._map_screen_rect
                    if mx_r <= cxy[0] <= mx_r + mw_r and my_r <= cxy[1] <= my_r + mh_r:
                        anch = getattr(self, "_drag_anchor_xy", None)
                        if anch is None:
                            self._drag_anchor_xy = cxy
                        else:
                            dx_p = cxy[0] - anch[0]
                            dy_p = cxy[1] - anch[1]
                            if abs(dx_p) >= 2 or abs(dy_p) >= 2:
                                active_pan = True
                                self.overlay.translate_during_drag(dx_p, dy_p)
                elif not dragging and getattr(self, "_drag_anchor_xy", None) is not None:
                    self._drag_anchor_xy = None
                    self._vp_tick = 99

                if not active_pan:
                    hover_sig = (
                        cxy,
                        getattr(self.overlay, "_viewport", None),
                        len(getattr(self.overlay, "_pins", ()) or ()),
                        len(getattr(self.overlay, "_bookmarks", ()) or ()),
                        len(getattr(self.overlay, "_temp_bookmarks", ()) or ()),
                    )
                    if hover_sig != getattr(self, "_last_hover_sig", None):
                        self._last_hover_cursor_xy = cxy
                        self._last_hover_sig = hover_sig
                        self.overlay.update_hover_point(cxy)

                # 1. Permanent bookmark hotkey (default Alt+B)
                vk = int(self._bm_key_meta.get("vk", 0))
                mod_vk = int(self._bm_key_meta.get("mod_vk", 0))
                if vk > 0:
                    mod_ok = (mod_vk == 0) or bool(user.GetAsyncKeyState(mod_vk) & 0x8000)
                    key_down = mod_ok and bool(user.GetAsyncKeyState(vk) & 0x8000)
                    if key_down and not self._bm_key_was_down:
                        self.add_bookmark_at_cursor(cxy)
                    self._bm_key_was_down = key_down

                # 2. Temporary session bookmark hotkey (default Mouse Wheel Click or Alt+T)
                t_combos = tuple(self._temp_key_meta.get("combos", ()))
                if t_combos:
                    t_down = _combo_is_down(user, t_combos)
                    if t_down and not self._temp_key_was_down:
                        self.toggle_temp_bookmark_at_cursor(cxy)
                    self._temp_key_was_down = t_down

                # 3. Clear all temporary bookmarks chord (Alt + Shift + X) vs single hovered bookmark delete (Del / Alt+X)
                alt_down = bool(user.GetAsyncKeyState(0x12) & 0x8000)
                shift_down = bool(user.GetAsyncKeyState(0x10) & 0x8000)
                x_down = bool(user.GetAsyncKeyState(0x58) & 0x8000)
                clear_chord = alt_down and shift_down and x_down
                if clear_chord and not self._clear_temp_was_down:
                    self.clear_temp_bookmarks_on_current_map()
                    self._del_key_was_down = True
                self._clear_temp_was_down = clear_chord

                d_combos = tuple(self._del_key_meta.get("combos", ()))
                if d_combos and not clear_chord:
                    d_down = _combo_is_down(user, d_combos)
                    if d_down and not self._del_key_was_down:
                        self.delete_hovered_bookmark(cxy)
                    self._del_key_was_down = d_down

            self._drain_viewport_queue()
            self._vp_tick += 1
            vp_cadence = 2 if dragging else 10
            if self._vp_tick >= vp_cadence:
                self._vp_tick = 0
                self._submit_viewport_refresh()
        except Exception:
            pass
        self._schedule_hover_poll()

    def hide(self, reason: str | None = None) -> None:
        was_visible = self.visible
        self._busy = False
        self._m_open_grace_until = 0.0
        self._last_camera = None
        self._last_hover_cursor_xy = None
        self._vp_closed_streak = 0
        if was_visible:
            # Prevent auto-probe from catching HUNGER's fading parchment animation right after M/Esc close
            self._auto_reopen_cooldown_until = max(self._auto_reopen_cooldown_until, time.monotonic() + 0.90)
        if self._poll_job is not None:
            try:
                self.app.root.after_cancel(self._poll_job)
            except tk.TclError:
                pass
            self._poll_job = None
        if self._hover_job is not None:
            try:
                self.app.root.after_cancel(self._hover_job)
            except tk.TclError:
                pass
            self._hover_job = None
        if self.overlay:
            self.overlay.hide()
        if reason:
            self.status(reason)
        if self._auto_open_enabled and sys.platform == "win32" and self._auto_watch_job is None:
            self._schedule_auto_watch(220)

    def destroy(self) -> None:
        self._destroyed = True
        self._auto_open_enabled = False
        self._vp_work_queue.put(None)
        if self._auto_watch_job is not None:
            try:
                self.app.root.after_cancel(self._auto_watch_job)
            except Exception:
                pass
            self._auto_watch_job = None
        self.hide()
        if self.overlay:
            self.overlay.destroy()
            self.overlay = None
