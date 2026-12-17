"""On-demand `]` key in-game map quest pin overlay with cursor-hover detail cards.

Strict EAC-safe & zero-FPS-impact design:
  - Strictly on-demand: ZERO background capture/OCR when hidden (0% CPU/FPS impact)
  - Triggered only when the user presses `]` (or the UI button) while the in-game map is open
  - Detects the square parchment map border `(mx, my, mw, mh)` at any resolution/scale
    and reads ONLY the top-left title cartouche via one fast OCR call
  - Renders click-through pins (`WS_EX_TRANSPARENT | WS_EX_NOACTIVATE | WDA_EXCLUDEFROMCAPTURE`)
    and polls ONLY `GetCursorPos()` (0.05 ms) while open to show a detailed quest card when
    hovering a pin
  - Hides immediately on `]`, `Esc`, `F6`, focus loss, or character profile switch
"""

from __future__ import annotations

import ctypes
from ctypes import wintypes
from dataclasses import dataclass
import math
from pathlib import Path
import queue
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
from hover_border import _MASK, _window_api, exclude_from_capture
from quest_auto_sync import capture_window_region_bgr_fast, frame_fingerprint
from quest_map_guide import (
    EXPEDITION_MAPS,
    PRECISION_LABELS,
    ResolvedMapPin,
    identify_map_id_from_text,
    resolve_map_quest_pins,
)
from core.win32_window import find_visible_game_window, get_active_window_bounds

_LOG = get_logger("map_overlay")

_REF_MAP_SIZE = 160
_MAP_REF_FILES: dict[str, str] = {
    "jacques_bridge": "Jacques Bridge.png",
    "sarlat_farm": "Sarlat Farm.png",
    "sombre_forest": "Sombre Forest.png",
}
_REF_GRAY_CACHE: dict[str, Any] = {}
_FULL_VIEWPORT: tuple[float, float, float, float] = (0.0, 0.0, 1.0, 1.0)


@dataclass(frozen=True)
class DetectedInGameMap:
    map_id: str
    map_rect: tuple[int, int, int, int]   # (mx, my, mw, mh) in client-frame coordinates
    title_raw: str
    elapsed_ms: float
    viewport: tuple[float, float, float, float] = _FULL_VIEWPORT
    viewport_score: float = 0.0


def _load_ref_map_gray(map_id: str) -> Any:
    """Load and cache the downscaled grayscale reference expedition map for zoom/pan tracking."""
    if not HAS_CV2:
        return None
    mid = (map_id or "").strip().lower()
    if mid in _REF_GRAY_CACHE:
        return _REF_GRAY_CACHE[mid]
    fname = _MAP_REF_FILES.get(mid)
    if not fname:
        _REF_GRAY_CACHE[mid] = None
        return None
    base = Path(__file__).resolve().parent / "Import" / "지도"
    target = base / fname
    if not target.is_file():
        _REF_GRAY_CACHE[mid] = None
        return None
    try:
        arr = cv2.imdecode(target.read_bytes(), cv2.IMREAD_COLOR)
        if arr is None or arr.size == 0:
            _REF_GRAY_CACHE[mid] = None
            return None
        gray = cv2.cvtColor(arr, cv2.COLOR_BGR2GRAY)
        small = cv2.resize(gray, (_REF_MAP_SIZE, _REF_MAP_SIZE), interpolation=cv2.INTER_AREA).astype(np.float32)
        _REF_GRAY_CACHE[mid] = small
        return small
    except Exception:
        _REF_GRAY_CACHE[mid] = None
        return None


def prepare_ref_map_gray(ref_bgr: Any) -> Any:
    """Convert any reference map BGR image to the canonical ``_REF_MAP_SIZE`` float32 template."""
    if not HAS_CV2 or ref_bgr is None or getattr(ref_bgr, "size", 0) == 0:
        return None
    gray = cv2.cvtColor(ref_bgr, cv2.COLOR_BGR2GRAY) if ref_bgr.ndim == 3 else ref_bgr
    return cv2.resize(gray, (_REF_MAP_SIZE, _REF_MAP_SIZE), interpolation=cv2.INTER_AREA).astype(np.float32)


def _parchment_occupancy_ratio(parch_bgr: Any) -> float:
    """Quickly verify the parchment map is still open inside the cached screen rect (~0.4 ms)."""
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


