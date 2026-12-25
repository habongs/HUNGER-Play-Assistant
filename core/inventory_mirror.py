"""Secondary-Monitor Interactive 2D Inventory Grid Mirror Board (`Phase 6` · `v3.3.0`).

Maintains a zero-image, zero-memory-leak in-memory snapshot of the latest analyzed
Stash / Weapon Locker / Bag / Field Container / Shop slot grids and re-evaluates every
identified slot dynamically against the active profile's live quest, cosmetic, profession,
lock (`🔒`), and high-value rules.

Coexistence design (`ON/OFF` toggle):
  - Works seamlessly alongside the in-game `F6` slot border overlay (`source='live_overlay'`),
    OR completely standalone with `F6` turned OFF (`source='f4_scan'` / `'web_scan'`), giving
    0% in-game visual clutter on the primary gaming monitor.
"""

from __future__ import annotations

from datetime import datetime, timezone
import threading
import time
from typing import Any

from recommendation import (
    COSMETIC_COLOR,
    DEFAULT_PRICE,
    FUTURE_COLOR,
    PROFESSION_COLOR,
    evaluate_item,
)

MIRROR_BOARD_ENABLED_KEY = "mirror.board_enabled.v1"

_VALID_MIRROR_SCREENS: frozenset[str] = frozenset({
    "stash_split",
    "weapon_locker",
    "standalone_inventory",
    "field_container",
    "shop",
})

_SCREEN_LABELS_KO: dict[str, str] = {
    "stash_split": "창고 + 가방 분할 화면",
    "weapon_locker": "무기 보관함 (2:1 와이드 격자)",
    "standalone_inventory": "단독 소지품(가방) 화면",
    "field_container": "원정 상자 / 전리품 + 가방",
    "shop": "상인 거래 화면 + 가방",
}

_REGION_LABELS_KO: dict[str, str] = {
    "stash": "창고 격자",
    "bag": "소지품(가방) 격자",
    "safe_pocket": "🔒 금고 격자 (사망 시 보존)",
    "equipment": "장착 장비 격자",
    "tool_belt": "도구 벨트 격자",
    "field_container": "전리품 / 보관함 격자",
    "shop": "상점 진열 격자",
    "unknown": "인벤토리 격자",
}

_SOURCE_LABELS_KO: dict[str, str] = {
    "live_overlay": "실시간 화면 연동",
    "f4_scan": "인게임 F4 스캔 (오버레이 OFF 호환)",
    "web_scan": "보조 모니터 웹 스캔",
}


def is_mirror_board_enabled(store) -> bool:
    raw = str(store.get(MIRROR_BOARD_ENABLED_KEY, "1") or "1").strip().lower()
    return raw not in ("0", "false", "no", "off")


def set_mirror_board_enabled(store, enabled: bool) -> bool:
    val = "1" if bool(enabled) else "0"
    with store.db:
        store.set(MIRROR_BOARD_ENABLED_KEY, val)
    return bool(enabled)


def _short_cell_label(name_ko: str) -> str:
    clean = (name_ko or "").strip()
    if " - " in clean:
        # Show specific item/skin part on compact 48px cell (e.g. '복식 제작자 제작법 - 마대 잡낭' -> '마대잡낭')
        tail = clean.split(" - ", 1)[1].strip()
        if tail:
            clean = tail
    compact = clean.replace(" ", "")
    return compact[:4] if len(compact) > 4 else compact


