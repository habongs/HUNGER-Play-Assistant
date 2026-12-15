"""Scale-adaptive UI landmark detection and automatic region classification."""

from __future__ import annotations

from dataclasses import dataclass, replace

import cv2
import numpy as np

from vision_v2.geometry import DetectedCell, DetectedGrid, GridGeometry


@dataclass(frozen=True)
class BagLandmark:
    x: int
    y: int
    score: float
    side: str  # "right" or "left"


def _bag_icon_template(scale: float) -> np.ndarray:
    """Synthesize the HUNGER 3x3 mosaic '아이템' header icon at any UI scale.

    Canonical FHD shape (measured on real screenshots):
      Row 0: 3 bright squares (8x8 px, 1px gap -> 26px wide)
      Row 1: center bright square, dark left & right
      Row 2: left bright square, dark center & right
    """
    base = np.full((28, 28), 15, dtype=np.float32)
    # 3x3 grid of 8x8 tiles separated by 1px dark lines, starting at (1, 1)
    bright_tiles = {(0, 0), (0, 1), (0, 2), (1, 1), (2, 0)}
    for r in range(3):
        for c in range(3):
            y0, x0 = 1 + r * 9, 1 + c * 9
            if (r, c) in bright_tiles:
                base[y0:y0 + 8, x0:x0 + 8] = 225.0
            else:
                base[y0:y0 + 8, x0:x0 + 8] = 45.0
    tw = max(11, int(round(28 * scale)))
    th = max(11, int(round(28 * scale)))
    return cv2.resize(base, (tw, th), interpolation=cv2.INTER_AREA)


