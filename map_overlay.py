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
    DEFAULT_MAP_BOOKMARK_KEY,
    MAP_BOOKMARK_KEY_SETTING,
    PermanentMapBookmark,
    cardinal_bearing_from,
    list_permanent_bookmarks,
    map_bookmark_key_meta,
    save_permanent_bookmark,
)
from core.overlay_engine import enforce_clickthrough_hwnd
from core.paths import app_home_dir
from core.win32_window import find_visible_game_window, get_active_window_bounds
from hover_border import _MASK, _window_api, exclude_from_capture
from quest_auto_sync import capture_window_region_bgr_fast, frame_fingerprint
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
class DetectedInGameMap:
    map_id: str
    map_rect: tuple[int, int, int, int]   # Overlay rect in client coordinates (full window when camera-tracked)
    title_raw: str
    elapsed_ms: float
    viewport: tuple[float, float, float, float] = _FULL_VIEWPORT
    viewport_score: float = 0.0
    camera: MapCamera | None = None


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
    target = _find_ref_map_path(mid)
    if target is None:
        return None
    try:
        arr = cv2.imdecode(target.read_bytes(), cv2.IMREAD_COLOR)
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
    # Pre-shrink once to 144x144 so every scale probe takes < 1.2 ms!
    patch_base = cv2.resize(patch_gray, (144, 144), interpolation=cv2.INTER_AREA)
    ref_h, ref_w = ref_gray.shape[:2]
    aspect = max(0.75, min(1.35, float(ref_aspect or 1.0)))

    best_score = -1.0
    best_s = float(fh)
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

    min_s = max(float(ps_w) * 1.05, float(fh) * 0.84)
    max_s = float(fh) * 4.6

    # 1. Fast incremental sweep around previous camera scale (~12 probes -> ~20ms!)
    if prev_camera is not None and min_s <= prev_camera.sx <= max_s:
        s_prev = float(prev_camera.sx)
        for mult in (0.72, 0.80, 0.88, 0.94, 0.97, 1.00, 1.03, 1.06, 1.12, 1.20, 1.30, 1.42):
            cand = s_prev * mult
            if min_s <= cand <= max_s:
                _probe(cand)

    # 2. Full multi-scale sweep when cold-starting or when incremental score is weak (< 0.65)
    if best_score < 0.65:
        for mult in np.geomspace(min_s, max_s, 30):
            _probe(float(mult))

    # 3. Fine ±7% scale refinement around winning peak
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


