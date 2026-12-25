"""Permanent & session-temporary user map bookmarks + live player map position state.

Strictly separated from per-quest coordinate overrides (zero SQLite schema changes required):
  - Quest coordinate overrides: ``source='user_calibrated'`` and ``related_quest_id != ''``
  - Permanent user bookmarks:   ``source='user_bookmark'``   and ``related_quest_id = ''``
  - Temporary session bookmarks: stored purely in-memory (`SessionMapNavigationState`),
    never written to SQLite ``HA_MapBookmark``, for current-raid/session tactical pings.

Bookmarks default to account-wide (``profile_id = 0``) so favorite extracts, loot rooms,
key doors, and landmarks stay visible across all character profiles, while still supporting
optional profile-specific bookmarks (``profile_id = active_profile_id``).
"""

from __future__ import annotations

from dataclasses import dataclass, replace
import math
import threading
import time
from typing import Any

from quest_map_guide import EXPEDITION_MAPS

BOOKMARK_SOURCE = "user_bookmark"

MAP_BOOKMARK_KEY_SETTING = "overlay.map_bookmark_key.v1"
DEFAULT_MAP_BOOKMARK_KEY = "alt_b"

MAP_TEMP_BOOKMARK_KEY_SETTING = "overlay.map_temp_bookmark_key.v1"
DEFAULT_MAP_TEMP_BOOKMARK_KEY = "mmb"

MAP_BOOKMARK_DELETE_KEY_SETTING = "overlay.map_bookmark_delete_key.v1"
DEFAULT_MAP_BOOKMARK_DELETE_KEY = "del_or_alt_x"

MAP_AUTO_OPEN_SETTING = "overlay.map_auto_open.v1"
DEFAULT_MAP_AUTO_OPEN = True

COMPASS_HUD_ENABLED_SETTING = "overlay.compass_hud.v1"
DEFAULT_COMPASS_HUD_ENABLED = True

COMPASS_SHOW_QUESTS_SETTING = "overlay.compass_show_quests.v1"
DEFAULT_COMPASS_SHOW_QUESTS = True

# Approximate full-map span in meters for distance display on Map & Compass Direction HUD.
DEFAULT_MAP_SPAN_METERS: float = 1000.0
MAP_SPAN_METERS: dict[str, float] = {
    "jacques_bridge": 1000.0,
    "sarlat_farm": 1000.0,
    "sombre_forest": 1000.0,
}
TEMP_BOOKMARK_COLOR = "#FF4757"
TEMP_BOOKMARK_SYMBOL = "◈"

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

MAP_TEMP_BOOKMARK_KEY_PRESETS: dict[str, dict[str, Any]] = {
    "mmb": {
        "key": "mmb",
        "label": "마우스 휠 클릭 + Alt+T (권장 · 한 손 핑 찍기/해제)",
        "short": "휠클릭/Alt+T",
        "combos": ((0x04, 0), (0x54, 0x12)),  # MMB or Alt+T
    },
    "alt_t": {
        "key": "alt_t",
        "label": "Alt + T (60%/텐키리스 포함 모든 키보드)",
        "short": "Alt+T",
        "combos": ((0x54, 0x12),),  # Alt+T
    },
    "t": {
        "key": "t",
        "label": "T (지도 열린 동안 단독 키)",
        "short": "T",
        "combos": ((0x54, 0),),
    },
    "off": {
        "key": "off",
        "label": "사용 안 함",
        "short": "OFF",
        "combos": (),
    },
}

MAP_BOOKMARK_DELETE_KEY_PRESETS: dict[str, dict[str, Any]] = {
    "del_or_alt_x": {
        "key": "del_or_alt_x",
        "label": "Delete 또는 Alt + X (권장 · 풀배열 + 60%/텐키리스 모두 호환)",
        "short": "Del/Alt+X",
        "combos": ((0x2E, 0), (0x58, 0x12)),  # VK_DELETE or Alt+X
    },
    "alt_x": {
        "key": "alt_x",
        "label": "Alt + X (60%/텐키리스 권장)",
        "short": "Alt+X",
        "combos": ((0x58, 0x12),),
    },
    "delete": {
        "key": "delete",
        "label": "Delete 단독 키",
        "short": "Del",
        "combos": ((0x2E, 0),),
    },
    "backspace": {
        "key": "backspace",
        "label": "Backspace (지도 열린 동안 호버 삭제)",
        "short": "Bksp",
        "combos": ((0x08, 0),),
    },
    "off": {
        "key": "off",
        "label": "인게임 삭제 단축키 끄기 (웹 지도에서만 삭제)",
        "short": "OFF",
        "combos": (),
    },
}


