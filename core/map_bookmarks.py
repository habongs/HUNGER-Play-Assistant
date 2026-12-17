"""Permanent user map bookmarks (reusing SQLite ``HA_MapBookmark`` with zero schema changes).

Strictly separated from per-quest coordinate overrides:
  - Quest coordinate overrides: ``source='user_calibrated'`` and ``related_quest_id != ''``
  - Permanent user bookmarks:   ``source='user_bookmark'``   and ``related_quest_id = ''``

Bookmarks default to account-wide (``profile_id = 0``) so favorite extracts, loot rooms,
key doors, and landmarks stay visible across all character profiles, while still supporting
optional profile-specific bookmarks (``profile_id = active_profile_id``).
"""

from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Any

from quest_map_guide import EXPEDITION_MAPS

BOOKMARK_SOURCE = "user_bookmark"

MAP_BOOKMARK_KEY_SETTING = "overlay.map_bookmark_key.v1"
DEFAULT_MAP_BOOKMARK_KEY = "alt_b"

# Works on 60%/65%/75%/TKL/full-size keyboards & gaming mice; checked ONLY while `]` map overlay is visible.
MAP_BOOKMARK_KEY_PRESETS: dict[str, dict[str, Any]] = {
    "alt_b": {
        "key": "alt_b",
        "label": "Alt + B (권장 · 60%/텐키리스 포함 모든 키보드)",
        "short": "Alt+B",
        "vk": 0x42,       # VK_B
        "mod_vk": 0x12,   # VK_MENU (Alt)
    },
    "b": {
        "key": "b",
        "label": "B (지도 열린 동안 단독 키)",
        "short": "B",
        "vk": 0x42,       # VK_B
        "mod_vk": 0,
    },
    "mmb": {
        "key": "mmb",
        "label": "마우스 휠 클릭 (가운데 버튼 · 한 손 입력)",
        "short": "휠클릭",
        "vk": 0x04,       # VK_MBUTTON
        "mod_vk": 0,
    },
    "semicolon": {
        "key": "semicolon",
        "label": "; (세미콜론 · ] 키 바로 옆)",
        "short": ";",
        "vk": 0xBA,       # VK_OEM_1 (;)
        "mod_vk": 0,
    },
    "f2": {
        "key": "f2",
        "label": "F2",
        "short": "F2",
        "vk": 0x71,       # VK_F2
        "mod_vk": 0,
    },
    "insert": {
        "key": "insert",
        "label": "Insert (풀배열 키보드)",
        "short": "Ins",
        "vk": 0x2D,       # VK_INSERT
        "mod_vk": 0,
    },
    "off": {
        "key": "off",
        "label": "사용 안 함 (웹 지도에서만 북마크 추가)",
        "short": "OFF",
        "vk": 0,
        "mod_vk": 0,
    },
}


def normalize_map_bookmark_key(raw: str | None) -> str:
    key = (raw or "").strip().lower()
    return key if key in MAP_BOOKMARK_KEY_PRESETS else DEFAULT_MAP_BOOKMARK_KEY


def map_bookmark_key_meta(raw: str | None) -> dict[str, Any]:
    return dict(MAP_BOOKMARK_KEY_PRESETS[normalize_map_bookmark_key(raw)])

# Strictly matches HA_MapBookmark SQLite CHECK constraint:
# category IN ('quest','item','container','key','extract','bookmark')
BOOKMARK_CATEGORIES: dict[str, dict[str, str]] = {
    "extract": {
        "key": "extract",
        "label": "탈출구",
        "color": "#53F291",
        "symbol": "▲",
        "shape": "triangle",
    },
    "container": {
        "key": "container",
        "label": "파밍 · 상자",
        "color": "#FBBF24",
        "symbol": "◆",
        "shape": "diamond",
    },
    "key": {
        "key": "key",
        "label": "열쇠 · 잠금",
        "color": "#C084FC",
        "symbol": "✦",
        "shape": "diamond",
    },
    "item": {
        "key": "item",
        "label": "주요 아이템 · 위험",
        "color": "#FF6068",
        "symbol": "▲",
        "shape": "triangle",
    },
    "bookmark": {
        "key": "bookmark",
        "label": "거점 · 여관 · 메모",
        "color": "#38BDF8",
        "symbol": "★",
        "shape": "star",
    },
    "quest": {
        "key": "quest",
        "label": "퀘스트 지점",
        "color": "#E2E8F0",
        "symbol": "●",
        "shape": "circle",
    },
}

