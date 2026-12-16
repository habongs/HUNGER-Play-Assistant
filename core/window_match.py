"""Game-agnostic desktop window matching and hover/region geometry pure functions."""

from __future__ import annotations

import re

from core.game_spec import RegionCropSpec, VisionGridSpec, WindowMatchSpec


def rect_contains(rect: tuple[int, int, int, int], point: tuple[int, int]) -> bool:
    x, y, width, height = rect
    return x <= point[0] < x + width and y <= point[1] < y + height


def matches_game_window(title: str, class_name: str, spec: WindowMatchSpec) -> bool:
    """Check whether a foreground desktop window matches the active game's WindowMatchSpec."""
    if spec.window_classes and class_name not in spec.window_classes:
        return False
    return bool(re.match(spec.title_regex, (title or "").strip(), re.IGNORECASE))


def compute_hover_capture_box(
    bounds: tuple[int, int, int, int],
    point: tuple[int, int],
    spec: VisionGridSpec,
    *,
    retry: bool = False,
) -> tuple[int, int, int, int]:
    """Compute bounded capture box around pointer clamped to window client bounds."""
    x, y = point
    left, top, width, height = bounds
    cap = spec.capture
    reach = cap.retry_reach_x if retry else cap.reach_x
    above = cap.retry_above_y if retry else cap.above_y
    below = cap.retry_below_y if retry else cap.below_y
    x1 = max(x - reach, left)
    y1 = max(y - above, top)
    x2 = min(x + reach, left + width)
    y2 = min(y + below, top + height)
    return x1, y1, x2 - x1, y2 - y1


def compute_region_crop_box(
    bounds: tuple[int, int, int, int],
    region_spec: RegionCropSpec | None,
) -> tuple[int, int, int, int] | None:
    """Compute a declarative sub-region crop box from client bounds."""
    if region_spec is None:
        return None
    left, top, w, h = bounds
    if not (region_spec.min_width <= w <= region_spec.max_width and region_spec.min_height <= h <= region_spec.max_height):
        return None
    x = max(0, (w * int(round(region_spec.x_ratio * 10000))) // 10000 + region_spec.x_offset)
    y = max(0, (h * int(round(region_spec.y_ratio * 10000))) // 10000 + region_spec.y_offset)
    if region_spec.right_ratio is None:
        right = w
    else:
        right = min(w, (w * int(round(region_spec.right_ratio * 10000))) // 10000 + region_spec.right_extra_px)
    bottom = min(h, (h * int(round(region_spec.bottom_ratio * 10000))) // 10000 + region_spec.bottom_extra_px)
    if right <= x or bottom <= y:
        return None
    return left + x, top + y, right - x, bottom - y


def is_valid_slot_rect(
    slot: tuple[int, int, int, int],
    bounds: tuple[int, int, int, int],
    point: tuple[int, int],
    spec: VisionGridSpec,
    *,
    allow_scaled: bool = False,
) -> bool:
    """Validate that a detected slot fits the game's 1x1 or wide slot proportions and encloses cursor."""
    x, y, w, h = slot
    if allow_scaled:
        is_sq = spec.min_scaled_slot_h <= h <= spec.max_scaled_slot_h and abs(w - h) <= max(3, h // 20)
        wide_expected = spec.wide_slot_multiplier * h + max(2, h // 20)
        is_wide = spec.min_scaled_slot_h <= h <= spec.max_scaled_slot_h and abs(w - wide_expected) <= max(6, h // 10)
        size_ok = is_sq or is_wide
    else:
        ref_sq = (spec.reference_slot_size, spec.reference_slot_size)
        ref_wide = (spec.reference_wide_width, spec.reference_slot_size)
        size_ok = (w, h) in (ref_sq, ref_wide)
    return (
        size_ok
        and rect_contains(slot, point)
        and rect_contains(bounds, (x, y))
        and rect_contains(bounds, (x + w - 1, y + h - 1))
    )