def normalize_map_bookmark_key(raw: str | None) -> str:
    key = (raw or "").strip().lower()
    return key if key in MAP_BOOKMARK_KEY_PRESETS else DEFAULT_MAP_BOOKMARK_KEY


def map_bookmark_key_meta(raw: str | None) -> dict[str, Any]:
    return dict(MAP_BOOKMARK_KEY_PRESETS[normalize_map_bookmark_key(raw)])


def normalize_map_temp_bookmark_key(raw: str | None) -> str:
    key = (raw or "").strip().lower()
    return key if key in MAP_TEMP_BOOKMARK_KEY_PRESETS else DEFAULT_MAP_TEMP_BOOKMARK_KEY


def map_temp_bookmark_key_meta(raw: str | None, *, permanent_key: str | None = None) -> dict[str, Any]:
    meta = dict(MAP_TEMP_BOOKMARK_KEY_PRESETS[normalize_map_temp_bookmark_key(raw)])
    # Avoid double-firing MMB if user explicitly assigned MMB to permanent bookmark
    if normalize_map_bookmark_key(permanent_key) == "mmb" and meta["key"] == "mmb":
        meta["combos"] = ((0x54, 0x12),)
        meta["short"] = "Alt+T"
    return meta


def normalize_map_bookmark_delete_key(raw: str | None) -> str:
    key = (raw or "").strip().lower()
    return key if key in MAP_BOOKMARK_DELETE_KEY_PRESETS else DEFAULT_MAP_BOOKMARK_DELETE_KEY


def map_bookmark_delete_key_meta(raw: str | None) -> dict[str, Any]:
    return dict(MAP_BOOKMARK_DELETE_KEY_PRESETS[normalize_map_bookmark_delete_key(raw)])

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
        "label": "내 핑 · 거점",
        "color": "#FF4757",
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
_CIRCLED_NUMS = (
    "①", "②", "③", "④", "⑤", "⑥", "⑦", "⑧", "⑨", "⑩",
    "⑪", "⑫", "⑬", "⑭", "⑮", "⑯", "⑰", "⑱", "⑲", "⑳",
)


def waypoint_order_badge(order_num: int) -> str:
    n = max(1, int(order_num or 1))
    return _CIRCLED_NUMS[n - 1] if 1 <= n <= len(_CIRCLED_NUMS) else f"({n})"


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