def identify_map_visually(frame_or_parch_bgr: Any) -> tuple[str, MapCamera] | None:
    """Identify which expedition map is shown even when zoomed in past the top-left title banner."""
    if not HAS_CV2 or frame_or_parch_bgr is None:
        return None
    ranked: list[tuple[float, str, MapCamera]] = []
    for mid in _MAP_REF_FILES:
        ref_g = _load_ref_map_gray(mid)
        if ref_g is None:
            continue
        cam = estimate_map_camera(
            frame_or_parch_bgr,
            ref_g,
            ref_aspect=_get_ref_map_aspect(mid),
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


def _ocr_map_banner(banner_bgr) -> str:
    """Run one fast Windows OCR read on the top-left map title cartouche (English + Korean)."""
    from win_ocr import recognize

    if banner_bgr is None or banner_bgr.size == 0:
        return ""
    img = cv2.resize(banner_bgr, None, fx=2.0, fy=2.0, interpolation=cv2.INTER_CUBIC)
    border_val = tuple(int(v) for v in np.median(img[0], axis=0))
    img = cv2.copyMakeBorder(img, 12, 12, 16, 16, cv2.BORDER_CONSTANT, value=border_val)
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
) -> DetectedInGameMap | None:
    """Detect the in-game expedition map, identify map ID, and compute exact 2D similarity camera."""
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

    if is_square_1x:
        # Read top-left map title cartouche ('JACQUES BRIDGE', 'SARLAT FARM', 'SOMBRE FOREST')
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
        if ref_g is None and is_square_1x:
            # Auto-cache this live 1.0x map capture for future zoom/pan tracking!
            _cache_live_reference_map(map_id, bgr[my : my + mh, mx : mx + mw])
            ref_g = _load_ref_map_gray(map_id)
        if ref_g is not None:
            camera = estimate_map_camera(
                bgr,
                ref_g,
                frame_size=(fw, fh),
                ref_aspect=_get_ref_map_aspect(map_id),
            )
    else:
        # Already zoomed past title cartouche OR banner unreadable -> identify visually across all 3 maps!
        vis = identify_map_visually(bgr)
        if vis is not None:
            map_id, camera = vis
            title_raw = title_raw or f"visual:{map_id}"
        else:
            # Last fallback: try reading full-screen OCR landmarks if a single map has >= 2 hits
            if ocr_fn is None:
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

    elapsed = round((time.perf_counter() - t0) * 1000.0, 2)
    return DetectedInGameMap(
        map_id=map_id,
        map_rect=overlay_rect,
        title_raw=title_raw,
        elapsed_ms=elapsed,
        viewport=viewport,
        viewport_score=vp_score,
        camera=camera,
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


class MapQuestOverlayWindow:
    """Click-through transparent full-window map pin overlay with zoomed tactical hover inset."""

    def __init__(self, root: tk.Misc):
        self.root = root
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
        self._pin_coords: list[tuple[int, int]] = []
        self._raw_pin_coords: list[tuple[int, int]] = []
        self._pin_onscreen: list[bool] = []
        self._bm_coords: list[tuple[int, int]] = []
        self._bm_onscreen: list[bool] = []
        self._other_counts: dict[str, int] = {}
        self._bm_key_short: str = "Alt+B"
        self._hovered_idx: int | None = None
        self._hovered_bm_idx: int | None = None
        self._hover_photo: Any = None
        self._preview_cache: dict[tuple[str, str, float, float], Any] = {}
        if sys.platform == "win32":
            self.api = _window_api()
            self.api.GetCursorPos.argtypes = [ctypes.POINTER(wintypes.POINT)]
            self.api.GetCursorPos.restype = wintypes.BOOL
            self.api.GetAsyncKeyState.argtypes = [ctypes.c_int]
            self.api.GetAsyncKeyState.restype = ctypes.c_short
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

    def show_map_pins(
        self,
        map_id: str,
        map_screen_rect: tuple[int, int, int, int],
        pins: list[ResolvedMapPin],
        other_counts: dict[str, int],
        *,
        bookmarks: list[PermanentMapBookmark] | None = None,
        viewport: tuple[float, float, float, float] = _FULL_VIEWPORT,
        bookmark_key_short: str = "Alt+B",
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
        self._other_counts = dict(other_counts)
        self._bm_key_short = str(bookmark_key_short or "Alt+B")
        self._hovered_idx = None
        self._hovered_bm_idx = None
        self._hover_photo = None
        self._recompute_projected_coords()
        self._redraw()

    def update_viewport(
        self,
        viewport: tuple[float, float, float, float],
        *,
        bookmarks: list[PermanentMapBookmark] | None = None,
    ) -> None:
        """Dynamically re-project pins and permanent bookmarks when the player zooms or pans."""
        changed = False
        if bookmarks is not None:
            self._bookmarks = list(bookmarks)
            changed = True
        if any(abs(a - b) > 0.0025 for a, b in zip(viewport, self._viewport)):
            self._viewport = viewport
            changed = True
        if changed and self._visible:
            self._recompute_projected_coords()
            self._redraw()

    def update_hover_point(self, cursor_xy: tuple[int, int]) -> int | None:
        """Update hovered pin or bookmark index; redraws ONLY when hovered target changes."""
        if not self._visible:
            return None
        cx, cy = cursor_xy
        best_idx: int | None = None
        best_d2 = 26 * 26
        for idx, (px, py) in enumerate(self._pin_coords):
            d2 = (cx - px) ** 2 + (cy - py) ** 2
            if d2 <= best_d2:
                best_d2 = d2
                best_idx = idx
        best_bm: int | None = None
        if best_idx is None:
            bm_d2 = 24 * 24
            for bidx, (bx, by) in enumerate(self._bm_coords):
                d2 = (cx - bx) ** 2 + (cy - by) ** 2
                if d2 <= bm_d2:
                    bm_d2 = d2
                    best_bm = bidx
        if best_idx != self._hovered_idx or best_bm != self._hovered_bm_idx:
            self._hovered_idx = best_idx
            self._hovered_bm_idx = best_bm
            self._redraw()
        return best_idx

    @staticmethod
    def _edge_arrow(nx: float, ny: float, vp: tuple[float, float, float, float]) -> str:
        vx0, vy0, vw, vh = vp
        cx, cy = vx0 + vw * 0.5, vy0 + vh * 0.5
        dx, dy = nx - cx, ny - cy
        if abs(dx) > abs(dy):
            return "▶" if dx > 0 else "◀"
        return "▼" if dy > 0 else "▲"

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

    def _redraw(self) -> None:
        mx, my, mw, mh = self._screen_rect
        canvas = self.canvas
        canvas.delete("all")
        self._hover_photo = None
        # Synchronize Tk Toplevel geometry to physical screen rect to guarantee 0px canvas offset!
        self.win.geometry(f"{mw}x{mh}+{mx}+{my}")
        canvas.configure(width=mw, height=mh)
        self.win.update_idletasks()

        # 1. Crisp map boundary frame projected from true [0..1, 0..1] map corners
        vx0, vy0, vw, vh = self._viewport
        fx0 = max(1, min(mw - 2, int(round((0.0 - vx0) / max(0.05, vw) * mw))))
        fy0 = max(1, min(mh - 2, int(round((0.0 - vy0) / max(0.05, vh) * mh))))
        fx1 = max(2, min(mw - 2, int(round((1.0 - vx0) / max(0.05, vw) * mw))))
        fy1 = max(2, min(mh - 2, int(round((1.0 - vy0) / max(0.05, vh) * mh))))
        if fx1 - fx0 >= 80 and fy1 - fy0 >= 80:
            canvas.create_rectangle(fx0, fy0, fx1, fy1, outline="#53F291", width=2, tags="frame")

        # Top-right header status pill (zoom indicator based on map height ratio!)
        info = EXPEDITION_MAPS.get(self._map_id)
        map_title = info.name_ko if info else self._map_id
        zoom = 1.0 / max(0.1, float(vh))
        zoom_tag = f" · {zoom:.1f}×" if zoom >= 1.08 else ""
        active_cnt = sum(1 for p in self._pins if p.is_active)
        bm_tag = f" · 북마크 {len(self._bookmarks)}" if self._bookmarks else ""
        bm_hint = f" · {self._bm_key_short} 북마크" if self._bm_key_short and self._bm_key_short != "OFF" else ""
        if active_cnt > 0:
            hdr_text = f"[{map_title}{zoom_tag}] 진행 {active_cnt}곳{bm_tag}{bm_hint} · M/]/Esc 닫기"
            hdr_color = "#53F291"
        else:
            hdr_text = f"[{map_title}{zoom_tag}] 참고 {len(self._pins)}곳{bm_tag}{bm_hint} · M/]/Esc 닫기"
            hdr_color = "#FBBF24"
        if self._other_counts:
            others = ", ".join(
                f"{EXPEDITION_MAPS[k].name_ko} {v}" for k, v in self._other_counts.items() if k in EXPEDITION_MAPS
            )
            if others:
                hdr_text += f"  |  다른 맵: {others}"

        hdr_right = min(mw - 18, max(360, fx1 - 14))
        hdr_y = max(22, fy0 + 22)
        tid = canvas.create_text(
            hdr_right, hdr_y, text=hdr_text, anchor="e", fill="#F4F9FB",
            font=("맑은 고딕", -12, "bold"), tags="hdr",
        )
        hb = canvas.bbox(tid) or (hdr_right - 380, hdr_y - 10, hdr_right, hdr_y + 10)
        canvas.create_rectangle(
            hb[0] - 12, hb[1] - 5, hb[2] + 10, hb[3] + 5,
            fill="#111E24", outline=hdr_color, width=1, tags="hdr_bg",
        )
        canvas.tag_raise(tid)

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
                    outline="#FFFFFF", width=2, tags="bookmark",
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

        # 3. Draw all quest pins (exact spot crosshair + badge + de-clutter tether)
        for idx, (pin, (spx, spy), (rpx, rpy), on_scr) in enumerate(
            zip(self._pins, self._pin_coords, getattr(self, "_raw_pin_coords", self._pin_coords), self._pin_onscreen)
        ):
            rx = spx - mx
            ry = spy - my
            tx = rpx - mx
            ty = rpy - my
            is_hov = (idx == self._hovered_idx)
            color = "#FBBF24" if pin.precision == "user_bookmark" else ("#53F291" if pin.is_active else "#53B4FF")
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
                    outline="#FFFFFF", width=2, tags="pin",
                )
            canvas.create_oval(
                rx - rad, ry - rad, rx + rad, ry + rad,
                fill="#111E24", outline=color, width=2, tags="pin",
            )
            canvas.create_text(
                rx, ry, text=str(idx + 1), fill=color,
                font=("맑은 고딕", -11, "bold"), tags="pin",
            )
            short_lbl = pin.title_ko[:16]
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

        # 4. Draw rich hover detail card (WITH 4x magnified tactical reference thumbnail!)
        if self._hovered_idx is not None and 0 <= self._hovered_idx < len(self._pins):
            self._draw_detail_card(canvas, self._hovered_idx, mw, mh, mx, my)
        elif self._hovered_bm_idx is not None and 0 <= self._hovered_bm_idx < len(self._bookmarks):
            self._draw_bookmark_card(canvas, self._hovered_bm_idx, mw, mh, mx, my)

        user = self.api
        hwnd = user.GetAncestor(self.win.winfo_id(), 2)
        if not hwnd:
            raise ctypes.WinError(ctypes.get_last_error())
        if not enforce_clickthrough_hwnd(hwnd):
            self.hide()
            raise RuntimeError("클릭 통과 스타일을 적용할 수 없어 맵 퀘스트 오버레이를 숨겼습니다.")
        if not user.SetWindowPos(hwnd, -1, mx, my, mw, mh, 0x10 | 0x40):
            raise ctypes.WinError(ctypes.get_last_error())
        self._visible = True

    def _draw_bookmark_card(self, canvas: tk.Canvas, bidx: int, mw: int, mh: int, mx: int, my: int) -> None:
        bm = self._bookmarks[bidx]
        sbx, sby = self._bm_coords[bidx]
        rx, ry = sbx - mx, sby - my
        accent = bm.color_hex or "#38BDF8"
        scope_ko = "계정 공용 영구 북마크" if bm.shared else "현재 캐릭터 북마크"

        card_w = min(360, max(260, mw - 40))
        pad = 12
        wrap = card_w - pad * 2 - 4
        lines_spec: list[tuple[str, tuple, str]] = [
            (f"{bm.symbol} {bm.label}", ("맑은 고딕", -13, "bold"), "#FFFFFF"),
            (f"{bm.category_label}  ·  {bm.bearing_ko} ({bm.bearing_deg}°)  ·  {scope_ko}", ("맑은 고딕", -11, "bold"), accent),
        ]
        if bm.memo:
            lines_spec.append((bm.memo, ("맑은 고딕", -11), "#E6F0F3"))
        lines_spec.append((f"좌표 ({bm.nx:.3f}, {bm.ny:.3f}) · 웹 [퀘스트 & 지도]에서 편집/삭제 가능", ("맑은 고딕", -10), "#8FA5AD"))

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
            (f"지점: {pin.landmark_ko}" + (f" ({pin.landmark_en})" if pin.landmark_en else ""), ("맑은 고딕", -11, "bold"), "#7DD3FC"),
            (pin.summary_ko, ("맑은 고딕", -11), "#E6F0F3"),
        ]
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
        self._hovered_idx = None
        self._hovered_bm_idx = None
        self._hover_photo = None
        try:
            self.win.withdraw()
        except tk.TclError:
            pass

    def destroy(self) -> None:
        self.hide()
        self._preview_cache.clear()
        try:
            self.win.destroy()
        except tk.TclError:
            pass


