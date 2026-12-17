"""One-shot HUNGER inventory recognition on packed, top-down RGB bytes.

Only the 80 px slot layout is calibrated. Row numbers are local to this
viewport. A missing or obstructed slot is never evidence of zero stock.
"""

from collections import Counter
from dataclasses import dataclass

SIZE = 80
PITCH = 84
COLS = 10
SPAN = PITCH * (COLS - 1) + SIZE


@dataclass(frozen=True)
class Slot:
    x: int
    y: int
    size: int
    row: int
    col: int
    qty: int | None
    empty: bool
    blocked: bool
    marker: str = ""
    number: int | None = None  # Also includes capacity and charge/currency figures.
    occluded: bool = False  # True when a known grid slot is covered (e.g. by a tooltip).


# Width, top, bottom (exclusive) -> digit and conservative ink-area limits.
# The game's old-style figures have different ascenders and descenders.
# Leave uncalibrated shapes, merged components and unknown fonts unread.
# Antialiasing can add a column to the right of an 8 or the left of a 9.
_DIGITS = {
    (7, 62, 71): (0, 30, 36),
    (4, 62, 71): (1, 17, 22),
    (6, 62, 71): (2, 21, 27),
    (6, 62, 75): (3, 28, 33),
    (8, 62, 76): (4, 40, 48),
    (7, 63, 75): (5, 24, 30),
    (9, 59, 71): (6, 34, 41),
    (7, 62, 72): (7, 24, 28),
    (7, 58, 71): (8, 37, 41),
    (8, 58, 71): (8, 41, 45),
    (8, 62, 75): (9, 39, 43),
    (9, 62, 75): (9, 41, 47),
}


def _components(points):
    """Yield bounding rectangles and area of 8-connected ink."""
    while points:
        left, top = points.pop()
        right, bottom = left, top
        stack = [(left, top)]
        area = 0
        while stack:
            x, y = stack.pop()
            area += 1
            left, right = min(left, x), max(right, x)
            top, bottom = min(top, y), max(bottom, y)
            for u in (x - 1, x, x + 1):
                for v in (y - 1, y, y + 1):
                    if (u, v) in points:
                        points.remove((u, v))
                        stack.append((u, v))
        yield left, top, right + 1, bottom + 1, area


def _read_number(rgb, width, x, y):
    # Scan only the bottom-right corner. Markers are brighter than the text.
    ink, bright = set(), set()
    for v in range(58, 77):
        base = 3 * ((y + v) * width + x)
        for u in range(39, 76):
            i = base + 3 * u
            level = min(rgb[i], rgb[i + 1], rgb[i + 2])
            if u >= 52 and level >= 115:
                ink.add((u, v))
            if u < 62 and v < 73 and level >= 185:
                bright.add((u, v))

    # Small white squares precede capacity. A compact bright pictogram
    # precedes charge counts or currency. Never use those as stack sizes.
    squares = sum(1 for l, t, r, b, a in _components(bright.copy())
                  if 3 <= r - l <= 4 and 3 <= b - t <= 4 and a >= 7)
    marker = "capacity" if squares >= 4 else "counter" if len(bright) >= 32 else ""
    figures = sorted(c for c in _components(ink) if c[3] - c[1] >= 6)
    if not 1 <= len(figures) <= 2 or not 72 <= figures[-1][2] <= 74:
        return None, marker
    if len(figures) == 2 and not 1 <= figures[1][0] - figures[0][2] <= 3:
        return None, marker
    value = 0
    for left, top, right, bottom, area in figures:
        form = _DIGITS.get((right - left, top, bottom))
        if not form or not form[1] <= area <= form[2] or (not value and not form[0]):
            return None, marker
        value = 10 * value + form[0]
    return value, marker


def _side_hits(p, start, step, gap):
    in1 = -gap // 2
    n = len(p)
    hits = 0
    for j in range(3, SIZE - 3, 4):
        i = start + j * step
        for shift in (0, in1, -in1):
            k = i + shift
            ko = k + gap
            ki = k - gap
            if not (0 <= k < n and 0 <= ko < n and 0 <= ki < n):
                continue
            bv = p[k]
            if ((bv >= 26 and ((p[ko] <= 38 and bv - p[ko] >= 10)
                               or (p[ki] <= 38 and bv - p[ki] >= 10)))
                    or (bv >= 145 and (bv - p[ki] >= 35 or bv - p[ko] >= 35))):
                hits += 1
                break
    return hits