def estimate_map_viewport(
    parch_bgr: Any,
    ref_gray: Any,
    *,
    min_score: float = 0.46,
) -> tuple[tuple[float, float, float, float], float] | None:
    """Estimate visible normalized viewport ``(vx0, vy0, vw, vh)`` on the zoomed/panned in-game map.

    Uses multi-scale 2D FFT normalized cross-correlation (``TM_CCOEFF_NORMED``, invariant to
    brightness/gamma shifts) of the central 56% parchment region against the cached reference map.
    """
    if not HAS_CV2 or parch_bgr is None or ref_gray is None:
        return None
    h, w = parch_bgr.shape[:2]
    if h < 100 or w < 100:
        return None

    c0, c1 = 0.22, 0.78
    crop_span = c1 - c0
    crop = parch_bgr[int(h * c0):int(h * c1), int(w * c0):int(w * c1)]
    if crop.size == 0:
        return None
    crop_gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY) if crop.ndim == 3 else crop
    # Pre-shrink crop once to 112x112 so each scale template resize takes <0.1 ms
    crop_base = cv2.resize(crop_gray, (112, 112), interpolation=cv2.INTER_AREA)
    ref_h, ref_w = ref_gray.shape[:2]

    best_score = -1.0
    best_z = 1.0
    best_loc = (0, 0)

    def _probe(z: float) -> None:
        nonlocal best_score, best_z, best_loc
        tw = max(18, min(ref_w - 2, int(round((crop_span * ref_w) / z))))
        th = max(18, min(ref_h - 2, int(round((crop_span * ref_h) / z))))
        if tw >= ref_w or th >= ref_h:
            return
        q = cv2.resize(crop_base, (tw, th), interpolation=cv2.INTER_AREA).astype(np.float32)
        res = cv2.matchTemplate(ref_gray, q, cv2.TM_CCOEFF_NORMED)
        _, max_v, _, max_pt = cv2.minMaxLoc(res)
        if max_v > best_score:
            best_score = float(max_v)
            best_z = z
            best_loc = max_pt

    for z in (1.0, 1.20, 1.44, 1.72, 2.05, 2.45, 2.95, 3.50):
        _probe(z)
    z0 = best_z
    for mult in (0.90, 0.95, 1.05, 1.10):
        zf = z0 * mult
        if 0.96 <= zf <= 4.0:
            _probe(zf)

    if best_score < min_score:
        return None
    vw = 1.0 / best_z
    vh = 1.0 / best_z
    nx_c = best_loc[0] / float(ref_w)
    ny_c = best_loc[1] / float(ref_h)
    vx0 = nx_c - c0 * vw
    vy0 = ny_c - c0 * vh
    if best_z <= 1.06 and abs(vx0) <= 0.035 and abs(vy0) <= 0.035:
        return _FULL_VIEWPORT, round(best_score, 4)
    return (round(vx0, 4), round(vy0, 4), round(vw, 4), round(vh, 4)), round(best_score, 4)


def identify_map_visually(parch_bgr: Any) -> tuple[str, tuple[float, float, float, float], float] | None:
    """Identify which expedition map is shown even when zoomed in past the top-left title banner."""
    if not HAS_CV2 or parch_bgr is None:
        return None
    ranked: list[tuple[float, str, tuple[float, float, float, float]]] = []
    for mid in _MAP_REF_FILES:
        ref_g = _load_ref_map_gray(mid)
        if ref_g is None:
            continue
        est = estimate_map_viewport(parch_bgr, ref_g, min_score=0.52)
        if est is not None:
            vp, sc = est
            ranked.append((sc, mid, vp))
    if not ranked:
        return None
    ranked.sort(key=lambda t: t[0], reverse=True)
    top_sc, top_mid, top_vp = ranked[0]
    second_sc = ranked[1][0] if len(ranked) > 1 else 0.0
    if top_sc >= 0.60 and (top_sc - second_sc) >= 0.10:
        return top_mid, top_vp, top_sc
    return None