class MapQuestOverlayController:
    """On-demand `]` key controller coordinating 2D camera tracking & 40ms hover/dismiss polling."""

    def __init__(
        self,
        app,
        status: Callable[[str], None],
        toast: Callable[..., None],
    ):
        self.app = app
        self.status = status
        self.toast = toast
        self.overlay: MapQuestOverlayWindow | None = None
        self._busy = False
        self._queue: queue.SimpleQueue = queue.SimpleQueue()
        self._poll_job: str | None = None
        self._hover_job: str | None = None
        self._target_hwnd: int = 0
        self._bounds: tuple[int, int, int, int] = (0, 0, 0, 0)
        self._epoch: int = -1
        self._map_id: str = ""
        self._map_screen_rect: tuple[int, int, int, int] = (0, 0, 0, 0)
        self._last_camera: MapCamera | None = None
        self._vp_tick: int = 0
        self._vp_busy: bool = False
        self._vp_last_fp: str = ""
        self._vp_queue: queue.SimpleQueue = queue.SimpleQueue()
        self._bm_key_was_down: bool = False
        self._dismiss_m_was_down: bool = False
        self._dismiss_esc_was_down: bool = False
        self._bm_key_meta: dict[str, Any] = map_bookmark_key_meta(DEFAULT_MAP_BOOKMARK_KEY)
        self._ocr_fallback_score_threshold: float = 0.52
        self._ocr_fallback_cooldown_sec: float = 1.2
        self._ocr_fallback_cooldown_until: float = 0.0
        self._ocr_fallback_fn: Callable[..., MapCamera | None] = _ocr_landmark_camera_from_bgr
        self._capture_region_fn: Callable[..., Any] = capture_window_region_bgr_fast

    @property
    def visible(self) -> bool:
        return bool(self.overlay and self.overlay.visible)

    def toggle(self, *, target=None, allow_visible: bool = False) -> None:
        if self.visible:
            self.hide("맵 퀘스트 오버레이를 숨겼습니다 (] 키로 다시 표시).")
            return
        if self._busy or not HAS_CV2 or sys.platform != "win32":
            return
        self._busy = True
        epoch = getattr(self.app.s, "profile_epoch", 0)
        self._epoch = epoch
        win_info = get_active_window_bounds(target)
        require_fg = True
        if win_info is None and allow_visible:
            vis = find_visible_game_window(target)
            if vis is not None and not vis[2]:
                win_info = (vis[0], vis[1])
                require_fg = False
        if win_info is None:
            self._busy = False
            msg = "HUNGER 창에서 인게임 지도를 연 뒤 ] 키를 누르세요."
            self.status(msg)
            self.toast(f"[]] {msg}", color="#FBBF24")
            return
        hwnd, bounds = win_info
        self._target_hwnd = hwnd
        self._bounds = bounds
        self.status("인게임 지도 카메라·맵 종류를 판별하는 중...")
        self.toast("[]] 인게임 지도 퀘스트 위치 탐색 중...", bounds=bounds, color="#53B4FF", duration_ms=1800)

        def worker():
            try:
                bgr = capture_window_region_bgr_fast(bounds, expected_hwnd=hwnd, require_foreground=require_fg)
                if bgr is None:
                    self._queue.put(("msg", "캡처 중 게임 창 상태가 바뀌어 중단했습니다.", epoch))
                    return
                detected = detect_ingame_map(bgr)
                if detected is None:
                    self._queue.put(
                        ("msg", "현재 화면에서 원정 지도를 찾지 못했습니다. 지도를 켠 상태에서 ] 키를 누르세요.", epoch)
                    )
                    return
                self._queue.put(("ok", detected, epoch))
            except Exception as exc:
                _LOG.exception("Map overlay detection worker failed")
                self._queue.put(("err", exc, epoch))

        threading.Thread(target=worker, daemon=True, name="MapOverlayDetectWorker").start()
        self._poll_job = self.app.root.after(80, self._poll_detect)

    def _poll_detect(self) -> None:
        self._poll_job = None
        try:
            kind, payload, epoch = self._queue.get_nowait()
        except queue.Empty:
            if self._busy:
                self._poll_job = self.app.root.after(80, self._poll_detect)
            return
        self._busy = False
        if epoch != getattr(self.app.s, "profile_epoch", 0):
            return
        if kind == "err":
            self.status(f"맵 퀘스트 오버레이 오류 · {payload}")
            self.toast(f"[]] 맵 판별 오류: {payload}", bounds=self._bounds, color="#FF6068")
            return
        if kind == "msg":
            self.status(str(payload))
            self.toast(f"[]] {payload}", bounds=self._bounds, color="#FBBF24")
            return

        detected: DetectedInGameMap = payload
        pins, other_counts = resolve_map_quest_pins(self.app.s, detected.map_id)
        bookmarks = list_permanent_bookmarks(self.app.s, detected.map_id)
        ox, oy, _bw, _bh = self._bounds
        mx, my, mw, mh = detected.map_rect
        map_screen_rect = (ox + mx, oy + my, mw, mh)
        self._map_id = detected.map_id
        self._map_screen_rect = map_screen_rect
        self._last_camera = detected.camera
        self._vp_tick = 0
        self._vp_busy = False
        self._vp_last_fp = ""
        self._ocr_fallback_cooldown_until = 0.0
        self._bm_key_was_down = False
        self._dismiss_m_was_down = False
        self._dismiss_esc_was_down = False
        raw_bmk = self.app.s.get(MAP_BOOKMARK_KEY_SETTING, DEFAULT_MAP_BOOKMARK_KEY) if hasattr(self.app, "s") else DEFAULT_MAP_BOOKMARK_KEY
        self._bm_key_meta = map_bookmark_key_meta(raw_bmk)

        if self.overlay is None:
            self.overlay = MapQuestOverlayWindow(self.app.root)
        self.overlay.show_map_pins(
            detected.map_id,
            map_screen_rect,
            pins,
            other_counts,
            bookmarks=bookmarks,
            viewport=detected.viewport,
            bookmark_key_short=self._bm_key_meta["short"],
        )
        info = EXPEDITION_MAPS.get(detected.map_id)
        mname = info.name_ko if info else detected.map_id
        act_cnt = sum(1 for p in pins if p.is_active)
        _LOG.info(
            "Map quest overlay shown: map=%s rect=%s cam=%s vp=%s active_pins=%d total_pins=%d bookmarks=%d (%.1fms)",
            detected.map_id,
            detected.map_rect,
            f"({detected.camera.tx:.1f},{detected.camera.ty:.1f},S={detected.camera.sx:.1f},sc={detected.camera.score:.3f})" if detected.camera else "-",
            detected.viewport,
            act_cnt,
            len(pins),
            len(bookmarks),
            detected.elapsed_ms,
        )
        bmk_short = self._bm_key_meta["short"]
        bmk_status = f" · {bmk_short} 커서 북마크" if bmk_short != "OFF" else ""
        self.status(
            f"맵 퀘스트 표시 중 [{mname}] · 진행 {act_cnt}곳 · 영구 북마크 {len(bookmarks)}개 · "
            f"확대/이동 실시간 추적{bmk_status} · M/]/Esc 즉시 숨김"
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
        b_ko, b_deg = cardinal_bearing_from((0.5, 0.5), (nx, ny))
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
        updated = list_permanent_bookmarks(self.app.s, self._map_id)
        self.overlay.update_viewport(self.overlay.viewport, bookmarks=updated)
        msg = f"[{key_short}] 영구 북마크 저장: {bm.label} ({nx:.2f}, {ny:.2f}) · 웹 지도에서 이름/분류 변경 가능"
        self.status(msg)
        self.toast(msg, bounds=self._bounds, color=bm.color_hex, duration_ms=2400)
        return True

    def _submit_viewport_refresh(self) -> None:
        if self._vp_busy or not self.visible or not self._map_id:
            return
        ref_g = _load_ref_map_gray(self._map_id)
        if ref_g is None:
            return
        ox, oy, bw, bh = self._bounds
        if bw < 200 or bh < 200:
            return
        # Capture ONLY the clean center 480x480 parchment patch (~2ms GDI SRCCOPY, 4x faster than full screen!)
        ps = min(480, max(160, int(round(min(bw, bh) * 0.46))))
        px0 = (bw - ps) // 2
        py0 = (bh - ps) // 2
        patch_screen_rect = (ox + px0, oy + py0, ps, ps)
        pcx = px0 + ps * 0.5
        pcy = py0 + ps * 0.5
        hwnd = self._target_hwnd
        prev_fp = self._vp_last_fp
        prev_cam = self._last_camera
        aspect = _get_ref_map_aspect(self._map_id)
        map_id = self._map_id
        epoch = self._epoch
        score_thresh = self._ocr_fallback_score_threshold
        cap_fn = self._capture_region_fn
        ocr_fb_fn = self._ocr_fallback_fn
        self._vp_busy = True

        def worker():
            try:
                patch = cap_fn(patch_screen_rect, expected_hwnd=hwnd, require_foreground=True)
                if patch is None:
                    self._vp_queue.put(("skip", None, prev_fp, epoch))
                    return
                fp = frame_fingerprint(patch)
                if fp and fp == prev_fp:
                    self._vp_queue.put(("skip", None, fp, epoch))
                    return
                if _parchment_occupancy_ratio(patch) < 0.34:
                    self._vp_queue.put(("closed", None, fp, epoch))
                    return
                cam = estimate_map_camera(
                    patch,
                    ref_g,
                    frame_size=(bw, bh),
                    patch_center_xy=(pcx, pcy),
                    ref_aspect=aspect,
                    prev_camera=prev_cam,
                )
                # Deep-zoom / low-confidence automatic OCR landmark anchor recovery (cooldown-gated)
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
                self._vp_queue.put(("cam", cam, fp, epoch))
            except Exception:
                self._vp_queue.put(("skip", None, prev_fp, epoch))

        threading.Thread(target=worker, daemon=True, name="MapViewportTrackWorker").start()

    def _drain_viewport_queue(self) -> None:
        try:
            kind, payload, fp, epoch = self._vp_queue.get_nowait()
        except queue.Empty:
            return
        self._vp_busy = False
        if not self.visible or epoch != self._epoch or self.overlay is None:
            return
        self._vp_last_fp = fp
        if kind == "closed":
            self.hide("인게임 지도가 닫혀 맵 오버레이를 자동으로 숨겼습니다.")
            return
        if kind == "cam" and isinstance(payload, MapCamera):
            self._last_camera = payload
            ox, oy, bw, bh = self._bounds
            # Ensure overlay covers full game window whenever camera is active
            if self._map_screen_rect != (ox, oy, bw, bh):
                self._map_screen_rect = (ox, oy, bw, bh)
                self.overlay._screen_rect = (ox, oy, bw, bh)
            vp = payload.to_viewport(bw, bh)
            self.overlay.update_viewport(vp)

    def _schedule_hover_poll(self) -> None:
        if self._hover_job is not None:
            try:
                self.app.root.after_cancel(self._hover_job)
            except tk.TclError:
                pass
            self._hover_job = None
        if not self.visible:
            return
        self._hover_job = self.app.root.after(40, self._tick_hover)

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
                key_lbl = "M" if m_down else "Esc"
                self.hide(f"인게임 지도 종료({key_lbl}) 감지 — 맵 오버레이를 즉시 숨겼습니다.")
                return
            self._dismiss_m_was_down = m_down
            self._dismiss_esc_was_down = esc_down

            pt = wintypes.POINT()
            if user.GetCursorPos(ctypes.byref(pt)):
                cxy = (int(pt.x), int(pt.y))
                self.overlay.update_hover_point(cxy)
                vk = int(self._bm_key_meta.get("vk", 0))
                mod_vk = int(self._bm_key_meta.get("mod_vk", 0))
                if vk > 0:
                    mod_ok = (mod_vk == 0) or bool(user.GetAsyncKeyState(mod_vk) & 0x8000)
                    key_down = mod_ok and bool(user.GetAsyncKeyState(vk) & 0x8000)
                    if key_down and not self._bm_key_was_down:
                        self.add_bookmark_at_cursor(cxy)
                    self._bm_key_was_down = key_down
            # Responsive 120ms change-gated zoom/pan tracking (center patch only -> ~0.3ms when static, ~25ms when zoomed/panned!)
            self._drain_viewport_queue()
            self._vp_tick += 1
            if self._vp_tick >= 3:
                self._vp_tick = 0
                self._submit_viewport_refresh()
        except Exception:
            pass
        self._schedule_hover_poll()

    def hide(self, reason: str | None = None) -> None:
        self._busy = False
        self._last_camera = None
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

    def destroy(self) -> None:
        self.hide()
        if self.overlay:
            self.overlay.destroy()
            self.overlay = None