def _frame(p, width, x, y):
    """All four borders must be visible against dark gutters, dark interiors, or hover highlight."""
    a = y * width + x
    b = a + (SIZE - 1) * (width + 1)
    for start, step, gap in ((a, 1, -2 * width), (b, -1, 2 * width),
                             (a, width, -2), (b, -width, 2)):
        if _side_hits(p, start, step, gap) < 13:
            return False
    return True


def _bottom_border_visible(p, width, x, y):
    """Detect a slot whose top is covered by a tooltip while its bottom border still peeks out."""
    b = (y + SIZE - 1) * width + (x + SIZE - 1)
    hits = 0
    for j in range(3, SIZE - 3, 4):
        i = b - j
        bv = max(p[i], p[i - width])
        inner = p[i - 3 * width]
        if bv >= 26 and inner <= 24 and bv - inner >= 12:
            hits += 1
    return hits >= 15


def _slots(rgb, p, width, height, x0, y0, rows, cols=COLS, *, preserve_occluded=False, pitch_y=None):
    py = PITCH if pitch_y is None else int(pitch_y)
    result = []
    for row in range(rows):
        y = y0 + row * py
        if y + SIZE + 2 > height:
            break
        line = []
        for col in range(cols):
            x = x0 + col * PITCH
            if x + SIZE + 2 > width:
                break
            blocked = not _frame(p, width, x, y)
            occluded = False
            empty = False
            number, marker = None, ""
            if not blocked:
                base = y * width + x
                peak = max(max(p[i + 13:i + 67:2])
                           for i in range(base + 13 * width, base + 67 * width, 2 * width))
                empty = peak <= 22
                blocked = not empty and peak < 34
                if not empty and not blocked:
                    number, marker = _read_number(rgb, width, x, y)
            elif preserve_occluded and _bottom_border_visible(p, width, x, y):
                occluded = True
            line.append(Slot(x, y, SIZE, row, col, None if marker else number,
                             empty, blocked, marker, number, occluded))
        # A real row must contain at least one fully visible slot frame.
        if not any(not s.blocked for s in line):
            break
        # Keep trailing occluded cells only while contiguous from a visible slot in this row.
        if preserve_occluded:
            last_valid = -1
            for idx, s in enumerate(line):
                if not s.blocked:
                    last_valid = idx
                elif s.occluded and (last_valid == idx - 1):
                    last_valid = idx
            line = [
                Slot(s.x, s.y, s.size, s.row, s.col, s.qty, s.empty, s.blocked, s.marker, s.number, False)
                if idx > last_valid and s.blocked else s
                for idx, s in enumerate(line)
            ]
        result.extend(line)
    # A shorter final row may end in unused space. Keep occluded holes
    # between frames and contiguous trailing slots whose bottom border is visible.
    while result and result[-1].blocked and not result[-1].occluded:
        result.pop()
    # Any remaining blocked slot inside the restored lattice is occluded (never empty/stock 0).
    return [
        Slot(s.x, s.y, s.size, s.row, s.col, s.qty, False, True, s.marker, s.number, True)
        if s.blocked and not s.occluded else s
        for s in result
    ]


