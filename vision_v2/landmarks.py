"""Scale-adaptive UI landmark detection and landmark-anchored region restoration."""

from __future__ import annotations

from dataclasses import dataclass, replace

import numpy as np

from core import vision_ops as cv2

from core.game_spec import GameSpec, get_active_game_spec
from core.vision_rules import synthesize_mosaic_base
from vision_v2.geometry import (
    SHOP_PRICE_PITCH_RATIO,
    DetectedCell,
    DetectedGrid,
    GridGeometry,
    _bottom_border_ratio,
    _fast_cell_ok,
    _find_lattice_grids,
    _find_wide_lattice_grids,
    _is_highlighted_slot,
    _overlap_ratio,
    _precompute_border_maps,
    estimate_grid_geometry,
    make_visible_cell,
    rect_overlap_fraction,
)
from vision_v2.tooltip import DetectedTooltip, detect_tooltip, find_highlighted_slot


@dataclass(frozen=True)
class BagLandmark:
    x: int
    y: int
    score: float
    side: str  # "right" or "left"


_TMPL_CACHE: dict[tuple[str, int], np.ndarray] = {}


def _bag_icon_template(scale: float, *, spec: GameSpec | None = None) -> np.ndarray:
    """Synthesize the game's mosaic inventory header landmark icon at any UI scale (cached)."""
    active = spec or get_active_game_spec()
    lm = active.vision.landmark
    tw = max(11, int(round(lm.base_size * scale)))
    cache_key = (active.game_id, tw)
    cached = _TMPL_CACHE.get(cache_key)
    if cached is not None:
        return cached
    base = np.asarray(synthesize_mosaic_base(lm), dtype=np.float32)
    tmpl = cv2.resize(base, (tw, tw), interpolation=cv2.INTER_AREA)
    _TMPL_CACHE[cache_key] = tmpl
    return tmpl


