"""Pre-Raid Tactical Briefing engine for HUNGER expedition maps (v0.9.0).

Aggregates the active character's live quest state (excluding completed and
chain-superseded prerequisites), map landmarks, required dungeon/room keys
(cross-checked against personal stash/bag), and collectible item shortages into
a 1-glance pre-raid card per expedition map.

Strictly local, read-only, non-combat, zero external calls.
"""

from __future__ import annotations

from typing import Any

from quest_map_guide import EXPEDITION_MAPS, resolve_map_quest_pins
from recommendation import evaluate_item


# Verified key hints per (quest_id, map_id) — matched against active items by English keyword(s).
# Optional 3rd tuple element indicates a verified non-key bypass route (so missing the key does not block quest progress).
QUEST_KEY_HINTS: dict[tuple[str, str], tuple[tuple[Any, ...], ...]] = {
    ("[메인] 피로 · 옛 시대의 보존물", "sarlat_farm"): (
        ("Undercroft Key", "지하 납골당(Undercroft) 동굴 입구 열쇠"),
    ),
    ("[메인] 루이 · 마지막 포로", "jacques_bridge"): (
        ("Jacques Folly", "자크 폴리(Jacques Folly) 지하 던전 열쇠"),
    ),
    ("[메인] 피로 · 실험 기록", "jacques_bridge"): (
        ("Jacques Folly", "자크 폴리(Jacques Folly) 던전 진입 열쇠"),
    ),
    ("[메인] 피로 · 자각몽", "jacques_bridge"): (
        ("Jacques Folly", "자크 폴리(Jacques Folly) 던전 진입 열쇠"),
    ),
    ("[메인] 엘루아즈 · 시나이산에서 내려와", "sarlat_farm"): (
        ("Silver Key", "가르니에 풍차 최상층 잠긴 문 (은 열쇠)"),
        (("Gold Key", "Bronze Key"), "가르니에 농장 잠긴 방 (금/청동 열쇠 또는 측면 창문 우회)", "측면 창문 우회 가능"),
    ),
}

MAP_ORDER: tuple[str, ...] = ("jacques_bridge", "sarlat_farm", "sombre_forest")


def _lookup_key_status(
    store,
    en_keyword: str | tuple[str, ...],
    purpose: str,
    bypass_note: str = "",
) -> dict[str, Any]:
    """Check whether the active character owns a matching key in stash/bag (supporting alternate keys & bypass routes)."""
    keywords = (en_keyword,) if isinstance(en_keyword, str) else tuple(en_keyword)
    bypassable = bool(bypass_note)
    candidates: list[dict[str, Any]] = []
    for kw_raw in keywords:
        kw = str(kw_raw).lower()
        row = store.db.execute(
            """SELECT id, ko, en FROM items
               WHERE active=1 AND (LOWER(en) LIKE ? OR LOWER(category)='keys' AND LOWER(en) LIKE ?)
               ORDER BY CASE WHEN LOWER(category)='keys' THEN 0 ELSE 1 END, LENGTH(en)
               LIMIT 1""",
            (f"%{kw}%", f"%{kw}%"),
        ).fetchone()
        if row is None:
            continue
        dec = evaluate_item(store, row["id"])
        safe_qty = store.count(row["id"], "safe_pocket") or 0
        carried = (dec.bag_qty or 0) + safe_qty
        in_stash = (dec.stash_qty or 0) > 0
        owned = carried + (dec.stash_qty or 0) > 0
        status_ko = (
            "지참 확인"
            if carried > 0
            else (
                "창고에서 챙기기"
                if in_stash
                else (f"우회 가능 ({bypass_note})" if bypassable else "소지 미확인")
            )
        )
        candidates.append(
            {
                "item_id": row["id"],
                "name_ko": dec.name_ko,
                "name_en": dec.name_en,
                "purpose": purpose,
                "stash_qty": dec.stash_qty,
                "bag_qty": dec.bag_qty,
                "safe_pocket_qty": safe_qty,
                "in_stash": in_stash,
                "owned": owned,
                "ready": carried > 0,
                "bypassable": bypassable,
                "alternative_ko": bypass_note,
                "status_ko": status_ko,
            }
        )
    if candidates:
        # Prefer carried key -> owned in stash -> primary canonical key
        candidates.sort(key=lambda c: (1 if c["ready"] else 0, 1 if c["owned"] else 0), reverse=True)
        return candidates[0]

    primary_kw = str(keywords[0])
    return {
        "item_id": None,
        "name_ko": primary_kw,
        "name_en": primary_kw,
        "purpose": purpose,
        "stash_qty": None,
        "bag_qty": None,
        "safe_pocket_qty": 0,
        "in_stash": False,
        "owned": False,
        "ready": False,
        "bypassable": bypassable,
        "alternative_ko": bypass_note,
        "status_ko": f"우회 가능 ({bypass_note})" if bypassable else "소지 미확인",
    }


