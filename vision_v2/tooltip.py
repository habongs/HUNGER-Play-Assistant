"""Relative-contrast, scale-adaptive tooltip and highlighted-slot detector (OpenCV)."""

from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np

from vision_v2.geometry import GridGeometry, _is_highlighted_slot, estimate_grid_geometry


@dataclass(frozen=True)
class DetectedTooltip:
    panel_rect: tuple[int, int, int, int]
    title_rect: tuple[int, int, int, int]
    badge_rect: tuple[int, int, int, int] | None
    slot_rect: tuple[int, int, int, int]
    scale: float
    rule_contrast: float


def find_highlighted_slot(bgr: np.ndarray, geom: GridGeometry,
                          point: tuple[int, int] | None = None) -> tuple[int, int, int, int] | None:
    """Locate the highlighted square (1x1) or wide weapon (2x1) slot.

    If `point` is given, searches only slots containing `point`. Otherwise scans
    the full frame (used for offline benchmarking on screenshots).
    """
    h, w = bgr.shape[:2]
    sw = geom.slot_size
    wide_w = sw * 2 + geom.gutter
    b_ch = bgr[:, :, 0].astype(np.int16)
    g_ch = bgr[:, :, 1].astype(np.int16)
    r_ch = bgr[:, :, 2].astype(np.int16)
    # Fast vectorized horizontal-border mask for highlighted slots (2px tolerance).
    bright_mask = ((r_ch >= 115) & (g_ch >= 130) & (b_ch >= 65)).astype(np.uint8)
    bright_2px = np.maximum(bright_mask[:-1, :], bright_mask[1:, :])
    bright_2px = np.pad(bright_2px, ((0, 1), (0, 0)))

    for cand_w in (sw, wide_w):
        if cand_w >= w or sw >= h:
            continue
        if point is not None:
            px, py = point
            x_min = max(0, px - cand_w + 1)
            x_max = min(w - cand_w, px)
            y_min = max(0, py - sw + 1)
            y_max = min(h - sw, py)
        else:
            x_min, x_max = 0, w - cand_w
            y_min, y_max = 0, h - sw
        if x_min > x_max or y_min > y_max:
            continue

        # Fast horizontal integral projection to find rows/cols with a continuous bright top edge.
        row_integral = np.cumsum(
            np.pad(bright_2px[y_min:y_max + sw, x_min:x_max + cand_w], ((0, 0), (1, 0))),
            axis=1,
        )
        nx = x_max - x_min + 1
        ny = y_max - y_min + 1
        m = max(3, cand_w // 16)
        span = cand_w - 2 * m
        min_hits = int(span * 0.58)
        top_sums = row_integral[:ny, cand_w - m:cand_w - m + nx] - row_integral[:ny, m:m + nx]
        bot_sums = row_integral[sw - 2:ny + sw - 2, cand_w - m:cand_w - m + nx] - row_integral[sw - 2:ny + sw - 2, m:m + nx]
        ys, xs = np.where((top_sums >= min_hits) & (bot_sums >= min_hits))
        best = None
        best_score = -1.0
        for dy, dx in zip(ys, xs):
            x, y = int(x_min + dx), int(y_min + dy)
            if _is_highlighted_slot(bgr, x, y, cand_w, sw):
                # Prefer the sharpest border peak (handles 2px anti-aliased highlight borders).
                score = float(np.mean(g_ch[y, x + m:x + cand_w - m]) + np.mean(g_ch[y + sw - 1, x + m:x + cand_w - m]))
                if score > best_score:
                    best_score = score
                    best = (x, y, cand_w, sw)
        if best is not None:
            return best
    return None


def detect_tooltip(bgr: np.ndarray, geom: GridGeometry | None = None,
                   point: tuple[int, int] | None = None) -> DetectedTooltip | None:
    """Detect a scale-adaptive HUNGER tooltip beside a highlighted slot using relative contrast."""
    if geom is None:
        geom = estimate_grid_geometry(bgr)
    slot = find_highlighted_slot(bgr, geom, point=point)
    if slot is None:
        return None
    sx, sy, sw, sh = slot
    h, w = bgr.shape[:2]
    scale = geom.scale
    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY).astype(np.float32)

    min_panel_w = max(130, int(round(260 * scale)))
    max_panel_w = min(w - 2, int(round(780 * scale)))
    panel_header_h = max(40, int(round(81 * scale)))
    tol_x = max(5, int(round(14 * scale)))
    bg3_off = max(2, int(round(3 * scale)))
    bg12_off = max(5, int(round(12 * scale)))
    cat_y0, cat_y1 = max(8, int(round(20 * scale))), max(16, int(round(39 * scale)))
    title_y0, title_y1 = max(20, int(round(42 * scale))), max(40, int(round(81 * scale)))
    title_text_y0, title_text_y1 = max(24, int(round(50 * scale))), max(38, int(round(77 * scale)))

    # Search tooltip top-rule y from well above the slot (shifted bottom tooltips) to slightly below.
    y_start = max(0, sy - int(round(620 * scale)))
    y_end = min(h - panel_header_h, sy + int(round(45 * scale)))

    best_candidate: DetectedTooltip | None = None
    best_score = -1.0

    # Check right side of slot first (normal), then left side (right-edge flipped tooltips).
    for side in ("right", "left"):
        if side == "right":
            x_anchor = sx + sw + max(2, int(round(5 * scale)))
            if x_anchor + min_panel_w >= w:
                continue
        else:
            x_anchor = sx - max(2, int(round(5 * scale)))
            if x_anchor - min_panel_w <= 0:
                continue

        # Vectorized pre-filter of candidate rows so we only inspect rows with a sharp rule-to-bg12 drop!
        if side == "right":
            s_lo = max(sx + sw, x_anchor - max(3, int(round(6 * scale))))
            s_hi = min(w - min_panel_w, x_anchor + tol_x)
            if s_lo > s_hi:
                continue
            probe_x = s_lo + min_panel_w // 2
        else:
            e_lo = max(min_panel_w, x_anchor - tol_x)
            e_hi = min(sx - 1, x_anchor + max(3, int(round(6 * scale))))
            if e_lo > e_hi:
                continue
            probe_x = e_hi - min_panel_w // 2

        ys_band = np.arange(y_start, y_end + 1)
        if len(ys_band) == 0:
            continue
        p_rule = gray[ys_band, probe_x]
        p_bg12 = gray[ys_band + bg12_off, probe_x]
        cand_ys = ys_band[(p_bg12 <= 42.0) & (p_rule - p_bg12 >= 12.0)]

        for y_val in cand_ys:
            y = int(y_val)
            row_rule = gray[y]
            row_bg3 = gray[y + bg3_off]
            row_bg12 = gray[y + bg12_off]

            if side == "right":
                left = -1
                for x in range(s_lo, s_hi + 1):
                    if (x + 3 < w and row_rule[x] >= 22.0 and row_rule[x + 1] >= 22.0 and row_rule[x + 2] >= 22.0
                            and row_rule[x + 2] - row_bg12[x + 2] >= 10.0):
                        left = x
                        break
                if left < 0:
                    continue
                x = left + 2
                gaps = 0
                max_x = min(w, left + max_panel_w)
                while x < max_x:
                    g = row_rule[x]
                    bg12 = row_bg12[x]
                    ok = g >= 22.0 and g <= 145.0 and (bg12 < 24.0 or (bg12 < 42.0 and g - bg12 >= 11.0))
                    if not ok:
                        if x - left < max(16, int(round(30 * scale))) or gaps >= 12:
                            break
                        bridge = 0
                        while bridge < 4 and x + bridge < max_x:
                            if row_bg12[x + bridge] >= 40.0:
                                bridge = 0
                                break
                            gb = row_rule[x + bridge]
                            bb = row_bg12[x + bridge]
                            if gb >= 22.0 and gb <= 145.0 and (bb < 24.0 or (bb < 42.0 and gb - bb >= 11.0)):
                                break
                            bridge += 1
                        if bridge == 0 or x + bridge >= max_x or gaps + bridge > 12:
                            break
                        gaps += bridge
                        x += bridge
                        continue
                    x += 1
                right = x
            else:
                right = -1
                for x in range(e_hi, e_lo - 1, -1):
                    if (x >= 3 and row_rule[x] >= 22.0 and row_rule[x - 1] >= 22.0 and row_rule[x - 2] >= 22.0
                            and row_rule[x - 2] - row_bg12[x - 2] >= 10.0):
                        right = x + 1
                        break
                if right < 0:
                    continue
                x = right - 3
                gaps = 0
                min_x = max(0, right - max_panel_w)
                while x >= min_x:
                    g = row_rule[x]
                    bg12 = row_bg12[x]
                    ok = g >= 22.0 and g <= 145.0 and (bg12 < 24.0 or (bg12 < 42.0 and g - bg12 >= 11.0))
                    if not ok:
                        if right - x < max(16, int(round(30 * scale))) or gaps >= 12:
                            break
                        bridge = 0
                        while bridge < 4 and x - bridge >= min_x:
                            if row_bg12[x - bridge] >= 40.0:
                                bridge = 0
                                break
                            gb = row_rule[x - bridge]
                            bb = row_bg12[x - bridge]
                            if gb >= 22.0 and gb <= 145.0 and (bb < 24.0 or (bb < 42.0 and gb - bb >= 11.0)):
                                break
                            bridge += 1
                        if bridge == 0 or x - bridge < min_x or gaps + bridge > 12:
                            break
                        gaps += bridge
                        x -= bridge
                        continue
                    x -= 1
                left = x + 1

            pw = right - left
            if pw < min_panel_w or pw > max_panel_w:
                continue
            pad = max(4, int(round(8 * scale)))
            mean_rule = float(np.mean(row_rule[left + pad:right - pad]))
            mean_bg3 = float(np.mean(row_bg3[left + pad:right - pad]))
            mean_bg12 = float(np.mean(row_bg12[left + pad:right - pad]))
            contrast = mean_rule - mean_bg12
            if mean_bg12 > 36.0 or mean_bg3 > 38.0 or contrast < 15.0 or mean_rule - mean_bg3 < 12.0:
                continue

            # Verify category text row and title text row exist inside the dark header.
            cat_band = gray[y + cat_y0:y + cat_y1, left + pad:right - pad]
            title_band = gray[y + title_text_y0:y + title_text_y1, left + pad:right - pad]
            cat_ink = int(np.sum(cat_band > max(55.0, mean_bg12 + 40.0)))
            title_mask = title_band > max(120.0, mean_bg12 + 95.0)
            title_cols = np.where(np.any(title_mask, axis=0))[0]
            if cat_ink < max(8, int(round(18 * scale * scale))) or len(title_cols) < max(8, int(round(16 * scale))):
                continue
            t_start = int(title_cols[0]) + pad
            t_end = int(title_cols[-1]) + pad
            if t_start > int(round(65 * scale)) or t_end >= pw - pad:
                continue

            # Detect optional white stack badge beside title (relative to bright white interior).
            badge_y0 = y + max(24, int(round(53 * scale)))
            badge_y1 = y + max(32, int(round(72 * scale)))
            b_row = (gray[badge_y0, left + pad:right - pad] > 215.0) & (gray[badge_y1, left + pad:right - pad] > 215.0)
            badge_rect = None
            title_right = min(right, left + t_end + max(8, int(round(15 * scale))))
            min_bw = max(12, int(round(22 * scale)))
            max_bw = max(35, int(round(72 * scale)))
            idx = max(16, int(round(24 * scale)))
            while idx < len(b_row):
                if b_row[idx]:
                    s_idx = idx
                    while idx < len(b_row) and b_row[idx]:
                        idx += 1
                    bw = idx - s_idx
                    if min_bw <= bw <= max_bw:
                        abs_start = left + pad + s_idx
                        title_right = max(left + int(round(24 * scale)), abs_start - max(2, int(round(2 * scale))))
                        badge_rect = (
                            abs_start + 1,
                            y + title_y0 + max(4, int(round(9 * scale))),
                            max(8, bw - 2),
                            max(12, int(round(24 * scale))),
                        )
                        break
                idx += 1

            tx = left + max(6, int(round(12 * scale)))
            ty = y + title_y0
            tw = max(12, title_right - tx)
            th = max(18, title_y1 - title_y0)

            # Favor natural vertical alignment near the slot top (~9*scale px above slot)
            # over unrelated dark overlays far above the slot.
            dy_err = abs((sy - y) - 9.0 * scale)
            align_bonus = max(-30.0, 25.0 - dy_err * 0.5)
            score = contrast + align_bonus
            if score > best_score:
                best_score = score
                best_candidate = DetectedTooltip(
                    panel_rect=(left, y, pw, panel_header_h),
                    title_rect=(tx, ty, tw, th),
                    badge_rect=badge_rect,
                    slot_rect=slot,
                    scale=round(scale, 3),
                    rule_contrast=round(contrast, 1),
                )
    return best_candidate