def cardinal_bearing_exact(
    origin_xy: tuple[float, float],
    target_xy: tuple[float, float],
) -> tuple[str, float]:
    """Compute exact floating-point compass bearing (0.0..360.0) and 8-way Korean cardinal."""
    dx = float(target_xy[0]) - float(origin_xy[0])
    dy = float(target_xy[1]) - float(origin_xy[1])
    if abs(dx) < 1e-6 and abs(dy) < 1e-6:
        return "중앙", 0.0
    deg_f = math.degrees(math.atan2(dx, -dy)) % 360.0
    idx = int(((deg_f + 22.5) % 360.0) // 45.0)
    return _CARDINALS_KO[idx], round(deg_f, 2)


def compute_target_vector(
    origin_xy: tuple[float, float],
    target_xy: tuple[float, float],
    *,
    map_id: str = "",
) -> tuple[str, float, float, int]:
    """Return ``(bearing_ko, bearing_deg_float, norm_dist, est_meters)`` from origin to target."""
    dx = float(target_xy[0]) - float(origin_xy[0])
    dy = float(target_xy[1]) - float(origin_xy[1])
    norm_d = math.hypot(dx, dy)
    span_m = MAP_SPAN_METERS.get((map_id or "").strip().lower(), DEFAULT_MAP_SPAN_METERS)
    meters = int(round(norm_d * span_m))
    b_ko, b_deg = cardinal_bearing_exact(origin_xy, target_xy)
    return b_ko, b_deg, round(norm_d, 4), meters


def format_distance_m(meters: int) -> str:
    m = max(0, int(meters))
    if m >= 1000:
        return f"{m / 1000.0:.2f}km"
    return f"{m}m"


@dataclass(frozen=True)
class TemporaryMapBookmark:
    """Session-only raid waypoint (never persisted to SQLite ``HA_MapBookmark``)."""

    temp_id: int
    map_id: str
    label: str
    nx: float
    ny: float
    color_hex: str = TEMP_BOOKMARK_COLOR
    symbol: str = TEMP_BOOKMARK_SYMBOL
    memo: str = ""
    bearing_ko: str = ""
    bearing_deg: int = 0
    created_ts: float = 0.0
    order_num: int = 1
    is_primary: bool = True

    def to_dict(self) -> dict[str, Any]:
        return {
            "temp_id": self.temp_id,
            "map_id": self.map_id,
            "label": self.label,
            "nx": self.nx,
            "ny": self.ny,
            "color_hex": self.color_hex,
            "symbol": self.symbol,
            "memo": self.memo,
            "bearing_ko": self.bearing_ko,
            "bearing_deg": self.bearing_deg,
            "order_num": self.order_num,
            "order_badge": waypoint_order_badge(self.order_num),
            "is_primary": self.is_primary,
            "temporary": True,
        }


@dataclass(frozen=True)
class PlayerMapPosition:
    """Last visually detected player red-arrow position on an expedition map."""

    map_id: str
    nx: float
    ny: float
    heading_hint_deg: float | None = None
    confidence: float = 1.0
    updated_ts: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        age_sec = round(max(0.0, time.time() - float(self.updated_ts)), 1) if self.updated_ts > 0 else None
        return {
            "map_id": self.map_id,
            "nx": self.nx,
            "ny": self.ny,
            "heading_hint_deg": self.heading_hint_deg,
            "confidence": self.confidence,
            "updated_ts": self.updated_ts,
            "age_sec": age_sec,
            "is_stale": bool(age_sec is not None and age_sec >= 45.0),
        }


_LAST_PLAYER_BY_MAP: dict[str, PlayerMapPosition] = {}


class SessionMapNavigationState:
    """Thread-safe in-memory store for session temporary bookmarks & detected player position."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._next_id: int = 1
        self._temp_by_map: dict[str, list[TemporaryMapBookmark]] = {}
        self._primary_temp_by_map: dict[str, int] = {}
        self._player_by_map: dict[str, PlayerMapPosition] = {}
        self._active_map_id: str = ""
        self._revision: int = 0

    def _sync_route_orders_locked(self, mid: str) -> None:
        rows = self._temp_by_map.get(mid)
        if not rows:
            self._primary_temp_by_map.pop(mid, None)
            return
        prim_id = self._primary_temp_by_map.get(mid)
        if prim_id is None or not any(item.temp_id == prim_id for item in rows):
            prim_id = rows[0].temp_id
            self._primary_temp_by_map[mid] = prim_id
        self._temp_by_map[mid] = [
            replace(item, order_num=idx + 1, is_primary=(item.temp_id == prim_id))
            for idx, item in enumerate(rows)
        ]

    @property
    def revision(self) -> int:
        with self._lock:
            return self._revision

    @property
    def active_map_id(self) -> str:
        with self._lock:
            return self._active_map_id

    def set_active_map(self, map_id: str) -> None:
        mid, _ = _map_key_for_id(map_id)
        with self._lock:
            if self._active_map_id != mid:
                self._active_map_id = mid
                self._revision += 1

    def set_player_position(
        self,
        map_id: str,
        nx: float,
        ny: float,
        *,
        heading_hint_deg: float | None = None,
        confidence: float = 1.0,
    ) -> PlayerMapPosition:
        mid, _ = _map_key_for_id(map_id)
        fx = round(max(0.005, min(0.995, float(nx))), 4)
        fy = round(max(0.005, min(0.995, float(ny))), 4)
        h_deg = round(float(heading_hint_deg) % 360.0, 1) if heading_hint_deg is not None else None
        pos = PlayerMapPosition(
            map_id=mid,
            nx=fx,
            ny=fy,
            heading_hint_deg=h_deg,
            confidence=round(float(confidence), 3),
            updated_ts=time.time(),
        )
        with self._lock:
            self._active_map_id = mid
            self._player_by_map[mid] = pos
            _LAST_PLAYER_BY_MAP[mid] = pos
            self._revision += 1
        return pos

    def get_player_position(self, map_id: str | None = None) -> PlayerMapPosition | None:
        with self._lock:
            mid = (map_id or self._active_map_id or "").strip().lower()
            return self._player_by_map.get(mid) if mid else None

    def list_temp_bookmarks(self, map_id: str) -> list[TemporaryMapBookmark]:
        mid, _ = _map_key_for_id(map_id)
        with self._lock:
            rows = list(self._temp_by_map.get(mid, ()))
            ppos = self._player_by_map.get(mid)
            if ppos is None or not rows:
                return rows
            origin = (ppos.nx, ppos.ny)
            refreshed: list[TemporaryMapBookmark] = []
            for tb in rows:
                b_ko, b_deg = cardinal_bearing_from(origin, (tb.nx, tb.ny))
                if tb.bearing_ko != b_ko or tb.bearing_deg != b_deg:
                    refreshed.append(replace(tb, bearing_ko=b_ko, bearing_deg=b_deg))
                else:
                    refreshed.append(tb)
            return refreshed

    def add_temp_bookmark(
        self,
        *,
        map_id: str,
        nx: float,
        ny: float,
        label: str = "",
        color_hex: str = TEMP_BOOKMARK_COLOR,
        memo: str = "",
        activate_map: bool = True,
    ) -> TemporaryMapBookmark:
        mid, _ = _map_key_for_id(map_id)
        try:
            fx = float(nx)
            fy = float(ny)
        except (TypeError, ValueError) as exc:
            raise ValueError("좌표(nx, ny)는 0.01~0.99 사이의 숫자여야 합니다.") from exc
        if not (0.005 <= fx <= 0.995 and 0.005 <= fy <= 0.995):
            raise ValueError("좌표는 지도 영역(0.01 ~ 0.99) 안쪽이어야 합니다.")
        fx = round(fx, 4)
        fy = round(fy, 4)
        with self._lock:
            cur_list = self._temp_by_map.setdefault(mid, [])
            origin = (0.5, 0.5)
            ppos = self._player_by_map.get(mid)
            if ppos is not None:
                origin = (ppos.nx, ppos.ny)
            b_ko, b_deg = cardinal_bearing_from(origin, (fx, fy))
            tid = self._next_id
            self._next_id += 1
            clean_lbl = str(label or "").strip()[:48] or f"임시 #{len(cur_list) + 1}"
            clean_col = normalize_color_hex(color_hex, TEMP_BOOKMARK_COLOR)
            bm = TemporaryMapBookmark(
                temp_id=tid,
                map_id=mid,
                label=clean_lbl,
                nx=fx,
                ny=fy,
                color_hex=clean_col,
                symbol=TEMP_BOOKMARK_SYMBOL,
                memo=str(memo or "").strip()[:160],
                bearing_ko=b_ko,
                bearing_deg=b_deg,
                created_ts=time.time(),
            )
            cur_list.append(bm)
            self._sync_route_orders_locked(mid)
            if activate_map or not self._active_map_id:
                self._active_map_id = mid
            self._revision += 1
            return self._temp_by_map[mid][-1]

    def get_primary_temp_bookmark(self, map_id: str | None = None) -> TemporaryMapBookmark | None:
        with self._lock:
            raw_mid = (map_id or self._active_map_id or "").strip().lower()
            if not raw_mid:
                for k, rows in self._temp_by_map.items():
                    if rows:
                        raw_mid = k
                        break
            if not raw_mid:
                return None
            rows = self._temp_by_map.get(raw_mid, [])
            for item in rows:
                if item.is_primary:
                    return item
            return rows[0] if rows else None

    def advance_primary_temp_bookmark(self, map_id: str | None = None) -> TemporaryMapBookmark | None:
        """Cycle the active primary waypoint along the numbered route (① → ② → ③ → ①)."""
        with self._lock:
            raw_mid = (map_id or self._active_map_id or "").strip().lower()
            if not raw_mid:
                for k, rows in self._temp_by_map.items():
                    if rows:
                        raw_mid = k
                        break
            if not raw_mid:
                return None
            rows = self._temp_by_map.get(raw_mid)
            if not rows:
                return None
            cur_prim = self._primary_temp_by_map.get(raw_mid, rows[0].temp_id)
            cur_idx = next((i for i, it in enumerate(rows) if it.temp_id == cur_prim), 0)
            next_idx = (cur_idx + 1) % len(rows)
            self._primary_temp_by_map[raw_mid] = rows[next_idx].temp_id
            self._sync_route_orders_locked(raw_mid)
            self._revision += 1
            return self._temp_by_map[raw_mid][next_idx]

    def delete_temp_bookmark(self, temp_id: int, *, map_id: str | None = None) -> TemporaryMapBookmark | None:
        tid = int(temp_id)
        with self._lock:
            target_maps = [map_id.strip().lower()] if map_id else list(self._temp_by_map.keys())
            for mid in target_maps:
                rows = self._temp_by_map.get(mid)
                if not rows:
                    continue
                for idx, item in enumerate(rows):
                    if item.temp_id == tid:
                        removed = rows.pop(idx)
                        self._sync_route_orders_locked(mid)
                        self._revision += 1
                        return removed
        return None

    def clear_temp_bookmarks(self, map_id: str | None = None) -> int:
        with self._lock:
            if map_id:
                mid, _ = _map_key_for_id(map_id)
                removed = len(self._temp_by_map.pop(mid, ()))
                self._primary_temp_by_map.pop(mid, None)
            else:
                removed = sum(len(v) for v in self._temp_by_map.values())
                self._temp_by_map.clear()
                self._primary_temp_by_map.clear()
            if removed > 0:
                self._revision += 1
            return removed

    def reset_session(self) -> None:
        with self._lock:
            self._temp_by_map.clear()
            self._primary_temp_by_map.clear()
            self._player_by_map.clear()
            _LAST_PLAYER_BY_MAP.clear()
            self._active_map_id = ""
            self._revision += 1


SHARED_SESSION_NAV = SessionMapNavigationState()


def _map_key_for_id(map_id: str) -> tuple[str, str]:
    mid = (map_id or "").strip().lower()
    if mid not in EXPEDITION_MAPS:
        raise ValueError(f"지원하지 않는 원정 지도 ID입니다: {map_id}")
    return mid, EXPEDITION_MAPS[mid].name_en


def _resolve_bearing_origin(
    map_id: str,
    session_nav: SessionMapNavigationState | None = None,
) -> tuple[float, float]:
    ppos = None
    if session_nav is not None:
        ppos = session_nav.get_player_position(map_id)
    if ppos is None:
        ppos = SHARED_SESSION_NAV.get_player_position(map_id)
    if ppos is None:
        ppos = _LAST_PLAYER_BY_MAP.get(map_id)
    if ppos is not None:
        return (ppos.nx, ppos.ny)
    return (0.5, 0.5)


def _row_to_bookmark(
    row: Any,
    map_id: str,
    *,
    origin_xy: tuple[float, float] = (0.5, 0.5),
) -> PermanentMapBookmark:
    cat = normalize_category(row["category"])
    meta = BOOKMARK_CATEGORIES[cat]
    nx = float(row["pos_x"])
    ny = float(row["pos_y"])
    # Normalize legacy pixel coordinates (>1.0) gracefully if any exist
    if nx > 1.0 or ny > 1.0:
        nx = max(0.01, min(0.99, nx / 1000.0))
        ny = max(0.01, min(0.99, ny / 1000.0))
    bearing_ko, bearing_deg = cardinal_bearing_from(origin_xy, (nx, ny))
    pid = int(row["profile_id"] or 0)
    raw_hex = str(row["color_hex"] or "").strip()
    if cat == "bookmark" and raw_hex.upper() == "#38BDF8":
        raw_hex = "#FF4757"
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
        color_hex=normalize_color_hex(raw_hex, meta["color"]),
        nx=round(nx, 4),
        ny=round(ny, 4),
        memo=str(row["memo"] or "").strip(),
        shared=(pid == 0),
        bearing_ko=bearing_ko,
        bearing_deg=bearing_deg,
        created_at=str(row["created_at"] or ""),
    )


def list_permanent_bookmarks(
    store,
    map_id: str,
    *,
    session_nav: SessionMapNavigationState | None = None,
) -> list[PermanentMapBookmark]:
    """Return all account-shared (profile_id=0) + active-profile permanent bookmarks for `map_id`."""
    mid, map_key = _map_key_for_id(map_id)
    pid = int(getattr(store, "active_profile_id", 1) or 1)
    origin_xy = _resolve_bearing_origin(mid, session_nav)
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
    return [_row_to_bookmark(r, mid, origin_xy=origin_xy) for r in rows]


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
    session_nav: SessionMapNavigationState | None = None,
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
    origin_xy = _resolve_bearing_origin(mid, session_nav)
    return _row_to_bookmark(row, mid, origin_xy=origin_xy)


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