class SharedInventoryMirror:
    """Thread-safe lightweight 2D slot-grid mirror shared between Vision workers and Local Web API."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._seq: int = 0
        self._snapshot: dict[str, Any] | None = None
        self._clean_bag_shape: tuple[int, int, int] | None = None
        self._clean_bag_cells: dict[tuple[int, int], tuple[float, dict[str, Any]]] = {}
        self._clean_safe_shape: tuple[int, int, int] | None = None
        self._clean_safe_cells: dict[tuple[int, int], tuple[float, dict[str, Any]]] = {}

    @property
    def seq(self) -> int:
        with self._lock:
            return self._seq

    def clear(self) -> None:
        with self._lock:
            self._seq += 1
            self._snapshot = None
            self._clean_bag_shape = None
            self._clean_bag_cells.clear()
            self._clean_safe_shape = None
            self._clean_safe_cells.clear()

    def record_analysis(
        self,
        analysis: Any,
        *,
        profile_id: int = 1,
        source: str = "live_overlay",
    ) -> int:
        """Record a compact pure-Python 2D grid snapshot from a `ScreenAnalysis` (retains 0 image bytes)."""
        if analysis is None:
            return self.seq
        stype = str(getattr(analysis, "screen_type", "") or "")
        grids_raw = tuple(getattr(analysis, "grids", ()) or ())
        if stype not in _VALID_MIRROR_SCREENS or not grids_raw:
            return self.seq

        # Map (region, row, col) -> (item_id, uncertain, score)
        id_map: dict[tuple[str, int, int], tuple[str, bool, float]] = {}
        for slot_id in tuple(getattr(analysis, "identified", ()) or ()):
            c = getattr(slot_id, "cell", None)
            m = getattr(slot_id, "match", None)
            reg = str(getattr(slot_id, "region", "") or "")
            if c is None or m is None:
                continue
            iid = str(getattr(m, "item_id", "") or "")
            unc = bool(getattr(m, "uncertain", False))
            sc = float(getattr(m, "score", 0.0) or 0.0)
            if iid:
                id_map[(reg, int(c.row), int(c.col))] = (iid, unc, round(sc, 3))

        tip_obj = getattr(analysis, "tooltip", None)
        tip_rect = getattr(tip_obj, "panel_rect", None) if tip_obj is not None else None
        if not (isinstance(tip_rect, (tuple, list)) and len(tip_rect) == 4 and tip_rect[2] > 0 and tip_rect[3] > 0):
            tip_rect = None

        norm_grids: list[dict[str, Any]] = []
        for g in grids_raw:
            reg = str(getattr(g, "region", "unknown") or "unknown")
            rows = max(1, int(getattr(g, "rows", 1) or 1))
            cols = max(1, int(getattr(g, "cols", 1) or 1))
            gw = max(1, int(getattr(g, "cell_w", 64) or 64))
            gh = max(1, int(getattr(g, "cell_h", 64) or 64))
            g_bounds_raw = getattr(g, "bounds", None)
            if isinstance(g_bounds_raw, (tuple, list)) and len(g_bounds_raw) == 4:
                g_bounds = [int(v) for v in g_bounds_raw]
            else:
                g_origin = getattr(g, "origin", (0, 0)) or (0, 0)
                g_pitch = int(getattr(g, "pitch", gw) or gw)
                g_pitch_y = int(getattr(g, "pitch_y", gh) or gh)
                g_bounds = [int(g_origin[0]), int(g_origin[1]), int(cols * g_pitch), int(rows * g_pitch_y)]
            is_wide_grid = bool(stype == "weapon_locker" and reg == "stash") or (gw >= int(gh * 1.45))

            cell_entries: list[dict[str, Any]] = []
            for c in tuple(getattr(g, "cells", ()) or ()):
                r_idx = int(getattr(c, "row", 0) or 0)
                c_idx = int(getattr(c, "col", 0) or 0)
                cx = int(getattr(c, "x", 0) or 0)
                cy = int(getattr(c, "y", 0) or 0)
                cw = int(getattr(c, "w", gw) or gw)
                ch = int(getattr(c, "h", gh) or gh)
                is_wide = is_wide_grid or (cw >= int(max(1, ch) * 1.45))
                m_info = id_map.get((reg, r_idx, c_idx))
                qty_raw = getattr(c, "qty", None)
                qty_val = int(qty_raw) if isinstance(qty_raw, int) and qty_raw >= 1 else None
                tip_occ = False
                if tip_rect is not None and cw > 0 and ch > 0:
                    ix1 = max(cx, int(tip_rect[0]))
                    iy1 = max(cy, int(tip_rect[1]))
                    ix2 = min(cx + cw, int(tip_rect[0]) + int(tip_rect[2]))
                    iy2 = min(cy + ch, int(tip_rect[1]) + int(tip_rect[3]))
                    if ix2 > ix1 and iy2 > iy1:
                        tip_occ = ((ix2 - ix1) * (iy2 - iy1)) >= (0.08 * cw * ch)
                cell_entries.append(
                    {
                        "row": r_idx,
                        "col": c_idx,
                        "x": cx,
                        "y": cy,
                        "w": cw,
                        "h": ch,
                        "empty": bool(getattr(c, "empty", False)),
                        "blocked": bool(getattr(c, "blocked", False)),
                        "occluded": bool(getattr(c, "occluded", False)),
                        "tooltip_occluded": bool(tip_occ),
                        "highlighted": bool(getattr(c, "highlighted", False)),
                        "is_wide": bool(is_wide),
                        "qty": qty_val,
                        "item_id": m_info[0] if m_info else "",
                        "uncertain": m_info[1] if m_info else False,
                        "score": m_info[2] if m_info else 0.0,
                    }
                )

            cell_entries.sort(key=lambda it: (it["row"], it["col"]))
            if not any(b for b in g_bounds) and cell_entries:
                min_x = min(it["x"] for it in cell_entries)
                min_y = min(it["y"] for it in cell_entries)
                max_x = max(it["x"] + it["w"] for it in cell_entries)
                max_y = max(it["y"] + it["h"] for it in cell_entries)
                g_bounds = [min_x, min_y, max(1, max_x - min_x), max(1, max_y - min_y)]
            norm_grids.append(
                {
                    "region": reg,
                    "rows": rows,
                    "cols": cols,
                    "bounds": g_bounds,
                    "is_wide_grid": is_wide_grid,
                    "cells": cell_entries,
                }
            )

        elapsed_ms = round(float(getattr(analysis, "elapsed_ms", 0.0) or 0.0), 1)
        now_iso = datetime.now(timezone.utc).isoformat(timespec="seconds")
        now_mono = time.monotonic()
        with self._lock:
            bag_g = next((ng for ng in norm_grids if ng["region"] == "bag"), None)
            if bag_g is not None:
                b_shape = (int(profile_id), int(bag_g["rows"]), int(bag_g["cols"]))
                if self._clean_bag_shape != b_shape:
                    self._clean_bag_shape = b_shape
                    self._clean_bag_cells.clear()
                for ce in bag_g["cells"]:
                    if not ce["blocked"] and not ce["occluded"]:
                        self._clean_bag_cells[(ce["row"], ce["col"])] = (now_mono, dict(ce))
            safe_g = next((ng for ng in norm_grids if ng["region"] == "safe_pocket"), None)
            if safe_g is not None:
                s_shape = (int(profile_id), int(safe_g["rows"]), int(safe_g["cols"]))
                if self._clean_safe_shape != s_shape:
                    self._clean_safe_shape = s_shape
                    self._clean_safe_cells.clear()
                for ce in safe_g["cells"]:
                    if not ce["blocked"] and not ce["occluded"]:
                        self._clean_safe_cells[(ce["row"], ce["col"])] = (now_mono, dict(ce))
            self._seq += 1
            self._snapshot = {
                "seq": self._seq,
                "profile_id": int(profile_id),
                "screen_type": stype,
                "source": str(source or "live_overlay"),
                "elapsed_ms": elapsed_ms,
                "updated_at_utc": now_iso,
                "updated_mono": now_mono,
                "grids": norm_grids,
            }
            return self._seq

    def get_live_bag_state(
        self,
        *,
        profile_id: int | None = None,
        max_age_sec: float = 25.0,
    ) -> dict[str, Any] | None:
        """Return live unobstructed/de-occluded bag occupancy & slot items for in-raid swap/drop math."""
        now_mono = time.monotonic()
        with self._lock:
            snap = self._snapshot
            if snap is None:
                return None
            if profile_id is not None and int(snap.get("profile_id", 1)) != int(profile_id):
                return None
            age = now_mono - float(snap.get("updated_mono", 0.0) or 0.0)
            if max_age_sec > 0 and age > max_age_sec:
                return None
            bag_g = next((ng for ng in snap["grids"] if ng["region"] == "bag"), None)
            if bag_g is None or not bag_g["cells"]:
                return None
            safe_g = next((ng for ng in snap["grids"] if ng["region"] == "safe_pocket"), None)
            clean_cache = dict(self._clean_bag_cells)
            clean_safe_cache = dict(self._clean_safe_cells)
            g_bounds = list(bag_g.get("bounds") or [0, 0, 0, 0])
            raw_cells = [dict(ce) for ce in bag_g["cells"]]
            safe_bounds = list(safe_g.get("bounds") or [0, 0, 0, 0]) if safe_g is not None else [0, 0, 0, 0]
            raw_safe_cells = [dict(ce) for ce in safe_g["cells"]] if safe_g is not None else []
            stype = str(snap["screen_type"])

        clean_ttl = 8.0 if max_age_sec <= 0 else min(float(max_age_sec), 8.0)
        merged_cells: list[dict[str, Any]] = []
        free_slots = 0
        unknown_occluded = 0
        for ce in raw_cells:
            key = (ce["row"], ce["col"])
            if not ce["blocked"] and not ce["occluded"]:
                if ce["empty"]:
                    free_slots += 1
                merged_cells.append(ce)
                continue
            cached = clean_cache.get(key)
            if cached is not None and (now_mono - cached[0]) <= clean_ttl:
                restored = dict(cached[1])
                restored["restored_from_clean"] = True
                restored["clean_age_sec"] = round(max(0.0, now_mono - cached[0]), 2)
                if restored["empty"]:
                    free_slots += 1
                merged_cells.append(restored)
                continue
            unknown_occluded += 1
            merged_cells.append(ce)

        merged_safe_cells: list[dict[str, Any]] = []
        safe_free_slots = 0
        safe_unknown_occluded = 0
        for ce in raw_safe_cells:
            key = (ce["row"], ce["col"])
            if not ce["blocked"] and not ce["occluded"]:
                if ce["empty"]:
                    safe_free_slots += 1
                merged_safe_cells.append(ce)
                continue
            cached_s = clean_safe_cache.get(key)
            if cached_s is not None and (now_mono - cached_s[0]) <= clean_ttl:
                restored_s = dict(cached_s[1])
                restored_s["restored_from_clean"] = True
                restored_s["clean_age_sec"] = round(max(0.0, now_mono - cached_s[0]), 2)
                if restored_s["empty"]:
                    safe_free_slots += 1
                merged_safe_cells.append(restored_s)
                continue
            safe_unknown_occluded += 1
            merged_safe_cells.append(ce)

        total_slots = len(merged_cells)
        if total_slots < 4:
            return None
        used_slots = max(0, total_slots - free_slots - unknown_occluded)
        safe_total_slots = len(merged_safe_cells)
        safe_used_slots = max(0, safe_total_slots - safe_free_slots - safe_unknown_occluded)
        return {
            "screen_type": stype,
            "bounds": g_bounds,
            "total_slots": total_slots,
            "used_slots": used_slots,
            "free_slots": free_slots,
            "unknown_occluded": unknown_occluded,
            "is_full": bool(free_slots == 0 and unknown_occluded == 0 and used_slots >= total_slots),
            "cells": merged_cells,
            "safe_pocket_bounds": safe_bounds,
            "safe_pocket_total_slots": safe_total_slots,
            "safe_pocket_used_slots": safe_used_slots,
            "safe_pocket_free_slots": safe_free_slots,
            "safe_pocket_unknown_occluded": safe_unknown_occluded,
            "safe_pocket_cells": merged_safe_cells,
        }

    def build_board_payload(
        self,
        store,
        *,
        high_price: int = DEFAULT_PRICE,
    ) -> dict[str, Any]:
        """Build JSON-ready Mirror Board response with live item recommendation colors & lock states."""
        enabled = is_mirror_board_enabled(store)
        with self._lock:
            seq = self._seq
            snap = dict(self._snapshot) if self._snapshot is not None else None

        active_pid = int(getattr(store, "active_profile_id", 1))
        if snap is not None and int(snap.get("profile_id", 1)) != active_pid:
            snap = None

        if snap is None:
            return {
                "enabled": enabled,
                "seq": seq,
                "profile_id": active_pid,
                "has_snapshot": False,
                "screen_type": "",
                "screen_label_ko": "대기 중 (인게임 창고·가방 열기 또는 F4 / [지금 미러 스캔])",
                "source": "",
                "source_label_ko": "",
                "updated_at_utc": "",
                "elapsed_ms": 0.0,
                "summary_counts": {
                    "urgent_quest": 0,
                    "locked": 0,
                    "future": 0,
                    "valuable": 0,
                    "cosmetic": 0,
                    "profession": 0,
                    "neutral": 0,
                    "unknown": 0,
                },
                "grids": [],
            }

        counts = {
            "urgent_quest": 0,
            "locked": 0,
            "future": 0,
            "valuable": 0,
            "cosmetic": 0,
            "profession": 0,
            "neutral": 0,
            "unknown": 0,
        }
        eval_cache: dict[str, Any] = {}
        pref_cache: dict[str, tuple[Any, bool, bool]] = {}

        out_grids: list[dict[str, Any]] = []
        stype = str(snap["screen_type"])
        for g in snap["grids"]:
            reg = str(g["region"])
            reg_ko = (
                "무기 보관함 격자 (2:1)"
                if (stype == "weapon_locker" and reg == "stash")
                else _REGION_LABELS_KO.get(reg, reg)
            )
            occupied_cnt = 0
            identified_cnt = 0
            out_cells: list[dict[str, Any]] = []

            for c in g["cells"]:
                if c["blocked"]:
                    state = "blocked"
                elif c["occluded"]:
                    state = "occluded"
                elif c["empty"]:
                    state = "empty"
                else:
                    occupied_cnt += 1
                    iid = str(c["item_id"] or "")
                    if not iid or c["uncertain"]:
                        state = "unknown"
                        counts["unknown"] += 1
                    else:
                        state = "item"

                if state != "item":
                    is_safe_empty = bool(reg == "safe_pocket" and state == "empty")
                    out_cells.append(
                        {
                            "row": c["row"],
                            "col": c["col"],
                            "state": state,
                            "is_wide": c["is_wide"],
                            "highlighted": c["highlighted"],
                            "qty": c["qty"],
                            "item_id": "",
                            "name_ko": "",
                            "name_en": "",
                            "short_ko": (
                                "가림"
                                if state == "occluded"
                                else ("?" if state == "unknown" else ("🔒" if is_safe_empty else ""))
                            ),
                            "tag": "",
                            "color": "",
                            "kind": "neutral",
                            "badge": "",
                            "locked": False,
                            "unit_price": 0,
                            "est_value": 0,
                            "detail_line": (
                                "툴팁으로 가려진 슬롯"
                                if state == "occluded"
                                else (
                                    "미학습 아이콘 (마우스를 한 번 올리면 자동 학습)"
                                    if state == "unknown"
                                    else ("🔒 금고 보호 빈칸 (원정 중 사망 시에도 보존)" if is_safe_empty else "")
                                )
                            ),
                        }
                    )
                    continue

                iid = str(c["item_id"])
                dec = eval_cache.get(iid)
                if dec is None:
                    try:
                        dec = evaluate_item(store, iid, high_price)
                    except ValueError:
                        dec = None
                    eval_cache[iid] = dec

                if dec is None:
                    counts["unknown"] += 1
                    out_cells.append(
                        {
                            "row": c["row"],
                            "col": c["col"],
                            "state": "unknown",
                            "is_wide": c["is_wide"],
                            "highlighted": c["highlighted"],
                            "qty": c["qty"],
                            "item_id": iid,
                            "name_ko": iid,
                            "name_en": "",
                            "short_ko": "?",
                            "tag": "",
                            "color": "",
                            "kind": "neutral",
                            "badge": "",
                            "locked": False,
                            "unit_price": 0,
                            "est_value": 0,
                            "detail_line": "카탈로그 미등록 항목",
                        }
                    )
                    continue

                identified_cnt += 1
                p_info = pref_cache.get(iid)
                if p_info is None:
                    try:
                        p_row = store.pref(iid)
                        if p_row is not None:
                            p_info = (p_row["target"], bool(p_row["locked"]), bool(p_row["recipe_known"]))
                        else:
                            p_info = (None, False, False)
                    except Exception:
                        p_info = (None, False, False)
                    pref_cache[iid] = p_info
                is_locked = p_info[1]

                is_future = bool(dec.kind == "neutral" and dec.future_quests)
                is_prof_use = bool(
                    (dec.profession_material or dec.profession_next_tier)
                    and not (dec.category == "Recipes" and dec.recipe_known)
                )
                if dec.kind == "essential":
                    if dec.has_active_quest:
                        tag = "Q!"
                        counts["urgent_quest"] += 1
                    else:
                        tag = "보"
                        counts["locked"] += 1
                    color = dec.color
                elif dec.kind == "quest":
                    tag = "Q?"
                    color = dec.color
                    counts["urgent_quest"] += 1
                elif is_locked:
                    tag = "보"
                    color = "#53F291"
                    counts["locked"] += 1
                elif is_future:
                    tag = "미"
                    color = FUTURE_COLOR
                    counts["future"] += 1
                elif dec.kind == "valuable":
                    tag = "₩"
                    color = dec.color
                    counts["valuable"] += 1
                elif dec.cosmetic_needed:
                    tag = "스"
                    color = COSMETIC_COLOR
                    counts["cosmetic"] += 1
                elif is_prof_use:
                    tag = "직"
                    color = PROFESSION_COLOR
                    counts["profession"] += 1
                else:
                    tag = ""
                    color = "#3A4E59"
                    counts["neutral"] += 1

                unit_price = int(dec.price or 0)
                eff_qty = int(c["qty"] or 1)
                detail_parts = ["🔒 금고 보호(사망 시 보존)" if reg == "safe_pocket" else "", dec.badge]
                if dec.quest_names:
                    detail_parts.append(", ".join(dec.quest_names[:2]))
                elif dec.cosmetic_needed and getattr(dec, "cosmetic_note", ""):
                    detail_parts.append(str(dec.cosmetic_note))
                elif is_prof_use and getattr(dec, "profession_note", ""):
                    detail_parts.append(str(dec.profession_note))
                if unit_price > 0:
                    detail_parts.append(f"단가 {unit_price:,}동")

                out_cells.append(
                    {
                        "row": c["row"],
                        "col": c["col"],
                        "state": "item",
                        "is_wide": c["is_wide"],
                        "highlighted": c["highlighted"],
                        "qty": c["qty"],
                        "item_id": dec.item_id,
                        "name_ko": dec.name_ko,
                        "name_en": dec.name_en,
                        "short_ko": _short_cell_label(dec.name_ko),
                        "tag": tag,
                        "color": color,
                        "kind": dec.kind,
                        "badge": dec.badge,
                        "locked": is_locked,
                        "unit_price": unit_price,
                        "est_value": unit_price * eff_qty,
                        "detail_line": " · ".join(p for p in detail_parts if p),
                    }
                )

            out_grids.append(
                {
                    "region": reg,
                    "region_ko": reg_ko,
                    "rows": g["rows"],
                    "cols": g["cols"],
                    "is_wide_grid": g["is_wide_grid"],
                    "occupied_count": occupied_cnt,
                    "identified_count": identified_cnt,
                    "cells": out_cells,
                }
            )

        src = str(snap["source"])
        return {
            "enabled": enabled,
            "seq": seq,
            "has_snapshot": True,
            "profile_id": snap["profile_id"],
            "screen_type": stype,
            "screen_label_ko": _SCREEN_LABELS_KO.get(stype, stype),
            "source": src,
            "source_label_ko": _SOURCE_LABELS_KO.get(src, src),
            "updated_at_utc": snap["updated_at_utc"],
            "elapsed_ms": snap["elapsed_ms"],
            "summary_counts": counts,
            "grids": out_grids,
        }


SHARED_INVENTORY_MIRROR = SharedInventoryMirror()


def locate_slot_in_live_bag(
    live_bag_state: dict[str, Any] | None,
    slot: tuple[int, int, int, int] | None,
    client_bounds: tuple[int, int, int, int] | list[int] | None,
) -> tuple[bool, tuple[int, int] | None]:
    """Check whether screen-space `slot` sits inside the live `bag` grid, returning `(in_bag, (row, col))`."""
    if not live_bag_state or not slot or len(slot) != 4:
        return False, None
    sx, sy, sw, sh = int(slot[0]), int(slot[1]), int(slot[2]), int(slot[3])
    ox = int(client_bounds[0]) if (client_bounds and len(client_bounds) >= 2) else 0
    oy = int(client_bounds[1]) if (client_bounds and len(client_bounds) >= 2) else 0
    rcx = (sx - ox) + sw * 0.5
    rcy = (sy - oy) + sh * 0.5

    for ce in live_bag_state.get("cells") or ():
        cx, cy, cw, ch = int(ce.get("x", 0)), int(ce.get("y", 0)), int(ce.get("w", 0)), int(ce.get("h", 0))
        if cw > 0 and ch > 0 and (cx - 6) <= rcx <= (cx + cw + 6) and (cy - 6) <= rcy <= (cy + ch + 6):
            return True, (int(ce["row"]), int(ce["col"]))

    gb = live_bag_state.get("bounds")
    if isinstance(gb, (list, tuple)) and len(gb) == 4 and gb[2] > 0 and gb[3] > 0:
        gx, gy, gw, gh = int(gb[0]), int(gb[1]), int(gb[2]), int(gb[3])
        if (gx - 10) <= rcx <= (gx + gw + 10) and (gy - 10) <= rcy <= (gy + gh + 10):
            return True, None
    return False, None


def locate_slot_in_live_safe_pocket(
    live_bag_state: dict[str, Any] | None,
    slot: tuple[int, int, int, int] | None,
    client_bounds: tuple[int, int, int, int] | list[int] | None,
) -> tuple[bool, tuple[int, int] | None]:
    """Check whether screen-space `slot` sits inside the live death-protected `safe_pocket` ('금고') grid."""
    if not live_bag_state or not slot or len(slot) != 4:
        return False, None
    safe_cells = live_bag_state.get("safe_pocket_cells") or ()
    if not safe_cells:
        return False, None
    sx, sy, sw, sh = int(slot[0]), int(slot[1]), int(slot[2]), int(slot[3])
    ox = int(client_bounds[0]) if (client_bounds and len(client_bounds) >= 2) else 0
    oy = int(client_bounds[1]) if (client_bounds and len(client_bounds) >= 2) else 0
    rcx = (sx - ox) + sw * 0.5
    rcy = (sy - oy) + sh * 0.5

    for ce in safe_cells:
        cx, cy, cw, ch = int(ce.get("x", 0)), int(ce.get("y", 0)), int(ce.get("w", 0)), int(ce.get("h", 0))
        if cw > 0 and ch > 0 and (cx - 6) <= rcx <= (cx + cw + 6) and (cy - 6) <= rcy <= (cy + ch + 6):
            return True, (int(ce["row"]), int(ce["col"]))

    sb = live_bag_state.get("safe_pocket_bounds")
    if isinstance(sb, (list, tuple)) and len(sb) == 4 and sb[2] > 0 and sb[3] > 0:
        gx, gy, gw, gh = int(sb[0]), int(sb[1]), int(sb[2]), int(sb[3])
        if (gx - 8) <= rcx <= (gx + gw + 8) and (gy - 8) <= rcy <= (gy + gh + 8):
            return True, None
    return False, None