def scan_grid(rgb: bytes, width: int, height: int) -> list[Slot]:
    """Detect the left 10-column stash. Only report complete rows."""
    if width < SPAN + 4 or height < 3 * PITCH or len(rgb) != 3 * width * height:
        return []
    p = rgb[1::3]  # Green channel provides contrast for frame detection.
    # Search for pairs of vertical edges separated by one slot. Sparse
    # sampling avoids walking all pixels or running OCR on an entire frame.
    best, x0 = 0, 0
    for x in range(2, min(2 * PITCH + 1, width - SPAN - 1)):
        votes = 0
        for col in range(COLS):
            for i in range(x + col * PITCH, width * height, width * 23):
                j = i + SIZE - 1
                if p[i] - p[i - 2] > 20 and p[j] - p[j + 2] > 15:
                    votes += 1
        if votes > best:
            best, x0 = votes, x
    if best < 50:
        return []

    starts = []
    for y in range(2, height - SIZE - 1):
        votes = 0
        base = y * width + x0
        for i in range(base + 8, base + SPAN - 6, 14):
            j = i + (SIZE - 1) * width
            if p[i] - p[i - 2 * width] > 20 and p[j] - p[j + 2 * width] > 16:
                votes += 1
        if votes >= 20:
            starts.append(y)
    if not starts:
        return []
    phase, count = Counter(y % PITCH for y in starts).most_common(1)[0]
    if count < 3:
        return []
    ys = [y for y in starts if y % PITCH == phase]
    slots = _slots(rgb, p, width, height, x0, ys[0], (ys[-1] - ys[0]) // PITCH + 1)
    return slots if sum(not s.blocked for s in slots) >= 15 else []


def _scan_bag_region(rgb, p, width, height, left, top, full_w, full_h, x_pct, y_pct, cols):
    xs = range(max(9, full_w * x_pct[0] // 100 - left),
               min(full_w * x_pct[1] // 100 - left, width - SIZE - 1))
    for y in range(max(38, full_h * y_pct[0] // 100 - top),
                   min(full_h * y_pct[1] // 100 - top, height - SIZE - 1)):
        base = (y - 38) * width
        for x in xs:
            i = base + x
            c = p[i]
            if c <= 160 or p[i - 9] <= 160 or p[i + 9] <= 160:
                continue
            dark_max = min(95, c - 70)
            if (p[i - 5] <= dark_max and p[i + 4] <= dark_max
                    and p[i + 4 * width] <= dark_max and p[i + 13 * width] <= dark_max):
                best = []
                best_vis = 0
                for dy in (0, -1, 1):
                    for dx in (0, -1, 1):
                        nx, ny = x + dx, y + dy
                        if nx < 2 or ny < 2 or nx + SIZE + 2 > width or ny + SIZE + 2 > height:
                            continue
                        cand = _slots(rgb, p, width, height, nx, ny, 5, cols=cols, preserve_occluded=True)
                        # If only 1 row was found at standard 84px pitch, also probe Shop 114px price-row pitch!
                        if cand and max(s.row for s in cand) == 0:
                            cand_shop = _slots(
                                rgb, p, width, height, nx, ny, 5, cols=cols,
                                preserve_occluded=True, pitch_y=114,
                            )
                            if sum(not s.blocked for s in cand_shop) > sum(not s.blocked for s in cand):
                                cand = cand_shop
                        vis = sum(not s.blocked for s in cand)
                        if vis > best_vis:
                            best, best_vis = cand, vis
                if best_vis >= 2:
                    return best
    return []


def scan_bag(rgb: bytes, width: int, height: int, *, offset=(0, 0), full_size=None) -> list[Slot]:
    """Read ordinary bag slots anchored from the 3x3 '아이템' header landmark.

    Supports split-screen right bags (stash, shop, and field container screens,
    10 columns) and the standalone inventory screen's top-left bag (12 columns).
    Slots covered by a tooltip are retained as blocked/occluded, never empty.
    """
    left, top = offset
    full_w, full_h = full_size if full_size is not None else (width, height)
    if (width < 2 * PITCH or height < 2 * PITCH or len(rgb) != 3 * width * height
            or left < 0 or top < 0 or left + width > full_w or top + height > full_h):
        return []
    p = rgb[1::3]
    # Anchor on the 3x3 '아이템' mosaic landmark to avoid tool belt/equipment rows
    # and reconstruct occluded bag structure relative to the header.
    slots = _scan_bag_region(rgb, p, width, height, left, top, full_w, full_h, (38, 65), (32, 65), COLS)
    if slots:
        return slots
    if full_w >= 1280 and full_h >= 720:
        return _scan_bag_region(rgb, p, width, height, left, top, full_w, full_h, (1, 22), (8, 34), 12)
    return []
