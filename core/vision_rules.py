"""Game-agnostic vision geometry, masking, landmark, and qty-region pure functions.

Pure Python + optional NumPy: works even in headless environments without OpenCV.
"""

from __future__ import annotations

from core.game_spec import IconMaskSpec, LandmarkSpec, QtyRegionSpec, VisionGridSpec


def expected_pitch_for_width(ref_width: int, spec: VisionGridSpec) -> int:
    """Scale the game's reference slot pitch linearly to a viewport width."""
    return max(24, int(round(ref_width * float(spec.reference_pitch) / float(spec.reference_width))))


def slot_size_from_pitch(pitch: int, spec: VisionGridSpec) -> int:
    """Derive slot interior size from estimated grid pitch using reference ratio."""
    return max(16, int(round(pitch * float(spec.reference_slot_size) / float(spec.reference_pitch))))


def compute_wide_slot_width(slot_size: int, gutter: int, spec: VisionGridSpec) -> int:
    """Compute multi-column wide slot width (e.g. 2x1 weapon slots)."""
    return slot_size * spec.wide_slot_multiplier + gutter


def build_slot_mask_rows(size: int, mask_spec: IconMaskSpec) -> list[list[int]]:
    """Return a 2D binary mask (255=item art, 0=excluded border/UI badges) from IconMaskSpec."""
    m = max(mask_spec.min_border_px, int(round(size * mask_spec.border_margin_ratio)))
    grid = [[0] * size for _ in range(size)]
    for y in range(m, max(m, size - m)):
        row = grid[y]
        for x in range(m, max(m, size - m)):
            row[x] = 255
    for rect in mask_spec.exclude_rects:
        x0 = max(0, min(size, int(round(size * rect.x0))))
        y0 = max(0, min(size, int(round(size * rect.y0))))
        x1 = max(0, min(size, int(round(size * rect.x1))))
        y1 = max(0, min(size, int(round(size * rect.y1))))
        for y in range(y0, y1):
            row = grid[y]
            for x in range(x0, x1):
                row[x] = 0
    return grid


def qty_crop_bounds(patch_w: int, patch_h: int, qty_spec: QtyRegionSpec) -> tuple[int, int, int, int, int, int]:
    """Return (target_w, target_h, y0, y1, x0, x1) for fingerprinting slot quantity text."""
    is_wide = patch_w > int(round(patch_h * qty_spec.wide_aspect_threshold))
    target_w = qty_spec.wide_canonical_w if is_wide else qty_spec.canonical_h
    target_h = qty_spec.canonical_h
    y0 = qty_spec.top_px
    y1 = qty_spec.bottom_px
    x0 = target_w - qty_spec.right_inset_start
    x1 = target_w - qty_spec.right_inset_end
    return target_w, target_h, y0, y1, x0, x1


def synthesize_mosaic_base(landmark_spec: LandmarkSpec) -> list[list[float]]:
    """Build the unscaled base grayscale mosaic matrix for a game's UI landmark icon."""
    s = landmark_spec.base_size
    base = [[landmark_spec.bg_value] * s for _ in range(s)]
    bright_set = set(landmark_spec.bright_tiles)
    for r in range(landmark_spec.grid_rows):
        for c in range(landmark_spec.grid_cols):
            y0 = landmark_spec.tile_offset + r * landmark_spec.tile_step
            x0 = landmark_spec.tile_offset + c * landmark_spec.tile_step
            val = landmark_spec.bright_value if (r, c) in bright_set else landmark_spec.dark_value
            for y in range(y0, min(s, y0 + landmark_spec.tile_size)):
                row = base[y]
                for x in range(x0, min(s, x0 + landmark_spec.tile_size)):
                    row[x] = val
    return base