def find_bag_landmark(bgr: np.ndarray, geom: GridGeometry, *,
                      gray_u8: np.ndarray | None = None,
                      spec: GameSpec | None = None) -> BagLandmark | None:
    """Locate the game's UI mosaic landmark icon anywhere in the UI body via coarse-to-fine NCC."""
    active = spec or get_active_game_spec()
    lm_spec = active.vision.landmark
    h, w = bgr.shape[:2]
    if gray_u8 is None:
        gray_u8 = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    tmpl = _bag_icon_template(geom.scale, spec=active)
    th, tw = tmpl.shape[:2]
    y0, y1 = int(h * 0.06), int(h * 0.82)
    x0, x1 = 0, int(w * 0.88)
    if x1 - x0 <= tw + 4 or y1 - y0 <= th + 4:
        return None

    roi_u8 = gray_u8[y0:y1, x0:x1]
    # Coarse 0.5x search when wide (>= 960 px) cuts latency from ~35 ms to < 2 ms
    # with identical peak accuracy after full-resolution refinement.
    if w >= 960 and tw >= 16:
        small_roi = roi_u8[::2, ::2].astype(np.float32)
        small_tmpl = cv2.resize(tmpl, (max(8, tw // 2), max(8, th // 2)), interpolation=cv2.INTER_AREA)
        res_small = cv2.matchTemplate(small_roi, small_tmpl, cv2.TM_CCOEFF_NORMED)
        # Inspect top-3 coarse peaks in case a synthetic bright shape competes at 0.5x.
        rc = res_small.copy()
        stw, sth = small_tmpl.shape[1], small_tmpl.shape[0]
        best: BagLandmark | None = None
        for _ in range(3):
            _, mv, _, ml = cv2.minMaxLoc(rc)
            if mv < lm_spec.coarse_threshold:
                break
            cv2.rectangle(rc, (max(0, ml[0] - stw), max(0, ml[1] - sth)), (ml[0] + stw, ml[1] + sth), -1.0, -1)
            cx, cy = ml[0] * 2, ml[1] * 2
            pad = max(12, tw // 2)
            rx0 = max(0, cx - pad)
            ry0 = max(0, cy - pad)
            rx1 = min(roi_u8.shape[1], cx + tw + pad)
            ry1 = min(roi_u8.shape[0], cy + th + pad)
            if rx1 - rx0 <= tw or ry1 - ry0 <= th:
                continue
            sub_res = cv2.matchTemplate(roi_u8[ry0:ry1, rx0:rx1].astype(np.float32), tmpl, cv2.TM_CCOEFF_NORMED)
            _, fval, _, floc = cv2.minMaxLoc(sub_res)
            if fval < lm_spec.min_match_score:
                continue
            mx = x0 + rx0 + floc[0]
            my = y0 + ry0 + floc[1]
            patch = gray_u8[my:my + th, mx:mx + tw]
            if float(np.percentile(patch, 95)) < 140.0 or float(np.percentile(patch, 95) - np.percentile(patch, 25)) < 65.0:
                continue
            cx_full = mx + tw // 2
            cy_full = my + th // 2
            side = "left" if cx_full < int(w * lm_spec.left_side_max_x_ratio) else "right"
            cand = BagLandmark(x=cx_full, y=cy_full, score=round(float(fval), 3), side=side)
            if best is None or cand.score > best.score:
                best = cand
        return best

    res = cv2.matchTemplate(roi_u8.astype(np.float32), tmpl, cv2.TM_CCOEFF_NORMED)
    _, max_val, _, max_loc = cv2.minMaxLoc(res)
    if max_val < lm_spec.min_match_score:
        return None
    mx, my = x0 + max_loc[0], y0 + max_loc[1]
    patch = gray_u8[my:my + th, mx:mx + tw]
    if float(np.percentile(patch, 95)) < 140.0 or float(np.percentile(patch, 95) - np.percentile(patch, 25)) < 65.0:
        return None
    cx_full = mx + tw // 2
    cy_full = my + th // 2
    side = "left" if cx_full < int(w * 0.25) else "right"
    return BagLandmark(x=cx_full, y=cy_full, score=round(float(max_val), 3), side=side)


def _cell_visible_near(bgr: np.ndarray, maps: tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray],
                       h: int, w: int, sx: int, sy: int, sw: int) -> tuple[bool, int, int, float]:
    """Check whether a slot at (sx, sy) is fully visible (normal or highlighted, +-1px tolerance)."""
    ok, score = _fast_cell_ok(maps, h, w, sx, sy, sw)
    if ok:
        return True, sx, sy, score
    if _is_highlighted_slot(bgr, sx, sy, sw, sw):
        return True, sx, sy, 0.95
    for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
        ok2, s2 = _fast_cell_ok(maps, h, w, sx + dx, sy + dy, sw)
        if ok2:
            return True, sx + dx, sy + dy, s2
        if _is_highlighted_slot(bgr, sx + dx, sy + dy, sw, sw):
            return True, sx + dx, sy + dy, 0.95
    return False, sx, sy, 0.0


def restore_bag_grid(bgr: np.ndarray, gray_u8: np.ndarray, geom: GridGeometry,
                     maps: tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray],
                     lm: BagLandmark, *, tooltip: DetectedTooltip | None = None,
                     read_qty: bool = True) -> DetectedGrid | None:
    """Restore the full ordinary bag lattice anchored strictly from the '아이템' landmark.

    Tooltip-occluded cells are retained with blocked=True, occluded=True, empty=False
    and are NEVER marked empty or treated as zero stock.
    """
    h, w = gray_u8.shape
    pitch, sw = geom.pitch, geom.slot_size
    max_cols = 12 if lm.side == "left" else 10
    base_x = lm.x
    base_y = lm.y + int(round(29.0 * geom.scale))

    # Micro-refine (base_x, base_y) within +-2px if exact anchor has fewer visible frames.
    bx0, by0 = base_x, base_y
    best_hits = -1
    for dy in (0, -1, 1, -2, 2):
        for dx in (0, -1, 1, -2, 2):
            tx, ty = base_x + dx, base_y + dy
            if tx < 2 or ty < 2 or tx + sw >= w - 1 or ty + sw >= h - 1:
                continue
            hits = 0
            for c in range(max_cols):
                sx = tx + c * pitch
                if sx + sw >= w - 1:
                    break
                ok, _ = _fast_cell_ok(maps, h, w, sx, ty, sw)
                if ok or _is_highlighted_slot(bgr, sx, ty, sw, sw):
                    hits += 1
            if hits > best_hits:
                best_hits = hits
                bx0, by0 = tx, ty
            if dx == 0 and dy == 0 and hits >= 4:
                break
        if best_hits >= 4 and bx0 == base_x and by0 == base_y:
            break

    # Detect exact vertical row pitch: standard (84px) vs Shop price-row pitch (~114px at FHD).
    def _scan_row(r: int, sy: int) -> tuple[list[tuple[str, DetectedCell]], int, int]:
        row_items: list[tuple[str, DetectedCell]] = []
        vis_count = 0
        bot_occ_count = 0
        for c in range(max_cols):
            sx = bx0 + c * pitch
            if sx + sw >= w - 1:
                break
            vis, fx, fy, sc = _cell_visible_near(bgr, maps, h, w, sx, sy, sw)
            if vis:
                cell = make_visible_cell(bgr, fx, fy, sw, sw, r, c, sc, read_qty=read_qty)
                row_items.append(("vis", cell))
                vis_count += 1
            else:
                overlaps_tip = (
                    tooltip is not None
                    and rect_overlap_fraction((sx, sy, sw, sw), tooltip.panel_rect) >= 0.08
                )
                bot_vis = _bottom_border_ratio(gray_u8, maps, sx, sy, sw) >= 0.68
                if overlaps_tip or bot_vis:
                    tag = "occ_bot" if bot_vis else "occ_tip"
                    if bot_vis:
                        bot_occ_count += 1
                    cell = DetectedCell(sx, sy, sw, sw, r, c, False, True, False, 0.0, 0.0, occluded=True)
                    row_items.append((tag, cell))
                else:
                    cell = DetectedCell(sx, sy, sw, sw, r, c, False, True, False, 0.0, 0.0, occluded=False)
                    row_items.append(("none", cell))
        return row_items, vis_count, bot_occ_count

    row_states: list[list[tuple[str, DetectedCell]]] = []
    row_pitch_y = pitch
    if by0 + sw < h - 1:
        r0_items, r0_vis, _r0_bot = _scan_row(0, by0)
        if r0_vis > 0:
            row_states.append(r0_items)

    if row_states:
        # Check Row 1 at standard pitch first; if empty, probe Shop price-row pitch (~1.357 * pitch).
        sy_std = by0 + pitch
        r1_items: list[tuple[str, DetectedCell]] = []
        r1_vis, r1_bot = 0, 0
        if sy_std + sw < h - 1:
            r1_items, r1_vis, r1_bot = _scan_row(1, sy_std)
        if r1_vis == 0 and r1_bot < 2:
            exp_shop_py = int(round(pitch * SHOP_PRICE_PITCH_RATIO))
            best_shop: tuple[int, int, int, list[tuple[str, DetectedCell]]] | None = None
            for d in (0, -1, 1, -2, 2, -3, 3):
                cand_py = exp_shop_py + d
                sy_s = by0 + cand_py
                if sy_s + sw >= h - 1:
                    continue
                s_items, s_vis, s_bot = _scan_row(1, sy_s)
                if s_vis > 0 or s_bot >= 2:
                    if best_shop is None or (s_vis, s_bot) > (best_shop[0], best_shop[1]):
                        best_shop = (s_vis, s_bot, cand_py, s_items)
                    if d == 0 and s_vis >= 3:
                        break
            if best_shop is not None:
                r1_vis, r1_bot, row_pitch_y, r1_items = best_shop

        if r1_vis > 0 or r1_bot >= 2:
            row_states.append(r1_items)
            # Scan remaining rows (up to 6 total rows for large upgraded bags / shop views)
            for r in range(2, 6):
                sy = by0 + r * row_pitch_y
                if sy + sw >= h - 1:
                    break
                ri, rv, rb = _scan_row(r, sy)
                if rv == 0 and rb < 2:
                    break
                row_states.append(ri)

    if not row_states:
        return None

    # Reconstruct exact per-row column extent:
    # - Any non-final row must span all max_cols columns (gaps inside are occluded, never empty!).
    # - The final row extends to the rightmost slot that is visible OR (tooltip-occluded with
    #   contiguous bottom border peeking out from a visible slot).
    final_cells: list[DetectedCell] = []
    n_rows = len(row_states)
    max_col_used = 0
    for r, row_items in enumerate(row_states):
        if r < n_rows - 1:
            end_col = len(row_items) - 1
        else:
            last_valid = -1
            for idx, (tag, _) in enumerate(row_items):
                if tag == "vis":
                    last_valid = idx
                elif tag == "occ_bot" and (last_valid == idx - 1):
                    last_valid = idx
            # Also handle the case where row 0 is the only row and tooltip covers trailing slots with bottom edge:
            end_col = last_valid
        if end_col < 0:
            break
        max_col_used = max(max_col_used, end_col + 1)
        for idx in range(end_col + 1):
            tag, cell = row_items[idx]
            if tag == "vis":
                final_cells.append(cell)
            else:
                final_cells.append(replace(cell, empty=False, blocked=True, occluded=True))

    if sum(not c.blocked for c in final_cells) < 1:
        return None
    return DetectedGrid(
        cells=tuple(final_cells),
        origin=(bx0, by0),
        rows=max(c.row for c in final_cells) + 1,
        cols=max_col_used,
        cell_w=sw,
        cell_h=sw,
        pitch=pitch,
        region="bag",
        pitch_y=row_pitch_y,
    )


def _has_safe_padlock_badge(gray_u8: np.ndarray, h: int, w: int, x: int, y: int, sw: int) -> bool:
    """Verify the bright diamond padlock emblem centered on a safe-pocket slot's bottom border."""
    pad_y0 = max(0, y + sw - max(8, int(round(sw * 0.16))))
    pad_y1 = min(h, y + sw + max(5, int(round(sw * 0.11))))
    pad_x0 = max(0, x + int(round(sw * 0.37)))
    pad_x1 = min(w, x + sw - int(round(sw * 0.37)))
    if pad_y1 - pad_y0 < 5 or pad_x1 - pad_x0 < 5:
        return False
    badge = gray_u8[pad_y0:pad_y1, pad_x0:pad_x1]
    flat = badge.ravel()
    hi_idx = max(0, flat.size - max(2, flat.size // 10))
    pad_p90 = float(np.partition(flat, hi_idx)[hi_idx])
    if pad_p90 < 115.0:
        return False
    # Compare against dark outer margin right below the left/right bottom flanks so bright background never spoofs a padlock.
    out_y = min(h - 1, y + sw + max(2, int(round(sw * 0.04))))
    m = max(2, sw // 16)
    flank_end = max(m + 3, int(round(sw * 0.32)))
    left_out = gray_u8[out_y, max(0, x + m):min(w, x + flank_end)]
    right_out = gray_u8[out_y, max(0, x + sw - flank_end):min(w, x + sw - m)]
    if left_out.size == 0 or right_out.size == 0:
        return False
    outer_med = 0.5 * (float(np.median(left_out)) + float(np.median(right_out)))
    return (pad_p90 - outer_med) >= 42.0


def _safe_padlock_cell_ok(
    bgr: np.ndarray,
    gray_u8: np.ndarray,
    maps: tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray],
    h: int,
    w: int,
    x: int,
    y: int,
    sw: int,
) -> tuple[bool, float]:
    """Check a 1:1 square safe-pocket ('금고') slot whose bottom border center holds a padlock emblem.

    Explicitly requires the 1:1 right vertical border at `x + sw - 1` so 2:1 wide '보관 무기' weapon slots
    (`164x80`) are 100% rejected.
    """
    if x < 2 or y < 2 or x + sw >= w - 1 or y + sw >= h - 1:
        return False, 0.0
    if not _has_safe_padlock_badge(gray_u8, h, w, x, y, sw):
        return False, 0.0
    if _is_highlighted_slot(bgr, x, y, sw, sw):
        return True, 0.95
    m = max(2, sw // 16)
    span = sw - 2 * m
    if span < 6:
        return False, 0.0
    min_hits = int(span * 0.58)
    h_edge, _, h_sum, v_sum = maps
    xm = x + m
    ym = y + m
    t_hits = max(int(h_sum[y, xm]), int(h_sum[y - 1, xm]))
    if t_hits < min_hits:
        return False, 0.0
    l_hits = max(int(v_sum[ym, x]), int(v_sum[ym, x - 1]))
    if l_hits < min_hits:
        return False, 0.0
    r_hits = max(int(v_sum[ym, x + sw - 1]), int(v_sum[ym, x + sw - 2]))
    if r_hits < min_hits:
        return False, 0.0
    flank_end = max(m + 4, int(round(sw * 0.34)))
    lx0, lx1 = x + m, x + flank_end
    rx0, rx1 = x + sw - flank_end, x + sw - m
    flank_span = max(1, (lx1 - lx0) + (rx1 - rx0))
    by1 = y + sw - 1
    by2 = y + sw - 2
    b_flank_1 = int(h_edge[by1, lx0:lx1].sum()) + int(h_edge[by1, rx0:rx1].sum())
    b_flank_2 = int(h_edge[by2, lx0:lx1].sum()) + int(h_edge[by2, rx0:rx1].sum())
    b_flank = max(b_flank_1, b_flank_2)
    if b_flank < int(flank_span * 0.55):
        return False, 0.0
    b_equiv = (b_flank / float(flank_span)) * span
    exact_align_bonus = 0.002 * (int(h_sum[y, xm]) + b_flank_1) / float(span)
    return True, float(t_hits + b_equiv + l_hits + r_hits) / (4.0 * span) + exact_align_bonus


def _safe_cell_visible_near(
    bgr: np.ndarray,
    gray_u8: np.ndarray,
    maps: tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray],
    h: int,
    w: int,
    sx: int,
    sy: int,
    sw: int,
    *,
    allow_plain_square: bool = False,
) -> tuple[bool, int, int, float]:
    ok, sc = _safe_padlock_cell_ok(bgr, gray_u8, maps, h, w, sx, sy, sw)
    if ok:
        return True, sx, sy, sc
    for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
        ok2, sc2 = _safe_padlock_cell_ok(bgr, gray_u8, maps, h, w, sx + dx, sy + dy, sw)
        if ok2:
            return True, sx + dx, sy + dy, sc2
    if allow_plain_square:
        return _cell_visible_near(bgr, maps, h, w, sx, sy, sw)
    return False, sx, sy, 0.0


def restore_safe_pocket_grid(
    bgr: np.ndarray,
    gray_u8: np.ndarray,
    geom: GridGeometry,
    maps: tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray],
    bx0: int,
    by0: int,
    bag_grid: DetectedGrid | None,
    *,
    tooltip: DetectedTooltip | None = None,
    read_qty: bool = True,
) -> DetectedGrid | None:
    """Restore the death-protected '금고' (`safe_pocket`) grid located below `bag` and `보관 무기`."""
    h, w = gray_u8.shape
    pitch, sw = geom.pitch, geom.slot_size
    if bx0 < 2 or bx0 + sw >= w - 1:
        return None
    bag_bot = (bag_grid.origin[1] + bag_grid.rows * bag_grid.pitch_y) if bag_grid is not None else (by0 + pitch)
    y_min = max(2, bag_bot + int(round(1.85 * pitch)))
    y_max = min(h - sw - 2, bag_bot + int(round(4.65 * pitch)))
    if y_min >= y_max:
        return None

    max_safe_cols = 6
    best_y = -1
    best_score = 0.0
    for y in range(y_min, y_max + 1, 2):
        row_sc = 0.0
        for c in range(min(3, max_safe_cols)):
            sx = bx0 + c * pitch
            if sx + sw >= w - 1:
                break
            ok, sc = _safe_padlock_cell_ok(bgr, gray_u8, maps, h, w, sx, y, sw)
            if ok:
                row_sc += sc
        if row_sc > best_score:
            best_score = row_sc
            best_y = y

    if best_y < 0 or best_score <= 0.0:
        return None

    ry_best = best_y
    rscore_best = best_score
    for y in range(max(y_min, best_y - 2), min(y_max, best_y + 2) + 1):
        row_sc = 0.0
        for c in range(min(3, max_safe_cols)):
            sx = bx0 + c * pitch
            if sx + sw >= w - 1:
                break
            ok, sc = _safe_padlock_cell_ok(bgr, gray_u8, maps, h, w, sx, y, sw)
            if ok:
                row_sc += sc
        if row_sc > rscore_best:
            rscore_best = row_sc
            ry_best = y

    final_cells: list[DetectedCell] = []
    max_col_used = 0
    for r in range(2):
        sy = ry_best + r * pitch
        if sy + sw >= h - 1:
            break
        row_items: list[tuple[str, DetectedCell]] = []
        padlock_hits = 0
        for c in range(max_safe_cols):
            sx = bx0 + c * pitch
            if sx + sw >= w - 1:
                break
            vis, fx, fy, sc = _safe_cell_visible_near(
                bgr, gray_u8, maps, h, w, sx, sy, sw, allow_plain_square=(padlock_hits > 0)
            )
            if vis:
                if _has_safe_padlock_badge(gray_u8, h, w, fx, fy, sw):
                    padlock_hits += 1
                cell = make_visible_cell(bgr, fx, fy, sw, sw, r, c, sc, read_qty=read_qty)
                row_items.append(("vis", cell))
            else:
                overlaps_tip = (
                    tooltip is not None
                    and rect_overlap_fraction((sx, sy, sw, sw), tooltip.panel_rect) >= 0.08
                )
                if overlaps_tip:
                    cell = DetectedCell(sx, sy, sw, sw, r, c, False, True, False, 0.0, 0.0, occluded=True)
                    row_items.append(("occ_tip", cell))
                else:
                    cell = DetectedCell(sx, sy, sw, sw, r, c, False, True, False, 0.0, 0.0, occluded=False)
                    row_items.append(("none", cell))
        if padlock_hits == 0:
            break
        last_vis = -1
        for idx, (tag, _) in enumerate(row_items):
            if tag == "vis":
                last_vis = idx
        if last_vis < 0:
            break
        max_col_used = max(max_col_used, last_vis + 1)
        for idx in range(last_vis + 1):
            tag, cell = row_items[idx]
            if tag == "vis":
                final_cells.append(cell)
            else:
                final_cells.append(replace(cell, empty=False, blocked=True, occluded=True))

    if sum(not c.blocked for c in final_cells) < 1:
        return None
    return DetectedGrid(
        cells=tuple(final_cells),
        origin=(bx0, ry_best),
        rows=max(c.row for c in final_cells) + 1,
        cols=max_col_used,
        cell_w=sw,
        cell_h=sw,
        pitch=pitch,
        region="safe_pocket",
        pitch_y=pitch,
    )


def _restore_split_player_row(bgr: np.ndarray, maps: tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray],
                              geom: GridGeometry, x0: int, y_min: int, y_max: int,
                              cols_range: range, region: str, *,
                              tooltip: DetectedTooltip | None = None,
                              read_qty: bool = True) -> DetectedGrid | None:
    """Locate a 1-row right-side player panel (equipment: 9 cols, tool_belt: cols 4..7) anchored on lm.x."""
    h, w = bgr.shape[:2]
    pitch, sw = geom.pitch, geom.slot_size
    y0 = max(2, y_min)
    y1 = min(h - sw - 2, y_max)
    if y0 >= y1:
        return None

    # Fast coarse vertical scan (step 2 px) followed by +-2 px fine search.
    best_y, best_hits = -1, 0
    for y in range(y0, y1 + 1, 2):
        hits = 0
        for c in cols_range:
            sx = x0 + c * pitch
            if sx + sw >= w - 1:
                break
            ok, _ = _fast_cell_ok(maps, h, w, sx, y, sw)
            if ok or _is_highlighted_slot(bgr, sx, y, sw, sw):
                hits += 1
        if hits > best_hits:
            best_hits = hits
            best_y = y
    if best_hits < 2 or best_y < 0:
        return None

    # Refine y within +-2 px.
    ry_best, rhits = best_y, best_hits
    for y in range(max(y0, best_y - 2), min(y1, best_y + 2) + 1):
        hits = 0
        for c in cols_range:
            sx = x0 + c * pitch
            if sx + sw >= w - 1:
                break
            ok, _ = _fast_cell_ok(maps, h, w, sx, y, sw)
            if ok or _is_highlighted_slot(bgr, sx, y, sw, sw):
                hits += 1
        if hits > rhits:
            rhits = hits
            ry_best = y

    cells: list[DetectedCell] = []
    start_c = cols_range.start
    for local_c, c in enumerate(cols_range):
        sx = x0 + c * pitch
        if sx + sw >= w - 1:
            break
        vis, fx, fy, sc = _cell_visible_near(bgr, maps, h, w, sx, ry_best, sw)
        if vis:
            cells.append(make_visible_cell(bgr, fx, fy, sw, sw, 0, local_c, sc, read_qty=read_qty))
        else:
            overlaps_tip = (
                tooltip is not None
                and rect_overlap_fraction((sx, ry_best, sw, sw), tooltip.panel_rect) >= 0.08
            )
            cells.append(DetectedCell(sx, ry_best, sw, sw, 0, local_c, False, True, False, 0.0, 0.0, occluded=overlaps_tip))
    while cells and cells[-1].blocked and not cells[-1].occluded:
        cells.pop()
    if sum(not c.blocked for c in cells) < 2:
        return None
    # Mark any internal blocked slots between visible slots as occluded.
    cells = [replace(c, occluded=True, empty=False) if c.blocked else c for c in cells]
    return DetectedGrid(
        cells=tuple(cells),
        origin=(x0 + start_c * pitch, ry_best),
        rows=1,
        cols=len(cells),
        cell_w=sw,
        cell_h=sw,
        pitch=pitch,
        region=region,
    )


def _restore_standalone_right_panels(bgr: np.ndarray, gray_u8: np.ndarray, geom: GridGeometry,
                                     maps: tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray],
                                     *, read_qty: bool = True) -> list[DetectedGrid]:
    """Detect standalone inventory's right-side vertical equipment columns (4+5) and bottom-right tool belt (1x4)."""
    h, w = gray_u8.shape
    sw, pitch = geom.slot_size, geom.pitch
    results: list[DetectedGrid] = []

    # 1. Bottom-right tool belt (4 square slots in a horizontal row, y >= 62% h, x >= 60% w).
    tb_grids = _find_lattice_grids(
        bgr, gray_u8, geom, maps,
        (int(w * 0.60), w - 2), (int(h * 0.62), h - 2),
        read_qty=read_qty, max_x_phases=2, max_y_phases=2,
    )
    for g in tb_grids:
        if g.rows == 1 and 2 <= g.cols <= 6:
            results.append(replace(g, region="tool_belt"))

    # 2. Upper-right vertical equipment columns (standalone uses ~96*scale vertical pitch, not 84*scale).
    x0, x1 = int(w * 0.58), w - sw - 2
    y0, y1 = int(h * 0.10), int(h * 0.68)
    if x1 <= x0 or y1 <= y0:
        return results
    v_edge = maps[1]
    v_col = v_edge[y0:y1, :].sum(axis=0, dtype=np.int32).astype(np.float64)
    col_score = v_col[x0:x1] + v_col[x0 + sw - 2:x1 + sw - 2]
    # Find up to 2 strong well-separated x-columns (> 2*pitch apart).
    picked_xs: list[int] = []
    order = np.argsort(col_score)[::-1]
    for idx in order:
        if col_score[idx] < sw * 1.5:
            break
        cx = x0 + int(idx)
        if all(abs(cx - px) > pitch * 2 for px in picked_xs):
            picked_xs.append(cx)
            if len(picked_xs) >= 2:
                break
    picked_xs.sort()
    for cx in picked_xs:
        col_cells: list[DetectedCell] = []
        y = y0
        while y <= y1 - sw:
            vis, fx, fy, sc = _cell_visible_near(bgr, maps, h, w, cx, y, sw)
            if vis:
                col_cells.append(make_visible_cell(bgr, fx, fy, sw, sw, len(col_cells), 0, sc, read_qty=read_qty))
                y = fy + sw + max(4, geom.gutter)
            else:
                y += 2
        if len(col_cells) >= 3:
            results.append(DetectedGrid(
                cells=tuple(col_cells),
                origin=(col_cells[0].x, col_cells[0].y),
                rows=len(col_cells),
                cols=1,
                cell_w=sw,
                cell_h=sw,
                pitch=int(round(np.median(np.diff([c.y for c in col_cells])))) if len(col_cells) > 1 else pitch,
                region="equipment",
            ))
    return results


def _apply_tooltip_occlusion(grids: list[DetectedGrid], tooltip: DetectedTooltip | None) -> list[DetectedGrid]:
    """Ensure any cell inside a detected grid that overlaps a tooltip panel is marked occluded (never empty)."""
    if tooltip is None:
        return grids
    out: list[DetectedGrid] = []
    for g in grids:
        updated: list[DetectedCell] = []
        changed = False
        for c in g.cells:
            if c.blocked and not c.occluded:
                updated.append(replace(c, occluded=True, empty=False))
                changed = True
            elif not c.blocked and not c.highlighted and rect_overlap_fraction((c.x, c.y, c.w, c.h), tooltip.panel_rect) >= 0.25:
                updated.append(replace(c, empty=False, blocked=True, occluded=True, qty=None, marker="", number=None))
                changed = True
            else:
                updated.append(c)
        out.append(replace(g, cells=tuple(updated)) if changed else g)
    return out


def analyze_layout(bgr: np.ndarray, *, geom: GridGeometry | None = None,
                   gray_u8: np.ndarray | None = None,
                   tooltip: DetectedTooltip | None = None,
                   detect_tip: bool = True,
                   read_qty: bool = True,
                   cursor_pt: tuple[int, int] | None = None) -> tuple[str, GridGeometry, list[DetectedGrid], BagLandmark | None, DetectedTooltip | None]:
    """Landmark-first full screen layout analysis and region classification.

    1. Estimate resolution-adaptive slot pitch & size.
    2. Locate the universal 3x3 '아이템' header landmark across the full UI body.
    3. Detect any visible tooltip panel (for exact slot occlusion bounds).
    4. Restore player regions (bag, equipment, tool_belt) anchored on the landmark.
    5. Search only the disjoint left external panel (x < lm.x - pitch/2) for
       stash / field_container / shop so right-side player panels are NEVER
       misclassified as field_container.
    """
    h, w = bgr.shape[:2]
    if gray_u8 is None:
        gray_u8 = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    if geom is None:
        geom = estimate_grid_geometry(bgr, gray=gray_u8)

    maps = _precompute_border_maps(gray_u8, geom.slot_size)
    lm = find_bag_landmark(bgr, geom, gray_u8=gray_u8)

    if tooltip is None and detect_tip:
        hl = find_highlighted_slot(bgr, geom, point=cursor_pt)
        if hl is not None:
            tooltip = detect_tooltip(bgr, geom=geom, slot=hl, gray=gray_u8.astype(np.float32))

    classified: list[DetectedGrid] = []
    has_stash = False
    has_weapon_locker = False
    has_bag = False
    has_field = False
    has_shop = False

    if lm is not None:
        bag_grid = restore_bag_grid(bgr, gray_u8, geom, maps, lm, tooltip=tooltip, read_qty=read_qty)
        if bag_grid is not None:
            classified.append(bag_grid)
            has_bag = True
            bx0, by0 = bag_grid.origin
        else:
            bx0, by0 = lm.x, lm.y + int(round(29.0 * geom.scale))

        safe_grid = restore_safe_pocket_grid(
            bgr, gray_u8, geom, maps, bx0, by0, bag_grid, tooltip=tooltip, read_qty=read_qty
        )
        if safe_grid is not None:
            classified.append(safe_grid)

        if lm.side == "left":
            # Standalone inventory: bag is top-left (12 cols), equipment & tool belt on right.
            # Never emit stash, shop, or field_container on standalone inventory!
            right_panels = _restore_standalone_right_panels(bgr, gray_u8, geom, maps, read_qty=read_qty)
            classified.extend(right_panels)
            classified = _apply_tooltip_occlusion(classified, tooltip)
            return "standalone_inventory", geom, classified, lm, tooltip

        # Right-side split screen: player inventory column starts strictly at bx0 (== lm.x).
        equip_grid = _restore_split_player_row(
            bgr, maps, geom, bx0,
            by0 - int(round(2.45 * geom.pitch)), by0 - int(round(1.45 * geom.pitch)),
            range(0, 9), "equipment", tooltip=tooltip, read_qty=read_qty,
        )
        if equip_grid is not None:
            classified.append(equip_grid)

        tb_grid = _restore_split_player_row(
            bgr, maps, geom, bx0,
            by0 - int(round(4.80 * geom.pitch)), by0 - int(round(3.30 * geom.pitch)),
            range(4, 8), "tool_belt", tooltip=tooltip, read_qty=read_qty,
        )
        if tb_grid is not None:
            classified.append(tb_grid)

        # Left external panel lives strictly to the left of the player inventory column.
        split_x = max(geom.pitch, bx0 - max(geom.gutter * 3, geom.pitch // 3))
        shop_pitch_y = int(round(geom.pitch * SHOP_PRICE_PITCH_RATIO))
        bag_is_shop_pitched = bool(bag_grid is not None and bag_grid.pitch_y > geom.pitch + 6)
        left_grids = _find_lattice_grids(
            bgr, gray_u8, geom, maps,
            (2, split_x), (int(h * 0.10), h - 2),
            read_qty=read_qty, max_x_phases=2, max_y_phases=3,
        )
        # If no standard multi-row stash on the left, also probe Shop price-row vertical pitch (~114px at FHD)
        # so multi-row merchant wares (2+ rows with prices underneath) are detected in full!
        has_std_stash_left = any(g.cols >= 9 and g.rows >= 3 for g in left_grids)
        if not has_std_stash_left:
            shop_left = _find_lattice_grids(
                bgr, gray_u8, geom, maps,
                (2, split_x), (int(h * 0.10), h - 2),
                read_qty=read_qty, max_x_phases=2, max_y_phases=3,
                pitch_y=shop_pitch_y,
            )
            # Only add multi-row shop-pitched grids (1-row grids are already covered by standard pitch)
            left_grids.extend(g for g in shop_left if g.rows >= 2)
        # Deduplicate overlapping left sub-grids (prefer grids with more total cells).
        dedup_left: list[DetectedGrid] = []
        for g in sorted(left_grids, key=lambda item: (len(item.cells), item.rows), reverse=True):
            if any(_overlap_ratio(g.bounds, prev.bounds) > 0.35 for prev in dedup_left):
                continue
            dedup_left.append(g)

        for g in dedup_left:
            gx, gy = g.origin
            is_shop_grid = (g.pitch_y > geom.pitch + 6) or bag_is_shop_pitched
            if is_shop_grid:
                classified.append(replace(g, region="shop"))
                has_shop = True
            elif g.cols >= 9 and g.rows >= 3:
                classified.append(replace(g, region="stash"))
                has_stash = True
            elif bx0 < int(w * 0.475) or gx > int(w * 0.05):
                # Narrower split-screen raid loot view (bx0 ~ 43.6%) or horizontally centered container box.
                classified.append(replace(g, region="field_container"))
                has_field = True
            else:
                classified.append(replace(g, region="shop"))
                has_shop = True

        # Weapon Locker ('무기 보관함'): left external panel displays a 5x6 (or 4+x3+) wide 2:1 grid
        # whenever the player switches stash tabs from '일반 보관함' to '무기 보관함'.
        if not has_stash:
            wide_left = _find_wide_lattice_grids(
                bgr, gray_u8, geom, maps,
                (2, split_x), (int(h * 0.10), h - 2),
                read_qty=read_qty, max_x_phases=2, max_y_phases=3,
            )
            for wg in sorted(wide_left, key=lambda item: len(item.cells), reverse=True):
                if any(_overlap_ratio(wg.bounds, prev.bounds) > 0.35 for prev in dedup_left):
                    continue
                if wg.cols >= 4 and wg.rows >= 3:
                    classified.append(replace(wg, region="weapon_locker"))
                    dedup_left.append(wg)
                    has_weapon_locker = True
                elif not has_field and not has_shop and len(wg.cells) >= 2:
                    reg = "field_container" if bx0 < int(w * 0.475) else "shop"
                    classified.append(replace(wg, region=reg))
                    dedup_left.append(wg)
                    if reg == "field_container":
                        has_field = True
                    else:
                        has_shop = True

        # Merchant screens may show a single square item (e.g. beside a 164x80 wide weapon),
        # which a >=2-cell lattice detector does not emit on its own.
        if not has_stash and not has_weapon_locker and not has_field and not has_shop and bx0 >= int(w * 0.475):
            if tooltip is not None:
                sx, sy, sw_t, sh_t = tooltip.slot_rect
                if sx + sw_t <= split_x and abs(sw_t - sh_t) <= max(2, int(round(sh_t * 0.06))):
                    cell = make_visible_cell(bgr, sx, sy, sw_t, sh_t, 0, 0, 0.95, read_qty=read_qty)
                    classified.append(DetectedGrid(
                        cells=(cell,), origin=(sx, sy), rows=1, cols=1,
                        cell_w=sw_t, cell_h=sh_t, pitch=geom.pitch, region="shop",
                    ))
                    has_shop = True

        classified = _apply_tooltip_occlusion(classified, tooltip)
        if has_stash:
            screen_type = "stash_split"
        elif has_weapon_locker:
            screen_type = "weapon_locker"
        elif has_field or bx0 < int(w * 0.475):
            screen_type = "field_container"
        elif has_shop:
            screen_type = "shop"
        elif has_bag:
            screen_type = "shop"
        else:
            screen_type = "unknown"
        return screen_type, geom, classified, lm, tooltip

    # Fallback when no '아이템' landmark is visible at all (e.g., stash-only, weapon-locker, or Shop -> Stash sell tab).
    all_grids = _find_lattice_grids(bgr, gray_u8, geom, maps, (2, w - 2), (int(h * 0.10), h - 2), read_qty=read_qty)
    mid_x = w * 0.48
    for g in all_grids:
        gx, _ = g.origin
        if gx < mid_x and g.cols >= 9 and g.rows >= 3:
            classified.append(replace(g, region="stash"))
            has_stash = True
        elif gx < mid_x:
            classified.append(replace(g, region="field_container"))
            has_field = True
        else:
            classified.append(replace(g, region="unknown"))
    if not has_stash:
        # Also probe Shop price-row pitch (~114px at FHD) for Shop -> Stash sell tab (right 10-col stash + left merchant).
        # Probe left and right panels independently so a large 10-col right stash never crowds out a smaller left merchant x-phase.
        shop_pitch_y = int(round(geom.pitch * SHOP_PRICE_PITCH_RATIO))
        split_mid = int(round(mid_x))
        shop_left = _find_lattice_grids(
            bgr, gray_u8, geom, maps,
            (2, split_mid), (int(h * 0.10), h - 2),
            read_qty=read_qty, pitch_y=shop_pitch_y,
        )
        shop_right = _find_lattice_grids(
            bgr, gray_u8, geom, maps,
            (split_mid, w - 2), (int(h * 0.10), h - 2),
            read_qty=read_qty, pitch_y=shop_pitch_y,
        )
        multi_shop = [g for g in (shop_left + shop_right) if g.rows >= 2]
        if multi_shop:
            # Replace overlapping 1-row fragments with the complete multi-row shop-pitched grids
            kept_base = [
                prev for prev in classified
                if not any(_overlap_ratio(prev.bounds, sg.bounds) > 0.35 for sg in multi_shop)
            ]
            # Any remaining non-overlapping left-panel 1-row grid (e.g. 1x4 Louis merchant beside 3x10 shop-stash)
            # belongs to the merchant ("shop"), not a field_container.
            classified = [
                replace(prev, region="shop") if prev.region == "field_container" else prev
                for prev in kept_base
            ]
            has_field = False
            for sg in sorted(multi_shop, key=lambda item: len(item.cells), reverse=True):
                if any(_overlap_ratio(sg.bounds, prev.bounds) > 0.35 for prev in classified):
                    continue
                gx, _ = sg.origin
                if gx < mid_x:
                    classified.append(replace(sg, region="shop"))
                    has_shop = True
                else:
                    classified.append(replace(sg, region="stash"))
                    has_shop = True
        wide_all = _find_wide_lattice_grids(bgr, gray_u8, geom, maps, (2, int(w * 0.60)), (int(h * 0.10), h - 2), read_qty=read_qty)
        for wg in wide_all:
            if any(_overlap_ratio(wg.bounds, prev.bounds) > 0.35 for prev in classified):
                continue
            if wg.cols >= 4 and wg.rows >= 3:
                classified.append(replace(wg, region="weapon_locker"))
                has_weapon_locker = True
    classified = _apply_tooltip_occlusion(classified, tooltip)
    screen_type = (
        "stash_split" if has_stash
        else ("weapon_locker" if has_weapon_locker else ("shop" if has_shop else ("field_container" if has_field else "unknown")))
    )
    return screen_type, geom, classified, None, tooltip


def classify_regions(bgr: np.ndarray, geom: GridGeometry,
                     grids: list[DetectedGrid]) -> tuple[str, list[DetectedGrid], BagLandmark | None]:
    """Classify screen regions using landmark-anchored structural restoration.

    Preserves the v0.6.0-exp API while upgrading to landmark-first restoration so
    bag, equipment, tool_belt, stash, shop, and field_container are never confused.
    """
    screen_type, _, classified, lm, _ = analyze_layout(bgr, geom=geom, detect_tip=True, read_qty=True)
    return screen_type, classified, lm
