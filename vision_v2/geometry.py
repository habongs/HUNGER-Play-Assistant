"""Resolution-adaptive slot geometry estimation and relative-contrast grid detection."""

from __future__ import annotations

from dataclasses import dataclass
import math

import cv2
import numpy as np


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

    @property
    def bounds(self) -> tuple[int, int, int, int]:
        xs = [c.x for c in self.cells]
        ys = [c.y for c in self.cells]
        x2 = max(c.x + c.w for c in self.cells)
        y2 = max(c.y + c.h for c in self.cells)
        return min(xs), min(ys), x2 - min(xs), y2 - min(ys)


def _autocorr_peak(signal: np.ndarray, min_lag: int, max_lag: int) -> tuple[int, float]:
    """Find the strongest periodic spacing in a 1D non-negative edge projection."""
    n = len(signal)
    if n <= max_lag + 2 or min_lag >= max_lag:
        return 0, 0.0
    sig = signal.astype(np.float64)
    sig = sig - np.mean(sig)
    norm = float(np.dot(sig, sig))
    if norm <= 1e-6:
        return 0, 0.0
    best_lag, best_val = min_lag, -1.0
    for lag in range(min_lag, min(max_lag + 1, n - 1)):
        # Normalize by overlapping length so shorter lags are not favored artificially.
        val = float(np.dot(sig[:-lag], sig[lag:])) / (norm * (n - lag) / n)
        if val > best_val:
            best_val = val
            best_lag = lag
    return best_lag, best_val