def find_bag_landmark(bgr: np.ndarray, geom: GridGeometry) -> BagLandmark | None:
    """Locate the '아이템' header icon anywhere in the frame via normalized cross-correlation.

    TM_CCOEFF_NORMED is invariant to uniform brightness/contrast shifts from
    semi-transparent 3D backgrounds and scales smoothly from 1024px to QHD.
    """
    h, w = bgr.shape[:2]
    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY).astype(np.float32)
    tmpl = _bag_icon_template(geom.scale)
    th, tw = tmpl.shape[:2]
    if th >= h or tw >= w:
        return None

    # Search right-half split-screen zone and top-left standalone inventory zone.
    zones = [
        ("right", (int(w * 0.44), int(h * 0.34), int(w * 0.65), int(h * 0.65))),
        ("left", (0, int(h * 0.08), int(w * 0.18), int(h * 0.32))),
    ]
    best: BagLandmark | None = None
    for side, (x0, y0, x1, y1) in zones:
        if x1 - x0 <= tw + 2 or y1 - y0 <= th + 2:
            continue
        roi = gray[y0:y1, x0:x1]
        res = cv2.matchTemplate(roi, tmpl, cv2.TM_CCOEFF_NORMED)
        _, max_val, _, max_loc = cv2.minMaxLoc(res)
        if max_val < 0.62:
            continue
        # Verify the matched icon actually contains bright white top-row pixels (not flat grey noise).
        mx, my = x0 + max_loc[0], y0 + max_loc[1]
        patch = gray[my:my + th, mx:mx + tw]
        if float(np.percentile(patch, 95)) < 140.0 or float(np.percentile(patch, 95) - np.percentile(patch, 25)) < 65.0:
            continue
        cand = BagLandmark(x=mx + tw // 2, y=my + th // 2, score=round(float(max_val), 3), side=side)
        if best is None or cand.score > best.score:
            best = cand
    return best


def classify_regions(bgr: np.ndarray, geom: GridGeometry,
                     grids: list[DetectedGrid]) -> tuple[str, list[DetectedGrid], BagLandmark | None]:
    """Classify each detected grid into stash, bag, shop, field_container, equipment, or tool_belt."""
    h, w = bgr.shape[:2]
    mid_x = w * 0.48
    landmark = find_bag_landmark(bgr, geom)

    classified: list[DetectedGrid] = []
    has_stash = False
    has_bag = False
    bag_idx = -1

    # First pass: bind the bag landmark to the grid directly beneath it, and merge
    # any co-aligned split fragment (caused by a tooltip occluding middle bag columns).
    if landmark is not None:
        best_dist = 1e9
        for i, g in enumerate(grids):
            gx, gy = g.origin
            dy = gy - landmark.y
            dx = abs(gx - landmark.x)
            if 0 < dy <= geom.pitch * 1.15 and dx <= geom.pitch * 0.9:
                dist = dx + dy
                if dist < best_dist:
                    best_dist = dist
                    bag_idx = i
        if bag_idx >= 0:
            bag_g = grids[bag_idx]
            bx, by = bag_g.origin
            max_bag_cols = 12 if landmark.side == "left" else 10
            absorbed = {bag_idx}
            cell_map: dict[tuple[int, int], DetectedCell] = {(c.row, c.col): c for c in bag_g.cells if not c.blocked}
            for j, other in enumerate(grids):
                if j == bag_idx:
                    continue
                ox, oy = other.origin
                if abs(oy - by) <= max(3, geom.gutter + 1) and ox > bx:
                    col_shift = int(round((ox - bx) / geom.pitch))
                    if 1 <= col_shift < max_bag_cols and abs((ox - bx) - col_shift * geom.pitch) <= max(4, geom.gutter + 2):
                        for c in other.cells:
                            if not c.blocked and c.col + col_shift < max_bag_cols:
                                cell_map[(c.row, c.col + col_shift)] = replace(c, col=c.col + col_shift)
                        absorbed.add(j)
            if len(absorbed) > 1:
                n_rows = max(r for r, _ in cell_map) + 1
                n_cols = max(c for _, c in cell_map) + 1
                merged_cells: list[DetectedCell] = []
                for rr in range(n_rows):
                    for cc in range(n_cols):
                        if (rr, cc) in cell_map:
                            merged_cells.append(cell_map[(rr, cc)])
                        else:
                            merged_cells.append(DetectedCell(
                                bx + cc * geom.pitch, by + rr * geom.pitch,
                                geom.slot_size, geom.slot_size, rr, cc, False, True, False, 0.0, 0.0,
                            ))
                while merged_cells and merged_cells[-1].blocked:
                    merged_cells.pop()
                grids = [g for k, g in enumerate(grids) if k not in absorbed]
                grids.insert(0, DetectedGrid(
                    cells=tuple(merged_cells), origin=(bx, by), rows=n_rows, cols=n_cols,
                    cell_w=geom.slot_size, cell_h=geom.slot_size, pitch=geom.pitch,
                ))
                bag_idx = 0

    for i, g in enumerate(grids):
        gx, gy = g.origin
        if i == bag_idx:
            region = "bag"
            has_bag = True
        elif gx < mid_x and g.cols >= 9 and g.rows >= 3:
            region = "stash"
            has_stash = True
        elif gx >= mid_x and bag_idx >= 0 and gy < grids[bag_idx].origin[1] - geom.pitch * 0.8:
            # Rows above the right-side bag are equipment (directly above) or tool belt (top).
            if grids[bag_idx].origin[1] - gy <= geom.pitch * 2.7 and g.rows == 1:
                region = "equipment"
            else:
                region = "tool_belt"
        elif gx < mid_x and g.rows <= 2 and g.cols <= 6:
            region = "shop" if (landmark and landmark.side == "right") else "field_container"
        elif gx < mid_x:
            region = "field_container"
        else:
            # Right-side standalone equipment/tool belt or unidentified right grid.
            if landmark and landmark.side == "left":
                region = "tool_belt" if gy > h * 0.62 else "equipment"
            else:
                region = "bag" if not has_bag and g.cols >= 6 else "unknown"
                if region == "bag":
                    has_bag = True
        classified.append(replace(g, region=region))

    if has_stash and has_bag:
        screen_type = "stash_split"
    elif has_stash:
        screen_type = "stash_split"
    elif landmark and landmark.side == "left":
        screen_type = "standalone_inventory"
    elif any(g.region == "shop" for g in classified):
        screen_type = "shop"
    elif any(g.region == "field_container" for g in classified):
        screen_type = "field_container"
    elif has_bag:
        # Merchant screens often show 1 wide weapon + 1 square slot (single square cell -> not a 2+ cell grid)
        # while the right-side bag IS visible.
        screen_type = "shop_or_container"
    else:
        screen_type = "unknown"

    return screen_type, classified, landmark
