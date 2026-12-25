"""Resolution-adaptive slot geometry estimation and fast vectorized relative-contrast grid detection."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from core import vision_ops as cv2

from core.game_spec import GameSpec, get_active_game_spec
from core.vision_rules import compute_wide_slot_width, expected_pitch_for_width, slot_size_from_pitch
from grid import _DIGITS, _components


@dataclass(frozen=True)
class GridGeometry:
    pitch: int
    slot_size: int
    gutter: int
    scale: float
    confidence: float


@dataclass(frozen=True)
class DetectedCell:
    x: int
    y: int
    w: int
    h: int
    row: int
    col: int
    empty: bool
    blocked: bool
    highlighted: bool
    border_contrast: float
    interior_std: float
    occluded: bool = False
    qty: int | None = None
    marker: str = ""
    number: int | None = None
    vhash: int = 0


@dataclass(frozen=True)
class DetectedGrid:
    cells: tuple[DetectedCell, ...]
    origin: tuple[int, int]
    rows: int
    cols: int
    cell_w: int
    cell_h: int
    pitch: int
    region: str = "unknown"
    pitch_y: int = 0

    @property
    def bounds(self) -> tuple[int, int, int, int]:
        xs = [c.x for c in self.cells]
        ys = [c.y for c in self.cells]
        x2 = max(c.x + c.w for c in self.cells)
        y2 = max(c.y + c.h for c in self.cells)
        return min(xs), min(ys), x2 - min(xs), y2 - min(ys)


def _autocorr_peak(signal: np.ndarray, min_lag: int, max_lag: int) -> tuple[int, float]:
    """Find the strongest periodic spacing in a 1D edge projection via FFT autocorrelation."""
    n = len(signal)
    if n <= max_lag + 2 or min_lag >= max_lag:
        return 0, 0.0
    sig = signal.astype(np.float64) - float(np.mean(signal))
    norm = float(np.dot(sig, sig))
    if norm <= 1e-6:
        return 0, 0.0
    # Zero-padded FFT computes all lags in O(N log N) (< 0.1 ms).
    size = 1 << (2 * n - 1).bit_length()
    fft = np.fft.rfft(sig, n=size)
    ac = np.fft.irfft(fft * np.conj(fft), n=size)[:n]
    hi = min(max_lag + 1, n - 1)
    lags = np.arange(min_lag, hi)
    if len(lags) == 0:
        return 0, 0.0
    vals = ac[lags] / (norm * (n - lags) / n)
    idx = int(np.argmax(vals))
    return int(lags[idx]), float(vals[idx])


def estimate_grid_geometry(bgr: np.ndarray, *, gray: np.ndarray | None = None,
                           viewport_width: int | None = None,
                           spec: GameSpec | None = None) -> GridGeometry:
    """Automatically estimate slot pitch and slot size from edge periodicity.

    Works across FHD (pitch~84, size~80), QHD (pitch~112, size~107), and
    downscaled screenshots without hardcoding fixed pixel dimensions.
    When analyzing a bounded hover crop, pass `viewport_width=bounds[2]`
    so expected pitch anchors to the true client width.
    """
    vspec = (spec or get_active_game_spec()).vision
    h, w = bgr.shape[:2]
    if gray is None:
        gray_u8 = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    elif gray.dtype != np.uint8:
        gray_u8 = np.clip(gray, 0, 255).astype(np.uint8)
    else:
        gray_u8 = gray

    y0, y1 = (int(h * 0.12), int(h * 0.94)) if viewport_width is None else (0, h)
    # 2x vertical/horizontal stride for fast projection when frame >= 1200px wide.
    body = gray_u8[y0:y1, :]
    step_y = 2 if h >= 800 else 1
    body_sub = body[::step_y, :].astype(np.int16)
    gx = np.abs(body_sub[:, 2:] - body_sub[:, :-2])
    gy = np.abs(body[2:, ::2].astype(np.int16) - body[:-2, ::2].astype(np.int16))

    vx = np.mean(np.maximum(0, gx - 16), axis=0)
    hy = np.mean(np.maximum(0, gy - 16), axis=1)

    ref_w = viewport_width if (viewport_width is not None and viewport_width > 0) else w
    expected_pitch = expected_pitch_for_width(ref_w, vspec)
    min_lag = max(20, int(round(expected_pitch * 0.72)))
    max_lag = min(w // 3 if viewport_width else w // 4, int(round(expected_pitch * 1.35)))

    px_lag, px_score = _autocorr_peak(vx, min_lag, max_lag)
    py_lag, py_score = _autocorr_peak(hy, min_lag, min(max_lag, len(hy) // 2))

    if px_score > 0.52 and py_score > 0.52 and abs(px_lag - py_lag) <= 2:
        pitch = int(round((px_lag * px_score + py_lag * py_score) / (px_score + py_score)))
        conf = min(1.0, (px_score + py_score) * 0.5)
    elif px_score >= py_score and px_score > 0.52:
        pitch = px_lag
        conf = min(1.0, px_score)
    elif py_score > 0.52:
        pitch = py_lag
        conf = min(1.0, py_score)
    else:
        lo = max(min_lag, expected_pitch - 2)
        hi = min(max_lag, expected_pitch + 2)
        local_lag, local_score = _autocorr_peak(vx, lo, hi)
        pitch = local_lag if local_score > 0.45 else expected_pitch
        conf = max(0.0, round(local_score, 3))

    slot_size = slot_size_from_pitch(pitch, vspec)
    gutter = max(1, pitch - slot_size)
    scale = slot_size / float(vspec.canonical_slot_size)
    return GridGeometry(pitch=pitch, slot_size=slot_size, gutter=gutter, scale=scale, confidence=round(conf, 3))


def _edge_response_score(gray: np.ndarray, x: int, y: int, sw: int, sh: int) -> tuple[bool, float]:
    """Verify all 4 slot borders using relative border-to-interior contrast."""
    h, w = gray.shape
    if x < 2 or y < 2 or x + sw >= w - 1 or y + sh >= h - 1:
        return False, 0.0
    m = max(2, sw // 16)
    inward = max(2, int(round(min(sw, sh) * 0.04)))
    outward = max(2, int(round(min(sw, sh) * 0.03)))

    top_b = np.maximum(gray[y, x + m:x + sw - m], gray[y + 1, x + m:x + sw - m])
    top_in = gray[y + inward, x + m:x + sw - m]
    top_out = gray[max(0, y - outward), x + m:x + sw - m]

    bot_b = np.maximum(gray[y + sh - 1, x + m:x + sw - m], gray[y + sh - 2, x + m:x + sw - m])
    bot_in = gray[y + sh - 1 - inward, x + m:x + sw - m]
    bot_out = gray[min(h - 1, y + sh - 1 + outward), x + m:x + sw - m]

    left_b = np.maximum(gray[y + m:y + sh - m, x], gray[y + m:y + sh - m, x + 1])
    left_in = gray[y + m:y + sh - m, x + inward]
    left_out = gray[y + m:y + sh - m, max(0, x - outward)]

    right_b = np.maximum(gray[y + m:y + sh - m, x + sw - 1], gray[y + m:y + sh - m, x + sw - 2])
    right_in = gray[y + m:y + sh - m, x + sw - 1 - inward]
    right_out = gray[y + m:y + sh - m, min(w - 1, x + sw - 1 + outward)]

    contrasts = []
    for b, inner, outer in (
        (top_b, top_in, top_out),
        (bot_b, bot_in, bot_out),
        (left_b, left_in, left_out),
        (right_b, right_in, right_out),
    ):
        if len(b) < 6:
            return False, 0.0
        c_in = b - inner
        c_out = b - outer
        good = (
            ((b >= 25.0) & (((outer <= 40.0) & (c_out >= 7.0)) | ((inner <= 45.0) & (c_in >= 8.0))))
            | ((b >= 145.0) & ((c_in >= 35.0) | (c_out >= 35.0)))
        )
        if float(np.mean(good)) < 0.58:
            return False, 0.0
        contrasts.append(float(np.median(np.maximum(c_in, c_out))))
    return True, float(np.mean(contrasts))


def _is_highlighted_slot(bgr: np.ndarray, x: int, y: int, sw: int, sh: int) -> bool:
    """Check if all 4 borders exhibit the warm bright hover highlight relative to interior."""
    h, w = bgr.shape[:2]
    if x < 0 or y < 0 or x + sw > w or y + sh > h:
        return False
    m = max(3, sw // 16)
    inward = max(3, int(round(min(sw, sh) * 0.06)))
    sides = (
        (np.maximum(bgr[y, x + m:x + sw - m], bgr[min(h - 1, y + 1), x + m:x + sw - m]),
         bgr[y + inward, x + m:x + sw - m]),
        (np.maximum(bgr[y + sh - 1, x + m:x + sw - m], bgr[max(0, y + sh - 2), x + m:x + sw - m]),
         bgr[y + sh - 1 - inward, x + m:x + sw - m]),
        (np.maximum(bgr[y + m:y + sh - m, x], bgr[y + m:y + sh - m, min(w - 1, x + 1)]),
         bgr[y + m:y + sh - m, x + inward]),
        (np.maximum(bgr[y + m:y + sh - m, x + sw - 1], bgr[y + m:y + sh - m, max(0, x + sw - 2)]),
         bgr[y + m:y + sh - m, x + sw - 1 - inward]),
    )
    for border, inner in sides:
        b = border[:, 0].astype(np.int16)
        g = border[:, 1].astype(np.int16)
        r = border[:, 2].astype(np.int16)
        ig = inner[:, 1].astype(np.int16)
        bright = (r >= 115) & (g >= 130) & (b >= 65)
        if float(np.mean(bright)) < 0.58:
            return False
        if float(np.mean(g - ig)) < 36.0:
            return False
    return True


def _cell_occupancy(bgr: np.ndarray, x: int, y: int, sw: int, sh: int) -> tuple[bool, float]:
    """Fast occupancy check using strided interior texture range & std (no slow np.percentile)."""
    mx = max(4, int(round(sw * 0.16)))
    my = max(4, int(round(sh * 0.16)))
    crop = bgr[y + my:y + sh - my:2, x + mx:x + sw - mx:2, 1]
    if crop.size == 0:
        return True, 0.0
    flat = crop.ravel()
    std = float(np.std(flat))
    n = flat.size
    if n >= 16:
        hi_idx = max(0, n - max(2, n // 30))
        lo_idx = min(n - 1, max(1, n // 10))
        part = np.partition(flat, (lo_idx, hi_idx))
        peak = float(part[hi_idx])
        span = peak - float(part[lo_idx])
    else:
        peak = float(flat.max())
        span = peak - float(flat.min())
    empty = peak <= 25.0 or (span < 12.0 and std < 3.5)
    if not empty and std < 9.0 and crop.shape[0] >= 4 and crop.shape[1] >= 4:
        # Reject smooth hover-glow gradients inside empty hovered slots (e.g. weapon_locker empty hover:
        # max step <= 2 vs >= 9 on real item icons).
        c16 = crop.astype(np.int16)
        max_step = max(
            int(np.max(np.abs(np.diff(c16, axis=1)))),
            int(np.max(np.abs(np.diff(c16, axis=0)))),
        )
        if max_step <= 4:
            empty = True
    return empty, round(std, 2)


def read_slot_quantity(bgr: np.ndarray, x: int, y: int, sw: int, sh: int) -> tuple[int | None, str, int | None]:
    """Fast scale-adaptive quantity/capacity/counter reader on only the bottom-right corner.

    Wide 2:1 weapon slots (e.g., 164x80 in Weapon Locker / Tool Belt) display loaded/reserve
    ammo counters like '0/110' rather than stack counts; every occupied weapon slot holds 1 unit.
    """
    h, w = bgr.shape[:2]
    if x < 0 or y < 0 or x + sw > w or y + sh > h or sw < 24 or sh < 24:
        return None, "", None
    if sw / float(sh) >= 1.4:
        return 1, "", None
    if sw == 80 and sh == 80:
        corner = bgr[y + 58:y + 77, x + 39:x + 76]
    else:
        patch = cv2.resize(bgr[y:y + sh, x:x + sw], (80, 80),
                           interpolation=cv2.INTER_AREA if sw > 80 else cv2.INTER_LINEAR)
        corner = patch[58:77, 39:76]
    # Exact pixel-identical criteria to grid._read_number without copying the whole 80x80 slot.
    level = np.minimum(np.minimum(corner[:, :, 0], corner[:, :, 1]), corner[:, :, 2])
    ink_ys, ink_xs = np.where(level[:, 13:] >= 115)  # u >= 52 -> 52 - 39 = 13
    br_ys, br_xs = np.where(level[:15, :23] >= 185)  # v < 73 (73-58=15), u < 62 (62-39=23)
    if len(ink_xs) == 0 and len(br_xs) == 0:
        return None, "", None
    bright = {(int(u) + 39, int(v) + 58) for v, u in zip(br_ys, br_xs)}
    squares = sum(1 for l, t, r, b, a in _components(bright.copy())
                  if 3 <= r - l <= 4 and 3 <= b - t <= 4 and a >= 7)
    marker = "capacity" if squares >= 4 else "counter" if len(bright) >= 32 else ""
    if len(ink_xs) == 0:
        return None, marker, None
    ink = {(int(u) + 52, int(v) + 58) for v, u in zip(ink_ys, ink_xs)}
    figures = sorted(c for c in _components(ink) if c[3] - c[1] >= 6)
    if not 1 <= len(figures) <= 3 or not 71 <= figures[-1][2] <= 75:
        return None, marker, None
    if len(figures) >= 2:
        for i in range(len(figures) - 1):
            gap = figures[i + 1][0] - figures[i][2]
            if not 0 <= gap <= 4:
                return None, marker, None
    # Match exact vertical baseline first, then tolerate a uniform ±1px slot alignment shift
    # (recovers bag / tool-belt / scaled slots whose detected y is off by 1 pixel).
    value: int | None = None
    for dy in (0, -1, 1):
        cand = 0
        ok = True
        for left, top, right, bottom, area in figures:
            form = _DIGITS.get((right - left, top - dy, bottom - dy))
            if not form or not form[1] <= area <= form[2] or (not cand and not form[0]):
                ok = False
                break
            cand = 10 * cand + form[0]
        if ok:
            value = cand
            break
    if value is None:
        return None, marker, None
    qty = None if marker else value
    return qty, marker, value


def _compute_cell_vhash(bgr: np.ndarray, x: int, y: int, sw: int, sh: int) -> int:
    """Fast (~4us) 64-bit central icon perceptual dHash immune to <=20% top/bottom scroll border clipping."""
    h, w = bgr.shape[:2]
    y0 = max(0, min(h - 2, y + max(3, int(round(sh * 0.20)))))
    y1 = max(y0 + 2, min(h, y + min(sh - 3, int(round(sh * 0.78)))))
    x0 = max(0, min(w - 2, x + max(3, int(round(sw * 0.20)))))
    x1 = max(x0 + 2, min(w, x + min(sw - 3, int(round(sw * 0.80)))))
    if y1 - y0 < 8 or x1 - x0 < 9:
        return 0
    ys = np.linspace(y0, y1 - 1, 8, dtype=np.intp)
    xs = np.linspace(x0, x1 - 1, 9, dtype=np.intp)
    # Luminance proxy (2*G + R + B) on 8x9 grid
    sub = bgr[np.ix_(ys, xs)].astype(np.uint16)
    lum = (sub[:, :, 1] << 1) + sub[:, :, 2] + sub[:, :, 0]
    bits = (lum[:, 1:] > lum[:, :-1]).ravel()
    val = int(np.packbits(bits, bitorder="little").view(np.uint64)[0])
    return val if val != 0 else 1


def make_visible_cell(bgr: np.ndarray, x: int, y: int, sw: int, sh: int,
                      row: int, col: int, score: float, *, read_qty: bool = True) -> DetectedCell:
    empty, std = _cell_occupancy(bgr, x, y, sw, sh)
    lit = _is_highlighted_slot(bgr, x, y, sw, sh)
    qty, marker, number = (None, "", None)
    if read_qty and not empty:
        qty, marker, number = read_slot_quantity(bgr, x, y, sw, sh)
    vhash = _compute_cell_vhash(bgr, x, y, sw, sh) if not empty else 0
    return DetectedCell(
        x=x, y=y, w=sw, h=sh, row=row, col=col,
        empty=empty, blocked=False, highlighted=lit,
        border_contrast=round(score * 100.0, 1), interior_std=std,
        occluded=False, qty=qty, marker=marker, number=number, vhash=vhash,
    )


def _precompute_border_maps(gray: np.ndarray, sw: int) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Fast 2-direction OpenCV SIMD border maps + boxFilter sums (3x faster than 4-way cumsum).

    Returns (h_edge, v_edge, h_sum, v_sum) where:
      - h_sum[y, x + m] is the exact count of horizontal border pixels on [x+m .. x+sw-m)
      - v_sum[y + m, x] is the exact count of vertical border pixels on [y+m .. y+sw-m)
    """
    inward = max(2, int(round(sw * 0.04)))
    outward = max(2, int(round(sw * 0.03)))
    h, w = gray.shape
    g = gray if gray.dtype == np.uint8 else np.clip(gray, 0, 255).astype(np.uint8)
    m = max(2, sw // 16)
    span = max(6, sw - 2 * m)

    h2 = np.empty_like(g)
    cv2.max(g[:-1, :], g[1:, :], dst=h2[:-1, :])
    h2[-1, :] = 0
    v2 = np.empty_like(g)
    cv2.max(g[:, :-1], g[:, 1:], dst=v2[:, :-1])
    v2[:, -1] = 0

    # Shared dark & bright boolean masks across both axes (zero uint8*255 intermediate passes!).
    g_dark = g <= 45
    h_ge25 = h2 >= 25
    h_ge145 = h2 >= 145
    v_ge25 = v2 >= 25
    v_ge145 = v2 >= 145

    off = inward + outward
    h_dn = cv2.subtract(h2[outward:h - inward, :], g[off:h, :])
    h_up = cv2.subtract(h2[outward:h - inward, :], g[:h - off, :])
    h_bool = (
        (h_ge25[outward:h - inward, :] & ((g_dark[off:h, :] & (h_dn >= 8)) | (g_dark[:h - off, :] & (h_up >= 7))))
        | (h_ge145[outward:h - inward, :] & ((h_dn >= 35) | (h_up >= 35)))
    )
    h_edge = np.zeros((h, w), dtype=np.uint8)
    h_edge[outward:h - inward, :] = h_bool.view(np.uint8)

    v_rt = cv2.subtract(v2[:, outward:w - inward], g[:, off:w])
    v_lt = cv2.subtract(v2[:, outward:w - inward], g[:, :w - off])
    v_bool = (
        (v_ge25[:, outward:w - inward] & ((g_dark[:, off:w] & (v_rt >= 8)) | (g_dark[:, :w - off] & (v_lt >= 7))))
        | (v_ge145[:, outward:w - inward] & ((v_rt >= 35) | (v_lt >= 35)))
    )
    v_edge = np.zeros((h, w), dtype=np.uint8)
    v_edge[:, outward:w - inward] = v_bool.view(np.uint8)

    h_sum = cv2.boxFilter(h_edge, cv2.CV_16U, (span, 1), anchor=(0, 0),
                          normalize=False, borderType=cv2.BORDER_CONSTANT)
    v_sum = cv2.boxFilter(v_edge, cv2.CV_16U, (1, span), anchor=(0, 0),
                          normalize=False, borderType=cv2.BORDER_CONSTANT)
    return h_edge, v_edge, h_sum, v_sum


def _fast_cell_ok(maps: tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray],
                  h: int, w: int, x: int, y: int, sw: int) -> tuple[bool, float]:
    if x < 2 or y < 2 or x + sw >= w - 1 or y + sw >= h - 1:
        return False, 0.0
    m = max(2, sw // 16)
    span = sw - 2 * m
    if span < 6:
        return False, 0.0
    min_hits = int(span * 0.58)
    _, _, h_sum, v_sum = maps
    xm = x + m
    t_hits = max(int(h_sum[y, xm]), int(h_sum[y - 1, xm]))
    if t_hits < min_hits:
        return False, 0.0
    b_hits = max(int(h_sum[y + sw - 1, xm]), int(h_sum[y + sw - 2, xm]))
    if b_hits < min_hits:
        return False, 0.0
    ym = y + m
    l_hits = max(int(v_sum[ym, x]), int(v_sum[ym, x - 1]))
    if l_hits < min_hits:
        return False, 0.0
    r_hits = max(int(v_sum[ym, x + sw - 1]), int(v_sum[ym, x + sw - 2]))
    if r_hits < min_hits:
        return False, 0.0
    return True, float(t_hits + b_hits + l_hits + r_hits) / (4.0 * span)


def _bottom_border_ratio(gray_u8: np.ndarray, maps: tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray],
                         x: int, y: int, sw: int) -> float:
    """Fraction of bottom slot border clearly visible against dark interior (for tooltip-occluded slots)."""
    h, w = gray_u8.shape
    if x < 2 or y < 2 or x + sw >= w - 1 or y + sw >= h - 1:
        return 0.0
    m = max(2, sw // 16)
    span = sw - 2 * m
    if span < 6:
        return 0.0
    h_sum = maps[2]
    b_hits = max(int(h_sum[y + sw - 1, x + m]), int(h_sum[y + sw - 2, x + m]))
    in_off = max(3, int(round(sw * 0.05)))
    inner_mean = float(np.mean(gray_u8[y + sw - 1 - in_off, x + m:x + sw - m]))
    if inner_mean > 28.0:
        return 0.0
    return b_hits / float(span)


def _lattice_partial_rect_ok(
    bgr: np.ndarray,
    h_edge: np.ndarray,
    v_edge: np.ndarray,
    h_sum_w: np.ndarray,
    v_sum: np.ndarray,
    h: int,
    w: int,
    x: int,
    y: int,
    cw: int,
    ch: int,
    *,
    mode: str = "interior",
) -> tuple[bool, float, bool]:
    """Check a slot sitting on an ALREADY-VERIFIED multi-column lattice (`n_cols >= 4`).

    Returns `(is_visible, score, qty_safe)`:
      - `mode="interior"`: recovers slots where bright item artwork or minor edge fade hid 1 of the 4
        borders (requires >=3 of 4 borders OR hover highlight; tooltip-covered cells fail cleanly).
      - `mode="top_clipped"`: recovers a top scroll-boundary row whose top border is clipped by <=22%
        of `ch` while the bottom border + lower 72% of left & right borders are intact (`qty_safe=True`).
      - `mode="bottom_clipped"`: recovers a bottom scroll-boundary row whose bottom border is clipped by
        <=22% of `ch` while the top border + upper 72% of left & right borders are intact (`qty_safe=False`
        when bottom border is missing so clipped stack digits are never misread).
    """
    if x < 2 or x + cw >= w - 1 or y < 0 or y + ch > h:
        return False, 0.0, False
    if y >= 2 and y + ch < h - 1 and _is_highlighted_slot(bgr, x, y, cw, ch):
        return True, 0.92, True
    mx = max(2, cw // 16)
    my = max(2, ch // 16)
    span_x = cw - 2 * mx
    span_y = ch - 2 * my
    if span_x < 6 or span_y < 6:
        return False, 0.0, False
    xm = x + mx
    ym = y + my
    min_hx = int(span_x * 0.48)
    min_vy = int(span_y * 0.48)

    if mode == "interior":
        if y < 2 or y + ch >= h - 1:
            return False, 0.0, False
        t_hits = max(int(h_sum_w[y, xm]), int(h_sum_w[y - 1, xm]))
        b_hits = max(int(h_sum_w[y + ch - 1, xm]), int(h_sum_w[y + ch - 2, xm]))
        l_hits = max(int(v_sum[ym, x]), int(v_sum[ym, x - 1]))
        r_hits = max(int(v_sum[ym, x + cw - 1]), int(v_sum[ym, x + cw - 2]))
        passed = int(t_hits >= min_hx) + int(b_hits >= min_hx) + int(l_hits >= min_vy) + int(r_hits >= min_vy)
        if passed < 3:
            return False, 0.0, False
        sc = 0.25 * ((t_hits + b_hits) / float(span_x) + (l_hits + r_hits) / float(span_y))
        return True, float(sc), bool(b_hits >= int(span_x * 0.40))

    clip_band = max(4, int(round(ch * 0.24)))
    if mode == "top_clipped":
        if y + ch >= h - 1:
            return False, 0.0, False
        b_hits = max(int(h_sum_w[y + ch - 1, xm]), int(h_sum_w[y + ch - 2, xm]))
        if b_hits < int(span_x * 0.50):
            return False, 0.0, False
        vy0 = max(2, y + clip_band)
        vy1 = min(h - 2, y + ch - my)
        v_len = vy1 - vy0
        if v_len < int(ch * 0.52):
            return False, 0.0, False
        l_sub = max(int(v_edge[vy0:vy1, x].sum()), int(v_edge[vy0:vy1, x - 1].sum()))
        r_sub = max(int(v_edge[vy0:vy1, x + cw - 1].sum()), int(v_edge[vy0:vy1, x + cw - 2].sum()))
        if l_sub < int(v_len * 0.50) or r_sub < int(v_len * 0.50):
            return False, 0.0, False
        sc = (b_hits / float(span_x) + (l_sub + r_sub) / float(2 * v_len)) * 0.5
        return True, float(sc), True

    if mode == "bottom_clipped":
        if y < 2:
            return False, 0.0, False
        t_hits = max(int(h_sum_w[y, xm]), int(h_sum_w[y - 1, xm]))
        if t_hits < int(span_x * 0.50):
            return False, 0.0, False
        vy0 = max(2, y + my)
        vy1 = min(h - 2, y + ch - clip_band)
        v_len = vy1 - vy0
        if v_len < int(ch * 0.52):
            return False, 0.0, False
        l_sub = max(int(v_edge[vy0:vy1, x].sum()), int(v_edge[vy0:vy1, x - 1].sum()))
        r_sub = max(int(v_edge[vy0:vy1, x + cw - 1].sum()), int(v_edge[vy0:vy1, x + cw - 2].sum()))
        if l_sub < int(v_len * 0.50) or r_sub < int(v_len * 0.50):
            return False, 0.0, False
        b_hits = max(int(h_sum_w[min(h - 2, y + ch - 1), xm]), int(h_sum_w[min(h - 2, y + ch - 2), xm]))
        sc = (t_hits / float(span_x) + (l_sub + r_sub) / float(2 * v_len)) * 0.5
        return True, float(sc), bool(b_hits >= int(span_x * 0.48))

    return False, 0.0, False


def _assemble_recovered_lattice_cells(
    bgr: np.ndarray,
    h_edge: np.ndarray,
    v_edge: np.ndarray,
    h_sum_w: np.ndarray,
    v_sum: np.ndarray,
    h: int,
    w: int,
    ox: int,
    oy: int,
    n_rows: int,
    n_cols: int,
    min_r: int,
    min_c: int,
    cw: int,
    ch: int,
    pitch_x: int,
    pitch_y: int,
    comp: set[tuple[int, int]],
    valid_coords: dict[tuple[int, int], tuple[int, int, float]],
    *,
    y_bounds: tuple[int, int],
    read_qty: bool,
) -> tuple[list[DetectedCell], int, int]:
    """Build grid cells while recovering 3-border interior slots and top/bottom scroll-clipped rows."""
    allow_partial = n_cols >= 4
    allow_clipped_rows = n_cols >= 4 and n_rows >= 2

    prepend_top: list[tuple[bool, int, int, float, bool]] = []
    if allow_clipped_rows:
        sy_top = oy - pitch_y
        # Only probe top-clipped row if central icon core [20%..78%] sits strictly within y_bounds
        if sy_top >= max(0, y_bounds[0] - int(round(ch * 0.24))) and sy_top + ch < h - 1:
            top_hits = 0
            cand_top: list[tuple[bool, int, int, float, bool]] = []
            for cc in range(n_cols):
                sx = ox + cc * pitch_x
                ok_t, sc_t, q_ok = _lattice_partial_rect_ok(
                    bgr, h_edge, v_edge, h_sum_w, v_sum, h, w, sx, sy_top, cw, ch, mode="top_clipped"
                )
                if ok_t:
                    top_hits += 1
                cand_top.append((ok_t, sx, sy_top, sc_t, q_ok))
            if top_hits >= max(3, (n_cols + 1) // 2):
                prepend_top = cand_top

    append_bot: list[tuple[bool, int, int, float, bool]] = []
    if allow_clipped_rows:
        sy_bot = oy + n_rows * pitch_y
        if sy_bot >= 2 and sy_bot + int(round(ch * 0.78)) <= min(h, y_bounds[1]) and sy_bot + ch <= h:
            bot_hits = 0
            cand_bot: list[tuple[bool, int, int, float, bool]] = []
            for cc in range(n_cols):
                sx = ox + cc * pitch_x
                ok_b, sc_b, q_ok = _lattice_partial_rect_ok(
                    bgr, h_edge, v_edge, h_sum_w, v_sum, h, w, sx, sy_bot, cw, ch, mode="bottom_clipped"
                )
                if ok_b:
                    bot_hits += 1
                cand_bot.append((ok_b, sx, sy_bot, sc_b, q_ok))
            if bot_hits >= max(3, (n_cols + 1) // 2):
                append_bot = cand_bot

    cells: list[DetectedCell] = []
    row_offset = 1 if prepend_top else 0
    eff_oy = (oy - pitch_y) if prepend_top else oy

    if prepend_top:
        for cc, (ok_t, sx, sy_t, sc_t, q_ok) in enumerate(prepend_top):
            if ok_t:
                cells.append(make_visible_cell(bgr, sx, sy_t, cw, ch, 0, cc, sc_t, read_qty=(read_qty and q_ok)))
            else:
                cells.append(DetectedCell(sx, sy_t, cw, ch, 0, cc, False, True, False, 0.0, 0.0, occluded=True))

    for rr in range(n_rows):
        out_r = rr + row_offset
        for cc in range(n_cols):
            key = (min_r + rr, min_c + cc)
            sx = ox + cc * pitch_x
            sy = oy + rr * pitch_y
            if key in comp:
                sx_v, sy_v, score = valid_coords[key]
                cells.append(make_visible_cell(bgr, sx_v, sy_v, cw, ch, out_r, cc, score, read_qty=read_qty))
            elif allow_partial:
                ok_p, sc_p, q_ok = _lattice_partial_rect_ok(
                    bgr, h_edge, v_edge, h_sum_w, v_sum, h, w, sx, sy, cw, ch, mode="interior"
                )
                if ok_p:
                    cells.append(make_visible_cell(bgr, sx, sy, cw, ch, out_r, cc, sc_p, read_qty=(read_qty and q_ok)))
                else:
                    cells.append(DetectedCell(sx, sy, cw, ch, out_r, cc, False, True, False, 0.0, 0.0, occluded=True))
            else:
                cells.append(DetectedCell(sx, sy, cw, ch, out_r, cc, False, True, False, 0.0, 0.0, occluded=True))

    if append_bot:
        bot_r = n_rows + row_offset
        for cc, (ok_b, sx, sy_b, sc_b, q_ok) in enumerate(append_bot):
            if ok_b:
                cells.append(make_visible_cell(bgr, sx, sy_b, cw, ch, bot_r, cc, sc_b, read_qty=(read_qty and q_ok)))
            else:
                cells.append(DetectedCell(sx, sy_b, cw, ch, bot_r, cc, False, True, False, 0.0, 0.0, occluded=True))

    total_rows = n_rows + row_offset + (1 if append_bot else 0)
    return cells, eff_oy, total_rows
# Shop/Merchant screens render a price row under every slot (~30px at FHD: 84px -> 114px vertical pitch).
SHOP_PRICE_PITCH_RATIO = 114.0 / 84.0


def _find_lattice_grids(bgr: np.ndarray, gray_u8: np.ndarray, geom: GridGeometry,
                        maps: tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray],
                        x_bounds: tuple[int, int], y_bounds: tuple[int, int],
                        *, read_qty: bool = True, max_x_phases: int = 2, max_y_phases: int = 3,
                        pitch_y: int | None = None) -> list[DetectedGrid]:
    """Detect all regular slot grids within a viewport sub-region using fast border maps.

    Supports non-square vertical row pitch via ``pitch_y`` (e.g. Shop/Merchant screens where
    price rows beneath every slot expand vertical row pitch from 84px to ~114px at FHD).
    """
    h, w = gray_u8.shape
    x0, x1 = max(2, x_bounds[0]), min(w - 2, x_bounds[1])
    y0, y1 = max(2, y_bounds[0]), min(h - 2, y_bounds[1])
    pitch, size = geom.pitch, geom.slot_size
    py_step = pitch if pitch_y is None else max(size + 2, int(pitch_y))
    if x1 - x0 < size + 4 or y1 - y0 < size + 4:
        return []

    h_edge, v_edge, h_sum, v_sum = maps
    v_score = v_edge[y0:y1, x0:x1].sum(axis=0, dtype=np.int32).astype(np.float64)
    h_score = h_edge[y0:y1, x0:x1].sum(axis=1, dtype=np.int32).astype(np.float64)

    span_x = size - 2
    nx = len(v_score) - span_x
    ny = len(h_score) - span_x
    if nx <= 0 or ny <= 0:
        return []

    x_phases = np.bincount(np.arange(nx) % pitch, weights=v_score[:nx] + v_score[span_x:span_x + nx], minlength=pitch)
    y_phases = np.bincount(np.arange(ny) % py_step, weights=h_score[:ny] + h_score[span_x:span_x + ny], minlength=py_step)

    def top_phases(arr: np.ndarray, k: int, mod: int) -> list[int]:
        order = np.argsort(arr)[::-1]
        picked: list[int] = []
        min_sep = max(2, mod // 14)
        for idx in order:
            p = int(idx)
            if arr[p] <= 0:
                break
            if all(min((p - q) % mod, (q - p) % mod) > min_sep for q in picked):
                picked.append(p)
                if len(picked) >= k:
                    break
        return picked

    used_rects: list[tuple[int, int, int, int]] = []
    grids: list[DetectedGrid] = []

    for xp in top_phases(x_phases, max_x_phases, pitch):
        for yp in top_phases(y_phases, max_y_phases, py_step):
            valid_coords: dict[tuple[int, int], tuple[int, int, float]] = {}
            xs = list(range(x0 + xp, x1 - size, pitch))
            ys = list(range(y0 + yp, y1 - size, py_step))
            if not xs or not ys:
                continue
            for r, cy in enumerate(ys):
                for c, cx in enumerate(xs):
                    ok, score = _fast_cell_ok(maps, h, w, cx, cy, size)
                    sx, sy = cx, cy
                    if not ok:
                        for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                            ok2, s2 = _fast_cell_ok(maps, h, w, cx + dx, cy + dy, size)
                            if ok2 and s2 > score:
                                ok, score, sx, sy = True, s2, cx + dx, cy + dy
                    if ok:
                        valid_coords[(r, c)] = (sx, sy, score)
            if len(valid_coords) < 2:
                continue
            remaining = set(valid_coords)
            while remaining:
                seed = min(remaining)
                comp = set()
                stack = [seed]
                while stack:
                    cur = stack.pop()
                    if cur not in remaining:
                        continue
                    remaining.remove(cur)
                    comp.add(cur)
                    r, c = cur
                    # Connect up to 6 columns across tooltip gaps in the same horizontal row.
                    for dr, dc in ((0, -1), (0, 1), (0, -2), (0, 2), (-1, 0), (1, 0)):
                        nxt = (r + dr, c + dc)
                        if nxt in remaining:
                            stack.append(nxt)
                if len(comp) < 2:
                    continue
                min_r = min(r for r, _ in comp)
                max_r = max(r for r, _ in comp)
                min_c = min(c for _, c in comp)
                max_c = max(c for _, c in comp)
                ox = int(round(np.median([valid_coords[(r, c)][0] - (c - min_c) * pitch for r, c in comp])))
                oy = int(round(np.median([valid_coords[(r, c)][1] - (r - min_r) * py_step for r, c in comp])))
                n_rows = max_r - min_r + 1
                n_cols = max_c - min_c + 1
                cells, eff_oy, eff_rows = _assemble_recovered_lattice_cells(
                    bgr, h_edge, v_edge, h_sum, v_sum, h, w,
                    ox, oy, n_rows, n_cols, min_r, min_c, size, size, pitch, py_step,
                    comp, valid_coords, y_bounds=y_bounds, read_qty=read_qty,
                )
                while cells and cells[-1].blocked:
                    cells.pop()
                if sum(not cell.blocked for cell in cells) < 2:
                    continue
                eff_rows = max(c.row for c in cells) + 1
                comp_rect = (ox, eff_oy, n_cols * pitch, eff_rows * py_step)
                if any(_overlap_ratio(comp_rect, prev) > 0.35 for prev in used_rects):
                    continue
                used_rects.append(comp_rect)
                grids.append(DetectedGrid(
                    cells=tuple(cells),
                    origin=(ox, eff_oy),
                    rows=eff_rows,
                    cols=n_cols,
                    cell_w=size,
                    cell_h=size,
                    pitch=pitch,
                    pitch_y=py_step,
                ))
    return grids


def _fast_rect_cell_ok(
    h_sum_w: np.ndarray,
    v_sum: np.ndarray,
    h: int,
    w: int,
    x: int,
    y: int,
    cw: int,
    ch: int,
) -> tuple[bool, float]:
    """Verify all 4 borders of a rectangular (e.g. 164x80 wide weapon) slot using precomputed sums."""
    if x < 2 or y < 2 or x + cw >= w - 1 or y + ch >= h - 1:
        return False, 0.0
    mx = max(2, cw // 16)
    my = max(2, ch // 16)
    span_x = cw - 2 * mx
    span_y = ch - 2 * my
    if span_x < 6 or span_y < 6:
        return False, 0.0
    min_hx = int(span_x * 0.56)
    min_vy = int(span_y * 0.56)
    xm = x + mx
    t_hits = max(int(h_sum_w[y, xm]), int(h_sum_w[y - 1, xm]))
    if t_hits < min_hx:
        return False, 0.0
    b_hits = max(int(h_sum_w[y + ch - 1, xm]), int(h_sum_w[y + ch - 2, xm]))
    if b_hits < min_hx:
        return False, 0.0
    ym = y + my
    l_hits = max(int(v_sum[ym, x]), int(v_sum[ym, x - 1]))
    if l_hits < min_vy:
        return False, 0.0
    r_hits = max(int(v_sum[ym, x + cw - 1]), int(v_sum[ym, x + cw - 2]))
    if r_hits < min_vy:
        return False, 0.0
    score = 0.25 * ((t_hits + b_hits) / float(span_x) + (l_hits + r_hits) / float(span_y))
    return True, float(score)


def _find_wide_lattice_grids(
    bgr: np.ndarray,
    gray_u8: np.ndarray,
    geom: GridGeometry,
    maps: tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray],
    x_bounds: tuple[int, int],
    y_bounds: tuple[int, int],
    *,
    read_qty: bool = True,
    max_x_phases: int = 2,
    max_y_phases: int = 3,
    spec: GameSpec | None = None,
) -> list[DetectedGrid]:
    """Detect regular wide 2:1 weapon-slot grids (e.g., Weapon Locker 5x6 of 164x80px at FHD)."""
    h, w = gray_u8.shape
    x0, x1 = max(2, x_bounds[0]), min(w - 2, x_bounds[1])
    y0, y1 = max(2, y_bounds[0]), min(h - 2, y_bounds[1])
    vspec = (spec or get_active_game_spec()).vision
    slot_h = geom.slot_size
    wide_w = compute_wide_slot_width(slot_h, geom.gutter, vspec)
    pitch_x = geom.pitch * vspec.wide_slot_multiplier
    pitch_y = geom.pitch
    if x1 - x0 < wide_w + 4 or y1 - y0 < slot_h + 4 or pitch_x <= 0 or pitch_y <= 0:
        return []

    h_edge, v_edge, _, v_sum = maps
    mx = max(2, wide_w // 16)
    span_w = max(6, wide_w - 2 * mx)
    h_sum_w = cv2.boxFilter(
        h_edge, cv2.CV_16U, (span_w, 1), anchor=(0, 0),
        normalize=False, borderType=cv2.BORDER_CONSTANT,
    )

    v_score = v_edge[y0:y1, x0:x1].sum(axis=0, dtype=np.int32).astype(np.float64)
    h_score = h_edge[y0:y1, x0:x1].sum(axis=1, dtype=np.int32).astype(np.float64)

    edge_span_x = wide_w - 2
    edge_span_y = slot_h - 2
    nx = len(v_score) - edge_span_x
    ny = len(h_score) - edge_span_y
    if nx <= 0 or ny <= 0:
        return []

    x_phases = np.bincount(
        np.arange(nx) % pitch_x,
        weights=v_score[:nx] + v_score[edge_span_x:edge_span_x + nx],
        minlength=pitch_x,
    )
    y_phases = np.bincount(
        np.arange(ny) % pitch_y,
        weights=h_score[:ny] + h_score[edge_span_y:edge_span_y + ny],
        minlength=pitch_y,
    )

    def top_phases(arr: np.ndarray, period: int, k: int) -> list[int]:
        order = np.argsort(arr)[::-1]
        picked: list[int] = []
        min_sep = max(2, period // 14)
        for idx in order:
            p = int(idx)
            if arr[p] <= 0:
                break
            if all(min((p - q) % period, (q - p) % period) > min_sep for q in picked):
                picked.append(p)
                if len(picked) >= k:
                    break
        return picked

    used_rects: list[tuple[int, int, int, int]] = []
    grids: list[DetectedGrid] = []

    for xp in top_phases(x_phases, pitch_x, max_x_phases):
        for yp in top_phases(y_phases, pitch_y, max_y_phases):
            valid_coords: dict[tuple[int, int], tuple[int, int, float]] = {}
            xs = list(range(x0 + xp, x1 - wide_w + 1, pitch_x))
            ys = list(range(y0 + yp, y1 - slot_h + 1, pitch_y))
            if not xs or not ys:
                continue
            for r, cy in enumerate(ys):
                for c, cx in enumerate(xs):
                    ok, score = _fast_rect_cell_ok(h_sum_w, v_sum, h, w, cx, cy, wide_w, slot_h)
                    sx, sy = cx, cy
                    if not ok:
                        for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                            ok2, s2 = _fast_rect_cell_ok(h_sum_w, v_sum, h, w, cx + dx, cy + dy, wide_w, slot_h)
                            if ok2 and s2 > score:
                                ok, score, sx, sy = True, s2, cx + dx, cy + dy
                    if ok:
                        valid_coords[(r, c)] = (sx, sy, score)
            if len(valid_coords) < 2:
                continue
            remaining = set(valid_coords)
            while remaining:
                seed = min(remaining)
                comp = set()
                stack = [seed]
                while stack:
                    cur = stack.pop()
                    if cur not in remaining:
                        continue
                    remaining.remove(cur)
                    comp.add(cur)
                    r, c = cur
                    # Connect horizontally across tooltip gaps (up to 3 wide cols) and vertically.
                    for dr, dc in ((0, -1), (0, 1), (0, -2), (0, 2), (0, -3), (0, 3), (-1, 0), (1, 0)):
                        nxt = (r + dr, c + dc)
                        if nxt in remaining:
                            stack.append(nxt)
                if len(comp) < 2:
                    continue
                min_r = min(r for r, _ in comp)
                max_r = max(r for r, _ in comp)
                min_c = min(c for _, c in comp)
                max_c = max(c for _, c in comp)
                ox = int(round(np.median([valid_coords[(r, c)][0] - (c - min_c) * pitch_x for r, c in comp])))
                oy = int(round(np.median([valid_coords[(r, c)][1] - (r - min_r) * pitch_y for r, c in comp])))
                n_rows = max_r - min_r + 1
                n_cols = max_c - min_c + 1
                cells, eff_oy, eff_rows = _assemble_recovered_lattice_cells(
                    bgr, h_edge, v_edge, h_sum_w, v_sum, h, w,
                    ox, oy, n_rows, n_cols, min_r, min_c, wide_w, slot_h, pitch_x, pitch_y,
                    comp, valid_coords, y_bounds=y_bounds, read_qty=read_qty,
                )
                while cells and cells[-1].blocked:
                    cells.pop()
                if sum(not cell.blocked for cell in cells) < 2:
                    continue
                eff_rows = max(c.row for c in cells) + 1
                comp_rect = (ox, eff_oy, n_cols * pitch_x, eff_rows * pitch_y)
                if any(_overlap_ratio(comp_rect, prev) > 0.35 for prev in used_rects):
                    continue
                used_rects.append(comp_rect)
                grids.append(
                    DetectedGrid(
                        cells=tuple(cells),
                        origin=(ox, eff_oy),
                        rows=eff_rows,
                        cols=n_cols,
                        cell_w=wide_w,
                        cell_h=slot_h,
                        pitch=pitch_x,
                    )
                )
    return grids


def _overlap_ratio(a: tuple[int, int, int, int], b: tuple[int, int, int, int]) -> float:
    """Intersection over min(area_a, area_b) so sub-grids inside larger grids are deduplicated."""
    ax1, ay1, aw, ah = a
    bx1, by1, bw, bh = b
    ix1, iy1 = max(ax1, bx1), max(ay1, by1)
    ix2, iy2 = min(ax1 + aw, bx1 + bw), min(ay1 + ah, by1 + bh)
    if ix2 <= ix1 or iy2 <= iy1:
        return 0.0
    inter = (ix2 - ix1) * (iy2 - iy1)
    denom = min(aw * ah, bw * bh)
    return inter / denom if denom > 0 else 0.0


def rect_overlap_fraction(cell_rect: tuple[int, int, int, int], panel_rect: tuple[int, int, int, int]) -> float:
    """Fraction of `cell_rect` area covered by `panel_rect`."""
    ax1, ay1, aw, ah = cell_rect
    bx1, by1, bw, bh = panel_rect
    ix1, iy1 = max(ax1, bx1), max(ay1, by1)
    ix2, iy2 = min(ax1 + aw, bx1 + bw), min(ay1 + ah, by1 + bh)
    if ix2 <= ix1 or iy2 <= iy1 or aw <= 0 or ah <= 0:
        return 0.0
    return ((ix2 - ix1) * (iy2 - iy1)) / float(aw * ah)


def detect_slot_grids(bgr: np.ndarray, geom: GridGeometry | None = None, *,
                      split_x: int | None = None,
                      gray_u8: np.ndarray | None = None,
                      maps: tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray] | None = None,
                      read_qty: bool = True) -> tuple[GridGeometry, list[DetectedGrid]]:
    """Detect all regular square slot grids across the screen."""
    if gray_u8 is None:
        gray_u8 = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    if geom is None:
        geom = estimate_grid_geometry(bgr, gray=gray_u8)
    h, w = gray_u8.shape
    if maps is None:
        maps = _precompute_border_maps(gray_u8, geom.slot_size)

    if split_x is not None and geom.pitch < split_x < w - geom.pitch:
        left_grids = _find_lattice_grids(bgr, gray_u8, geom, maps, (2, split_x), (int(h * 0.10), h - 2), read_qty=read_qty)
        right_grids = _find_lattice_grids(bgr, gray_u8, geom, maps, (split_x, w - 2), (int(h * 0.10), h - 2), read_qty=read_qty)
    else:
        left_grids = _find_lattice_grids(bgr, gray_u8, geom, maps, (2, int(w * 0.62)), (int(h * 0.10), h - 2), read_qty=read_qty)
        right_grids = _find_lattice_grids(bgr, gray_u8, geom, maps, (int(w * 0.40), w - 2), (int(h * 0.10), h - 2), read_qty=read_qty)

    mid = split_x if split_x is not None else w // 2
    merged: list[DetectedGrid] = []
    for g in sorted(left_grids + right_grids, key=lambda item: len(item.cells), reverse=True):
        if any(_overlap_ratio(g.bounds, prev.bounds) > 0.40 for prev in merged):
            continue
        merged.append(g)
    merged.sort(key=lambda item: (item.origin[0] >= mid, item.origin[1], item.origin[0]))
    return geom, merged