_CATEGORY_ALIASES: dict[str, str] = {
    "loot": "container",
    "chest": "container",
    "danger": "item",
    "boss": "item",
    "landmark": "bookmark",
    "inn": "bookmark",
    "custom": "bookmark",
    "memo": "bookmark",
}

_CARDINALS_KO = ("북", "북동", "동", "남동", "남", "남서", "서", "북서")


@dataclass(frozen=True)
class PermanentMapBookmark:
    bookmark_id: int
    profile_id: int          # 0 = account-shared, >0 = profile-only
    map_id: str
    map_key: str
    category: str
    category_label: str
    symbol: str
    shape: str
    label: str
    color_hex: str
    nx: float
    ny: float
    memo: str
    shared: bool
    bearing_ko: str
    bearing_deg: int
    created_at: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "bookmark_id": self.bookmark_id,
            "profile_id": self.profile_id,
            "map_id": self.map_id,
            "map_key": self.map_key,
            "category": self.category,
            "category_label": self.category_label,
            "symbol": self.symbol,
            "shape": self.shape,
            "label": self.label,
            "color_hex": self.color_hex,
            "nx": self.nx,
            "ny": self.ny,
            "memo": self.memo,
            "shared": self.shared,
            "bearing_ko": self.bearing_ko,
            "bearing_deg": self.bearing_deg,
            "created_at": self.created_at,
        }


def normalize_category(raw: str | None) -> str:
    key = (raw or "").strip().lower()
    key = _CATEGORY_ALIASES.get(key, key)
    return key if key in BOOKMARK_CATEGORIES else "bookmark"


def normalize_color_hex(raw: str | None, fallback: str) -> str:
    s = (raw or "").strip()
    if len(s) == 7 and s.startswith("#") and all(c in "0123456789abcdefABCDEF" for c in s[1:]):
        return s.upper()
    return fallback


