"""Relative-contrast, scale-adaptive tooltip and highlighted-slot detector (OpenCV)."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from core import vision_ops as cv2

from core.game_spec import GameSpec, get_active_game_spec
from core.vision_rules import compute_wide_slot_width
from vision_v2.geometry import GridGeometry, _is_highlighted_slot, estimate_grid_geometry


@dataclass(frozen=True)
class DetectedTooltip:
    panel_rect: tuple[int, int, int, int]   # Full tooltip panel bounding box (x, y, w, full_h)
    title_rect: tuple[int, int, int, int]
    badge_rect: tuple[int, int, int, int] | None
    slot_rect: tuple[int, int, int, int]
    scale: float
    rule_contrast: float


def find_highlighted_slot(bgr: np.ndarray, geom: GridGeometry,
                          point: tuple[int, int] | None = None,
                          *, spec: GameSpec | None = None) -> tuple[int, int, int, int] | None:
    """Locate the highlighted square (1x1) or wide (e.g. 2x1) slot via fast OpenCV inRange."""
    vspec = (spec or get_active_game_spec()).vision
    h, w = bgr.shape[:2]
    sw = geom.slot_size
    wide_w = compute_wide_slot_width(sw, geom.gutter, vspec)

    if point is not None:
        px, py = point
        rx0 = max(0, px - wide_w + 1)
        rx1 = min(w, px + wide_w)
        ry0 = max(0, py - sw + 1)
        ry1 = min(h, py + sw)
    else:
        rx0, ry0, rx1, ry1 = 0, 0, w, h

    roi = bgr[ry0:ry1, rx0:rx1]
    rh, rw = roi.shape[:2]
    if rh < sw or rw < sw:
        return None

    # Single SIMD threshold (0 or 255 -> 0 or 1).
    mask255 = cv2.inRange(roi, vspec.highlight.bgr_low, vspec.highlight.bgr_high)
    if cv2.countNonZero(mask255) < sw * 2:
        return None
    # Tighten full-frame search to the active highlight bounding box (30x faster on 1080p!).
    if point is None:
        ys_m, xs_m = np.nonzero(mask255)
        if ys_m.size < sw * 2:
            return None
        bx0 = max(0, int(xs_m.min()) - 2)
        by0 = max(0, int(ys_m.min()) - 2)
        bx1 = min(rw, int(xs_m.max()) + 3)
        by1 = min(rh, int(ys_m.max()) + 3)
        if (by1 - by0) < sw or (bx1 - bx0) < sw:
            return None
        if (bx1 - bx0) * (by1 - by0) < int(rw * rh * 0.85):
            rx0 += bx0
            ry0 += by0
            roi = roi[by0:by1, bx0:bx1]
            mask255 = mask255[by0:by1, bx0:bx1]
            rh, rw = roi.shape[:2]
    bright_h = np.zeros((rh, rw), dtype=np.uint8)
    _, bright_h[:-1, :] = cv2.threshold(cv2.max(mask255[:-1, :], mask255[1:, :]), 127, 1, cv2.THRESH_BINARY)
    bright_v = np.zeros((rh, rw), dtype=np.uint8)
    _, bright_v[:, :-1] = cv2.threshold(cv2.max(mask255[:, :-1], mask255[:, 1:]), 127, 1, cv2.THRESH_BINARY)
    g_ch = bgr[:, :, 1]
    inward = max(3, int(round(sw * 0.06)))
    in_bot = max(2, inward - 1)

    # Stage 1: Fast uint16 border-hit prefilter BEFORE allocating/computing 6 full-frame float32 contrast maps
    # (cuts unhighlighted 1920x1080 chest/stash layout scan from ~331 ms -> ~18 ms with 100% bit-identical output).
    hit_ratio = vspec.highlight.side_hit_ratio
    mv = max(3, sw // 16)
    span_v = sw - 2 * mv
    min_hits_v = int(span_v * hit_ratio)
    vsum = cv2.boxFilter(bright_v, cv2.CV_16U, (1, span_v), anchor=(0, 0),
                         normalize=False, borderType=cv2.BORDER_CONSTANT)

    contrast_ready = False
    top_diff = bot_diff = vl_con = vr_con = None

    for cand_w in (sw, wide_w):
        if cand_w > rw or sw > rh:
            continue
        m = max(3, cand_w // 16)
        span = cand_w - 2 * m
        min_hits = int(span * hit_ratio)
        if point is not None:
            x_min = max(0, (point[0] - rx0) - cand_w + 1)
            x_max = min(rw - cand_w, point[0] - rx0)
            y_min = max(0, (point[1] - ry0) - sw + 1)
            y_max = min(rh - sw, point[1] - ry0)
        else:
            x_min, x_max = 0, rw - cand_w
            y_min, y_max = 0, rh - sw
        if x_min > x_max or y_min > y_max:
            continue

        hsum = cv2.boxFilter(bright_h, cv2.CV_16U, (span, 1), anchor=(0, 0),
                             normalize=False, borderType=cv2.BORDER_CONSTANT)
        nx = x_max - x_min + 1
        ny = y_max - y_min + 1
        hit_cand = (
            (hsum[y_min:y_min + ny, x_min + m:x_min + m + nx] >= min_hits)
            & (hsum[y_min + sw - 2:y_min + sw - 2 + ny, x_min + m:x_min + m + nx] >= min_hits)
            & (vsum[y_min + mv:y_min + mv + ny, x_min:x_min + nx] >= min_hits_v)
            & (vsum[y_min + mv:y_min + mv + ny, x_min + cand_w - 2:x_min + cand_w - 2 + nx] >= min_hits_v)
        )
        if not np.any(hit_cand):
            continue

        if not contrast_ready:
            g_roi = roi[:, :, 1].astype(np.float32)
            gh2 = np.maximum(g_roi[:-1, :], g_roi[1:, :])
            gv2 = np.maximum(g_roi[:, :-1], g_roi[:, 1:])
            top_diff = np.zeros((rh, rw), dtype=np.float32)
            if rh - 1 > inward:
                top_diff[:rh - 1 - inward, :] = gh2[:rh - 1 - inward, :] - g_roi[inward:rh - 1, :]
            bot_diff = np.zeros((rh, rw), dtype=np.float32)
            if rh - 1 > in_bot:
                bot_diff[in_bot:rh - 1, :] = gh2[in_bot:, :] - g_roi[:rh - 1 - in_bot, :]
            left_diff = np.zeros((rh, rw), dtype=np.float32)
            if rw - 1 > inward:
                left_diff[:, :rw - 1 - inward] = gv2[:, :rw - 1 - inward] - g_roi[:, inward:rw - 1]
            right_diff = np.zeros((rh, rw), dtype=np.float32)
            if rw - 1 > in_bot:
                right_diff[:, in_bot:rw - 1] = gv2[:, in_bot:] - g_roi[:, :rw - 1 - in_bot]
            vl_con = cv2.boxFilter(left_diff, cv2.CV_32F, (1, span_v), anchor=(0, 0),
                                   normalize=True, borderType=cv2.BORDER_CONSTANT)
            vr_con = cv2.boxFilter(right_diff, cv2.CV_32F, (1, span_v), anchor=(0, 0),
                                   normalize=True, borderType=cv2.BORDER_CONSTANT)
            contrast_ready = True

        assert top_diff is not None and bot_diff is not None and vl_con is not None and vr_con is not None
        ht_con = cv2.boxFilter(top_diff, cv2.CV_32F, (span, 1), anchor=(0, 0),
                               normalize=True, borderType=cv2.BORDER_CONSTANT)
        hb_con = cv2.boxFilter(bot_diff, cv2.CV_32F, (span, 1), anchor=(0, 0),
                               normalize=True, borderType=cv2.BORDER_CONSTANT)
        con_ok = (
            hit_cand
            & (ht_con[y_min:y_min + ny, x_min + m:x_min + m + nx] >= 34.0)
            & (hb_con[y_min + sw - 2:y_min + sw - 2 + ny, x_min + m:x_min + m + nx] >= 34.0)
            & (vl_con[y_min + mv:y_min + mv + ny, x_min:x_min + nx] >= 34.0)
            & (vr_con[y_min + mv:y_min + mv + ny, x_min + cand_w - 2:x_min + cand_w - 2 + nx] >= 34.0)
        )
        ys, xs = np.where(con_ok)
        if len(ys) == 0:
            continue

        best = None
        best_score = -1.0
        for dy, dx in zip(ys, xs):
            x = int(rx0 + x_min + dx)
            y = int(ry0 + y_min + dy)
            if _is_highlighted_slot(bgr, x, y, cand_w, sw):
                score = float(np.mean(g_ch[y, x + m:x + cand_w - m]) + np.mean(g_ch[y + sw - 1, x + m:x + cand_w - m]))
                if score > best_score:
                    best_score = score
                    best = (x, y, cand_w, sw)
        if best is not None:
            return best
    return None


def _find_panel_bottom(gray: np.ndarray, left: int, top: int, width: int, scale: float) -> int:
    """Locate the bottom horizontal rule of a dark tooltip panel for accurate slot-occlusion bounds."""
    h, w = gray.shape
    pad = max(6, int(round(12 * scale)))
    x0 = left + pad
    x1 = min(w - 1, left + width - pad)
    if x1 - x0 < 20:
        return min(h, top + max(80, int(round(150 * scale))))
    in_off = max(3, int(round(6 * scale)))
    y_min = min(h - 3, top + max(50, int(round(95 * scale))))
    y_max = min(h - 3, top + int(round(640 * scale)))
    if y_min >= y_max:
        return min(h, top + max(80, int(round(150 * scale))))

    # Vectorized search for the first full-width bottom rule below a dark interior.
    band = gray[y_min:y_max + 2, x0:x1]
    row_b = np.maximum(band[:-1, :], band[1:, :])
    row_in = gray[y_min - in_off:y_max + 1 - in_off, x0:x1]
    frac = np.mean((row_b >= 22.0) & (row_b - row_in >= 12.0), axis=1)
    mean_b = np.mean(row_b, axis=1)
    mean_in = np.mean(row_in, axis=1)
    hits = np.where((frac >= 0.84) & (mean_in <= 22.0) & (mean_b - mean_in >= 14.0))[0]
    if len(hits) > 0:
        # Take the peak row inside the first contiguous bottom-border cluster (within 5px).
        first = int(hits[0])
        cluster = hits[hits <= first + 5]
        best_i = int(cluster[int(np.argmax(mean_b[cluster] - mean_in[cluster]))])
        return min(h, y_min + best_i + 1)
    # Fallback: estimate dark body extent down from header until interior brightens or ends.
    return min(h, top + max(80, int(round(160 * scale))))


def detect_tooltip(bgr: np.ndarray, geom: GridGeometry | None = None,
                   point: tuple[int, int] | None = None,
                   *, slot: tuple[int, int, int, int] | None = None,
                   gray: np.ndarray | None = None) -> DetectedTooltip | None:
    """Detect a scale-adaptive HUNGER tooltip beside a highlighted slot using relative contrast."""
    if geom is None:
        geom = estimate_grid_geometry(bgr)
    if slot is None:
        slot = find_highlighted_slot(bgr, geom, point=point)
    if slot is None:
        return None
    sx, sy, sw, sh = slot
    h, w = bgr.shape[:2]
    scale = geom.scale
    if gray is None:
        gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY).astype(np.float32)
    edge_grace = max(4, int(round(6 * scale)))

    min_panel_w = max(130, int(round(260 * scale)))
    max_panel_w = min(w - 2, int(round(780 * scale)))
    panel_header_h = max(40, int(round(81 * scale)))
    tol_x = max(5, int(round(14 * scale)))
    bg3_off = max(2, int(round(3 * scale)))
    bg12_off = max(5, int(round(12 * scale)))
    cat_y0, cat_y1 = max(8, int(round(20 * scale))), max(16, int(round(39 * scale)))
    title_y0, title_y1 = max(20, int(round(42 * scale))), max(40, int(round(81 * scale)))
    title_text_y0, title_text_y1 = max(24, int(round(50 * scale))), max(38, int(round(77 * scale)))

    y_start = max(0, sy - int(round(620 * scale)))
    y_end = min(h - panel_header_h, sy + int(round(45 * scale)))

    best_candidate: DetectedTooltip | None = None
    best_score = -1.0

    for side in ("right", "left"):
        if side == "right":
            x_anchor = sx + sw + max(2, int(round(5 * scale)))
            if x_anchor + min_panel_w >= w:
                continue
            s_lo = max(sx + sw, x_anchor - max(3, int(round(6 * scale))))
            s_hi = min(w - min_panel_w, x_anchor + tol_x)
            if s_lo > s_hi:
                continue
            probe_x = s_lo + min_panel_w // 2
        else:
            x_anchor = sx - max(2, int(round(5 * scale)))
            if x_anchor - min_panel_w <= 0:
                continue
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
                    in_edge = (x - left) < edge_grace
                    ok = g >= 22.0 and g <= 145.0 and (
                        bg12 < 24.0
                        or (bg12 < 42.0 and g - bg12 >= 11.0)
                        or (in_edge and bg12 < 65.0 and g - bg12 >= 8.0)
                    )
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
                    in_edge = (right - 1 - x) < edge_grace
                    ok = g >= 22.0 and g <= 145.0 and (
                        bg12 < 24.0
                        or (bg12 < 42.0 and g - bg12 >= 11.0)
                        or (in_edge and bg12 < 65.0 and g - bg12 >= 8.0)
                    )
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

            cat_band = bgr[y + cat_y0:y + cat_y1, left + pad:right - pad].max(axis=2)
            title_band = bgr[y + title_text_y0:y + title_text_y1, left + pad:right - pad].max(axis=2)
            cat_ink = int(np.sum(cat_band > max(55.0, mean_bg12 + 40.0)))
            title_mask = title_band > max(120.0, mean_bg12 + 95.0)
            title_cols = np.where(np.any(title_mask, axis=0))[0]
            if cat_ink < max(8, int(round(18 * scale * scale))) or len(title_cols) < max(6, int(round(10 * scale))):
                continue
            t_start = int(title_cols[0]) + pad
            max_title_gap = max(36, int(round(60 * scale)))
            last_col = int(title_cols[0])
            for tc in title_cols[1:]:
                tci = int(tc)
                if tci - last_col > max_title_gap:
                    break
                last_col = tci
            t_end = last_col + pad
            if t_start > int(round(65 * scale)) or t_end >= pw - pad:
                continue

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
                        b_left = abs_start
                        while (b_left > left + int(round(24 * scale))
                               and (gray[badge_y0, b_left - 1] > 90.0 or gray[badge_y1, b_left - 1] > 90.0)):
                            b_left -= 1
                        title_right = max(left + int(round(24 * scale)), b_left - max(2, int(round(2 * scale))))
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

            dy_err = abs((sy - y) - 9.0 * scale)
            align_bonus = max(-30.0, 25.0 - dy_err * 0.5)
            score = contrast + align_bonus
            if score > best_score:
                best_score = score
                panel_bottom = _find_panel_bottom(gray, left, y, pw, scale)
                full_h = max(panel_header_h, panel_bottom - y)
                best_candidate = DetectedTooltip(
                    panel_rect=(left, y, pw, full_h),
                    title_rect=(tx, ty, tw, th),
                    badge_rect=badge_rect,
                    slot_rect=slot,
                    scale=round(scale, 3),
                    rule_contrast=round(contrast, 1),
                )
    return best_candidate