def build_raid_briefing(store) -> dict[str, Any]:
    """Build per-map pre-raid tactical briefing and recommend the highest-value next expedition."""
    if hasattr(store, "sync_external_changes"):
        store.sync_external_changes()

    journal = store.planner.journal()
    maps_out: list[dict[str, Any]] = []

    for mid in MAP_ORDER:
        info = EXPEDITION_MAPS[mid]
        pins, _others = resolve_map_quest_pins(store, mid, include_reference_when_empty=False)
        active_pins = [p for p in pins if p.is_active and p.status != "user_bookmark"]

        seen_qids: list[str] = []
        quest_cards: list[dict[str, Any]] = []
        needed_items_map: dict[str, dict[str, Any]] = {}
        keys_seen: set[str] = set()
        key_checks: list[dict[str, Any]] = []
        conditional_qids: set[str] = set()

        for p in active_pins:
            q_meta = journal.get(p.quest_id) or {}
            cad_val = getattr(p, "cadence", "") or str(q_meta.get("cadence") or "")
            quest_cards.append(
                {
                    "quest_id": p.quest_id,
                    "cadence": cad_val,
                    "title_ko": p.title_ko,
                    "title_en": p.title_en,
                    "giver": p.giver,
                    "chain_label": p.chain_label,
                    "landmark_ko": p.landmark_ko,
                    "precision": p.precision,
                    "nx": p.nx,
                    "ny": p.ny,
                    "pin_id": p.pin_id,
                    "summary_ko": p.summary_ko,
                    "tip_ko": p.tip_ko,
                    "stock_lines": list(p.stock_lines),
                }
            )
            if p.quest_id in seen_qids:
                continue
            seen_qids.append(p.quest_id)

            # Check required keys for this quest on this map
            for hint in QUEST_KEY_HINTS.get((p.quest_id, mid), ()):
                kw_spec = hint[0]
                purpose = str(hint[1])
                bypass_note = str(hint[2]) if len(hint) >= 3 else ""
                dedup_token = "|".join(kw_spec) if isinstance(kw_spec, tuple) else str(kw_spec)
                k_status = _lookup_key_status(store, kw_spec, purpose, bypass_note)
                if not k_status.get("owned") and not k_status.get("bypassable"):
                    conditional_qids.add(p.quest_id)
                if dedup_token not in keys_seen:
                    keys_seen.add(dedup_token)
                    key_checks.append(k_status)

            # Collect needed items for this quest
            q = journal.get(p.quest_id)
            if q and q.get("requirements"):
                for iid, req in q["requirements"].items():
                    if iid in needed_items_map:
                        continue
                    try:
                        dec = evaluate_item(store, iid)
                    except Exception:
                        continue
                    needed_items_map[iid] = {
                        "item_id": iid,
                        "name_ko": dec.name_ko,
                        "required_qty": req.get("qty"),
                        "stash_qty": dec.stash_qty,
                        "bag_qty": dec.bag_qty,
                        "additional_needed": dec.additional_needed,
                        "badge": dec.badge,
                        "kind": dec.kind,
                    }

        unique_active_quests = len(seen_qids)
        conditional_count = len(conditional_qids)
        unblocked_count = max(0, unique_active_quests - conditional_count)
        shortage_items = [
            it for it in needed_items_map.values()
            if it["additional_needed"] is None or it["additional_needed"] > 0
        ]
        maps_out.append(
            {
                "map_id": mid,
                "name_ko": info.name_ko,
                "name_en": info.name_en,
                "active_quest_count": unique_active_quests,
                "unblocked_quest_count": unblocked_count,
                "conditional_quest_count": conditional_count,
                "pin_count": len(active_pins),
                "quests": quest_cards,
                "keys": key_checks,
                "items_to_loot": list(needed_items_map.values()),
                "shortage_count": len(shortage_items),
            }
        )

    all_unique_active_qids = {
        q["quest_id"]
        for m in maps_out
        for q in m["quests"]
    }
    active_map_count = sum(1 for m in maps_out if m["active_quest_count"] > 0)
    total_active_pins = sum(m["pin_count"] for m in maps_out)

    # Rank by immediately accessible quests first, then conditional/total quests, shortage items, and map order
    best = max(
        maps_out,
        key=lambda m: (
            m["unblocked_quest_count"],
            m["active_quest_count"],
            m["shortage_count"],
            -MAP_ORDER.index(m["map_id"]),
        ),
    )
    if best["active_quest_count"] > 0:
        rec_map_id = best["map_id"]
        rec_map_name = best["name_ko"]
        stash_only_keys = [k["name_ko"] for k in best["keys"] if not k["ready"] and k.get("in_stash")]
        missing_mandatory_keys = [
            k["name_ko"]
            for k in best["keys"]
            if not k["ready"] and not k.get("in_stash") and not k.get("bypassable")
        ]
        bypass_keys = [
            f"{k['name_ko']}({k.get('alternative_ko')})"
            for k in best["keys"]
            if not k["ready"] and not k.get("in_stash") and k.get("bypassable")
        ]
        note_parts: list[str] = []
        if stash_only_keys:
            note_parts.append(f"창고 열쇠 챙기기: {', '.join(stash_only_keys)}")
        if missing_mandatory_keys:
            note_parts.append(f"입장 열쇠 확인 필요: {', '.join(missing_mandatory_keys)}")
        if bypass_keys:
            note_parts.append(f"우회 경로 있음: {', '.join(bypass_keys)}")
        elif best["keys"] and not stash_only_keys and not missing_mandatory_keys:
            note_parts.append("필요 열쇠 지참 확인")
        key_note = (" · " + " / ".join(note_parts)) if note_parts else ""
        cond_note = (
            f" · 즉시 진입 {best['unblocked_quest_count']}건 / 열쇠 확인 {best['conditional_quest_count']}건"
            if best["conditional_quest_count"] > 0
            else ""
        )
        rec_reason = (
            f"{best['name_ko']} 진행 의뢰 {best['active_quest_count']}건 ({best['pin_count']}곳{cond_note}){key_note} "
            f"— 전체 활성 의뢰 {len(all_unique_active_qids)}건 · 지도 {active_map_count}개 · 지점 {total_active_pins}곳"
        )
    else:
        rec_map_id = ""
        rec_map_name = "선택 대기"
        rec_reason = (
            "현재 활성화된 원정 퀘스트가 없습니다. 인게임 일지/추적기에서 F5를 눌러 "
            "진행 중인 퀘스트를 동기화하거나 의뢰 탭에서 직접 선택해 주세요."
        )

    active_daily_count = sum(
        1
        for qk, qv in journal.items()
        if qv.get("state") in ("in_progress", "pinned")
        and (qv.get("cadence") == "일간" or str(qk).startswith("[일간]"))
    )
    active_weekly_count = sum(
        1
        for qk, qv in journal.items()
        if qv.get("state") in ("in_progress", "pinned")
        and (qv.get("cadence") in ("주간", "월간") or str(qk).startswith(("[주간]", "[월간]")))
    )

    return {
        "recommended_map_id": rec_map_id,
        "recommended_map_name": rec_map_name,
        "recommended_reason": rec_reason,
        "total_active_map_quests": len(all_unique_active_qids),
        "active_map_count": active_map_count,
        "total_active_pins": total_active_pins,
        "active_daily_count": active_daily_count,
        "active_weekly_count": active_weekly_count,
        "maps": maps_out,
    }