def cardinal_bearing_from(
    origin_xy: tuple[float, float],
    target_xy: tuple[float, float],
) -> tuple[str, int]:
    """Compute compass direction (8-way Korean + degree 0..359, North=0/East=90/South=180)."""
    dx = float(target_xy[0]) - float(origin_xy[0])
    dy = float(target_xy[1]) - float(origin_xy[1])
    if abs(dx) < 1e-6 and abs(dy) < 1e-6:
        return "중앙", 0
    # Screen/map Y increases downward, so North is (0, -1), East is (+1, 0)
    deg = int(round(math.degrees(math.atan2(dx, -dy)))) % 360
    idx = int(((deg + 22.5) % 360) // 45)
    return _CARDINALS_KO[idx], deg


def _map_key_for_id(map_id: str) -> tuple[str, str]:
    mid = (map_id or "").strip().lower()
    if mid not in EXPEDITION_MAPS:
        raise ValueError(f"지원하지 않는 원정 지도 ID입니다: {map_id}")
    return mid, EXPEDITION_MAPS[mid].name_en


def _row_to_bookmark(row: Any, map_id: str) -> PermanentMapBookmark:
    cat = normalize_category(row["category"])
    meta = BOOKMARK_CATEGORIES[cat]
    nx = float(row["pos_x"])
    ny = float(row["pos_y"])
    # Normalize legacy pixel coordinates (>1.0) gracefully if any exist
    if nx > 1.0 or ny > 1.0:
        nx = max(0.01, min(0.99, nx / 1000.0))
        ny = max(0.01, min(0.99, ny / 1000.0))
    bearing_ko, bearing_deg = cardinal_bearing_from((0.5, 0.5), (nx, ny))
    pid = int(row["profile_id"] or 0)
    return PermanentMapBookmark(
        bookmark_id=int(row["bookmark_id"]),
        profile_id=pid,
        map_id=map_id,
        map_key=str(row["map_key"] or ""),
        category=cat,
        category_label=meta["label"],
        symbol=meta["symbol"],
        shape=meta["shape"],
        label=str(row["label"] or "").strip() or meta["label"],
        color_hex=normalize_color_hex(row["color_hex"], meta["color"]),
        nx=round(nx, 4),
        ny=round(ny, 4),
        memo=str(row["memo"] or "").strip(),
        shared=(pid == 0),
        bearing_ko=bearing_ko,
        bearing_deg=bearing_deg,
        created_at=str(row["created_at"] or ""),
    )


def list_permanent_bookmarks(store, map_id: str) -> list[PermanentMapBookmark]:
    """Return all account-shared (profile_id=0) + active-profile permanent bookmarks for `map_id`."""
    mid, map_key = _map_key_for_id(map_id)
    pid = int(getattr(store, "active_profile_id", 1) or 1)
    rows = store.db.execute(
        """SELECT bookmark_id, profile_id, map_key, category, label, color_hex,
                  pos_x, pos_y, memo, created_at
           FROM HA_MapBookmark
           WHERE (profile_id = 0 OR profile_id = ?)
             AND (LOWER(map_key) = LOWER(?) OR LOWER(map_key) = LOWER(?))
             AND source = ?
             AND COALESCE(related_quest_id, '') = ''
           ORDER BY bookmark_id ASC""",
        (pid, map_key, mid, BOOKMARK_SOURCE),
    ).fetchall()
    return [_row_to_bookmark(r, mid) for r in rows]


def save_permanent_bookmark(
    store,
    *,
    map_id: str,
    nx: float,
    ny: float,
    label: str,
    category: str = "landmark",
    color_hex: str = "",
    memo: str = "",
    shared: bool = True,
    bookmark_id: int | None = None,
) -> PermanentMapBookmark:
    """Create or update a permanent user bookmark on `HA_MapBookmark`."""
    mid, map_key = _map_key_for_id(map_id)
    try:
        fx = float(nx)
        fy = float(ny)
    except (TypeError, ValueError) as exc:
        raise ValueError("좌표(nx, ny)는 0.01~0.99 사이의 숫자여야 합니다.") from exc
    if not (0.01 <= fx <= 0.99 and 0.01 <= fy <= 0.99):
        raise ValueError("좌표는 지도 영역(0.01 ~ 0.99) 안쪽이어야 합니다.")

    cat = normalize_category(category)
    meta = BOOKMARK_CATEGORIES[cat]
    clean_label = str(label or "").strip()[:60] or meta["label"]
    clean_color = normalize_color_hex(color_hex, meta["color"])
    clean_memo = str(memo or "").strip()[:240]
    pid = 0 if shared else int(getattr(store, "active_profile_id", 1) or 1)

    with store.db:
        if bookmark_id is not None:
            bid = int(bookmark_id)
            cur = store.db.execute(
                """UPDATE HA_MapBookmark
                   SET profile_id=?, map_key=?, category=?, label=?, color_hex=?,
                       pos_x=?, pos_y=?, memo=?
                   WHERE bookmark_id=? AND source=? AND COALESCE(related_quest_id, '') = ''""",
                (pid, map_key, cat, clean_label, clean_color, fx, fy, clean_memo, bid, BOOKMARK_SOURCE),
            )
            if not cur.rowcount:
                raise KeyError(f"수정할 영구 북마크를 찾지 못했습니다: {bid}")
            target_id = bid
        else:
            cur = store.db.execute(
                """INSERT INTO HA_MapBookmark(
                    profile_id, map_key, floor_level, category, label, color_hex,
                    pos_x, pos_y, related_quest_id, memo, source
                ) VALUES(?, ?, 0, ?, ?, ?, ?, ?, '', ?, ?)""",
                (pid, map_key, cat, clean_label, clean_color, fx, fy, clean_memo, BOOKMARK_SOURCE),
            )
            target_id = int(cur.lastrowid)

    if hasattr(store, "invalidate_caches"):
        store.invalidate_caches()

    row = store.db.execute(
        """SELECT bookmark_id, profile_id, map_key, category, label, color_hex,
                  pos_x, pos_y, memo, created_at
           FROM HA_MapBookmark WHERE bookmark_id=?""",
        (target_id,),
    ).fetchone()
    return _row_to_bookmark(row, mid)


def delete_permanent_bookmark(store, bookmark_id: int) -> bool:
    """Delete a permanent user bookmark (never deletes quest coordinate overrides)."""
    bid = int(bookmark_id)
    with store.db:
        cur = store.db.execute(
            """DELETE FROM HA_MapBookmark
               WHERE bookmark_id=? AND source=? AND COALESCE(related_quest_id, '') = ''""",
            (bid, BOOKMARK_SOURCE),
        )
    deleted = int(cur.rowcount or 0) > 0
    if deleted and hasattr(store, "invalidate_caches"):
        store.invalidate_caches()
    return deleted