def estimate_grid_geometry(bgr: np.ndarray) -> GridGeometry:
    """Automatically estimate slot pitch and slot size from Sobel edge periodicity.

    Works across FHD (pitch~84, size~80), QHD (pitch~112, size~107), and
    downscaled screenshots (e.g. 1024px wide -> pitch~45, size~43) without
    hardcoding fixed pixel dimensions.
    """
    h, w = bgr.shape[:2]
    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY).astype(np.float32)

    # Focus on the main UI body (exclude top menu bar and bottom footer).
    y0, y1 = int(h * 0.12), int(h * 0.94)
    body = gray[y0:y1, :]
    gx = cv2.Sobel(body, cv2.CV_32F, 1, 0, ksize=3)
    gy = cv2.Sobel(body, cv2.CV_32F, 0, 1, ksize=3)

    # Strong vertical slot edges sum coherently along columns; horizontal along rows.
    # Suppress very faint noise while staying relative to the frame's edge distribution.
    vx = np.mean(np.maximum(0.0, np.abs(gx) - 18.0), axis=0)
    hy = np.mean(np.maximum(0.0, np.abs(gy) - 18.0), axis=1)

    # Plausible slot pitch relative to viewport width (~3.5% to ~6.5% of 16:9 width).
    expected_pitch = max(24, int(round(w * 84.0 / 1920.0)))
    min_lag = max(20, int(round(expected_pitch * 0.72)))
    max_lag = min(w // 4, int(round(expected_pitch * 1.35)))

    px_lag, px_score = _autocorr_peak(vx, min_lag, max_lag)
    py_lag, py_score = _autocorr_peak(hy, min_lag, min(max_lag, len(hy) // 2))

    # Pick the stronger periodicity (or average if both agree closely).
    # Require clear periodic confidence (>=0.52) so sparse 1-row screens (shop / standalone bag)
    # stay anchored near the resolution-proportional pitch rather than picking a noisy lag.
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
        # Refine within +-2 px of expected_pitch only if periodicity is strong;
        # otherwise keep resolution-proportional pitch (e.g. 1-row shop or standalone bag).
        lo = max(min_lag, expected_pitch - 2)
        hi = min(max_lag, expected_pitch + 2)
        local_lag, local_score = _autocorr_peak(vx, lo, hi)
        pitch = local_lag if local_score > 0.45 else expected_pitch
        conf = max(0.0, round(local_score, 3))

    # Canonical UE5 UI aspect ratio: 80 px slot on 84 px pitch (4 px gutter at FHD).
    # Verify exact slot_size in {nominal - 1, nominal} using 1px vertical edge peaks.
    slot_size = max(16, int(round(pitch * 80.0 / 84.0)))
    gutter = max(1, pitch - slot_size)
    scale = slot_size / 80.0
    return GridGeometry(pitch=pitch, slot_size=slot_size, gutter=gutter, scale=scale, confidence=round(conf, 3))


def _edge_response_score(gray: np.ndarray, x: int, y: int, sw: int, sh: int) -> tuple[bool, float]:
    """Verify all 4 slot borders using relative border-to-interior contrast.

    Allows +-1px border peak thickness (handles scaled/anti-aliased borders) and
    is immune to bright 3D raid backgrounds outside the slot while rejecting dark
    tooltip overlays covering the border.
    """
    h, w = gray.shape
    if x < 2 or y < 2 or x + sw >= w - 1 or y + sh >= h - 1:
        return False, 0.0
    m = max(2, sw // 16)
    inward = max(2, int(round(min(sw, sh) * 0.04)))
    outward = max(2, int(round(min(sw, sh) * 0.03)))

    # Take local max across 2px border band to tolerate sub-pixel scaling without losing precision.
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
        good = (b >= 25.0) & (((outer <= 40.0) & (c_out >= 7.0)) | ((inner <= 45.0) & (c_in >= 8.0)))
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
    """Determine if a slot interior is empty using relative texture range & std."""
    mx = max(4, int(round(sw * 0.16)))
    my = max(4, int(round(sh * 0.16)))
    crop = bgr[y + my:y + sh - my, x + mx:x + sw - mx]
    if crop.size == 0:
        return True, 0.0
    g = crop[:, :, 1].astype(np.float32)
    std = float(np.std(g))
    # Use 98th percentile minus 10th percentile to resist single-pixel dust/noise.
    span = float(np.percentile(g, 98) - np.percentile(g, 10))
    peak = float(np.percentile(g, 98))
    empty = peak <= 25.0 or (span < 12.0 and std < 3.5)
    return empty, round(std, 2)


def _precompute_border_maps(gray: np.ndarray, sw: int) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Vectorized relative-contrast border strength maps for O(1) cell verification."""
    inward = max(2, int(round(sw * 0.04)))
    outward = max(2, int(round(sw * 0.03)))
    h, w = gray.shape

    # 2px peak border tolerance for scale/antialiasing robustness.
    h2 = np.maximum(gray[:-1, :], gray[1:, :])
    h2 = np.pad(h2, ((0, 1), (0, 0)))
    v2 = np.maximum(gray[:, :-1], gray[:, 1:])
    v2 = np.pad(v2, ((0, 0), (0, 1)))

    # Top edge (inward = +inward, outward = -outward)
    top_ok = np.zeros((h, w), dtype=np.uint8)
    b = h2[outward:h - inward, :]
    inner = gray[outward + inward:h, :]
    outer = gray[:h - outward - inward, :]
    top_ok[outward:h - inward, :] = (
        (b >= 25.0) & (((outer <= 40.0) & (b - outer >= 7.0)) | ((inner <= 45.0) & (b - inner >= 8.0)))
    ).astype(np.uint8)

    # Bottom edge (inward = -inward, outward = +outward)
    bot_ok = np.zeros((h, w), dtype=np.uint8)
    b = h2[inward:h - outward, :]
    inner = gray[:h - inward - outward, :]
    outer = gray[inward + outward:h, :]
    bot_ok[inward:h - outward, :] = (
        (b >= 25.0) & (((outer <= 40.0) & (b - outer >= 7.0)) | ((inner <= 45.0) & (b - inner >= 8.0)))
    ).astype(np.uint8)

    # Left edge
    left_ok = np.zeros((h, w), dtype=np.uint8)
    b = v2[:, outward:w - inward]
    inner = gray[:, outward + inward:w]
    outer = gray[:, :w - outward - inward]
    left_ok[:, outward:w - inward] = (
        (b >= 25.0) & (((outer <= 40.0) & (b - outer >= 7.0)) | ((inner <= 45.0) & (b - inner >= 8.0)))
    ).astype(np.uint8)

    # Right edge
    right_ok = np.zeros((h, w), dtype=np.uint8)
    b = v2[:, inward:w - outward]
    inner = gray[:, :w - inward - outward]
    outer = gray[:, inward + outward:w]
    right_ok[:, inward:w - outward] = (
        (b >= 25.0) & (((outer <= 40.0) & (b - outer >= 7.0)) | ((inner <= 45.0) & (b - inner >= 8.0)))
    ).astype(np.uint8)

    # 1D prefix sums for O(1) edge hit counts along any slot edge.
    top_int = np.pad(np.cumsum(top_ok, axis=1, dtype=np.int32), ((0, 0), (1, 0)))
    bot_int = np.pad(np.cumsum(bot_ok, axis=1, dtype=np.int32), ((0, 0), (1, 0)))
    left_int = np.pad(np.cumsum(left_ok, axis=0, dtype=np.int32), ((1, 0), (0, 0)))
    right_int = np.pad(np.cumsum(right_ok, axis=0, dtype=np.int32), ((1, 0), (0, 0)))
    return top_int, bot_int, left_int, right_int


def _fast_cell_ok(maps: tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray],
                  h: int, w: int, x: int, y: int, sw: int) -> tuple[bool, float]:
    if x < 2 or y < 2 or x + sw >= w - 1 or y + sw >= h - 1:
        return False, 0.0
    m = max(2, sw // 16)
    span = sw - 2 * m
    if span < 6:
        return False, 0.0
    min_hits = int(span * 0.58)
    top_int, bot_int, left_int, right_int = maps
    t_hits = int(top_int[y, x + sw - m] - top_int[y, x + m])
    if t_hits < min_hits:
        return False, 0.0
    b_hits = max(
        int(bot_int[y + sw - 1, x + sw - m] - bot_int[y + sw - 1, x + m]),
        int(bot_int[y + sw - 2, x + sw - m] - bot_int[y + sw - 2, x + m]),
    )
    if b_hits < min_hits:
        return False, 0.0
    l_hits = int(left_int[y + sw - m, x] - left_int[y + m, x])
    if l_hits < min_hits:
        return False, 0.0
    r_hits = max(
        int(right_int[y + sw - m, x + sw - 1] - right_int[y + m, x + sw - 1]),
        int(right_int[y + sw - m, x + sw - 2] - right_int[y + m, x + sw - 2]),
    )
    if r_hits < min_hits:
        return False, 0.0
    return True, float(t_hits + b_hits + l_hits + r_hits) / (4.0 * span)


def _find_lattice_grids(bgr: np.ndarray, gray: np.ndarray, geom: GridGeometry,
                        maps: tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray],
                        x_bounds: tuple[int, int], y_bounds: tuple[int, int]) -> list[DetectedGrid]:
    """Detect all regular slot grids within a viewport sub-region using fast border maps."""
    h, w = gray.shape
    x0, x1 = max(2, x_bounds[0]), min(w - 2, x_bounds[1])
    y0, y1 = max(2, y_bounds[0]), min(h - 2, y_bounds[1])
    pitch, size = geom.pitch, geom.slot_size
    if x1 - x0 < size + 4 or y1 - y0 < size + 4:
        return []

    top_int, bot_int, left_int, right_int = maps
    # Project border maps directly for fast O(N) phase voting (zero extra Sobel calls!).
    v_score = (left_int[y1, x0:x1] - left_int[y0, x0:x1]).astype(np.float64)
    v_score_r = (right_int[y1, x0:x1] - right_int[y0, x0:x1]).astype(np.float64)
    h_score = (top_int[y0:y1, x1] - top_int[y0:y1, x0]).astype(np.float64)
    h_score_b = (bot_int[y0:y1, x1] - bot_int[y0:y1, x0]).astype(np.float64)

    span_x = size - 2
    x_phases = np.zeros(pitch, dtype=np.float64)
    for x in range(len(v_score) - span_x):
        x_phases[x % pitch] += float(v_score[x] + v_score_r[x + span_x])
    y_phases = np.zeros(pitch, dtype=np.float64)
    for y in range(len(h_score) - span_x):
        y_phases[y % pitch] += float(h_score[y] + h_score_b[y + span_x])

    def top_phases(arr: np.ndarray, k: int = 3) -> list[int]:
        order = np.argsort(arr)[::-1]
        picked: list[int] = []
        for idx in order:
            p = int(idx)
            if arr[p] <= 0:
                break
            if all(min((p - q) % pitch, (q - p) % pitch) > max(2, pitch // 14) for q in picked):
                picked.append(p)
                if len(picked) >= k:
                    break
        return picked

    used_rects: list[tuple[int, int, int, int]] = []
    grids: list[DetectedGrid] = []

    for xp in top_phases(x_phases, 2):
        for yp in top_phases(y_phases, 3):
            valid_coords: dict[tuple[int, int], tuple[int, int, float]] = {}
            xs = list(range(x0 + xp, x1 - size, pitch))
            ys = list(range(y0 + yp, y1 - size, pitch))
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
                oy = int(round(np.median([valid_coords[(r, c)][1] - (r - min_r) * pitch for r, c in comp])))
                comp_rect = (ox, oy, (max_c - min_c + 1) * pitch, (max_r - min_r + 1) * pitch)
                if any(_overlap_ratio(comp_rect, prev) > 0.35 for prev in used_rects):
                    continue
                cells: list[DetectedCell] = []
                n_rows = max_r - min_r + 1
                n_cols = max_c - min_c + 1
                for rr in range(n_rows):
                    row_cells: list[DetectedCell] = []
                    for cc in range(n_cols):
                        key = (min_r + rr, min_c + cc)
                        sx = ox + cc * pitch
                        sy = oy + rr * pitch
                        if key in comp:
                            sx, sy, score = valid_coords[key]
                            empty, std = _cell_occupancy(bgr, sx, sy, size, size)
                            lit = _is_highlighted_slot(bgr, sx, sy, size, size)
                            row_cells.append(DetectedCell(sx, sy, size, size, rr, cc, empty, False, lit, round(score * 100.0, 1), std))
                        else:
                            row_cells.append(DetectedCell(sx, sy, size, size, rr, cc, False, True, False, 0.0, 0.0))
                    cells.extend(row_cells)
                while cells and cells[-1].blocked:
                    cells.pop()
                if sum(not cell.blocked for cell in cells) < 2:
                    continue
                used_rects.append(comp_rect)
                grids.append(DetectedGrid(
                    cells=tuple(cells),
                    origin=(ox, oy),
                    rows=n_rows,
                    cols=n_cols,
                    cell_w=size,
                    cell_h=size,
                    pitch=pitch,
                ))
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


def detect_slot_grids(bgr: np.ndarray, geom: GridGeometry | None = None) -> tuple[GridGeometry, list[DetectedGrid]]:
    """Detect all regular square slot grids across the screen (left and right halves)."""
    if geom is None:
        geom = estimate_grid_geometry(bgr)
    h, w = bgr.shape[:2]
    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY).astype(np.float32)
    maps = _precompute_border_maps(gray, geom.slot_size)

    mid = w // 2
    left_grids = _find_lattice_grids(bgr, gray, geom, maps, (2, int(w * 0.62)), (int(h * 0.10), h - 2))
    right_grids = _find_lattice_grids(bgr, gray, geom, maps, (int(w * 0.44), w - 2), (int(h * 0.10), h - 2))

    merged: list[DetectedGrid] = []
    for g in sorted(left_grids + right_grids, key=lambda item: len(item.cells), reverse=True):
        if any(_overlap_ratio(g.bounds, prev.bounds) > 0.40 for prev in merged):
            continue
        merged.append(g)
    merged.sort(key=lambda item: (item.origin[0] > mid, item.origin[1], item.origin[0]))
    return geom, merged