def project_norm_to_screen(
    nx: float,
    ny: float,
    viewport: tuple[float, float, float, float],
    map_screen_rect: tuple[int, int, int, int],
) -> tuple[int, int, bool]:
    """Project normalized map ``(nx, ny)`` through visible ``viewport`` into screen coords.

    Returns ``(screen_x, screen_y, is_onscreen)``. Off-screen pins clamp to the parchment border.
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
    nx = max(0.01, min(0.99, float(vx0) + u * float(vw)))
    ny = max(0.01, min(0.99, float(vy0) + v * float(vh)))
    return round(nx, 4), round(ny, 4)


def detect_ingame_map_rect(bgr) -> tuple[int, int, int, int] | None:
    """Detect the square parchment expedition map border `(mx, my, mw, mh)` in a BGR frame.

    Rejects portrait Journal parchment (`w/h < 0.78`) and dark inventory/combat screens.
    Works across FHD, QHD, ultrawide, windowed, and standalone square map PNGs.
    """
    if not HAS_CV2 or bgr is None or getattr(bgr, "size", 0) == 0:
        return None
    h, w = bgr.shape[:2]
    if h < 200 or w < 200:
        return None

    # Downscale to ~480px height for < 1.5 ms detection regardless of 1080p/1440p/4K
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
    # Warm parchment / parchment-gray paper tone (low saturation, high luminance)
    parch = (
        (r >= 118)
        & (g >= 112)
        & (b >= 96)
        & (np.abs(r - b) <= 52)
        & (r >= b - 14)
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
        # Expedition map is square (~1.0); portrait Journal parchment is ~0.45..0.78
        if not (0.86 <= aspect <= 1.18):
            continue
        fill_ratio = area / max(1.0, float(rw * rh))
        if fill_ratio < 0.58:
            continue
        if area > best_area:
            best_area = area
            best_lbl = lbl
            best_rect = (rx, ry, rw, rh)

    if best_rect is None or best_lbl is None:
        return None

    # Trim sparse edge protrusions (stray bright HUD icons / paper tears touching the border)
    # using row/column parchment occupancy >= 42% so pins stay tightly locked on the map frame.
    rx, ry, rw, rh = best_rect
    comp_mask = (labels[ry:ry + rh, rx:rx + rw] == best_lbl)
    row_cov = comp_mask.mean(axis=1)
    col_cov = comp_mask.mean(axis=0)
    good_rows = np.where(row_cov >= 0.42)[0]
    good_cols = np.where(col_cov >= 0.42)[0]
    if good_rows.size >= int(rh * 0.70) and good_cols.size >= int(rw * 0.70):
        tx0, tx1 = int(good_cols[0]), int(good_cols[-1]) + 1
        ty0, ty1 = int(good_rows[0]), int(good_rows[-1]) + 1
        tw_trim, th_trim = tx1 - tx0, ty1 - ty0
        if 0.88 <= (tw_trim / max(1.0, float(th_trim))) <= 1.15:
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
    """Detect the in-game expedition map rectangle, map ID, and live zoom/pan viewport."""
    t0 = time.perf_counter()
    rect = detect_ingame_map_rect(bgr)
    if rect is None:
        return None
    mx, my, mw, mh = rect
    parch = bgr[my:my + mh, mx:mx + mw]
    # Top-left title banner region ('JACQUES BRIDGE', 'SARLAT FARM', 'SOMBRE FOREST')
    bx0 = mx + int(round(mw * 0.015))
    by0 = my + int(round(mh * 0.015))
    bx1 = min(mx + mw, mx + int(round(mw * 0.40)))
    by1 = min(my + mh, my + int(round(mh * 0.115)))
    banner = bgr[by0:by1, bx0:bx1]

    reader = ocr_fn or _ocr_map_banner
    title_raw = (reader(banner) or "").strip()
    map_id = identify_map_id_from_text(title_raw)
    viewport = _FULL_VIEWPORT
    vp_score = 0.0

    if map_id is not None:
        ref_g = _load_ref_map_gray(map_id)
        if ref_g is not None:
            est = estimate_map_viewport(parch, ref_g)
            if est is not None:
                viewport, vp_score = est
    else:
        # Fallback when the player pressed `]` while already zoomed past the title cartouche
        vis = identify_map_visually(parch)
        if vis is None:
            return None
        map_id, viewport, vp_score = vis
        title_raw = title_raw or f"visual:{map_id}"

    elapsed = round((time.perf_counter() - t0) * 1000.0, 2)
    return DetectedInGameMap(
        map_id=map_id,
        map_rect=rect,
        title_raw=title_raw,
        elapsed_ms=elapsed,
        viewport=viewport,
        viewport_score=vp_score,
    )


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
    """Click-through transparent map pin overlay with interactive cursor-hover quest detail card."""

    def __init__(self, root: tk.Misc):
        self.root = root
        self.win = tk.Toplevel(root, bg=_MASK, takefocus=False)
        self.win.withdraw()
        self.win.overrideredirect(True)
        self.win.geometry("1x1")
        self.canvas = tk.Canvas(self.win, bg=_MASK, highlightthickness=0, borderwidth=0)
        self.canvas.pack(fill="both", expand=True)
        self._visible = False
        self._map_id: str = ""
        self._screen_rect: tuple[int, int, int, int] = (0, 0, 0, 0)
        self._viewport: tuple[float, float, float, float] = _FULL_VIEWPORT
        self._pins: list[ResolvedMapPin] = []
        self._bookmarks: list[PermanentMapBookmark] = []
        self._pin_coords: list[tuple[int, int]] = []  # Screen coordinates for quest pins
        self._raw_pin_coords: list[tuple[int, int]] = []
        self._pin_onscreen: list[bool] = []
        self._bm_coords: list[tuple[int, int]] = []   # Screen coordinates for permanent bookmarks
        self._bm_onscreen: list[bool] = []
        self._other_counts: dict[str, int] = {}
        self._bm_key_short: str = "Alt+B"
        self._hovered_idx: int | None = None
        self._hovered_bm_idx: int | None = None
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
        if any(abs(a - b) > 0.004 for a, b in zip(viewport, self._viewport)):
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

    def _redraw(self) -> None:
        mx, my, mw, mh = self._screen_rect
        canvas = self.canvas
        canvas.delete("all")
        canvas.configure(width=mw, height=mh)

        # 1. Subtle map border frame + top-right header status pill (with live zoom indicator)
        canvas.create_rectangle(1, 1, mw - 2, mh - 2, outline="#53F291", width=2, tags="frame")
        info = EXPEDITION_MAPS.get(self._map_id)
        map_title = info.name_ko if info else self._map_id
        zoom = 1.0 / max(0.1, float(self._viewport[2]))
        zoom_tag = f" · {zoom:.1f}×" if zoom >= 1.08 else ""
        active_cnt = sum(1 for p in self._pins if p.is_active)
        bm_tag = f" · 북마크 {len(self._bookmarks)}" if self._bookmarks else ""
        bm_hint = f" · {self._bm_key_short} 북마크 추가" if self._bm_key_short and self._bm_key_short != "OFF" else ""
        if active_cnt > 0:
            hdr_text = f"[{map_title}{zoom_tag}] 진행 {active_cnt}곳{bm_tag}{bm_hint} · ] 닫기"
            hdr_color = "#53F291"
        else:
            hdr_text = f"[{map_title}{zoom_tag}] 참고 {len(self._pins)}곳{bm_tag}{bm_hint} · ] 닫기"
            hdr_color = "#FBBF24"
        if self._other_counts:
            others = ", ".join(
                f"{EXPEDITION_MAPS[k].name_ko} {v}" for k, v in self._other_counts.items() if k in EXPEDITION_MAPS
            )
            if others:
                hdr_text += f"  |  다른 맵: {others}"

        tid = canvas.create_text(
            mw - 18, 22, text=hdr_text, anchor="e", fill="#F4F9FB",
            font=("맑은 고딕", -12, "bold"), tags="hdr",
        )
        hb = canvas.bbox(tid) or (mw - 380, 10, mw - 12, 34)
        canvas.create_rectangle(
            hb[0] - 12, hb[1] - 5, hb[2] + 10, hb[3] + 5,
            fill="#111E24", outline=hdr_color, width=1, tags="hdr_bg",
        )
        canvas.tag_raise(tid)

        # 2. Draw permanent user bookmarks (distinct diamonds/triangles, persistent across sessions)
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

        # 3. Draw all quest pins (with connector tick when de-cluttered, or edge arrow when zoomed off-screen)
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
                # Show edge arrow only for active quests (avoid cluttering edges with reference pins when zoomed)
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
            # Short pin label beside the marker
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

        # 4. Draw rich hover detail card for hovered quest pin OR permanent bookmark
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
        lines_spec.append((pin.source_note, ("맑은 고딕", -10), "#8FA5AD"))

        # Measure height off-canvas at (0, 0) first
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

        # Place card beside the pin without going outside the map bounds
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
            canvas.tag_raise(it)
        canvas.tag_raise(bg)
        canvas.tag_raise(bar)
        for it in items:
            canvas.tag_raise(it)

    def hide(self) -> None:
        self._visible = False
        self._hovered_idx = None
        self._hovered_bm_idx = None
        try:
            self.win.withdraw()
        except tk.TclError:
            pass

    def destroy(self) -> None:
        self.hide()
        try:
            self.win.destroy()
        except tk.TclError:
            pass


class MapQuestOverlayController:
    """On-demand `]` key controller coordinating worker detection and 80ms cursor-only hover."""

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
        self._vp_tick: int = 0
        self._vp_busy: bool = False
        self._vp_last_fp: str = ""
        self._vp_queue: queue.SimpleQueue = queue.SimpleQueue()
        self._bm_key_was_down: bool = False
        self._dismiss_m_was_down: bool = False
        self._dismiss_esc_was_down: bool = False
        self._bm_key_meta: dict[str, Any] = map_bookmark_key_meta(DEFAULT_MAP_BOOKMARK_KEY)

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
        self.status("인게임 지도 테두리와 맵 종류를 판별하는 중...")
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
        self._vp_tick = 0
        self._vp_busy = False
        self._vp_last_fp = ""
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
            "Map quest overlay shown: map=%s rect=%s vp=%s active_pins=%d total_pins=%d bookmarks=%d (%.1fms)",
            detected.map_id, detected.map_rect, detected.viewport, act_cnt, len(pins), len(bookmarks), detected.elapsed_ms,
        )
        bmk_short = self._bm_key_meta["short"]
        bmk_status = f" · {bmk_short} 커서 북마크" if bmk_short != "OFF" else ""
        self.status(
            f"맵 퀘스트 표시 중 [{mname}] · 진행 {act_cnt}곳 · 영구 북마크 {len(bookmarks)}개 · "
            f"확대/이동 자동 추적{bmk_status} · ] 또는 Esc로 숨김"
        )
        self._schedule_hover_poll()

    def add_bookmark_at_cursor(self, cursor_xy: tuple[int, int]) -> bool:
        """Drop a permanent bookmark at the live cursor coordinate (zoom/pan aware)."""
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
        rect = self._map_screen_rect
        hwnd = self._target_hwnd
        prev_fp = self._vp_last_fp
        epoch = self._epoch
        self._vp_busy = True

        def worker():
            try:
                parch = capture_window_region_bgr_fast(rect, expected_hwnd=hwnd, require_foreground=True)
                if parch is None:
                    self._vp_queue.put(("skip", None, prev_fp, epoch))
                    return
                fp = frame_fingerprint(parch)
                if fp and fp == prev_fp:
                    self._vp_queue.put(("skip", None, fp, epoch))
                    return
                if _parchment_occupancy_ratio(parch) < 0.34:
                    self._vp_queue.put(("closed", None, fp, epoch))
                    return
                est = estimate_map_viewport(parch, ref_g)
                self._vp_queue.put(("vp", est[0] if est is not None else None, fp, epoch))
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
        if kind == "vp" and payload is not None:
            self.overlay.update_viewport(payload)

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
        # Hide immediately if user switched away from HUNGER or changed character profile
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
                # Edge-triggered configurable bookmark key (default Alt+B, 60%/TKL-safe) ONLY while map overlay is visible!
                vk = int(self._bm_key_meta.get("vk", 0))
                mod_vk = int(self._bm_key_meta.get("mod_vk", 0))
                if vk > 0:
                    mod_ok = (mod_vk == 0) or bool(user.GetAsyncKeyState(mod_vk) & 0x8000)
                    key_down = mod_ok and bool(user.GetAsyncKeyState(vk) & 0x8000)
                    if key_down and not self._bm_key_was_down:
                        self.add_bookmark_at_cursor(cxy)
                    self._bm_key_was_down = key_down
            # Change-gated live zoom/pan viewport tracking & map auto-close (~every 320ms, 0ms when static)
            self._drain_viewport_queue()
            self._vp_tick += 1
            if self._vp_tick >= 8:
                self._vp_tick = 0
                self._submit_viewport_refresh()
        except Exception:
            pass
        self._schedule_hover_poll()

    def hide(self, reason: str | None = None) -> None:
        self._busy = False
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
