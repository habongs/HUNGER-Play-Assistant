"""Read-only inventory viewport analysis. No screenshot or automatic stock write."""

from dataclasses import dataclass, field
import json
import struct

from grid import COLS, Slot, scan_grid, scan_bag

MAX_BYTES = 32 * 1024 * 1024
MAX_PIXELS = 8_500_000
MATCH = 24  # L1 distance between 75 quantized colour values
ICONS = "slot.icons.v1"


def png_bytes(path):
    with path.open("rb") as stream:
        header = stream.read(24)
        if len(header) != 24 or header[:16] != b"\x89PNG\r\n\x1a\n\0\0\0\rIHDR":
            raise ValueError("올바른 PNG 화면을 선택하세요.")
        w, h = struct.unpack(">II", header[16:])
        if not (1 <= w <= 8192 and 1 <= h <= 8192 and w * h <= MAX_PIXELS):
            raise ValueError("PNG 해상도가 지원 범위를 벗어났습니다.")
        data = header + stream.read(MAX_BYTES + 1 - len(header))
        if len(data) > MAX_BYTES:
            raise ValueError("32 MB 이하의 PNG를 선택하세요.")
        return data


def signature(rgb, width, slot):
    """Low-resolution, quantized centre only. Exclude the hover border and all badges."""
    # Twenty-five colour means, ending above the number and capacity glyphs.
    values = bytearray()
    for dy in range(16, 56, 8):
        for dx in range(15, 65, 10):
            samples = [((slot.y + dy + j) * width + slot.x + dx + i) * 3
                       for j in (1, 3, 5, 7) for i in (2, 4, 6, 8)]
            for channel in range(3):
                values.append(sum(rgb[start + channel] for start in samples) // 64)
    return bytes(values)


def difference(a, b):
    return sum(abs(x - y) for x, y in zip(a, b, strict=True))


@dataclass(frozen=True)
class Cell:
    slot: Slot
    key: bytes
    image: bytes = field(default=b"", repr=False)


@dataclass
class Group:
    cells: list[Cell]

    @property
    def key(self):
        return self.cells[0].key

    @property
    def total(self):
        counts = [cell.slot.qty for cell in self.cells]
        return None if None in counts else sum(counts)


def viewport(rgb, width, height, place):
    detector = {"stash": scan_grid, "bag": scan_bag}[place]
    slots = detector(rgb, width, height)
    if not slots:
        raise ValueError("슬롯이 없습니다. 80 px 칸이 보이는 전체 보관함 화면을 선택하세요.")
    if any(s.blocked for s in slots):
        raise ValueError("가려진 칸이 있습니다. 툴팁을 치운 화면으로 다시 시도하세요.")
    result = []
    for slot in slots:
        if slot.empty:
            result.append(Cell(slot, b""))
            continue
        size = slot.size
        # Cache only a small preview for this dialog, never store source images.
        starts = [(y * width + slot.x) * 3 for y in range(slot.y, slot.y + size)]
        pixels = b"".join(rgb[i:i + size * 3] for i in starts)
        image = f"P6\n{size} {size}\n255\n".encode() + pixels
        result.append(Cell(slot, signature(rgb, width, slot), image))
    return result


def _aligned(first, second):
    anchors = []
    hover = 0
    for a, b in zip(first, second, strict=True):
        x, y = a.slot, b.slot
        if (x.empty, x.qty, x.marker, x.number) != (y.empty, y.qty, y.marker, y.number):
            return False
        if x.empty:
            continue
        delta = difference(a.key, b.key)
        if delta > MATCH:
            # One highlighted slot can be brighter than its unselected copy.
            hover += 1
            if delta > 105 or hover > 1:
                return False
        elif len(anchors) < 6 and all(difference(a.key, key) > MATCH for key in anchors):
            anchors.append(a.key)
    return len(anchors) >= 6


def merge(first, second):
    """Only merge one unambiguous suffix/prefix of at least two complete rows."""
    if not first or not second or len(first) % COLS:
        raise ValueError("마지막 행이 잘렸습니다. 창고 상단부터 파일 순서를 확인하세요.")
    candidates = [
        n for n in range(COLS * 2, min(len(first), len(second)) + 1, COLS)
        if _aligned(first[-n:], second[:n])
    ]
    if len(candidates) != 1:
        raise ValueError("같은 창고의 겹치는 구간을 확인할 수 없습니다. 변경 없이 두 줄 이상 겹쳐야 합니다.")
    overlap = candidates[0]
    return first + second[overlap:], overlap


def group_icons(cells):
    groups = []
    for cell in cells:
        if cell.slot.empty:
            continue
        matches = [g for g in groups if difference(g.key, cell.key) <= MATCH]
        if len(matches) == 1:
            matches[0].cells.append(cell)
        else:
            groups.append(Group([cell]))
    return groups


def decode_icons(text):
    """Local suggestions must be validated against active item IDs before display."""
    try:
        data = json.loads(text)
        if not isinstance(data, dict) or len(data) > 5000:
            return {}
        return {bytes.fromhex(k): v for k, v in data.items()
                if len(k) == 150 and isinstance(v, str) and len(bytes.fromhex(k)) == 75}
    except (ValueError, TypeError):
        return {}


def suggestion(group, icons):
    hits = {v for k, v in icons.items() if difference(group.key, k) <= MATCH}
    return hits.pop() if len(hits) == 1 else None


def remember(store, confirmed):
    icons = decode_icons(store.get(ICONS, "{}"))
    for key, item_id in confirmed:
        icons = {k: v for k, v in icons.items() if difference(k, key) > MATCH}
        icons[key] = item_id
    if len(icons) > 5000:
        raise ValueError("저장할 아이콘이 너무 많습니다.")
    with store.db:
        store.set(ICONS, json.dumps({k.hex(): v for k, v in icons.items()}))
