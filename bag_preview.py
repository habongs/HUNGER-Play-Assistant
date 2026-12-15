"""Read-only summary of the visible bag beside a hovered item."""

from grid import scan_bag
from slot_scan import MATCH, difference, signature
from tooltip_icons import same_art


def _distinct(icon):
    # Same minimum texture as the green channel in the hover reader.
    if not isinstance(icon, bytes) or len(icon) != 75:
        return False
    green = icon[1::3]
    return max(green) - min(green) >= 6


def _current(cell):
    if cell.marker and cell.number is not None:
        label = "용량" if cell.marker == "capacity" else "기호"
        return f"현재 칸 {label} {cell.number}"
    if cell.qty is not None:
        return f"현재 칸 {cell.qty}개"
    return "현재 칸"


def _infer_screen_type(cells, offset, full_size):
    if not cells or not full_size or full_size[0] <= 0:
        return "unknown"
    bag_x = cells[0].x + offset[0]
    ratio = bag_x / float(full_size[0])
    if ratio < 0.25:
        return "standalone_inventory"
    if ratio < 0.475:
        return "field_container"
    if ratio >= 0.515:
        return "stash_split"
    return "shop_or_stash"


def preview_details(rgb, width, height, offset, full_size, icon, slot) -> tuple[str, int | None, int | None, str]:
    """Return (summary_note, bag_total_slots, bag_occluded_slots, screen_type) without mutating stock."""
    cells = scan_bag(rgb, width, height, offset=offset, full_size=full_size)
    if not cells:
        return "", None, None, "unknown"
    total_slots = len(cells)
    occluded_slots = sum(1 for s in cells if s.blocked or s.occluded)
    screen_type = _infer_screen_type(cells, offset, full_size)
    occupied = [s for s in cells if not s.blocked and not s.empty]
    ox, oy = offset
    current = next(
        (s for s in occupied
         if slot is not None and len(slot) == 4
         and s.size == slot[2] == slot[3]
         and abs((s.x + ox) - slot[0]) <= 2 and abs((s.y + oy) - slot[1]) <= 2),
        None,
    )
    blocked = occluded_slots > 0
    if blocked and not current:
        return "", total_slots, occluded_slots, screen_type
    summary = "화면 가방 · 일부 가림" if blocked else f"화면 가방 {len(occupied)}/{total_slots}칸"
    if not _distinct(icon):
        return summary + (" · 현재 칸" if current else ""), total_slots, occluded_slots, screen_type
    if current:
        # A changed bag between observations must not supply a quantity.
        key = signature(rgb, width, current)
        if _distinct(key) and same_art(icon, key):
            return f"{summary} · {_current(current)}", total_slots, occluded_slots, screen_type
        return summary, total_slots, occluded_slots, screen_type

    matches = []
    for cell in occupied:
        key = signature(rgb, width, cell)
        if _distinct(key) and same_art(icon, key):
            # One hover can resemble several distinct plain icons.
            if any(difference(key, other) > MATCH for other in matches):
                return summary, total_slots, occluded_slots, screen_type
            matches.append(key)
    if matches:
        return f"{summary} · 같은 그림 추정 {len(matches)}칸", total_slots, occluded_slots, screen_type
    return summary, total_slots, occluded_slots, screen_type


def preview(rgb, width, height, offset, full_size, icon, slot) -> str:
    """Summarize visible squares, never infer the player's item total.

    Both offset and the hovered rectangle are relative to the game client.
    Only the detected bag squares are relative to the cropped RGB image.
    """
    note, _, _, _ = preview_details(rgb, width, height, offset, full_size, icon, slot)
    return note
